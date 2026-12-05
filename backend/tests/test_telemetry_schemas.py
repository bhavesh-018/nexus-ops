"""Unit tests for telemetry Pydantic schemas and observability config files."""

import json
import uuid
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.schemas.telemetry import (
    MetricBatchCreate,
    MetricCreate,
    TelemetryEventBatchCreate,
    TelemetryEventCreate,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_telemetry_event_batch_validation() -> None:
    sid = uuid.uuid4()
    batch = TelemetryEventBatchCreate(
        events=[TelemetryEventCreate(service_id=sid, message="db timeout", severity="error")]
    )
    assert len(batch.events) == 1

    with pytest.raises(ValidationError):
        TelemetryEventBatchCreate(events=[])

    with pytest.raises(ValidationError):
        TelemetryEventCreate(service_id=sid, message="x", severity="bogus")  # type: ignore[arg-type]


def test_metric_batch_validation() -> None:
    sid = uuid.uuid4()
    batch = MetricBatchCreate(
        metrics=[MetricCreate(service_id=sid, name="cpu_percent", value=42.5)]
    )
    assert batch.metrics[0].value == 42.5

    with pytest.raises(ValidationError):
        MetricBatchCreate(metrics=[])


def test_observability_configs_are_valid() -> None:
    obs_dir = REPO_ROOT / "infra" / "observability"
    otel = yaml.safe_load((obs_dir / "otel-collector-config.yaml").read_text())
    assert "otlp" in otel["receivers"]
    assert "prometheus" in otel["exporters"]

    prom = yaml.safe_load((obs_dir / "prometheus.yml").read_text())
    jobs = {job["job_name"] for job in prom["scrape_configs"]}
    assert {"payment-service", "order-service", "notification-service", "otel-collector"} <= jobs

    ds = yaml.safe_load(
        (obs_dir / "grafana" / "provisioning" / "datasources" / "prometheus.yml").read_text()
    )
    assert ds["datasources"][0]["uid"] == "prometheus"

    dashboard = json.loads(
        (obs_dir / "grafana" / "dashboards" / "nexusops-services.json").read_text()
    )
    assert dashboard["uid"] == "nexusops-services"
    assert len(dashboard["panels"]) >= 5
