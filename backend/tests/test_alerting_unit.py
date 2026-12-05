"""Unit tests for threshold evaluation, service health derivation, and incident schemas."""

import uuid

import pytest
from pydantic import ValidationError

from app.models.enums import Operator, ServiceStatus
from app.schemas.incident import IncidentCreate
from app.services.alerting import (
    build_dedup_key,
    compute_service_status,
    is_threshold_breached,
    severity_rank,
)


@pytest.mark.parametrize(
    ("op", "value", "threshold", "expected"),
    [
        (Operator.GT, 5.1, 5.0, True),
        (Operator.GT, 5.0, 5.0, False),
        (Operator.GTE, 5.0, 5.0, True),
        (Operator.GTE, 4.9, 5.0, False),
        (Operator.LT, 99.0, 99.5, True),
        (Operator.LT, 99.5, 99.5, False),
        (Operator.LTE, 99.5, 99.5, True),
        (Operator.LTE, 99.6, 99.5, False),
    ],
)
def test_threshold_operators(op: Operator, value: float, threshold: float, expected: bool) -> None:
    assert is_threshold_breached(op, value, threshold) is expected


def test_compute_service_status() -> None:
    assert compute_service_status(["critical"], has_telemetry=True) is ServiceStatus.DOWN
    assert compute_service_status(["warning", "critical"], has_telemetry=True) is ServiceStatus.DOWN
    assert compute_service_status(["warning"], has_telemetry=True) is ServiceStatus.DEGRADED
    assert compute_service_status(["info"], has_telemetry=True) is ServiceStatus.DEGRADED
    assert compute_service_status([], has_telemetry=True) is ServiceStatus.HEALTHY
    assert compute_service_status([], has_telemetry=False) is ServiceStatus.UNKNOWN


def test_severity_ranking_and_dedup_key() -> None:
    assert severity_rank("critical") > severity_rank("warning") > severity_rank("info")
    sid = uuid.uuid4()
    assert build_dedup_key(sid, "error_rate_percent") == f"{sid}:error_rate_percent"


def test_incident_create_validation() -> None:
    sid = uuid.uuid4()
    valid = IncidentCreate(service_id=sid, title="High latency on payment-service")
    assert valid.severity.value == "warning"
    with pytest.raises(ValidationError):
        IncidentCreate(service_id=sid, title="hi")  # min_length=3
