"""Configurable LLMProvider abstraction (MockRuleBasedProvider + OpenAI/Anthropic/Gemini).

All provider-specific HTTP calls live exclusively inside this module.
"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ToolCallRequest:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    rationale: str = ""


@dataclass(slots=True)
class PlannerDecision:
    action: Literal["call_tools", "finish"]
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    reasoning: str = ""


@dataclass(slots=True)
class SynthesizedReport:
    summary: str
    affected_services: list[str]
    timeline: list[dict[str, Any]]
    probable_root_cause: str
    supporting_evidence: list[dict[str, Any]]
    confidence_score: float
    recommended_actions: list[dict[str, Any]]


class LLMProvider(ABC):
    """Provider-agnostic interface consumed by the single LangGraph investigation agent."""

    provider_name: str = "unknown"

    @abstractmethod
    async def plan_next_step(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        available_tools: list[dict[str, Any]],
        verification_feedback: str | None,
        remaining_steps: int,
    ) -> PlannerDecision:
        """Choose the next read-only tool call(s) or conclude evidence gathering."""

    @abstractmethod
    async def synthesize_report(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        historical: list[dict[str, Any]],
        verification_feedback: str | None,
    ) -> SynthesizedReport:
        """Produce a structured, evidence-citing investigation report from real observations."""


class MockRuleBasedProvider(LLMProvider):
    """Offline deterministic provider that drives the EXACT same LangGraph tool loop.

    Never fabricates fake evidence: every conclusion is derived strictly from the
    tool observations collected during the current run.
    """

    provider_name = "mock-rule-based"

    async def plan_next_step(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        available_tools: list[dict[str, Any]],
        verification_feedback: str | None,
        remaining_steps: int,
    ) -> PlannerDecision:
        if remaining_steps <= 0:
            return PlannerDecision(action="finish", reasoning="Step budget reached.")

        service_id = str(incident["service_id"])
        called_tools = {obs["tool"] for obs in observations}
        called_windows = {
            (obs["tool"], obs.get("args", {}).get("window_minutes"))
            for obs in observations
        }

        # Step 1: Gather baseline service health + recent metrics.
        if "get_service_health" not in called_tools or "fetch_metrics" not in called_tools:
            calls: list[ToolCallRequest] = []
            if "get_service_health" not in called_tools:
                calls.append(
                    ToolCallRequest(
                        tool="get_service_health",
                        args={"service_id": service_id},
                        rationale=(
                            "Inspect current service status, cache health, and active alerts."
                        ),
                    )
                )
            if "fetch_metrics" not in called_tools:
                calls.append(
                    ToolCallRequest(
                        tool="fetch_metrics",
                        args={"service_id": service_id, "window_minutes": 60},
                        rationale=(
                            "Check latency, error rate, CPU, and DB pool metrics for breaches."
                        ),
                    )
                )
            return PlannerDecision(
                action="call_tools",
                tool_calls=calls,
                reasoning="Collecting baseline service health and metric series.",
            )

        # Step 2: Search structured logs for errors, stack traces, and trace_ids.
        if "search_logs" not in called_tools:
            return PlannerDecision(
                action="call_tools",
                tool_calls=[
                    ToolCallRequest(
                        tool="search_logs",
                        args={"service_id": service_id, "window_minutes": 60},
                        rationale="Search recent logs for error signatures and trace_ids.",
                    )
                ],
                reasoning="Correlating metric behavior with structured error logs.",
            )

        # Step 3: Follow trace_ids if discovered in logs, and inspect service dependencies.
        if "get_distributed_traces" not in called_tools:
            discovered_trace_id: str | None = None
            for obs in observations:
                if obs["tool"] == "search_logs":
                    trace_ids = obs.get("result", {}).get("trace_ids") or []
                    if trace_ids:
                        discovered_trace_id = str(trace_ids[0])
                        break

            calls = [
                ToolCallRequest(
                    tool="get_distributed_traces",
                    args=(
                        {"trace_id": discovered_trace_id}
                        if discovered_trace_id
                        else {"service_id": service_id}
                    ),
                    rationale="Inspect distributed trace spans for cross-service propagation.",
                )
            ]
            if "inspect_dependencies" not in called_tools:
                calls.append(
                    ToolCallRequest(
                        tool="inspect_dependencies",
                        args={"service_id": service_id},
                        rationale="Check upstream/downstream dependency blast radius.",
                    )
                )
            return PlannerDecision(
                action="call_tools",
                tool_calls=calls,
                reasoning="Tracing failure propagation and checking service dependencies.",
            )

        # Reflection retry: widen lookback window to 24h if verifier requested more evidence.
        if verification_feedback and ("fetch_metrics", 1440) not in called_windows:
            return PlannerDecision(
                action="call_tools",
                tool_calls=[
                    ToolCallRequest(
                        tool="fetch_metrics",
                        args={"service_id": service_id, "window_minutes": 1440},
                        rationale="Retry with wider 24h metric window per verifier feedback.",
                    ),
                    ToolCallRequest(
                        tool="search_logs",
                        args={"service_id": service_id, "window_minutes": 1440},
                        rationale="Retry with wider 24h log window per verifier feedback.",
                    ),
                ],
                reasoning="Expanding telemetry lookback window after evidence verification retry.",
            )

        return PlannerDecision(
            action="finish",
            reasoning="Collected health, metrics, logs, traces, and dependency context.",
        )

    async def synthesize_report(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        historical: list[dict[str, Any]],
        verification_feedback: str | None,
    ) -> SynthesizedReport:
        service_name = str(incident.get("service_name") or incident["service_id"])
        affected: list[str] = [service_name]
        evidence: list[dict[str, Any]] = []
        timeline: list[dict[str, Any]] = [
            {
                "timestamp": str(incident.get("started_at", "")),
                "source": "incident",
                "summary": (
                    f"Incident opened: {incident['title']} (severity={incident['severity']})"
                ),
            }
        ]

        # Extract concrete signals from real tool observations.
        breached_rules: list[dict[str, Any]] = []
        anomalies: list[str] = []
        error_messages: list[str] = []
        db_pool_signal = False
        timeout_signal = False
        cpu_signal = False
        error_rate_signal = False
        service_unhealthy = False

        for obs in observations:
            obs_id = obs["observation_id"]
            tool = obs["tool"]
            result = obs.get("result") or {}
            if result.get("error"):
                continue

            if tool == "get_service_health":
                if result.get("status") in ("degraded", "down"):
                    service_unhealthy = True
                if result.get("has_signal"):
                    evidence.append(
                        {
                            "observation_id": obs_id,
                            "tool": tool,
                            "finding": result.get("summary", ""),
                            "details": {
                                "status": result.get("status"),
                                "active_incidents_count": result.get("active_incidents_count", 0),
                            },
                        }
                    )

            elif tool == "fetch_metrics":
                obs_breaches = result.get("breached_rules") or []
                obs_anomalies = result.get("anomalies") or []
                breached_rules.extend(obs_breaches)
                anomalies.extend(obs_anomalies)
                metrics_map = result.get("metrics") or {}
                if "db_pool_active" in metrics_map and metrics_map["db_pool_active"]["max"] >= 18:
                    db_pool_signal = True
                if "cpu_percent" in metrics_map and metrics_map["cpu_percent"]["max"] >= 80:
                    cpu_signal = True
                if (
                    "error_rate_percent" in metrics_map
                    and metrics_map["error_rate_percent"]["max"] >= 5
                ):
                    error_rate_signal = True
                if result.get("has_signal"):
                    details = {
                        "breached_rules": obs_breaches,
                        "anomalies": obs_anomalies,
                    }
                    finding_parts = [
                        f"{b['metric_name']}={b['observed']} ({b['operator']} {b['threshold']})"
                        for b in obs_breaches
                    ] + list(obs_anomalies)
                    evidence.append(
                        {
                            "observation_id": obs_id,
                            "tool": tool,
                            "finding": "; ".join(dict.fromkeys(finding_parts))
                            or result.get("summary", ""),
                            "details": details,
                        }
                    )

            elif tool == "search_logs":
                events = result.get("events") or []
                err_events = [e for e in events if e.get("severity") in ("error", "critical")]
                for ev in err_events[:5]:
                    msg = str(ev.get("message", ""))
                    error_messages.append(msg)
                    low = msg.lower()
                    if "pool" in low or "database" in low or "connection" in low:
                        db_pool_signal = True
                    if "timeout" in low or "504" in low or "deadline" in low:
                        timeout_signal = True
                    timeline.append(
                        {
                            "timestamp": str(ev.get("occurred_at", "")),
                            "source": f"log:{ev.get('service_name', service_name)}",
                            "summary": f"[{ev.get('severity')}] {msg}",
                        }
                    )
                if err_events:
                    evidence.append(
                        {
                            "observation_id": obs_id,
                            "tool": tool,
                            "finding": (
                                f"Observed {len(err_events)} error/critical log(s), e.g. "
                                f"'{err_events[0].get('message', '')}'."
                            ),
                            "details": {
                                "error_count": len(err_events),
                                "sample_messages": error_messages[:3],
                            },
                        }
                    )

            elif tool == "get_distributed_traces":
                for svc in result.get("services_involved") or []:
                    if svc not in affected:
                        affected.append(str(svc))
                if result.get("has_signal"):
                    evidence.append(
                        {
                            "observation_id": obs_id,
                            "tool": tool,
                            "finding": result.get("summary", ""),
                            "details": {
                                "trace_id": result.get("trace_id"),
                                "services_involved": result.get("services_involved", []),
                                "error_span_count": result.get("error_span_count", 0),
                            },
                        }
                    )

        # Include historical matches as supporting context when present.
        for obs in historical:
            result = obs.get("result") or {}
            if obs["tool"] == "search_historical_incidents" and result.get("match_count", 0) > 0:
                top_match = result["matches"][0]
                evidence.append(
                    {
                        "observation_id": obs["observation_id"],
                        "tool": obs["tool"],
                        "finding": (
                            f"Similar prior resolved incident: '{top_match['title']}' "
                            f"on {top_match['service_name']}."
                        ),
                        "details": {"match_count": result["match_count"]},
                    }
                )

        # Determine probable root cause strictly from retrieved signals.
        has_strong_telemetry = bool(breached_rules or anomalies or error_messages)
        actions: list[dict[str, Any]] = []

        if db_pool_signal:
            probable_root_cause = (
                f"Database connection pool exhaustion in '{service_name}' drove elevated "
                "errors and request latency."
            )
            confidence = 0.88 if (breached_rules and error_messages) else 0.76
            actions = [
                {
                    "title": "Inspect and increase DB connection pool capacity",
                    "reason": (
                        "Telemetry shows active DB pool saturation alongside connection errors."
                    ),
                    "risk_level": "medium",
                    "requires_approval": True,
                },
                {
                    "title": "Audit long-running queries and recycle leaked workers",
                    "reason": "Releasing stuck DB connections restores request throughput.",
                    "risk_level": "low",
                    "requires_approval": True,
                },
            ]
        elif timeout_signal:
            probable_root_cause = (
                f"Upstream timeout / latency cascade affecting '{service_name}', causing "
                "deadline-exceeded responses across correlated trace spans."
            )
            confidence = 0.82 if (breached_rules and error_messages) else 0.72
            actions = [
                {
                    "title": "Verify downstream callee health and enable circuit breaking",
                    "reason": (
                        "Timeout logs indicate slow upstream responses cascading into callers."
                    ),
                    "risk_level": "low",
                    "requires_approval": True,
                },
                {
                    "title": "Scale replicas or roll back recent deployment on bottleneck hop",
                    "reason": "Reduces p95 queuing latency after human approval.",
                    "risk_level": "medium",
                    "requires_approval": True,
                },
            ]
        elif cpu_signal:
            probable_root_cause = (
                f"Compute saturation (high CPU) on '{service_name}' degraded latency and "
                "triggered active threshold alerts."
            )
            confidence = 0.78 if breached_rules else 0.68
            actions = [
                {
                    "title": "Scale service instances horizontally",
                    "reason": "CPU utilization exceeded 80% during the incident window.",
                    "risk_level": "medium",
                    "requires_approval": True,
                }
            ]
        elif breached_rules or error_rate_signal or error_messages:
            first_signal = (
                f"{breached_rules[0]['metric_name']}={breached_rules[0]['observed']}"
                if breached_rules
                else (error_messages[0] if error_messages else anomalies[0])
            )
            probable_root_cause = (
                f"Service degradation on '{service_name}' corroborated by runtime telemetry "
                f"({first_signal})."
            )
            confidence = 0.74 if (breached_rules and error_messages) else 0.62
            actions = [
                {
                    "title": "Review recent deployments and inspect detailed error traces",
                    "reason": "Runtime telemetry confirms elevated failure rate on the service.",
                    "risk_level": "low",
                    "requires_approval": True,
                }
            ]
        else:
            probable_root_cause = (
                f"Unconfirmed hypothesis (insufficient tool evidence): no anomalous metrics, "
                f"breached thresholds, or error logs were observed for '{service_name}' in the "
                "queried window."
            )
            confidence = 0.25 if service_unhealthy else 0.20
            actions = [
                {
                    "title": "Verify telemetry instrumentation and widen log/metric collection",
                    "reason": "Insufficient runtime telemetry was found to confirm a root cause.",
                    "risk_level": "low",
                    "requires_approval": True,
                }
            ]

        summary = (
            f"Investigated incident '{incident['title']}' affecting {', '.join(affected)} using "
            f"{len(observations) + len(historical)} platform tool call(s). "
            + (
                f"Found {len(evidence)} corroborating evidence item(s)."
                if has_strong_telemetry
                else "No corroborating runtime telemetry anomalies were detected yet."
            )
        )

        return SynthesizedReport(
            summary=summary,
            affected_services=affected,
            timeline=timeline,
            probable_root_cause=probable_root_cause,
            supporting_evidence=evidence,
            confidence_score=round(confidence, 2),
            recommended_actions=actions,
        )


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response was not a JSON object")
    return parsed


class _JSONPromptLLMProvider(LLMProvider):
    """Shared JSON-prompting base for external HTTP LLM providers (OpenAI/Anthropic/Gemini)."""

    def __init__(self, api_key: str, model: str, timeout: float = 30.0) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    @abstractmethod
    async def _complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Execute one provider-specific HTTP call and return parsed JSON."""

    async def plan_next_step(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        available_tools: list[dict[str, Any]],
        verification_feedback: str | None,
        remaining_steps: int,
    ) -> PlannerDecision:
        if remaining_steps <= 0:
            return PlannerDecision(action="finish", reasoning="Step budget reached.")

        system_prompt = (
            "You are NexusOps's single SRE Incident Investigation Agent. "
            "Respond ONLY with valid JSON: "
            '{"action": "call_tools"|"finish", "reasoning": "...", '
            '"tool_calls": [{"tool": "<name>", "args": {...}, "rationale": "..."}]}. '
            "Never call a tool with the exact same arguments already present in observations."
        )
        user_payload = {
            "incident": incident,
            "available_tools": available_tools,
            "observations": observations,
            "verification_feedback": verification_feedback,
            "remaining_steps": remaining_steps,
        }
        data = await self._complete_json(system_prompt, json.dumps(user_payload, default=str))
        action = "call_tools" if data.get("action") == "call_tools" else "finish"
        raw_calls = data.get("tool_calls") or []
        calls = [
            ToolCallRequest(
                tool=str(c["tool"]),
                args=dict(c.get("args") or {}),
                rationale=str(c.get("rationale") or ""),
            )
            for c in raw_calls
            if isinstance(c, dict) and c.get("tool")
        ]
        if action == "call_tools" and not calls:
            action = "finish"
        return PlannerDecision(
            action=action,
            tool_calls=calls[:3],
            reasoning=str(data.get("reasoning") or ""),
        )

    async def synthesize_report(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        historical: list[dict[str, Any]],
        verification_feedback: str | None,
    ) -> SynthesizedReport:
        system_prompt = (
            "You are NexusOps's SRE Root-Cause Synthesizer. NEVER claim a confirmed root cause "
            "without citing exact observation_id values from observations. Respond ONLY with JSON: "
            '{"summary": str, "affected_services": [str], '
            '"timeline": [{"timestamp": str, "source": str, "summary": str}], '
            '"probable_root_cause": str, '
            '"supporting_evidence": [{"observation_id": str, "tool": str, '
            '"finding": str, "details": {}}], '
            '"confidence_score": float(0..1), '
            '"recommended_actions": [{"title": str, "reason": str, '
            '"risk_level": str, "requires_approval": true}]}.'
        )
        user_payload = {
            "incident": incident,
            "observations": observations,
            "historical": historical,
            "verification_feedback": verification_feedback,
        }
        data = await self._complete_json(system_prompt, json.dumps(user_payload, default=str))
        conf = float(data.get("confidence_score", 0.3))
        conf = max(0.0, min(1.0, conf))
        actions = []
        for act in data.get("recommended_actions") or []:
            if isinstance(act, dict):
                actions.append(
                    {
                        "title": str(act.get("title", "Review incident telemetry")),
                        "reason": str(act.get("reason", "")),
                        "risk_level": str(act.get("risk_level", "low")),
                        "requires_approval": True,  # hard constraint: never autonomous
                    }
                )
        return SynthesizedReport(
            summary=str(data.get("summary") or "Investigation completed."),
            affected_services=[str(s) for s in (data.get("affected_services") or [])],
            timeline=[t for t in (data.get("timeline") or []) if isinstance(t, dict)],
            probable_root_cause=str(data.get("probable_root_cause") or ""),
            supporting_evidence=[
                e for e in (data.get("supporting_evidence") or []) if isinstance(e, dict)
            ],
            confidence_score=round(conf, 2),
            recommended_actions=actions,
        )


class OpenAIProvider(_JSONPromptLLMProvider):
    """OpenAI (and OpenAI-compatible) chat completions provider."""

    provider_name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 30.0,
    ) -> None:
        super().__init__(api_key=api_key, model=model, timeout=timeout)
        self.base_url = base_url.rstrip("/")

    async def _complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "response_format": {"type": "json_object"},
                    "temperature": 0.1,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return _extract_json_object(content)


class AnthropicProvider(_JSONPromptLLMProvider):
    """Anthropic Messages API provider."""

    provider_name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str = "claude-3-5-sonnet-latest",
        base_url: str = "https://api.anthropic.com/v1",
        timeout: float = 30.0,
    ) -> None:
        super().__init__(api_key=api_key, model=model, timeout=timeout)
        self.base_url = base_url.rstrip("/")

    async def _complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/messages",
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                },
                json={
                    "model": self.model,
                    "max_tokens": 1500,
                    "temperature": 0.1,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
            )
            resp.raise_for_status()
            content = resp.json()["content"][0]["text"]
            return _extract_json_object(content)


class GeminiProvider(_JSONPromptLLMProvider):
    """Google Gemini generateContent API provider."""

    provider_name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.0-flash",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout: float = 30.0,
    ) -> None:
        super().__init__(api_key=api_key, model=model, timeout=timeout)
        self.base_url = base_url.rstrip("/")

    async def _complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/models/{self.model}:generateContent",
                params={"key": self.api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {
                        "temperature": 0.1,
                        "responseMimeType": "application/json",
                    },
                },
            )
            resp.raise_for_status()
            content = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            return _extract_json_object(content)


def create_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate the configured LLM provider; defaults to offline MockRuleBasedProvider."""
    choice = (settings.llm_provider or "mock").strip().lower()
    if choice in ("mock", "mock-rule-based", ""):
        return MockRuleBasedProvider()

    if not settings.llm_api_key:
        logger.warning(
            "LLM_PROVIDER=%s requested without LLM_API_KEY; falling back to MockRuleBasedProvider",
            choice,
        )
        return MockRuleBasedProvider()

    if choice == "openai":
        return OpenAIProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model or "gpt-4o-mini",
            base_url=settings.llm_base_url or "https://api.openai.com/v1",
            timeout=settings.llm_timeout_seconds,
        )
    if choice == "anthropic":
        return AnthropicProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model or "claude-3-5-sonnet-latest",
            base_url=settings.llm_base_url or "https://api.anthropic.com/v1",
            timeout=settings.llm_timeout_seconds,
        )
    if choice == "gemini":
        return GeminiProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model or "gemini-2.0-flash",
            base_url=settings.llm_base_url or "https://generativelanguage.googleapis.com/v1beta",
            timeout=settings.llm_timeout_seconds,
        )
    raise ValueError(f"Unsupported LLM_PROVIDER: {settings.llm_provider!r}")
