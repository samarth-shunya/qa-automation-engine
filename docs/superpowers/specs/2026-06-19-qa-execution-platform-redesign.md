# Design Spec — QA Execution Platform Redesign

**Date:** 2026-06-19  
**Status:** Approved  
**Scope:** Pivot from AI test discovery platform → AI-assisted QA execution platform  

---

## Problem Statement

The platform previously generated test cases autonomously from APK static analysis. The new direction: users author their own test cases and the platform executes them on a real Android emulator with live streaming, detailed logs, and pass/fail reports. AI assists only with converting natural language test cases into executable steps — it no longer discovers application flows.

---

## Approved Approach

**Approach A — Minimal Refactor.** Preserve the entire execution engine (worker_dynamic, ADB, Maestro, WebSocket streaming, device lease, self-heal, crash detection). Replace only the test-generation input layer with a test-case ingestion and parsing pipeline.

---

## Core Workflow

```
Upload APK
  → (synchronous aapt2 metadata extraction at upload time)
Upload Test Cases (Gherkin / YAML / JSON / CSV / Excel / Plain English)
  → Preview parsed test cases in UI
  → Confirm and Start Execution
    → worker_parser: parse + generate Maestro YAML
    → worker_dynamic: lease emulator → install APK → execute → stream live
    → worker_report: generate JSON + PDF report
```

---

## Architecture

### What stays unchanged

- `worker_dynamic` — device lease, ADB, Maestro runner, self-heal, crash/ANR, screenshots, live WebSocket pubsub
- `worker_report` — JSON + PDF report builder
- `apps/gateway` — FastAPI REST + WebSocket relay (gains 4 routes, nothing removed)
- `apps/web` — Next.js frontend (gains one screen, rest updated minimally)
- `packages/core` — settings, storage, Celery, Redis pubsub, device lease
- `packages/db` — PostgreSQL + Alembic (additions only, no destructive changes)
- `packages/ai` — Gemini client (reused by worker_parser for NL path only)
- All infra — Docker Compose, OrbStack ADB bridge, GCP prod config

### What changes

| Old | New | Nature |
|---|---|---|
| `worker_aigen` | `worker_parser` | Replaced — same queue slot, same downstream interface |
| `worker_static` (mandatory, in critical path) | `worker_static` (optional, user-triggered via `/scan`) | Demoted — not in core execution flow |
| Frontend: 1-step upload | Frontend: 2-step upload (APK → test cases) | Screen added |
| `RunStatus` enum | Add `PARSING`, `PARSED`, `PARSE_FAILED` | Additive |
| DB: `test_cases` table | Add `source` column | Additive |
| DB: no `test_case_uploads` | Add `test_case_uploads` table | New table |

### Service dependency graph

```
Upload APK ──► gateway (aapt2 sync) ──► object storage
Upload Tests ► gateway ──────────────► object storage

POST /runs ──► Run(QUEUED) ──► q.parse
                                   │
                            worker_parser
                         (parse + Maestro gen)
                                   │
                            Run(PARSED) ──► q.dynamic
                                               │
                                        worker_dynamic
                                   (device → execute → stream)
                                               │
                                          Run(DONE) ──► q.report
                                                            │
                                                     worker_report

Optional (user-triggered):
POST /runs/{id}/scan ──► q.static ──► worker_static ──► scan findings
```

---

## Status Machine

```
QUEUED → PARSING → PARSED → RUNNING → DONE
                ↘ PARSE_FAILED
                             (FAILED | CANCELLED reachable from any active state)

Legacy statuses kept in enum (backward compat with existing run rows):
  STATIC, STATIC_DONE, AIGEN, PLAN_READY
```

---

## Test Case Parser (`worker_parser`)

### Supported formats

| Format | Parser | AI needed |
|---|---|---|
| `.feature` (Gherkin) | `lark` or `behave` | No |
| `.yaml` / `.yml` | PyYAML + Pydantic schema | No |
| `.json` | stdlib json + Pydantic | No |
| `.csv` | stdlib csv + column mapping | No |
| `.xlsx` / `.xls` | openpyxl / xlrd | No |
| `.txt` / `.md` / plain English | Gemini structured output | Yes |

Format detected by file extension + magic bytes fallback. Unknown format → `PARSE_FAILED` immediately, no emulator touched.

### Two-phase pipeline

```
Phase 1 — Parse (file → normalized TestSuite)
  Structured formats → deterministic parser → TestCase list
  Natural language  → Gemini structured output → same TestCase schema

Phase 2 — Maestro YAML generation (TestCase → executable flow)
  Each step → one Maestro command:
    "Tap Login"             → tapOn: {text: "Login"}
    "Enter email 'a@b.c'"  → inputText: {text: "a@b.c"}
    "Verify text visible"  → assertVisible: {text: "..."}
    "Scroll down"          → scroll: {}
    "Press back"           → pressKey: {key: "Back"}
    "Wait for X"           → waitForAnimationToEnd (≥500ms) or skipped
    Unknown action         → tapOn: {text: "...", optional: true}
```

Maestro YAML produced here feeds directly into the existing `maestro_runner.py` in `worker_dynamic` — no changes needed downstream.

### Validation + parse_progress event

After parsing, `worker_parser` emits a `parse_progress` WebSocket event:

```json
{
  "kind": "parse_progress",
  "payload": {
    "status": "parsed",
    "test_case_count": 12,
    "suite_names": ["login", "profile", "checkout"],
    "warnings": ["3 steps could not be mapped — best-effort tap"],
    "parse_errors": []
  }
}
```

If `parse_errors` is non-empty → status becomes `PARSE_FAILED`, emulator never leased.

---

## Limits

| Limit | Value | Rationale |
|---|---|---|
| Test case file size | 10 MB | Any real suite file is under this |
| Test cases per run | 100 (hard cap, truncate with warning) | Single emulator, sequential — 100 cases ≈ 50–200 min |
| Steps per test case | 30 | Prevents runaway Maestro flows |

Frontend shows estimated runtime after parsing: `~N min estimated` based on case count × avg step time.

---

## Database Changes

### New table: `test_case_uploads`

```sql
test_case_uploads
  id              UUID  PK
  upload_key      TEXT  NOT NULL   -- object storage key
  filename        TEXT  NOT NULL   -- original filename
  format          TEXT  NOT NULL   -- gherkin|yaml|json|csv|excel|natural_language
  file_size_bytes INT
  created_at      TIMESTAMPTZ DEFAULT now()
```

### Modified: `runs`

```sql
-- New column:
test_case_upload_id  UUID  FK → test_case_uploads(id)  NULLABLE
```

### Modified: `test_cases`

```sql
-- New column:
source  TEXT  NOT NULL  DEFAULT 'user_uploaded'
        -- "user_uploaded" | "ai_generated" (legacy rows keep "ai_generated")
```

### New Alembic migration: `0002_test_case_uploads`

Non-destructive. Adds table, adds two columns, adds enum values. Runs in < 1 second.

---

## API Changes

### New routes

```
POST  /uploads/test-cases
      Body: multipart/form-data { file }
      Returns: { test_case_upload_id, filename, format, file_size_bytes, put_url }

GET   /uploads/test-cases/{id}/preview
      Returns: { test_case_count, suite_names, sample_cases[0..2], warnings[] }

POST  /runs/{id}/scan
      Returns: 202 { job_id }   -- triggers optional worker_static

GET   /runs/{id}/scan
      Returns: { status, findings[], risk_score, permissions[], activities[] }
```

### Modified routes

```
POST  /runs
      Old: { upload_id, mode }
      New: { upload_id, test_case_upload_id }
      -- mode removed; every run is execution mode
```

### Unchanged routes (exact same contract)

```
GET  /uploads/{id}/meta
GET  /runs, GET /runs/{id}
GET  /runs/{id}/findings
GET  /runs/{id}/test-cases
GET  /runs/{id}/report.pdf
GET  /runs/{id}/report.json
DELETE /runs/{id}
WS   /runs/{id}/stream  (gains parse_progress event kind)
```

---

## Frontend Changes

### Screen 1a — APK Upload (`/`)
Unchanged.

### Screen 1b — Test Case Upload (`/upload/test-cases?apk={upload_id}`) — NEW
- File picker: accepts `.feature`, `.yaml`, `.json`, `.csv`, `.xlsx`, `.txt`
- On upload: fires `POST /uploads/test-cases` → presigned PUT → `GET /uploads/test-cases/{id}/preview`
- Shows: case count, suite names, warnings (yellow), parse errors (red)
- Estimated runtime shown: `~45 min estimated`
- "Start Execution" disabled if parse errors present
- "Start Execution" → `POST /runs` → navigate to Screen 2

### Screen 2 — Live Run (`/runs/{id}`)
Pipeline strip updated:
```
Old: [ Uploading ] → [ Analysing ] → [ Generating Tests ] → [ Running ] → [ Done ]
New: [ Uploading ] → [ Parsing Tests ] → [ Running ] → [ Done ]
```
- `PARSING`: spinner + suite names appearing via `parse_progress` WS event
- `PARSED`: full test case list shown, emulator launches
- `PARSE_FAILED`: error message + "Fix and re-upload" CTA → Screen 1b
- `RUNNING`: identical to today (live frame + step log)

### Screen 3 — Report (`/runs/{id}/report`)
- Label "AI-generated test cases" → "Uploaded test cases"
- Optional scan results shown as collapsible "Security Scan" section if `/scan` was triggered

---

## AI Role (narrowed)

AI is used only for:
1. **Natural language → structured steps** (in `worker_parser`, NL path only)
2. **Self-healing broken locators** (existing, in `worker_dynamic`)
3. **Failure root cause analysis** (existing, in `worker_dynamic`)

AI is NOT used for:
- Discovering application flows
- Generating test cases
- Deciding what to test

---

## APK Requirements

- **Debug build strongly preferred** (`assembleDebug` / `flutter build apk --debug`)
- Must be debuggable (`android:debuggable="true"` in manifest)
- Must match emulator ABI (`arm64-v8a` for local Mac dev, `x86_64` for GCP prod, or universal APK)
- Must not have aggressive emulator/root detection (Play Integrity API will block execution)
- Cert pinning blocks optional API interception but does not block test execution

---

## Folder Structure (delta)

```
qa-platform/
├── apps/
│   ├── web/app/
│   │   └── upload/test-cases/page.tsx     ← NEW
│   └── gateway/gateway/routers/
│       ├── uploads.py                     ← add /uploads/test-cases routes
│       ├── runs.py                        ← update POST /runs body
│       └── scan.py                        ← NEW
├── services/
│   ├── worker_parser/                     ← NEW (replaces worker_aigen in critical path)
│   │   └── worker_parser/
│   │       ├── parsers/{gherkin,yaml_parser,json_parser,csv_parser,excel_parser,nl_parser}.py
│   │       ├── maestro_gen.py
│   │       ├── tasks.py
│   │       └── celery_entry.py
│   └── worker_aigen/                      ← KEPT dormant (legacy run support)
├── packages/
│   ├── shared/qa_shared/
│   │   ├── enums.py                       ← add PARSING, PARSED, PARSE_FAILED
│   │   ├── testcase.py                    ← add source field
│   │   └── api.py                         ← add TestCaseUploadView, ParsePreview
│   └── db/qa_db/
│       ├── models.py                      ← add TestCaseUpload, runs FK, test_cases.source
│       └── migrations/0002_test_case_uploads.py  ← NEW
└── docs/
    └── test-case-authoring.md             ← NEW (user-facing guide)
```

---

## Emulator Scaling Economics

| Setup | Machine | Monthly (always-on) | Monthly (scale-to-zero, 10 runs/day) |
|---|---|---|---|
| 1 emulator — MVP | n2-standard-8 | ~$273 | ~$57 |
| 3 emulators — v1.3 | n2-standard-16 | ~$547 | ~$114 |
| 5 emulators | n2-standard-32 | ~$1,094 | ~$228 |

Disk per emulator: ~2–4 GB (system image shared). Scale-to-zero is the correct mitigation — VM shuts down when idle, wakes on job queue event.

---

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| **v1.0 MVP** | APK upload → test case upload (6 formats) → parse → Maestro gen → execute → live stream → pass/fail report | Build now |
| **v1.1** | Optional static security scan (`/scan` + UI card) | After v1.0 |
| **v1.2** | Test case re-use across runs; run history per suite | After v1.1 |
| **v1.3** | Parallel execution (2–3 emulators, queue position UI, scale-to-zero VM) | Requires device pool |
| **v2.0** | iOS simulator support (`.feature`/`.yaml`, `xcrun simctl`) | Phase 3 |

---

## Do NOT Build (MVP guardrails)

- No AI test discovery / autonomous exploration
- No device farm / parallel emulators (v1.3+)
- No iOS
- No Kubernetes
- No multi-tenant auth
- No advanced API fuzzing
- No test case editor in UI — users author externally, upload here
