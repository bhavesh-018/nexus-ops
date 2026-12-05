"""Unit tests for LLMProvider factory, tool deduplication, and Evidence-Verifier Reflection Loop."""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.ai.agent import UNCONFIRMED_PREFIX, _build_investigation_graph
from app.ai.providers import (
    AnthropicProvider,
    GeminiProvider,
    LLMProvider,
    MockRuleBasedProvider,
    OpenAIProvider,
    PlannerDecision,
    SynthesizedReport,
    ToolCallRequest,
    create_llm_provider,
)
from app.ai.tools import canonical_tool_signature
from app.core.config import Settings


def _make_settings(**overrides: Any) -> Settings:
    base = {
        "database_url": "postgresql+asyncpg://u:p@localhost:5432/db",
        "redis_url": "redis://localhost:6379/0",
        "jwt_secret": "a" * 40,
    }
    base.update(overrides)
    return Settings(**base)


def test_create_llm_provider_defaults_and_fallbacks() -> None:
    assert isinstance(create_llm_provider(_make_settings()), MockRuleBasedProvider)
    # Missing API key safely falls back to MockRuleBasedProvider
    assert isinstance(
        create_llm_provider(_make_settings(llm_provider="openai", llm_api_key="")),
        MockRuleBasedProvider,
    )
    assert isinstance(
        create_llm_provider(_make_settings(llm_provider="openai", llm_api_key="sk-test")),
        OpenAIProvider,
    )
    assert isinstance(
        create_llm_provider(_make_settings(llm_provider="anthropic", llm_api_key="sk-ant")),
        AnthropicProvider,
    )
    assert isinstance(
        create_llm_provider(_make_settings(llm_provider="gemini", llm_api_key="gm-key")),
        GeminiProvider,
    )
    with pytest.raises(ValueError, match="Unsupported LLM_PROVIDER"):
        create_llm_provider(_make_settings(llm_provider="unknown-llm", llm_api_key="k"))


def test_canonical_tool_signature_is_order_invariant() -> None:
    sig1 = canonical_tool_signature("search_logs", {"service_id": "s1", "window_minutes": 60})
    sig2 = canonical_tool_signature("search_logs", {"window_minutes": 60, "service_id": "s1"})
    assert sig1 == sig2


class _FakeToolset:
    def __init__(self, responses: dict[str, dict[str, Any]]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((tool_name, args))
        return self.responses.get(tool_name, {"has_signal": False, "summary": "no data"})


def _mock_session_with_incident(org_id: uuid.UUID, svc_id: uuid.UUID, inc_id: uuid.UUID) -> Any:
    from datetime import UTC, datetime

    incident = MagicMock(
        id=inc_id,
        organization_id=org_id,
        service_id=svc_id,
        title="Checkout latency spike",
        severity="critical",
        status="open",
        dedup_key="rule:r1",
        started_at=datetime.now(UTC),
    )
    service = MagicMock(id=svc_id)
    service.name = "payment-service"

    inc_result = MagicMock()
    inc_result.scalar_one_or_none.return_value = incident
    ev_result = MagicMock()
    ev_result.scalars.return_value = []

    session = MagicMock()
    session.execute = AsyncMock(side_effect=[inc_result, ev_result])
    session.get = AsyncMock(return_value=service)
    return session


class _HallucinateOnceThenFixProvider(LLMProvider):
    """First synthesis cites a fake observation_id; after verifier retry, cites real obs-1."""

    provider_name = "stub-self-correcting"

    def __init__(self) -> None:
        self.synthesis_calls = 0

    async def plan_next_step(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        available_tools: list[dict[str, Any]],
        verification_feedback: str | None,
        remaining_steps: int,
    ) -> PlannerDecision:
        if not observations:
            return PlannerDecision(
                action="call_tools",
                tool_calls=[
                    ToolCallRequest(
                        tool="fetch_metrics",
                        args={"service_id": incident["service_id"]},
                    )
                ],
            )
        if verification_feedback and len(observations) < 2:
            return PlannerDecision(
                action="call_tools",
                tool_calls=[
                    ToolCallRequest(
                        tool="search_logs",
                        args={"service_id": incident["service_id"]},
                    )
                ],
            )
        return PlannerDecision(action="finish")

    async def synthesize_report(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        historical: list[dict[str, Any]],
        verification_feedback: str | None,
    ) -> SynthesizedReport:
        self.synthesis_calls += 1
        if self.synthesis_calls == 1:
            return SynthesizedReport(
                summary="Draft with bad citation",
                affected_services=["payment-service"],
                timeline=[],
                probable_root_cause="DB pool exhausted",
                supporting_evidence=[
                    {
                        "observation_id": "obs-999",
                        "tool": "fetch_metrics",
                        "finding": "Hallucinated ID",
                    }
                ],
                confidence_score=0.92,
                recommended_actions=[],
            )
        return SynthesizedReport(
            summary="Verified draft",
            affected_services=["payment-service"],
            timeline=[],
            probable_root_cause="DB pool exhausted",
            supporting_evidence=[
                {
                    "observation_id": observations[0]["observation_id"],
                    "tool": observations[0]["tool"],
                    "finding": "error_rate_percent peaked at 24.0%",
                }
            ],
            confidence_score=0.85,
            recommended_actions=[
                {"title": "Scale pool", "reason": "High saturation", "requires_approval": False}
            ],
        )


class _LoopingUnsupportedProvider(LLMProvider):
    """Repeatedly requests the same tool call and emits an unsupported claim."""

    provider_name = "stub-looping"

    async def plan_next_step(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        available_tools: list[dict[str, Any]],
        verification_feedback: str | None,
        remaining_steps: int,
    ) -> PlannerDecision:
        return PlannerDecision(
            action="call_tools",
            tool_calls=[
                ToolCallRequest(
                    tool="get_service_health",
                    args={"service_id": incident["service_id"]},
                )
            ],
        )

    async def synthesize_report(
        self,
        *,
        incident: dict[str, Any],
        observations: list[dict[str, Any]],
        historical: list[dict[str, Any]],
        verification_feedback: str | None,
    ) -> SynthesizedReport:
        return SynthesizedReport(
            summary="Unsubstantiated claim",
            affected_services=["payment-service"],
            timeline=[],
            probable_root_cause="Confirmed kernel panic on node-4",
            supporting_evidence=[
                {"observation_id": "obs-fake", "tool": "search_logs", "finding": "made up"}
            ],
            confidence_score=0.95,
            recommended_actions=[],
        )


@pytest.mark.asyncio
async def test_verifier_reflection_retries_once_and_approves_corrected_report() -> None:
    org_id, svc_id, inc_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    session = _mock_session_with_incident(org_id, svc_id, inc_id)
    toolset = _FakeToolset(
        {
            "fetch_metrics": {"has_signal": True, "summary": "error_rate_percent=24%"},
            "search_logs": {"has_signal": True, "summary": "DB pool exhausted"},
        }
    )
    provider = _HallucinateOnceThenFixProvider()
    graph = _build_investigation_graph(session, toolset, provider)  # type: ignore[arg-type]

    final_state = await graph.ainvoke(
        {
            "incident_id": str(inc_id),
            "organization_id": str(org_id),
            "pending_tool_calls": [],
            "seen_signatures": [],
            "observations": [],
            "historical": [],
            "steps_taken": 0,
            "max_steps": 6,
            "reflection_retries": 0,
            "max_reflection_retries": 1,
            "verification_feedback": None,
            "evidence_verified": False,
        }
    )

    assert provider.synthesis_calls == 2
    assert final_state["reflection_retries"] == 1
    assert final_state["evidence_verified"] is True
    assert final_state["final_report"]["confidence_score"] == 0.85
    # Hard constraint: recommended actions must always require human approval.
    assert final_state["final_report"]["recommended_actions"][0]["requires_approval"] is True


@pytest.mark.asyncio
async def test_tool_dedup_and_unconfirmed_hypothesis_guardrail() -> None:
    org_id, svc_id, inc_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    session = _mock_session_with_incident(org_id, svc_id, inc_id)
    toolset = _FakeToolset({"get_service_health": {"has_signal": False, "summary": "healthy"}})
    provider = _LoopingUnsupportedProvider()
    graph = _build_investigation_graph(session, toolset, provider)  # type: ignore[arg-type]

    final_state = await graph.ainvoke(
        {
            "incident_id": str(inc_id),
            "organization_id": str(org_id),
            "pending_tool_calls": [],
            "seen_signatures": [],
            "observations": [],
            "historical": [],
            "steps_taken": 0,
            "max_steps": 6,
            "reflection_retries": 0,
            "max_reflection_retries": 1,
            "verification_feedback": None,
            "evidence_verified": False,
        }
    )

    # Duplicate get_service_health call was deduplicated to 1 execution (not 6!).
    health_calls = [c for c in toolset.calls if c[0] == "get_service_health"]
    assert len(health_calls) == 1
    assert final_state["reflection_retries"] == 1
    assert final_state["evidence_verified"] is False
    report = final_state["final_report"]
    assert report["confidence_score"] <= 0.35
    assert report["probable_root_cause"].startswith(UNCONFIRMED_PREFIX)
    assert report["supporting_evidence"] == []
