"""Single stateful LangGraph AI Investigation Agent with bounded ReAct & Evidence-Verifier loop."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers import LLMProvider, MockRuleBasedProvider, SynthesizedReport
from app.ai.tools import TOOL_SCHEMAS, PlatformToolset, canonical_tool_signature
from app.core.errors import NotFoundError
from app.models.incident import Incident, IncidentEvent
from app.models.service import Service

UNCONFIRMED_PREFIX = "Unconfirmed hypothesis (insufficient tool evidence): "


class InvestigationState(TypedDict, total=False):
    incident_id: str
    organization_id: str
    incident: dict[str, Any]
    pending_tool_calls: list[dict[str, Any]]
    seen_signatures: list[str]
    observations: list[dict[str, Any]]
    historical: list[dict[str, Any]]
    steps_taken: int
    max_steps: int
    reflection_retries: int
    max_reflection_retries: int
    verification_feedback: str | None
    evidence_verified: bool
    draft_report: dict[str, Any]
    final_report: dict[str, Any]
    llm_provider: str


@dataclass(slots=True)
class InvestigationResult:
    incident_id: uuid.UUID
    summary: str
    affected_services: list[str]
    timeline: list[dict[str, Any]]
    probable_root_cause: str
    supporting_evidence: list[dict[str, Any]]
    confidence_score: float
    recommended_actions: list[dict[str, Any]]
    evidence_verified: bool
    tool_calls_count: int
    reflection_retries: int
    llm_provider: str


def _build_investigation_graph(
    session: AsyncSession,
    toolset: PlatformToolset,
    provider: LLMProvider,
) -> Any:
    """Compile the single LangGraph StateGraph matching NexusOps technical blueprint Section 8."""

    async def gather_context(state: InvestigationState) -> dict[str, Any]:
        inc_id = uuid.UUID(state["incident_id"])
        org_id = uuid.UUID(state["organization_id"])
        incident = (
            await session.execute(
                select(Incident).where(
                    Incident.id == inc_id, Incident.organization_id == org_id
                )
            )
        ).scalar_one_or_none()
        if incident is None:
            raise NotFoundError("incident not found")

        service = await session.get(Service, incident.service_id)
        events = list(
            (
                await session.execute(
                    select(IncidentEvent)
                    .where(IncidentEvent.incident_id == incident.id)
                    .order_by(IncidentEvent.created_at.asc())
                )
            ).scalars()
        )
        return {
            "incident": {
                "id": str(incident.id),
                "organization_id": str(incident.organization_id),
                "service_id": str(incident.service_id),
                "service_name": service.name if service else str(incident.service_id),
                "title": incident.title,
                "severity": incident.severity,
                "status": incident.status,
                "dedup_key": incident.dedup_key,
                "started_at": incident.started_at.isoformat(),
                "events": [
                    {
                        "event_type": e.event_type,
                        "description": e.description,
                        "payload": e.payload,
                        "created_at": e.created_at.isoformat(),
                    }
                    for e in events[-10:]
                ],
            },
            "llm_provider": provider.provider_name,
        }

    async def planner(state: InvestigationState) -> dict[str, Any]:
        steps_taken = state.get("steps_taken", 0)
        max_steps = state.get("max_steps", 6)
        remaining = max(0, max_steps - steps_taken)
        if remaining <= 0:
            return {"pending_tool_calls": []}

        decision = await provider.plan_next_step(
            incident=state["incident"],
            observations=state.get("observations", []),
            available_tools=TOOL_SCHEMAS,
            verification_feedback=state.get("verification_feedback"),
            remaining_steps=remaining,
        )
        if decision.action != "call_tools" or not decision.tool_calls:
            return {"pending_tool_calls": []}

        seen = set(state.get("seen_signatures", []))
        deduped: list[dict[str, Any]] = []
        for req in decision.tool_calls:
            sig = canonical_tool_signature(req.tool, req.args)
            if sig in seen:
                continue
            seen.add(sig)
            deduped.append(
                {
                    "tool": req.tool,
                    "args": req.args,
                    "rationale": req.rationale,
                    "signature": sig,
                }
            )
            if len(deduped) >= remaining:
                break

        return {"pending_tool_calls": deduped}

    def route_after_planner(
        state: InvestigationState,
    ) -> Literal["execute_tools", "historical_cross_check"]:
        if state.get("pending_tool_calls"):
            return "execute_tools"
        return "historical_cross_check"

    async def execute_tools(state: InvestigationState) -> dict[str, Any]:
        observations = list(state.get("observations", []))
        seen = list(state.get("seen_signatures", []))
        steps_taken = state.get("steps_taken", 0)

        for call in state.get("pending_tool_calls", []):
            sig = call["signature"]
            if sig in seen:
                continue
            result = await toolset.execute(call["tool"], call["args"])
            obs_id = f"obs-{len(observations) + 1}"
            observations.append(
                {
                    "observation_id": obs_id,
                    "tool": call["tool"],
                    "args": call["args"],
                    "rationale": call.get("rationale", ""),
                    "executed_at": datetime.now(UTC).isoformat(),
                    "result": result,
                }
            )
            seen.append(sig)
            steps_taken += 1

        return {
            "observations": observations,
            "seen_signatures": seen,
            "steps_taken": steps_taken,
            "pending_tool_calls": [],
        }

    async def historical_cross_check(state: InvestigationState) -> dict[str, Any]:
        # Run RAG / historical cross-check once per investigation (deduped via seen_signatures).
        historical = list(state.get("historical", []))
        seen = list(state.get("seen_signatures", []))
        incident = state["incident"]
        query_parts = [incident["title"], incident.get("service_name", "")]
        for obs in state.get("observations", []):
            res = obs.get("result") or {}
            if obs["tool"] == "search_logs":
                for ev in (res.get("events") or [])[:2]:
                    if ev.get("severity") in ("error", "critical"):
                        query_parts.append(str(ev.get("message", "")))
            elif obs["tool"] == "fetch_metrics":
                for b in (res.get("breached_rules") or [])[:2]:
                    query_parts.append(str(b.get("metric_name", "")))
        query_text = " ".join(p for p in query_parts if p).strip()

        for tool_name, args in (
            ("search_historical_incidents", {"query_text": query_text, "top_k": 5}),
            ("search_operational_docs", {"query_text": query_text, "top_k": 3}),
        ):
            sig = canonical_tool_signature(tool_name, args)
            if sig in seen:
                continue
            result = await toolset.execute(tool_name, args)
            obs_id = f"hist-{len(historical) + 1}"
            historical.append(
                {
                    "observation_id": obs_id,
                    "tool": tool_name,
                    "args": args,
                    "executed_at": datetime.now(UTC).isoformat(),
                    "result": result,
                }
            )
            seen.append(sig)

        return {"historical": historical, "seen_signatures": seen}

    async def synthesize_report(state: InvestigationState) -> dict[str, Any]:
        report: SynthesizedReport = await provider.synthesize_report(
            incident=state["incident"],
            observations=state.get("observations", []),
            historical=state.get("historical", []),
            verification_feedback=state.get("verification_feedback"),
        )
        return {
            "draft_report": {
                "summary": report.summary,
                "affected_services": (
                    report.affected_services or [state["incident"]["service_name"]]
                ),
                "timeline": report.timeline,
                "probable_root_cause": report.probable_root_cause,
                "supporting_evidence": report.supporting_evidence,
                "confidence_score": max(0.0, min(1.0, float(report.confidence_score))),
                "recommended_actions": [
                    {**act, "requires_approval": True} for act in report.recommended_actions
                ],
            }
        }

    async def verify_evidence(state: InvestigationState) -> dict[str, Any]:
        """Evidence-Verifier Reflection Node.

        Ensures every cited evidence item maps to a real observation from this run and
        prevents presenting an unverified hypothesis as a confirmed root cause.
        """
        draft = dict(state["draft_report"])
        all_obs = list(state.get("observations", [])) + list(state.get("historical", []))
        obs_by_id = {obs["observation_id"]: obs for obs in all_obs}

        valid_evidence: list[dict[str, Any]] = []
        invalid_citations = 0
        runtime_signal_cited = False

        for item in draft.get("supporting_evidence") or []:
            obs_id = str(item.get("observation_id", ""))
            matched = obs_by_id.get(obs_id)
            if matched is None:
                invalid_citations += 1
                continue
            if item.get("tool") and item["tool"] != matched["tool"]:
                invalid_citations += 1
                continue
            finding = str(item.get("finding", "")).strip()
            if not finding:
                invalid_citations += 1
                continue
            valid_evidence.append(
                {
                    "observation_id": obs_id,
                    "tool": matched["tool"],
                    "finding": finding,
                    "details": dict(item.get("details") or {}),
                }
            )
            if matched["tool"] in (
                "fetch_metrics",
                "search_logs",
                "get_distributed_traces",
            ) and (matched.get("result") or {}).get("has_signal"):
                runtime_signal_cited = True

        # Does the report have real, verified runtime evidence backing its conclusion?
        is_verified = invalid_citations == 0 and len(valid_evidence) > 0 and runtime_signal_cited
        retries = state.get("reflection_retries", 0)
        max_retries = state.get("max_reflection_retries", 1)

        if not is_verified and retries < max_retries:
            reasons: list[str] = []
            if invalid_citations > 0:
                reasons.append(
                    f"{invalid_citations} citation(s) did not match real tool observations"
                )
            if not runtime_signal_cited:
                reasons.append("no corroborating runtime telemetry/log/metric signal was cited")
            feedback = (
                "Evidence verification failed: "
                + "; ".join(reasons)
                + ". Gather additional telemetry or cite exact observation_ids."
            )
            return {
                "reflection_retries": retries + 1,
                "verification_feedback": feedback,
                "evidence_verified": False,
            }

        draft["supporting_evidence"] = valid_evidence
        if not is_verified:
            draft["confidence_score"] = round(min(float(draft["confidence_score"]), 0.35), 2)
            root = str(draft.get("probable_root_cause", "")).strip()
            if not root.lower().startswith("unconfirmed hypothesis"):
                draft["probable_root_cause"] = f"{UNCONFIRMED_PREFIX}{root}"

        return {
            "evidence_verified": is_verified,
            "verification_feedback": None,
            "final_report": draft,
        }

    def route_after_verify(state: InvestigationState) -> Literal["planner", "__end__"]:
        if state.get("final_report") is not None:
            return END
        return "planner"

    graph = StateGraph(InvestigationState)
    graph.add_node("gather_context", gather_context)
    graph.add_node("planner", planner)
    graph.add_node("execute_tools", execute_tools)
    graph.add_node("historical_cross_check", historical_cross_check)
    graph.add_node("synthesize_report", synthesize_report)
    graph.add_node("verify_evidence", verify_evidence)

    graph.add_edge(START, "gather_context")
    graph.add_edge("gather_context", "planner")
    graph.add_conditional_edges(
        "planner",
        route_after_planner,
        {
            "execute_tools": "execute_tools",
            "historical_cross_check": "historical_cross_check",
        },
    )
    graph.add_edge("execute_tools", "planner")
    graph.add_edge("historical_cross_check", "synthesize_report")
    graph.add_edge("synthesize_report", "verify_evidence")
    graph.add_conditional_edges(
        "verify_evidence",
        route_after_verify,
        {"planner": "planner", END: END},
    )
    return graph.compile()


async def run_incident_investigation(
    session: AsyncSession,
    redis: Redis | None,
    *,
    organization_id: uuid.UUID,
    incident_id: uuid.UUID,
    provider: LLMProvider | None = None,
    max_steps: int = 6,
    max_reflection_retries: int = 1,
) -> InvestigationResult:
    """Execute the single LangGraph incident investigation agent and return structured results."""
    active_provider = provider or MockRuleBasedProvider()
    toolset = PlatformToolset(session=session, redis=redis, organization_id=organization_id)
    compiled = _build_investigation_graph(
        session=session, toolset=toolset, provider=active_provider
    )

    initial_state: InvestigationState = {
        "incident_id": str(incident_id),
        "organization_id": str(organization_id),
        "pending_tool_calls": [],
        "seen_signatures": [],
        "observations": [],
        "historical": [],
        "steps_taken": 0,
        "max_steps": max(1, max_steps),
        "reflection_retries": 0,
        "max_reflection_retries": max(0, max_reflection_retries),
        "verification_feedback": None,
        "evidence_verified": False,
    }
    final_state: InvestigationState = await compiled.ainvoke(initial_state)
    report = final_state["final_report"]
    total_tool_calls = len(final_state.get("observations", [])) + len(
        final_state.get("historical", [])
    )

    return InvestigationResult(
        incident_id=incident_id,
        summary=report["summary"],
        affected_services=report["affected_services"],
        timeline=report["timeline"],
        probable_root_cause=report["probable_root_cause"],
        supporting_evidence=report["supporting_evidence"],
        confidence_score=float(report["confidence_score"]),
        recommended_actions=report["recommended_actions"],
        evidence_verified=bool(final_state.get("evidence_verified", False)),
        tool_calls_count=total_tool_calls,
        reflection_retries=int(final_state.get("reflection_retries", 0)),
        llm_provider=final_state.get("llm_provider", active_provider.provider_name),
    )
