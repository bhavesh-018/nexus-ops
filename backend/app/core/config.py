from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo-root .env, so the API works no matter which directory it is started from.
# In Docker/AWS there is no file; real environment variables are used instead.
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """All configuration comes from environment variables (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str
    redis_url: str
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # Auth. The secret signs JWTs: anyone who has it can forge logins, so it is required
    # (no default) and must be long.
    jwt_secret: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7

    # Browser origins allowed to call the API (e.g. Vite dev server).
    cors_origins: list[str] = ["http://localhost:5173"]

    # Kafka event backbone & telemetry-worker tuning (Phase 3).
    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_telemetry_topic: str = "telemetry.events"
    kafka_incident_topic: str = "incident.created"
    kafka_dlq_topic: str = "telemetry.dlq"
    kafka_consumer_group: str = "nexusops-telemetry-worker"
    kafka_ai_dlq_topic: str = "ai.investigations.dlq"
    kafka_ai_consumer_group: str = "nexusops-ai-worker"
    worker_max_retries: int = Field(default=3, ge=1, le=10)
    worker_retry_base_seconds: float = Field(default=0.25, gt=0.0, le=30.0)
    worker_idempotency_ttl_seconds: int = Field(default=86_400, ge=60)

    # AI Investigation Engine (Phase 4). Defaults to offline MockRuleBasedProvider so the
    # full LangGraph loop runs with real platform data even when no external API key is set.
    llm_provider: str = "mock"
    llm_model: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_timeout_seconds: float = Field(default=30.0, gt=1.0, le=120.0)
    ai_max_steps: int = Field(default=6, ge=1, le=15)
    ai_max_reflection_retries: int = Field(default=1, ge=0, le=2)

    # Embeddings & pgvector RAG (Phase 5). Defaults to deterministic local 384-dim embeddings.
    embedding_provider: str = "deterministic"
    embedding_model: str = "text-embedding-3-small"

    # Rate limits (Redis-backed). Login is limited per (client IP + email) so one attacker
    # can't lock a victim out from elsewhere, plus a looser per-IP cap against email spraying.
    login_max_attempts: int = Field(default=5, ge=1)
    login_ip_max_attempts: int = Field(default=50, ge=1)
    login_window_seconds: int = Field(default=900, ge=1)
    register_max_per_window: int = Field(default=10, ge=1)
    register_window_seconds: int = Field(default=3600, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required fields come from env
