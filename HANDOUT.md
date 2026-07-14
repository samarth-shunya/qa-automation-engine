# HANDOUT — Developer Onboarding

> Get productive in under an hour. For the full picture, read `MASTERPLAN.md`. This is the execution cheat-sheet.
>
> **Current state:** Redesigned as an AI-assisted QA **Execution** Platform. Users upload their own test cases; the platform runs them on a real Android emulator with live streaming and pass/fail reports. AI assists with natural language parsing, self-healing locators, and failure triage only.

---

## What we're building (30 seconds)

Upload an Android APK + your own test cases (Gherkin, YAML, JSON, CSV, Excel, or plain English) → platform parses them → runs them on an Android emulator → streams execution live in the browser → produces a pass/fail report with screenshots, logs, and crash findings.

**The core bet:** reliable test execution on real emulators with a great live-streaming UX. AI does not discover or generate tests — users bring their own.

---

## Three rules you must internalize

1. **Execution-first.** Every run touches an emulator. The platform's value is reliable execution, not AI discovery.
2. **Artifact-by-reference.** Heavy bytes go to object storage; Postgres holds keys, never blobs.
3. **`q.dynamic` concurrency = device count, never load.** Backpressure on the device queue, not overspend.

---

## Stack

Next.js 14 + TS + Tailwind + shadcn (web) · FastAPI (gateway) · Celery + Redis (workers/broker/pubsub) · Gemini Flash (NL parsing + failure triage only) · Postgres 15 · MinIO (local) / GCS (prod) · Maestro + ADB (execution) · mitmproxy (optional scan) · MobSF/aapt2/apktool (optional scan) · weasyprint (PDF). Python via `uv`; JS via `npm`.

---

## Local setup

```bash
git clone <repo> && cd qa-platform

# Python deps
uv sync --all-packages

# Quality gates
uv run ruff check .
uv run mypy packages apps services
uv run pytest -q       # unit; integration auto-skips without services

# Bring up services (Postgres + Redis + MinIO + gateway + workers)
docker compose up -d --build

# DB migration
make migrate   # = uv run alembic -c packages/db/alembic.ini upgrade head

# Frontend
cd apps/web && npm install && npm run dev   # http://localhost:3000
npm run type-check && npm run lint
```

Emulator (required for execution):
```bash
# Start on host (Apple Silicon Mac)
~/android-sdk/emulator/emulator -avd qa_avd -no-audio -no-snapshot-load &
until adb devices | grep -q "emulator.*device"; do sleep 3; done

# Start workers (after emulator is booted)
cd qa-platform && docker compose up -d worker_parser worker_dynamic worker_report

# Reconnect ADB inside worker_dynamic
docker exec qa-platform-worker_dynamic-1 adb connect host.docker.internal:5555
```

---

## Repo map

```
apps/web/                     Next.js 14 — upload (APK + test cases), live run, report
apps/gateway/                 FastAPI — gateway/main.py + routers/{uploads,runs,reports,ws,scan}.py
services/worker_parser/       🔜 NEW — test case parser + Maestro flow generator
services/worker_aigen/        DORMANT — legacy support only, not in critical path
services/worker_static/       OPTIONAL — triggered by /runs/{id}/scan only
services/worker_dynamic/      ✅ Device execution engine (ADB, Maestro, self-heal, live stream)
services/worker_report/       ✅ JSON + PDF report builder
packages/shared/qa_shared/    Pydantic contract — enums, testcase, finding, events, api
packages/core/qa_core/        Settings, storage, Celery, Redis pubsub, device lease
packages/db/qa_db/            Models, session, Alembic migrations
packages/ai/qa_ai/            Gemini client (used by worker_parser NL path + self-heal vision)
docs/test-case-authoring.md   User guide — how to write test cases and what APK to upload
```

---

## How a run flows

```
POST /uploads               → APK presigned PUT (aapt2 metadata extracted sync)
POST /uploads/test-cases    → test case file presigned PUT
GET  /uploads/test-cases/preview → parsed preview (case count, suite names, warnings)

POST /runs { upload_id, test_case_upload_id }
  → Run QUEUED → q.parse
  worker_parser → parse file → generate Maestro YAML → TestCase rows
  → Run PARSED → q.dynamic
  worker_dynamic → lease device → install APK → execute Maestro flows
               → per step: screenshot + FRAME event → Redis pubsub → gateway WS → browser
               → crash/ANR → FINDING events
  → Run DONE → q.report
  worker_report → JSON + PDF report
```

Status: `QUEUED → PARSING → PARSED → RUNNING → DONE` (`PARSE_FAILED` / `FAILED` / `CANCELLED` anytime).

---

## Supported test case formats

| Format | Extension |
|---|---|
| Gherkin | `.feature` |
| YAML | `.yaml` / `.yml` |
| JSON | `.json` |
| CSV | `.csv` |
| Excel | `.xlsx` / `.xls` |
| Plain English | `.txt` / `.md` |

For authoring rules and format examples → **`docs/test-case-authoring.md`**

---

## APK to upload

Use a **debug build** — not the production app.

```bash
./gradlew assembleDebug                    # Android Studio / Gradle
flutter build apk --debug                  # Flutter
cd android && ./gradlew assembleDebug      # React Native
```

- Must be debuggable (`android:debuggable="true"` — debug builds set this automatically)
- Must match emulator ABI: `arm64-v8a` (Mac local) or `x86_64` (GCP prod), or universal APK
- Apps with Play Integrity API / emulator detection will block execution — nothing to bypass, report it

---

## Do NOT build

AI test discovery · AI-generated test plans · autonomous exploration · k8s/Terraform · multi-tenant auth · cert-pinning bypass · parallel emulators (v1.3+) · WebRTC streaming · iOS (v2.0) · real device farm · test case editor in UI. Full list + reasons in `MASTERPLAN.md §15`.

---

## Gotchas that will bite you

- **`uv sync` alone isn't enough** → use `uv sync --all-packages`
- **No Gemini key?** → NL file parsing fails; all structured formats (Gherkin, YAML, JSON, CSV, Excel) work without a key
- **MinIO CORS unimplemented on ARM** → browser can't PUT presigned URLs directly. `apps/web/app/api/upload-proxy/route.ts` proxies uploads. Not needed on GCS in prod.
- **ADB disconnects on emulator restart** → always re-run `docker exec ... adb connect host.docker.internal:5555`
- **Maestro 2.6 `delay` command invalid** → WAIT steps are emitted as `None` in YAML (skipped), handled by `time.sleep()` in the Python runner
- **`tc.priority` can be `None`** → never `sorted()` on it directly; use explicit list comprehensions
- **100 test case cap per run** → excess cases are truncated with a warning, not an error. Estimated runtime shown in UI before execution starts.
- **Test case uploads go to `test-case-uploads/` GCS prefix** → set lifecycle rules separately from APK retention
- **`runs.test_case_upload_id` is nullable** → legacy runs (pre-redesign) have no test case upload; handle gracefully in UI

---

## Testing & quality gates

```bash
uv run ruff check .
uv run mypy packages apps services
uv run pytest -q

# Full E2E integration (needs Postgres + MinIO):
DATABASE_URL=postgresql+psycopg://qa:qa@localhost:5432/qa \
S3_ENDPOINT_URL=http://localhost:9000 \
uv run pytest tests/integration -q
```

New unit tests needed: one per format parser (6 parsers) + Maestro gen + parse limit enforcement.

---

## Debugging quick reference

| Symptom | Check |
|---|---|
| Stuck in `QUEUED` | `worker_parser` alive? Redis reachable? |
| Stuck in `PARSING` | `worker_parser` logs; Gemini key for NL files? |
| `PARSE_FAILED` | Check `parse_progress` WS event for errors; check file format |
| Selectors all miss | Framework fingerprint — Flutter/RN → switch to OCR/vision self-heal |
| Stuck in `RUNNING` | `emulator:lock` TTL (auto-releases ≤5min), `worker_dynamic` logs |
| Live frame missing | Redis pubsub → REST fallback polls `/latest-frame` every 2s |
| Empty report | `worker_report` started? `q.report` consumed? |

Every log line carries `run_id` + `execution_id`. `step_events` is the replayable run timeline.

---

## Where to go next

- **Full architecture, decisions, roadmap, deployment checklist:** `MASTERPLAN.md`
- **How to write test cases + APK requirements:** `docs/test-case-authoring.md`
- **Design spec:** `docs/superpowers/specs/2026-06-19-qa-execution-platform-redesign.md`

Welcome aboard. Upload your test cases, not AI prompts.
