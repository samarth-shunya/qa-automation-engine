# QA Automation Platform

AI-powered Android QA: upload an APK → static analysis → AI-generated test plan →
(v0.2) emulator execution + live view → severity-classified findings report.

See `../MASTERPLAN.md` for the full architecture and roadmap, and `../HANDOUT.md`
for onboarding. This README is the quick start for the `qa-platform/` monorepo.

## Status: v0.1 backend (static → AI test-gen → report)

Implemented and verified end-to-end (no device required):
- Monorepo workspace (`uv`) with shared Pydantic contract, DB, core infra, AI client
- FastAPI gateway: presigned uploads, run submission, findings/test-cases, report links, live-view WS
- `worker_static`: aapt2 → apktool → MobSF → miners → `StaticReport` (degrades gracefully)
- `worker_aigen`: grounded LLM test generation with heuristic fallback (no key needed locally)
- `worker_report`: JSON + PDF report assembly
- Alembic migration; Celery queue routing; Redis device-lease semaphore (ready for v0.2)

**Not yet built (next):** `apps/web` frontend (Week 4) and `worker_dynamic` + emulator (v0.2).

## Quick start

```bash
# 1. Install the workspace
uv sync --all-packages

# 2. Run quality gates
uv run ruff check .
uv run pytest -q                 # unit tests (integration auto-skips w/o services)

# 3. Full local stack (Postgres + Redis + MinIO + MobSF + gateway + workers)
docker compose up -d --build
#    gateway → http://localhost:8000/docs

# 4. Migrations (if running gateway outside docker)
make migrate
```

## Layout

```
packages/shared   Pydantic contract (schemas, enums, events)
packages/core     settings, object storage, Celery app, Redis pub/sub + device lease
packages/db       SQLAlchemy models + Alembic migrations
packages/ai       Gemini client + cost tracking
apps/gateway      FastAPI control plane
services/worker_static | worker_aigen | worker_report
tests/            unit + integration (E2E pipeline smoke)
infra/docker/     Dockerfile.python (base) + Dockerfile.static (Android tools)
```

## Pipeline (v0.1)

```
POST /uploads → presigned PUT (gateway never proxies bytes)
POST /runs    → QUEUED → q.static
worker_static → StaticReport → STATIC_DONE → q.aigen
worker_aigen  → TestCase rows → PLAN_READY → q.report
worker_report → report.json (+ report.pdf) → DONE
```
