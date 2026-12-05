---
name: pre-pr-verify
description: >-
  Pre-pull-request verification runbook for NexusOps. Use when the user is ready to open a PR
  or asks to verify a branch before pushing, running linters, migration checks, backend/frontend
  tests, hook tests, and drafting a grounded PR description.
---

# NexusOps Pre-PR Verification

Run the full quality gate before pushing a branch or opening a PR to `main`.

## Steps

1. **Branch & Secret Sanity Check**
   - Verify current branch is NOT `main` (`git branch --show-current`).
   - Check `git status --short` to ensure `.env`, `.vite/`, `docs/`, or credentials are not staged.

2. **Backend Checks** (when `backend/` exists or changed)
   - Lint: `cd backend && .venv\Scripts\ruff check .`
   - Migrations (if Docker Postgres is running): `cd backend && .venv\Scripts\python -m alembic check`
   - Tests: `cd backend && .venv\Scripts\pytest -q` (set `RUN_INTEGRATION=1` when Docker Postgres + Redis are up).

3. **Frontend Checks** (when `frontend/` changed)
   - Typecheck & build: `cd frontend && npm run build`
   - Tests: `cd frontend && npm test`

4. **Agent Hooks Check** (when `.agents/hooks/` changed)
   - Run `python -m unittest discover -s .agents/hooks -p "test_*.py" -v`

5. **PR Summary**
   - Summarize only verified changes from `git diff main...HEAD` and exact observed check counts.
   - Include a copy-pasteable PR title and Markdown description.
