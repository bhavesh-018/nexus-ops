"""Seven strictly tenant-scoped, read-only platform tools for the AI Investigation Agent."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import IncidentStatus
from app.models.incident import Incident, IncidentEvent
from app.models.service import MonitoringConfig, Service
from app.models.telemetry import Metric, TelemetryEvent
from app.services import alerting, dependencies, health_cache, knowledge

# Built-in SRE runbooks used until Phase 5 populates pgvector knowledge_documents.
_BUILTIN_RUNBOOKS: list[dict[str, Any]] = [
    {
        "id": "runbook-db-pool",
        "title": "Database Connection Pool Exhaustion",
        "keywords": ["pool", "database", "db", "connection", "exhausted", "postgres", "timeout"],
        "guidance": (
            "Verify active vs max pool connections, identify long-running queries or connection "
            "leaks, and consider scaling pool size or restarting leaked workers after human review."
        ),
    },
    {
        "id": "runbook-latency-cascade",
        "title": "Upstream Latency Spike & 504 Timeout Cascade",
        "keywords": ["latency", "slow", "timeout", "504", "p95", "upstream", "cascade"],
        "guidance": (
            "Correlate trace_id across caller and callee services to isolate the slowest hop. "
            "Verify circuit-breaker thresholds and downstream health before scaling replicas."
        ),
    },
    {
        "id": "runbook-error-rate",
        "title": "Elevated HTTP 5xx / Error Rate Surge",
        "keywords": ["error", "500", "502", "503", "5xx", "exception", "crash", "failure"],
        "guidance": (
            "Inspect recent deployments and error-severity logs for stack traces. "
            "Prepare rollback or traffic-shift remediation for human approval."
        ),
    },
    {
        "id": "runbook-resource-saturation",
        "title": "CPU or Memory Saturation",
        "keywords": ["cpu", "memory", "oom", "saturation", "throttl", "gc"],
        "guidance": (
            "Compare CPU/memory curves against request volume. Capture profiling snapshots "
            "and verify container resource limits before scaling out."
        ),
    },
]

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "get_service_health",
        "description": (
            "Fetch current service status, Redis cached health, active incidents, and "
            "enabled monitoring thresholds for a service."
        ),
        "parameters": {"service_id": "UUID string of the target service"},
    },
    {
        "name": "search_logs",
        "description": (
            "Query structured telemetry_events logs for errors, warnings, stack traces, "
            "and correlated trace_ids within a time window."
        ),
        "parameters": {
            "service_id": "optional UUID string",
            "severity": "optional: debug|info|warning|error|critical",
            "trace_id": "optional trace_id",
            "window_minutes": "integer lookback window (default 60)",
        },
    },
    {
        "name": "fetch_metrics",
        "description": (
            "Query metrics for a service (latency_p95_ms, error_rate_percent, cpu_percent, "
            "memory_percent, db_pool_active, etc.) and detect breached thresholds."
        ),
        "parameters": {
            "service_id": "UUID string of the target service",
            "metric_names": "optional list of metric names",
            "window_minutes": "integer lookback window (default 60)",
        },
    },
    {
        "name": "get_distributed_traces",
        "description": (
            "Retrieve correlated distributed trace spans across services by trace_id "
            "(or latest error trace for a service_id)."
        ),
        "parameters": {
            "trace_id": "optional trace_id string",
            "service_id": "optional UUID string to locate latest error trace",
        },
    },
    {
        "name": "inspect_dependencies",
        "description": (
            "Inspect upstream and downstream service dependencies to estimate blast radius."
        ),
        "parameters": {"service_id": "UUID string of the target service"},
    },
    {
        "name": "search_historical_incidents",
        "description": (
            "Search prior resolved incidents in the same organization for similar failures."
        ),
        "parameters": {
            "query_text": "keywords describing the failure symptoms",
            "top_k": "integer max results (default 5)",
        },
    },
    {
        "name": "search_operational_docs",
        "description": (
            "Search operational runbooks and architecture docs matching incident symptoms."
        ),
        "parameters": {
            "query_text": "keywords describing the failure symptoms",
            "top_k": "integer max results (default 3)",
        },
    },
]


def canonical_tool_signature(tool_name: str, args: dict[str, Any]) -> str:
    """Stable key for tool-call deduplication inside the bounded ReAct loop."""
    return f"{tool_name}:{json.dumps(args, sort_keys=True, default=str)}"


def _parse_uuid(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _tokenize(text: str) -> set[str]:
    cleaned = "".join(ch.lower() if ch.isalnum() else " " for ch in text)
    return {tok for tok in cleaned.split() if len(tok) >= 3}


class PlatformToolset:
    """Executes all 7 read-only platform tools strictly within a single organization."""

    def __init__(
        self,
        session: AsyncSession,
        redis: Redis | None,
        organization_id: uuid.UUID,
    ) -> None:
        self.session = session
        self.redis = redis
        self.organization_id = organization_id

    async def execute(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        dispatch = {
            "get_service_health": self.get_service_health,
            "search_logs": self.search_logs,
            "fetch_metrics": self.fetch_metrics,
            "get_distributed_traces": self.get_distributed_traces,
            "inspect_dependencies": self.inspect_dependencies,
            "search_historical_incidents": self.search_historical_incidents,
            "search_operational_docs": self.search_operational_docs,
        }
        handler = dispatch.get(tool_name)
        if handler is None:
            return {"error": f"unknown tool: {tool_name}", "has_signal": False}
        try:
            return await handler(**args)
        except TypeError as exc:
            return {"error": f"invalid arguments for {tool_name}: {exc}", "has_signal": False}

    async def _get_org_service(self, service_id: str | None) -> Service | None:
        sid = _parse_uuid(service_id)
        if sid is None:
            return None
        res = await self.session.execute(
            select(Service).where(
                Service.id == sid, Service.organization_id == self.organization_id
            )
        )
        return res.scalar_one_or_none()

    async def get_service_health(self, service_id: str) -> dict[str, Any]:
        service = await self._get_org_service(service_id)
        if service is None:
            return {"error": "service not found", "has_signal": False}

        cached = (
            await health_cache.get_service_health(self.redis, service.id) if self.redis else None
        )

        active_rows = list(
            (
                await self.session.execute(
                    select(Incident)
                    .where(
                        Incident.organization_id == self.organization_id,
                        Incident.service_id == service.id,
                        Incident.status != IncidentStatus.RESOLVED.value,
                    )
                    .order_by(Incident.started_at.desc())
                )
            ).scalars()
        )
        rules = list(
            (
                await self.session.execute(
                    select(MonitoringConfig).where(
                        MonitoringConfig.service_id == service.id,
                        MonitoringConfig.enabled.is_(True),
                    )
                )
            ).scalars()
        )
        has_signal = service.status in ("degraded", "down") or len(active_rows) > 0
        return {
            "service_id": str(service.id),
            "service_name": service.name,
            "environment": service.environment,
            "tier": service.tier,
            "status": service.status,
            "cache_hit": cached is not None,
            "active_incidents_count": len(active_rows),
            "active_incidents": [
                {
                    "id": str(inc.id),
                    "title": inc.title,
                    "severity": inc.severity,
                    "status": inc.status,
                    "dedup_key": inc.dedup_key,
                }
                for inc in active_rows[:10]
            ],
            "monitoring_rules": [
                {
                    "metric_name": r.metric_name,
                    "operator": r.operator,
                    "threshold_value": r.threshold_value,
                    "severity": r.severity,
                }
                for r in rules
            ],
            "has_signal": has_signal,
            "summary": (
                f"Service '{service.name}' ({service.environment}) is currently "
                f"'{service.status}' with {len(active_rows)} active incident(s) and "
                f"{len(rules)} enabled threshold rule(s)."
            ),
        }

    async def search_logs(
        self,
        service_id: str | None = None,
        severity: str | None = None,
        trace_id: str | None = None,
        window_minutes: int = 60,
        limit: int = 30,
    ) -> dict[str, Any]:
        window_minutes = max(1, min(int(window_minutes), 10_080))
        limit = max(1, min(int(limit), 100))
        since = datetime.now(UTC) - timedelta(minutes=window_minutes)

        query = (
            select(TelemetryEvent, Service.name)
            .join(Service, TelemetryEvent.service_id == Service.id)
            .where(
                Service.organization_id == self.organization_id,
                TelemetryEvent.occurred_at >= since,
            )
        )
        if service_id:
            sid = _parse_uuid(service_id)
            if sid is None:
                return {"error": "invalid service_id", "events": [], "has_signal": False}
            query = query.where(TelemetryEvent.service_id == sid)
        if severity:
            query = query.where(TelemetryEvent.severity == severity.lower())
        if trace_id:
            query = query.where(TelemetryEvent.trace_id == trace_id)

        ordered = query.order_by(TelemetryEvent.occurred_at.desc()).limit(limit)
        rows = list((await self.session.execute(ordered)).all())
        events = [
            {
                "id": str(ev.id),
                "service_id": str(ev.service_id),
                "service_name": svc_name,
                "event_type": ev.event_type,
                "severity": ev.severity,
                "trace_id": ev.trace_id,
                "message": ev.message,
                "attributes": ev.attributes,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev, svc_name in rows
        ]
        error_events = [e for e in events if e["severity"] in ("error", "critical")]
        warning_events = [e for e in events if e["severity"] == "warning"]
        trace_ids = list(dict.fromkeys(e["trace_id"] for e in events if e["trace_id"]))

        return {
            "count": len(events),
            "error_count": len(error_events),
            "warning_count": len(warning_events),
            "trace_ids": trace_ids[:10],
            "events": events,
            "window_minutes": window_minutes,
            "has_signal": len(error_events) > 0 or len(warning_events) > 0,
            "summary": (
                f"Retrieved {len(events)} log event(s) in the last {window_minutes}m: "
                f"{len(error_events)} error/critical, {len(warning_events)} warning, "
                f"{len(trace_ids)} unique trace_id(s)."
            ),
        }

    async def fetch_metrics(
        self,
        service_id: str,
        metric_names: list[str] | None = None,
        window_minutes: int = 60,
    ) -> dict[str, Any]:
        service = await self._get_org_service(service_id)
        if service is None:
            return {"error": "service not found", "metrics": {}, "has_signal": False}

        window_minutes = max(1, min(int(window_minutes), 10_080))
        since = datetime.now(UTC) - timedelta(minutes=window_minutes)

        agg_query = (
            select(
                Metric.name,
                func.count(Metric.id).label("cnt"),
                func.min(Metric.value).label("min_val"),
                func.max(Metric.value).label("max_val"),
                func.avg(Metric.value).label("avg_val"),
            )
            .where(Metric.service_id == service.id, Metric.recorded_at >= since)
            .group_by(Metric.name)
        )
        if metric_names:
            agg_query = agg_query.where(Metric.name.in_(metric_names))
        agg_rows = list((await self.session.execute(agg_query)).all())

        latest_map: dict[str, float] = {}
        for row in agg_rows:
            latest = (
                await self.session.execute(
                    select(Metric.value)
                    .where(
                        Metric.service_id == service.id,
                        Metric.name == row.name,
                        Metric.recorded_at >= since,
                    )
                    .order_by(Metric.recorded_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if latest is not None:
                latest_map[row.name] = float(latest)

        rules = list(
            (
                await self.session.execute(
                    select(MonitoringConfig).where(
                        MonitoringConfig.service_id == service.id,
                        MonitoringConfig.enabled.is_(True),
                    )
                )
            ).scalars()
        )
        rules_by_metric: dict[str, list[MonitoringConfig]] = {}
        for r in rules:
            rules_by_metric.setdefault(r.metric_name, []).append(r)

        metrics_summary: dict[str, dict[str, Any]] = {}
        breached_rules: list[dict[str, Any]] = []
        for row in agg_rows:
            max_v = round(float(row.max_val), 3)
            min_v = round(float(row.min_val), 3)
            avg_v = round(float(row.avg_val), 3)
            latest_v = round(latest_map.get(row.name, max_v), 3)
            metrics_summary[row.name] = {
                "count": int(row.cnt),
                "min": min_v,
                "max": max_v,
                "avg": avg_v,
                "latest": latest_v,
            }
            for rule in rules_by_metric.get(row.name, []):
                check_val = min_v if rule.operator in ("lt", "lte") else max_v
                if alerting.is_threshold_breached(rule.operator, check_val, rule.threshold_value):
                    breached_rules.append(
                        {
                            "metric_name": row.name,
                            "operator": rule.operator,
                            "threshold": rule.threshold_value,
                            "observed": check_val,
                            "severity": rule.severity,
                        }
                    )

        anomalies: list[str] = []
        err_metric = metrics_summary.get("error_rate_percent")
        if err_metric and err_metric["max"] >= 5.0:
            anomalies.append(f"error_rate_percent peaked at {err_metric['max']}%")
        lat_metric = metrics_summary.get("latency_p95_ms")
        if lat_metric and lat_metric["max"] >= 500.0:
            anomalies.append(f"latency_p95_ms peaked at {lat_metric['max']}ms")
        if "cpu_percent" in metrics_summary and metrics_summary["cpu_percent"]["max"] >= 80.0:
            anomalies.append(f"cpu_percent peaked at {metrics_summary['cpu_percent']['max']}%")
        if "db_pool_active" in metrics_summary and metrics_summary["db_pool_active"]["max"] >= 18.0:
            anomalies.append(
                f"db_pool_active saturated at {metrics_summary['db_pool_active']['max']}"
            )

        has_signal = len(breached_rules) > 0 or len(anomalies) > 0
        return {
            "service_id": str(service.id),
            "service_name": service.name,
            "window_minutes": window_minutes,
            "metrics": metrics_summary,
            "breached_rules": breached_rules,
            "anomalies": anomalies,
            "has_signal": has_signal,
            "summary": (
                f"Analyzed {len(metrics_summary)} metric series for '{service.name}' "
                f"({window_minutes}m): {len(breached_rules)} threshold breach(es), "
                f"{len(anomalies)} elevated signal(s)."
            ),
        }

    async def get_distributed_traces(
        self,
        trace_id: str | None = None,
        service_id: str | None = None,
        limit: int = 30,
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit), 100))
        resolved_trace_id = trace_id

        if not resolved_trace_id and service_id:
            sid = _parse_uuid(service_id)
            if sid is not None:
                resolved_trace_id = (
                    await self.session.execute(
                        select(TelemetryEvent.trace_id)
                        .join(Service, TelemetryEvent.service_id == Service.id)
                        .where(
                            Service.organization_id == self.organization_id,
                            TelemetryEvent.service_id == sid,
                            TelemetryEvent.trace_id.is_not(None),
                        )
                        .order_by(TelemetryEvent.occurred_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()

        if not resolved_trace_id:
            return {
                "trace_id": None,
                "spans": [],
                "services_involved": [],
                "has_signal": False,
                "summary": "No correlated trace_id found in recent telemetry.",
            }

        rows = list(
            (
                await self.session.execute(
                    select(TelemetryEvent, Service.name)
                    .join(Service, TelemetryEvent.service_id == Service.id)
                    .where(
                        Service.organization_id == self.organization_id,
                        TelemetryEvent.trace_id == resolved_trace_id,
                    )
                    .order_by(TelemetryEvent.occurred_at.asc())
                    .limit(limit)
                )
            ).all()
        )
        spans = [
            {
                "service_id": str(ev.service_id),
                "service_name": svc_name,
                "severity": ev.severity,
                "message": ev.message,
                "attributes": ev.attributes,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev, svc_name in rows
        ]
        services_involved = list(dict.fromkeys(s["service_name"] for s in spans))
        error_spans = [s for s in spans if s["severity"] in ("error", "critical")]
        return {
            "trace_id": resolved_trace_id,
            "span_count": len(spans),
            "error_span_count": len(error_spans),
            "services_involved": services_involved,
            "spans": spans,
            "has_signal": len(error_spans) > 0,
            "summary": (
                f"Trace '{resolved_trace_id[:12]}' spans {len(spans)} event(s) across "
                f"{len(services_involved)} service(s) ({len(error_spans)} error/critical)."
            ),
        }

    async def inspect_dependencies(self, service_id: str) -> dict[str, Any]:
        service = await self._get_org_service(service_id)
        if service is None:
            return {"error": "service not found", "has_signal": False}
        return await dependencies.inspect_service_dependencies(
            self.session, self.organization_id, service.id
        )

    async def search_historical_incidents(
        self, query_text: str, top_k: int = 5
    ) -> dict[str, Any]:
        top_k = max(1, min(int(top_k), 10))

        # Primary path (Phase 5): pgvector HNSW cosine similarity over confirmed resolutions.
        rag_rows = await knowledge.search_incident_resolutions(
            self.session, None, self.organization_id, query=query_text, limit=top_k
        )
        if rag_rows:
            matches = [
                {
                    "incident_id": str(r.incident_id),
                    "service_name": r.service_name or "",
                    "title": r.incident_title or "",
                    "severity": r.severity or "",
                    "root_cause_confirmed": r.root_cause_confirmed,
                    "resolution_summary": r.resolution_summary,
                    "steps_taken": r.steps_taken,
                    "similarity_score": r.similarity_score,
                }
                for r in rag_rows
            ]
            return {
                "query": query_text,
                "retrieval_mode": "pgvector_cosine",
                "match_count": len(matches),
                "matches": matches,
                "has_signal": True,
                "summary": (
                    f"Retrieved {len(matches)} historical resolution(s) via pgvector cosine "
                    f"similarity (top score={matches[0]['similarity_score']})."
                ),
            }

        # Fallback: keyword overlap across resolved incidents without embedded resolutions yet.
        tokens = _tokenize(query_text)
        resolved_rows = list(
            (
                await self.session.execute(
                    select(Incident, Service.name)
                    .join(Service, Incident.service_id == Service.id)
                    .where(
                        Incident.organization_id == self.organization_id,
                        Incident.status == IncidentStatus.RESOLVED.value,
                    )
                    .order_by(Incident.resolved_at.desc())
                    .limit(50)
                )
            ).all()
        )
        scored: list[tuple[int, dict[str, Any]]] = []
        for inc, svc_name in resolved_rows:
            note_rows = list(
                (
                    await self.session.execute(
                        select(IncidentEvent.description)
                        .where(IncidentEvent.incident_id == inc.id)
                        .order_by(IncidentEvent.created_at.desc())
                        .limit(5)
                    )
                ).scalars()
            )
            corpus = f"{inc.title} {svc_name} {inc.dedup_key or ''} {' '.join(note_rows)}"
            overlap = len(tokens & _tokenize(corpus)) if tokens else 1
            if overlap > 0:
                scored.append(
                    (
                        overlap,
                        {
                            "incident_id": str(inc.id),
                            "service_name": svc_name,
                            "title": inc.title,
                            "severity": inc.severity,
                            "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
                            "recent_notes": note_rows,
                            "match_score": overlap,
                        },
                    )
                )
        scored.sort(key=lambda item: item[0], reverse=True)
        matches = [item[1] for item in scored[:top_k]]
        return {
            "query": query_text,
            "retrieval_mode": "keyword_fallback",
            "match_count": len(matches),
            "matches": matches,
            "has_signal": len(matches) > 0,
            "summary": (
                f"Found {len(matches)} similar resolved incident(s) in organization history."
            ),
        }

    async def search_operational_docs(self, query_text: str, top_k: int = 3) -> dict[str, Any]:
        top_k = max(1, min(int(top_k), 10))
        rag_docs = await knowledge.search_knowledge_documents(
            self.session, None, self.organization_id, query=query_text, limit=top_k
        )
        if rag_docs:
            matches = [
                {
                    "id": str(d.id),
                    "title": d.title,
                    "doc_type": d.doc_type.value,
                    "guidance": d.content[:600],
                    "similarity_score": d.similarity_score,
                }
                for d in rag_docs
            ]
            return {
                "query": query_text,
                "retrieval_mode": "pgvector_cosine",
                "match_count": len(matches),
                "matches": matches,
                "has_signal": False,
                "summary": (
                    f"Matched {len(matches)} organization knowledge doc(s) via pgvector "
                    f"(top score={matches[0]['similarity_score']})."
                ),
            }

        tokens = _tokenize(query_text)
        scored: list[tuple[int, dict[str, Any]]] = []
        for doc in _BUILTIN_RUNBOOKS:
            doc_tokens = set(doc["keywords"]) | _tokenize(doc["title"])
            overlap = len(tokens & doc_tokens)
            if overlap > 0:
                scored.append((overlap, doc))
        scored.sort(key=lambda item: item[0], reverse=True)
        matches = [
            {"id": d["id"], "title": d["title"], "guidance": d["guidance"]}
            for _, d in scored[:top_k]
        ]
        return {
            "query": query_text,
            "retrieval_mode": "builtin_runbooks",
            "match_count": len(matches),
            "matches": matches,
            "has_signal": False,  # runbooks aid guidance; they never prove runtime root cause
            "summary": f"Matched {len(matches)} operational runbook(s) for query.",
        }
