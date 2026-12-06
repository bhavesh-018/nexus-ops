<p>
  <img src="frontend/public/nexusops-logo.svg" alt="NexusOps" height="36" />
</p>

NexusOps is a cloud operations and incident intelligence platform for engineering teams. It collects service metrics, logs, and traces, turns threshold breaches into deduplicated incidents in real time, investigates root causes using an evidence-checked AI agent, and maps how failures spread across service dependencies.

## What it does

- **Service catalog & alerting:** Register services by environment and tier, define per-metric alert thresholds (`latency_p95_ms`, `error_rate_percent`, `cpu_percent`, etc.), and manage access with multi-tenant isolation and RBAC (`admin`, `operator`, `viewer`).
- **Metrics, logs & distributed traces:** Inspect time-series charts, search structured logs, and follow cross-service requests by `trace_id`. Includes optional Docker profiles for sample microservices, OpenTelemetry Collector, Prometheus, and Grafana.
- **Event processing & live incidents:** Processes telemetry through Kafka (`telemetry-worker`) with Redis idempotency, exponential backoff retries, and dead-letter queues. Repeated threshold breaches attach to the existing open incident instead of creating alert storms, and updates stream live to the UI over WebSockets (`/ws/live`).
- **Evidence-checked AI investigation:** A single stateful LangGraph agent inspects live service health, metrics, logs, traces, dependencies, and past incidents via 7 read-only tools. A verification step checks that every claim cites actual tool output from the run—if evidence is missing, it retries once and otherwise marks the result as an unconfirmed hypothesis. Works offline by default (`mock-rule-based`) or with Gemini, OpenAI, or Anthropic.
- **Operations assistant:** Ask questions about live service health, errors, or incidents and inspect the exact tool outputs behind each answer.
- **Service map & blast radius:** Interactive topology graph showing live service health, `hard` vs `soft` dependencies, and upstream services impacted when a downstream dependency degrades or goes down.
- **Runbooks & historical RAG:** Store operational runbooks and confirmed incident RCAs as 384-dim embeddings in PostgreSQL (`pgvector` HNSW) for semantic search and automatic lookup during future investigations.

## Architecture

```mermaid
flowchart TD
    Apps["Sample Microservices (Order, Payment, Notification)"] --> OTel["OTel Collector -> Prometheus -> Grafana"]
    Apps --> Kafka["Apache Kafka (KRaft)"]
    Kafka --> TWorker["telemetry-worker (Idempotency, Thresholds, DLQ)"]
    TWorker --> PG["PostgreSQL 16 + pgvector"]
    TWorker --> Redis["Redis (Health Cache, Rate Limits, Pub/Sub)"]
    TWorker -->|"incident.created"| AIWorker["ai-worker (Single LangGraph Agent)"]
    AIWorker --> PG
    AIWorker --> Redis
    Redis --> API["FastAPI API + /ws/live WebSockets"]
    PG --> API
    API --> UI["React + TypeScript + Tailwind UI"]
```

| Layer | Stack |
| :--- | :--- |
| **Backend API & Workers** | Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic, `aiokafka`, `langgraph` |
| **Data & Messaging** | PostgreSQL 16 + `pgvector` (HNSW), Redis 7, Apache Kafka (KRaft) |
| **Frontend** | React, TypeScript, Vite, Tailwind CSS, Recharts, React Flow (`@xyflow/react`) |
| **Observability** | OpenTelemetry Collector, Prometheus, Grafana (auto-provisioned dashboards) |
| **Security** | Argon2id password hashing, rotating refresh tokens with reuse detection, Redis rate limiting, append-only `audit_logs` |

## Key engineering choices

- **Modular monolith + 2 workers instead of many small services:** The REST API stays in one FastAPI codebase while heavy background jobs (`telemetry-worker` and `ai-worker`) scale independently via Kafka.
- **One LangGraph agent with an Evidence Verifier:** Incident triage is a step-by-step investigation over shared state (`health -> metrics -> logs -> traces -> history`). Keeping it as one bounded graph with tool deduplication and a verification pass avoids multi-agent overhead and prevents hallucinated root causes.
- **`pgvector` inside PostgreSQL:** Keeping embeddings in the same database as incidents and organizations preserves ACID writes, foreign-key cascades, and strict per-tenant filtering without syncing a second vector store.
- **No fake offline mode:** When no external LLM key is configured, `MockRuleBasedProvider` runs the exact same LangGraph tool loop on real database and Redis data rather than returning canned responses.

## Running locally

### 1. Start PostgreSQL and Redis
```bash
cp .env.example .env          # set DB passwords and a 32+ character JWT_SECRET
docker compose up -d          # starts PostgreSQL (pgvector) and Redis
```

*(On Windows PowerShell, use `copy .env.example .env`.)*

### 2. Run the backend API
```bash
cd backend
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```
API docs are available at `http://localhost:8000/docs`.

### 3. Run the frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`, create an organization account, register a few services, set alert thresholds, and emit a sample burst from **Metrics** to see incidents, AI investigation, service map blast radius, and historical search working end to end.

### Optional: Use a real LLM provider
By default `LLM_PROVIDER=mock` runs locally with zero external API keys. To use Gemini, OpenAI, or Anthropic, update your local `.env` (never commit `.env`) and restart the backend:

```env
LLM_PROVIDER=gemini           # mock | gemini | openai | anthropic
LLM_MODEL=gemini-3.5-flash-lite
LLM_API_KEY=your-api-key
```

### Optional Docker Compose profiles
```bash
# Sample microservices (order :8002, payment :8001, notification :8003)
docker compose --profile samples up -d --build

# OpenTelemetry Collector, Prometheus (:9090), Grafana (:3000)
docker compose --profile samples --profile observability up -d --build

# Kafka (KRaft :9092), telemetry-worker, and ai-worker
docker compose --profile streaming up -d --build
```

## Running tests

```bash
# Backend lint, migration drift check, and tests (set RUN_INTEGRATION=1 with Docker up)
cd backend
ruff check .
alembic check
RUN_INTEGRATION=1 pytest -q

# Frontend typecheck, production build, and unit tests
cd frontend
npm run build
npm test

# Sample microservices lint and tests
cd sample-services
ruff check .
pytest -q
```

## Project layout

```text
backend/
  app/
    ai/             # LangGraph agent, 7 read-only tools, LLM & embedding providers
    api/            # Versioned REST routers (/api/v1) and /ws/live WebSocket hub
    core/           # Settings, JWT/Argon2id security, structured logging, errors
    models/         # SQLAlchemy 2.0 ORM models + Alembic migrations (0001..0006)
    schemas/        # Pydantic v2 request/response schemas
    services/       # Domain logic (auth, services, telemetry, alerting, incidents, RAG, graph)
  workers/          # Kafka consumers: telemetry_worker.py and ai_worker.py
  tests/            # Unit and real Postgres/Redis integration tests
frontend/           # React + TypeScript + Tailwind SPA
sample-services/    # Instrumented Order, Payment, and Notification services + chaos toggles
infra/observability/# OTel Collector, Prometheus, and Grafana provisioning
```

## Roadmap

- **Phases 1–5 (Complete):** Auth/RBAC & Service Catalog, Observability & Sample Services, Kafka Event Processing & Live Incidents, LangGraph AI Investigation & Ops Assistant, `pgvector` Historical RAG & Service Dependency Map.
- **Phase 6 (Planned):** Human-in-the-loop Remediation Center with post-remediation health verification, Terraform AWS deployment modules (EC2, RDS, S3, Lambda), and CI/CD hardening.
