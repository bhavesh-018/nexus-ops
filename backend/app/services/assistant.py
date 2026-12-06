"""Evidence-grounded AI Operations Assistant reusing the read-only PlatformToolset."""

from __future__ import annotations

import uuid

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers import create_llm_provider
from app.ai.tools import PlatformToolset
from app.core.config import Settings
from app.models.enums import IncidentStatus
from app.models.incident import Incident
from app.models.investigation import InvestigationReport
from app.models.service import Service
from app.schemas.investigation import AssistantAskRequest, AssistantAskResponse, AssistantCitation
from app.services import incidents as incident_service
from app.services import service_registry


async def ask_operations_assistant(
    session: AsyncSession,
    redis: Redis | None,
    settings: Settings,
    *,
    organization_id: uuid.UUID,
    request: AssistantAskRequest,
) -> AssistantAskResponse:
    """Answer an operational question strictly from tenant-scoped read-only platform tools."""
    provider = create_llm_provider(settings)
    toolset = PlatformToolset(session=session, redis=redis, organization_id=organization_id)
    question = request.question.strip()
    q_lower = question.lower()

    citations: list[AssistantCitation] = []
    answer_sections: list[str] = []
    followups: list[str] = []
    evidence_backed = False

    target_service_id: uuid.UUID | None = None
    target_service_name: str | None = None

    # 1. If an explicit incident_id is provided, verify tenant ownership and inspect it.
    if request.incident_id is not None:
        incident = await incident_service.get_incident(
            session, organization_id, request.incident_id
        )
        target_service_id = incident.service_id
        latest_report = (
            await session.execute(
                select(InvestigationReport)
                .where(InvestigationReport.incident_id == incident.id)
                .order_by(InvestigationReport.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest_report is not None:
            evidence_backed = latest_report.evidence_verified
            answer_sections.append(
                f"Latest AI report for '{incident.title}' "
                f"(confidence {int(round(latest_report.confidence_score * 100))}%, "
                f"{'verified' if latest_report.evidence_verified else 'unconfirmed'}): "
                f"{latest_report.probable_root_cause}"
            )
            citations.append(
                AssistantCitation(
                    tool="investigation_reports",
                    summary=latest_report.summary,
                    details={
                        "report_id": str(latest_report.id),
                        "confidence_score": latest_report.confidence_score,
                        "evidence_verified": latest_report.evidence_verified,
                    },
                )
            )
        else:
            answer_sections.append(
                f"Incident '{incident.title}' is currently '{incident.status}' "
                f"(severity={incident.severity}) with no AI investigation report yet."
            )
            followups.append(
                "Run an AI investigation on this incident to collect full RCA evidence."
            )

    # 2. Resolve target service from explicit service_id or question text match.
    services = list(
        (
            await session.execute(
                select(Service).where(Service.organization_id == organization_id)
            )
        ).scalars()
    )
    if request.service_id is not None:
        svc = await service_registry.get_service(session, organization_id, request.service_id)
        target_service_id = svc.id
        target_service_name = svc.name
    elif target_service_id is not None:
        matched = next((s for s in services if s.id == target_service_id), None)
        if matched:
            target_service_name = matched.name
    else:
        for svc in services:
            if svc.name.lower() in q_lower or svc.slug.lower() in q_lower:
                target_service_id = svc.id
                target_service_name = svc.name
                break

    # 3. Run read-only platform tools for the matched service (or workspace overview).
    if target_service_id is not None:
        health = await toolset.get_service_health(str(target_service_id))
        metrics = await toolset.fetch_metrics(str(target_service_id), window_minutes=60)
        logs = await toolset.search_logs(service_id=str(target_service_id), window_minutes=60)

        citations.append(
            AssistantCitation(
                tool="get_service_health",
                summary=str(health.get("summary", "")),
                details={
                    "status": health.get("status"),
                    "active_incidents_count": health.get("active_incidents_count", 0),
                },
            )
        )
        citations.append(
            AssistantCitation(
                tool="fetch_metrics",
                summary=str(metrics.get("summary", "")),
                details={
                    "breached_rules": metrics.get("breached_rules", []),
                    "anomalies": metrics.get("anomalies", []),
                },
            )
        )
        citations.append(
            AssistantCitation(
                tool="search_logs",
                summary=str(logs.get("summary", "")),
                details={
                    "error_count": logs.get("error_count", 0),
                    "warning_count": logs.get("warning_count", 0),
                },
            )
        )

        if metrics.get("has_signal") or logs.get("has_signal") or health.get("has_signal"):
            evidence_backed = True

        svc_label = target_service_name or str(target_service_id)
        parts: list[str] = [str(health.get("summary", f"Checked service {svc_label}."))]
        breaches = metrics.get("breached_rules") or []
        anomalies = metrics.get("anomalies") or []
        if breaches:
            breach_desc = ", ".join(
                f"{b['metric_name']}={b['observed']} ({b['operator']} {b['threshold']})"
                for b in breaches[:3]
            )
            parts.append(f"Breached thresholds: {breach_desc}.")
        elif anomalies:
            parts.append(f"Elevated metrics: {', '.join(anomalies[:3])}.")
        if logs.get("error_count", 0) > 0:
            top_msg = logs["events"][0]["message"]
            parts.append(
                f"Recent logs show {logs['error_count']} error/critical event(s), "
                f"most recently: '{top_msg}'."
            )
        answer_sections.append(" ".join(parts))

        if logs.get("trace_ids"):
            trace_res = await toolset.get_distributed_traces(trace_id=logs["trace_ids"][0])
            citations.append(
                AssistantCitation(
                    tool="get_distributed_traces",
                    summary=str(trace_res.get("summary", "")),
                    details={
                        "trace_id": trace_res.get("trace_id"),
                        "services_involved": trace_res.get("services_involved", []),
                    },
                )
            )
            if trace_res.get("has_signal"):
                evidence_backed = True
    else:
        # Workspace-wide summary across org services & active incidents
        active_incidents = list(
            (
                await session.execute(
                    select(Incident)
                    .where(
                        Incident.organization_id == organization_id,
                        Incident.status != IncidentStatus.RESOLVED.value,
                    )
                    .order_by(Incident.started_at.desc())
                    .limit(10)
                )
            ).scalars()
        )
        unhealthy = [s.name for s in services if s.status in ("degraded", "down")]
        evidence_backed = len(services) > 0 or len(active_incidents) > 0
        citations.append(
            AssistantCitation(
                tool="workspace_inventory",
                summary=(
                    f"{len(services)} registered service(s), {len(unhealthy)} unhealthy, "
                    f"{len(active_incidents)} active incident(s)."
                ),
                details={
                    "unhealthy_services": unhealthy,
                    "active_incident_titles": [inc.title for inc in active_incidents[:5]],
                },
            )
        )
        if active_incidents:
            titles = "; ".join(
                f"{inc.title} ({inc.severity}/{inc.status})" for inc in active_incidents[:3]
            )
            answer_sections.append(
                f"Currently {len(active_incidents)} active incident(s) across {len(services)} "
                f"service(s): {titles}."
            )
        else:
            answer_sections.append(
                f"All {len(services)} registered service(s) currently have 0 active incidents."
            )

    # 4. Always cross-check historical incidents and runbooks for operational context.
    hist = await toolset.search_historical_incidents(question, top_k=3)
    docs = await toolset.search_operational_docs(question, top_k=2)
    if hist.get("match_count", 0) > 0:
        citations.append(
            AssistantCitation(
                tool="search_historical_incidents",
                summary=str(hist.get("summary", "")),
                details={"top_match": hist["matches"][0]["title"]},
            )
        )
        answer_sections.append(
            f"Historical context: found {hist['match_count']} similar resolved incident(s), "
            f"including '{hist['matches'][0]['title']}'."
        )
    if docs.get("match_count", 0) > 0:
        doc = docs["matches"][0]
        citations.append(
            AssistantCitation(
                tool="search_operational_docs",
                summary=f"Matched runbook '{doc['title']}'.",
                details={"runbook_id": doc["id"]},
            )
        )
        answer_sections.append(f"Runbook guidance ({doc['title']}): {doc['guidance']}")

    if not followups:
        followups = [
            "Which services currently have active incidents or threshold breaches?",
            "Show recent error logs and correlated traces for the affected service.",
        ]

    answer_text = " ".join(s.strip() for s in answer_sections if s.strip())
    if not answer_text:
        answer_text = (
            "Insufficient platform telemetry found to answer this question conclusively. "
            "Specify a service or incident to inspect live metrics and logs."
        )

    return AssistantAskResponse(
        question=question,
        answer=answer_text,
        evidence_backed=evidence_backed,
        citations=citations,
        suggested_followups=followups,
        llm_provider=provider.provider_name,
    )
