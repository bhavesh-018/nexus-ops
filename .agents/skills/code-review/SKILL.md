---
name: code-review
description: >-
  Structured code review workflow tailored to NexusOps. Use when the user asks to review
  a branch, pull request, diff, or newly implemented milestone against NexusOps's architecture,
  security, multi-tenancy, observability, and UI standards.
---

# NexusOps Code Review

Perform an evidence-based review of the target diff or files before merging into `main`.

## 1. Gather the Diff

Inspect only the actual changes:
- Working tree or branch diff: `git diff main...HEAD` (or `git diff` for uncommitted edits).
- Read full context around any changed security, migration, or worker logic.

## 2. Review Checklist

Check each area and cite exact `file:line` references for every issue found:

### A. Hard Architectural Constraints
- **No Kubernetes** manifests or Helm charts.
- **No committed secrets** (`.env`, API keys, cloud credentials, hardcoded JWT secrets).
- **Modular monolith + 2 workers only** (`telemetry-worker`, `ai-worker`); **exactly one** LangGraph AI agent.
- **No autonomous infrastructure execution**—remediation must require explicit human approval and write an `audit_logs` record.
- **No fake AI**—`MockRuleBasedProvider` must execute the real LangGraph tool loop; hypotheses without tool evidence must never be stated as confirmed root causes.

### B. Backend Security, Multi-Tenancy & Layering
- **Thin routers:** HTTP handlers in `backend/app/api/` delegate business logic to `backend/app/services/`.
- **RBAC:** Every non-public endpoint explicitly declares its role dependency (`CurrentUser`, `ViewerUser`, `OperatorUser`, `AdminUser`).
- **Tenant isolation:** Every database query filters by `organization_id` (foreign tenant IDs return `404`, not `403`).
- **Atomic audit logs:** Mutations stage `record_audit(...)` in the same DB transaction before `commit()`.
- **Validation & DB parity:** Pydantic schemas and SQLAlchemy `CHECK` / `UNIQUE` constraints stay aligned.
- **Migrations:** Model changes ship with a reviewed Alembic revision (with working `downgrade()`), and `alembic check` passes.

### C. Frontend & UX Standards
- TypeScript `strict` mode (`tsc --noEmit` passes with zero errors).
- Understated dark enterprise palette (no glowing neon gradients/glassmorphism); subtle ease-out transitions with `prefers-reduced-motion`.
- `position: fixed` drawers/modals render via `createPortal(..., document.body)` so parent CSS transforms never clip them.
- RBAC-aware UI (hide admin-only write actions for `viewer`/`operator`).

### D. Tests & CI
- Every new feature or bug fix includes unit and/or integration tests.
- New components (e.g., `sample-services/`, workers) are wired into `.github/workflows/ci.yml`.

## 3. Output Format

Group findings clearly by severity:
1. **Critical (Must Fix Before Merge):** Security flaws, tenant leaks, broken migrations, constraint violations, or failing tests.
2. **Warning (Should Fix):** Edge cases, missing error handling, race conditions, or weak test coverage.
3. **Nit (Optional):** Naming, readability, or minor cleanup.

If no Critical or Warning issues exist, explicitly state **Approved for merge** along with the checks verified.
