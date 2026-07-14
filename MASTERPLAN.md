# MASTERPLAN — AI-Assisted QA Execution Platform

> **Single source of truth.** Everything about what we build, in what order, why, and how it runs in production. If a decision isn't here, it isn't decided.
>
> **Last updated:** 2026-06-19 · **Owner:** Platform Eng · **Status:** Redesigned — pivot from AI test discovery → user-driven test execution platform. See §25 for full implementation status.

---

## 0. The thesis (read this before writing any code)

The platform is an **AI-assisted QA Execution Platform**. Users bring their own test cases. The platform runs them on a real Android emulator, streams the execution live, and produces detailed pass/fail reports.

AI plays a supporting role only:
- Converting natural language test cases into executable steps
- Self-healing broken UI locators during execution
- Explaining failures and root causes in reports

**AI does NOT discover application flows, generate test plans, or decide what to test.** The user is the test author. The platform is the test executor.

**Strategy, in one line:** *User uploads APK + test cases → platform runs them reliably → produces evidence of pass/fail with screenshots, logs, and crash reports.*

Three non-negotiable principles:
1. **Execution-first.** Every run touches a device. The platform's value is reliable execution, not AI discovery.
2. **Artifact-by-reference.** Heavy bytes (APKs, video, screenshots, logs) live in object storage; Postgres holds keys, never blobs.
3. **`q.dynamic` concurrency = device count, never load.** Backpressure on the device queue, not overspend.

---

## 1. Build order at a glance

| Phase | Ships | Emulator needed? | Status |
|---|---|---|---|
| **v1.0 MVP** | APK upload → test case upload (6 formats) → parse → Maestro execution → live stream → pass/fail report | Yes (1) | **Build now** |
| **v1.1** | Optional static security scan (`/scan` endpoint + Security Scan UI card) | Yes (1) | After v1.0 |
| **v1.2** | Test case re-use across runs; run history per test suite | Yes (1) | After v1.1 |
| **v1.3** | Parallel execution (2–3 emulators, queue position UI, scale-to-zero VM) | Yes (pool) | After v1.2 |
| **v2.0** | iOS simulator support (`.feature`/`.yaml` test cases, `xcrun simctl`) | Yes (macOS) | Phase 3 |

---

## 2. Architecture decisions

Locked for MVP. Revisit only with a written reason.

| Decision | Choice | Why | Tradeoff accepted |
|---|---|---|---|
| Deployment topology | Single GCP `n2-standard-8` VM + docker-compose | One box, nested-virt for KVM, no k8s ops tax during MVP | No HA, vertical ceiling. Migrate at v1.3. |
| Queue/broker | Celery + Redis | Mature, per-queue concurrency, Redis doubles as pub/sub + device-lease semaphore | Redis single point of failure in MVP (acceptable) |
| Test case parsing | Dedicated `worker_parser` service on `q.parse` queue | Parsing is async (AI for NL path can take 3–8s); keeps gateway stateless | One extra queue |
| Automation engine | Maestro first, Appium available for fine control | Maestro YAML is simpler and more resilient for MVP | Appium self-heal deferred |
| AI model | Gemini Flash | Cheap, fast, good enough for NL→steps conversion and triage | Vision model reserved for self-heal fallback |
| AI role | Narrowed to: NL parsing + locator self-healing + failure triage | Platform is an executor, not a discoverer | AI cannot be used to generate test plans |
| Live view transport | Throttled JPEG over WS (~2fps) | Cheap, good enough; scrcpy/WebRTC deferred | Not smooth video |
| Object storage | MinIO local / GCS prod | Identical S3-compatible API both envs | GCS egress cost at scale |
| DB | PostgreSQL 15 | Relational, JSONB for flexible payloads | — |
| Auth | None for MVP | Speed; single-tenant internal use | Hard gate before any external user |
| Static analysis | Optional add-on only | Not in core execution flow; user triggers via `/scan` | Security findings not auto-shown |

---

## 3. Monorepo structure

Legend: ✅ built & verified · 🔜 next · ⏳ later phase. Lives under `qa-platform/`.

```
qa-platform/
├── apps/
│   ├── web/                              ✅ Next.js 14 (App Router) + TS + Tailwind + shadcn
│   │   ├── app/
│   │   │   ├── page.tsx                  ✅ Screen 1a — APK upload
│   │   │   ├── upload/test-cases/        🔜 Screen 1b — test case upload (NEW)
│   │   │   ├── runs/[id]/page.tsx        ✅ Screen 2 — live run (update status labels)
│   │   │   └── runs/[id]/report/         ✅ Screen 3 — report
│   │   └── lib/{api.ts, ws.ts}           ✅ (add test-case upload + preview calls)
│   └── gateway/                          ✅ FastAPI control plane (stateless)
│       └── gateway/routers/
│           ├── uploads.py                ✅ (add /uploads/test-cases routes)
│           ├── runs.py                   ✅ (update POST /runs body schema)
│           ├── reports.py                ✅
│           ├── scan.py                   🔜 NEW — optional /runs/{id}/scan
│           └── ws.py                     ✅
├── services/
│   ├── worker_parser/                    🔜 NEW — replaces worker_aigen in critical path
│   │   └── worker_parser/
│   │       ├── parsers/
│   │       │   ├── gherkin.py            # lark/behave → TestCase list
│   │       │   ├── yaml_parser.py        # PyYAML + Pydantic schema
│   │       │   ├── json_parser.py        # stdlib json + Pydantic
│   │       │   ├── csv_parser.py         # stdlib csv + column mapping
│   │       │   ├── excel_parser.py       # openpyxl → TestCase list
│   │       │   └── nl_parser.py          # Gemini structured output (NL path only)
│   │       ├── maestro_gen.py            # TestCase → Maestro YAML
│   │       ├── tasks.py                  # parse_and_generate Celery task on q.parse
│   │       └── celery_entry.py
│   ├── worker_aigen/                     ✅ KEPT DORMANT — supports legacy run rows only
│   ├── worker_static/                    ✅ DEMOTED — only invoked via POST /runs/{id}/scan
│   ├── worker_dynamic/                   ✅ UNCHANGED — device execution engine
│   └── worker_report/                    ✅ UNCHANGED — JSON + PDF report builder
├── packages/
│   ├── shared/qa_shared/                 ✅ Pydantic contract
│   │   ├── enums.py                      (add PARSING, PARSED, PARSE_FAILED)
│   │   ├── testcase.py                   (add source field)
│   │   └── api.py                        (add TestCaseUploadView, ParsePreview models)
│   ├── core/qa_core/                     ✅ settings, storage, celery_app, pubsub
│   ├── db/qa_db/                         ✅ models, session, migrations
│   │   ├── models.py                     (add TestCaseUpload; runs FK; test_cases.source)
│   │   └── migrations/0002_test_case_uploads.py  🔜 NEW
│   └── ai/qa_ai/                         ✅ Gemini client (reused by worker_parser NL path)
├── docs/
│   ├── test-case-authoring.md            ✅ User-facing authoring guide
│   └── superpowers/specs/
│       └── 2026-06-19-qa-execution-platform-redesign.md  ✅
├── infra/
│   ├── docker/{Dockerfile.python, Dockerfile.static, Dockerfile.dynamic}  ✅
│   ├── gcp/startup.sh                    ✅
│   └── k8s/                              ⏳ v1.3+
├── tests/                                ✅ unit + integration
├── docker-compose.yml                    ✅ (add worker_parser service)
├── docker-compose.prod.yml               ✅ (add worker_parser service)
├── Makefile, README.md, .env.example     ✅
├── pyproject.toml                        ✅ (add worker_parser workspace member)
└── uv.lock                               ✅
```

---

## 4. Infra setup

### Local (docker-compose.yml)
- `postgres:15`, `redis:7`, `minio`, `gateway`, `worker_parser`, `worker_dynamic`, `worker_report`
- `worker_aigen` stays in compose but is not in the critical path
- `worker_static` stays but only runs on `q.static` (triggered by `/scan`)
- `web` (Next.js dev)
- Android AVD (`qa_avd`, Pixel 6, Android 14, arm64) — started on host, ADB bridge via TCP

### Production (GCP VM)
```
VM: n2-standard-8 (8 vCPU, 32GB RAM), nested virtualization ENABLED
  docker-compose.prod.yml runs all services
  1 warm Android AVD (arm64) via QEMU/KVM
  nginx reverse proxy :80/:443 → web(:3000) + gateway(:8000)
Cloud SQL: Postgres 15
GCS: 1 bucket → apks/ | test-case-uploads/ | artifacts/ | reports/
Redis: docker container on VM
Gemini: google-genai SDK, API key in Secret Manager
```

**Critical infra fact:** Android emulators require KVM. Plain managed k8s nodes will not work. You need nested-virt (`GCP n2 with nested virt`), bare-metal, or a SaaS emulator.

### Emulator scaling economics

| Setup | Machine | Monthly (always-on) | Monthly (scale-to-zero, 10 runs/day) |
|---|---|---|---|
| 1 emulator (MVP) | n2-standard-8 | ~$273 | ~$57 |
| 3 emulators (v1.3) | n2-standard-16 | ~$547 | ~$114 |
| 5 emulators | n2-standard-32 | ~$1,094 | ~$228 |

Disk per additional emulator: ~2–4 GB (system image shared). Scale-to-zero is the right mitigation — VM shuts down when idle, wakes on queue event.

---

## 5. Backend flow (end to end)

```
1. UI requests presigned PUT URL    → POST /uploads
                                      aapt2 metadata extraction (sync, fast)
                                      APK stored in object storage

2. UI uploads test case file        → POST /uploads/test-cases
                                      File stored in object storage
                                      GET /uploads/test-cases/{id}/preview
                                      (fast parse for preview — no Maestro gen yet)

3. UI confirms and starts run       → POST /runs { upload_id, test_case_upload_id }
                                      Run row (status=QUEUED), enqueue q.parse

4. worker_parser (on QUEUED):
     Download test case file from storage
     Detect format (extension + magic bytes)
     Parse → normalized TestCase list:
       Gherkin/YAML/JSON/CSV/Excel → deterministic parsers
       Plain English                → Gemini structured output
     Generate Maestro YAML per test case
     Persist TestCase rows (source="user_uploaded")
     Emit parse_progress WS event
     If parse errors → status=PARSE_FAILED (terminal)
     Else → status=PARSED → enqueue q.dynamic

5. worker_dynamic (leases device):
     Install APK → launch → execute Maestro flows
     Per step: screenshot → MinIO → FRAME event via Redis pubsub → WS → browser
     Crash/ANR detection → FINDING events
     Self-heal on selector miss (a11y → OCR → vision fallback chain)
     video + logcat → storage

6. worker_report:
     Assemble JSON + PDF (pass/fail per case, screenshots, crash findings)
     status=DONE

Optional (user-triggered separately):
7. POST /runs/{id}/scan → q.static → worker_static:
     aapt2 + apktool + MobSF + miners → security findings
     Stored as scan_findings, separate from execution findings
```

### Status machine

```
QUEUED → PARSING → PARSED → RUNNING → DONE
                ↘ PARSE_FAILED
                              (FAILED | CANCELLED reachable from any active state)

Legacy statuses in enum (backward compat): STATIC, STATIC_DONE, AIGEN, PLAN_READY
```

### Gateway API surface

```
POST   /uploads                          → { upload_id, put_url }
GET    /uploads/{id}/meta                → { package_name, version_name, version_code }
POST   /uploads/test-cases               → { test_case_upload_id, filename, format, put_url }
GET    /uploads/test-cases/{id}/preview  → { test_case_count, suite_names, sample_cases, warnings }
POST   /runs                             → 202 { run_id, status }
GET    /runs                             → [run list]
GET    /runs/{id}                        → detail
GET    /runs/{id}/findings               → paginated findings
GET    /runs/{id}/test-cases             → plan grouped by suite
GET    /runs/{id}/report.pdf             → 302 signed redirect
GET    /runs/{id}/report.json            → 302 signed redirect
DELETE /runs/{id}                        → cancel
POST   /runs/{id}/scan                   → 202 { job_id }  (optional static scan)
GET    /runs/{id}/scan                   → { status, findings[], risk_score }
WS     /runs/{id}/stream                 → { kind: "frame"|"step"|"finding"|"parse_progress" }
```

---

## 6. Frontend flow

**Screen 1a — APK Upload (`/`):** Drag-drop APK → presigned PUT → package/version shown → "Next".

**Screen 1b — Test Case Upload (`/upload/test-cases?apk={id}`) — NEW:**
File picker (`.feature`, `.yaml`, `.json`, `.csv`, `.xlsx`, `.txt`) → presigned PUT → preview panel shows parsed case count, suite names, warnings. Estimated runtime shown. "Start Execution" disabled if parse errors present.

**Screen 2 — Live Run (`/runs/{id}`):**
Pipeline strip: `[ Uploading ] → [ Parsing Tests ] → [ Running ] → [ Done ]`

- `PARSING` state: spinner + suite names appearing via `parse_progress` WS event
- `PARSED` state: test case list shown, emulator launches
- `PARSE_FAILED`: error + "Fix and re-upload" CTA
- `RUNNING`: live emulator frame (left) + step log with pass/fail icons (right) — identical to today

**Screen 3 — Report (`/runs/{id}/report`):**
Pass/fail per test case, screenshots, crash findings, execution timeline, PDF/JSON download. Optional "Security Scan" section shown if `/scan` was triggered.

---

## 7. Database schema

PostgreSQL 15. DDL in `packages/db/migrations` (Alembic).

### Tables

**`test_case_uploads`** (new):
```
id, upload_key, filename, format, file_size_bytes, created_at
```

**`runs`** (modified):
```
+ test_case_upload_id  UUID FK → test_case_uploads(id)  NULLABLE
```

**`test_cases`** (modified):
```
+ source  TEXT  DEFAULT 'user_uploaded'   -- "user_uploaded" | "ai_generated"
```

**All other tables unchanged:** `app_uploads`, `static_findings`, `endpoints`, `executions`, `findings`, `step_events`.

### Rules
- **Artifact-by-reference:** `upload_key` in `test_case_uploads`, `apk_key`, `video_key`, etc. in other tables — never blobs.
- `step_events` partitioned by month — append-only, drives live view timeline.
- Indexes: existing indexes unchanged. Add `test_case_uploads(id)`.

### Migration: `0002_test_case_uploads`
Non-destructive. Adds table, adds two columns, adds three enum values. < 1 second.

---

## 8. Queue architecture

```
q.parse    IO-bound (file parse + optional Gemini)   concurrency=4
q.dynamic  device-bound                              concurrency = #devices (HARD CAP; 1 for MVP)
q.report   light                                     concurrency=2
q.static   CPU-bound (optional scan only)            concurrency=2

Device lease: Redis key emulator:lock  SET NX + 5min TTL heartbeat.
Backpressure: no free device → task waits in queue → UI shows "position N in queue".
```

**The one rule you cannot break:** `q.dynamic` concurrency is bounded by physical device count. Never put dynamic execution behind the same autoscaler as parse — it scales on device availability.

---

## 9. Test case parser (`worker_parser`)

### Format support

| Format | Parser | AI needed |
|---|---|---|
| `.feature` (Gherkin) | `lark` or `behave` | No |
| `.yaml` | PyYAML + Pydantic schema | No |
| `.json` | stdlib json + Pydantic | No |
| `.csv` | stdlib csv + column mapping | No |
| `.xlsx` / `.xls` | openpyxl / xlrd | No |
| `.txt` / `.md` / plain English | Gemini structured output | Yes |

### Action → Maestro command mapping

```
tap / click / press "X"         → tapOn: {text: "X", optional: true}
input "V" in "F"                → inputText + tapOn field first
scroll down / up                → scroll: {}
press back                      → pressKey: {key: "Back"}
press home                      → pressKey: {key: "Home"}
wait for "X"                    → waitForAnimationToEnd: {timeout: 10000}
verify "X" is visible           → assertVisible: {text: "X", optional: false}
verify "X" is not visible       → assertNotVisible: {text: "X"}
unknown                         → tapOn: {text: "...", optional: true} + warning
```

### Limits
- File size: 10 MB hard cap
- Test cases per run: 100 (truncate with warning, not error)
- Steps per test case: 30 (excess steps dropped with warning)

---

## 10. AI integration (narrowed role)

### What AI does in the new platform

**1. Natural language → structured steps** (`worker_parser`, NL path only)
Gemini receives raw plain-English test case text and returns a structured `TestPlan` (same Pydantic schema as before). Prompt: "parse these test cases into structured steps — do not invent steps not in the input." Existing retry + schema validation logic reused from `generator.py`.

**2. Self-healing locators** (existing, `worker_dynamic`)
On selector miss: a11y tree → OCR → vision LLM (last resort). Redis 7-day cache means healed locators are free on subsequent runs. Unchanged.

**3. Failure triage** (existing, `worker_dynamic`)
Crash/ANR/log bundle → Gemini → `{severity, root_cause, repro_steps, suggested_fix}`. Unchanged.

### What AI does NOT do
- Generate test cases
- Discover application flows
- Decide what to test
- Autonomously explore the app

### Cost control
- NL parsing: only fires for `.txt`/`.md` files — one Gemini call per file
- Self-heal vision: last resort only, cached after first use
- Triage: cheap model (Gemini Flash) only
- Track `cost_cents` per run from day one

---

## 11. Emulator setup & orchestration

Identical to before. See local dev startup checklist:

```bash
# 1. Start emulator (host, Apple Silicon Mac)
~/android-sdk/emulator/emulator -avd qa_avd -no-audio -no-snapshot-load &

# 2. Wait for boot
until adb devices | grep -q "emulator.*device"; do sleep 3; done

# 3. Start services
cd qa-platform && docker compose up -d worker_parser worker_dynamic worker_report

# 4. Reconnect ADB in container
docker exec qa-platform-worker_dynamic-1 adb connect host.docker.internal:5555

# 5. Start frontend
cd apps/web && npm run dev
# Open http://localhost:3000
```

**Known quirks (unchanged):**
- ADB disconnects on emulator restart → always re-run step 4
- Maestro 2.6.1: WAIT steps emit `None` (not `delay`, not `waitForAnimationToEnd`) — skipped in YAML, handled by `time.sleep()` in Python runner
- Mac ADB TCP bridge: `worker_dynamic` uses `ADB_HOST=host.docker.internal` (compose default)

---

## 12. APK requirements

See `docs/test-case-authoring.md` for the user-facing guide. Technical summary:

- **Debug build preferred** (`assembleDebug`, `flutter build apk --debug`)
- Must be debuggable (`android:debuggable="true"` — set automatically by debug builds)
- Must match emulator ABI: `arm64-v8a` (Mac local), `x86_64` (GCP prod), or universal APK
- Apps with Play Integrity API / aggressive emulator detection will fail to execute — detect and report, do not attempt to bypass
- Cert pinning blocks optional API interception (`/scan`) but does not block test execution

---

## 13. Security & legal

- **No auth for MVP** — single-tenant, internal use. Hard gate before any external user.
- **Sandbox static workers** — uploaded APKs are untrusted. Static workers + emulators run in isolated containers.
- **Secrets found in APKs** (via optional scan) — encrypt at rest, redact in UI, short retention.
- **Emulator/Play Integrity detection** — detect and report gracefully. Never attempt bypass.

---

## 14. Roadmap

### v1.0 MVP — "upload and run" (current build)

1. **Test case parser service** (`worker_parser`): all 6 formats, Maestro gen, parse_progress WS event
2. **Test case upload API**: presigned upload + preview endpoint
3. **DB migration**: `test_case_uploads` table, `runs.test_case_upload_id`, `test_cases.source`
4. **Frontend Screen 1b**: test case file upload + preview + estimated runtime
5. **Frontend Screen 2**: update pipeline strip (`Parsing Tests` replaces `Analysing + Generating`)
6. **`POST /runs` schema update**: `test_case_upload_id` required, `mode` removed

Milestone: upload APK + Gherkin file → emulator runs all test cases → live stream → pass/fail report.

### v1.1 — Optional static scan

- `POST /runs/{id}/scan` endpoint + `scan.py` router
- `worker_static` triggered on demand (already built, just needs wiring)
- Security Scan card in report screen

### v1.2 — Test case re-use

- Upload once, select from library on run creation
- Run history per test suite

### v1.3 — Parallel emulators + scale-to-zero

- 2–3 emulators, `n2-standard-16`, queue position shown in UI
- VM scale-to-zero: shuts down when idle, wakes on first job in queue
- Per-case test case count cap lifted proportionally

### v2.0 — iOS

- `.ipa` upload + `Info.plist` metadata extraction
- `worker_dynamic_ios` on macOS host (Mac Mini or GCP Mac instance)
- Same `.feature`/`.yaml` test case format, Maestro iOS runner

---

## 15. Do NOT build (anti-overengineering guardrails)

- ❌ **AI test discovery / autonomous exploration** — the platform is an executor, not a discoverer
- ❌ **AI-generated test plans** — users author test cases externally; AI only parses NL input
- ❌ **Kubernetes / Terraform** — single VM + compose until v1.3
- ❌ **Multi-tenant auth / RBAC** — single-tenant MVP
- ❌ **Cert-pinning bypass / Frida** — detect & report; never bypass
- ❌ **Parallel emulators** — one device until v1.3 is explicitly scoped
- ❌ **WebRTC / scrcpy** — JPEG over WS is good enough for MVP
- ❌ **iOS support** — v2.0
- ❌ **Real device farm** — v2.0+
- ❌ **Generic plugin system** — build concrete pipelines; abstract after 2nd real use case
- ❌ **Test case editor in UI** — users author externally, upload here
- ❌ **Advanced API fuzzing** — optional scan only covers basic replayer probes

---

## 16. MVP acceptance criteria

A run is complete and correct when:
1. APK uploads and metadata (package name, version) is extracted.
2. Test case file uploads and preview shows correct case count and suite names.
3. Parse errors are caught before emulator is touched.
4. Emulator executes all test cases (up to 100) in sequence.
5. Live WS stream delivers frame events and step events to the browser during execution.
6. Each test case has a clear pass or fail status in the report.
7. A crash in the app under test is detected and appears as a CRITICAL finding.
8. Report screen shows per-case screenshots and PDF/JSON download works.

---

## 17. Testing strategy

**Unit tests:**
- Each format parser (Gherkin, YAML, JSON, CSV, Excel, NL) produces correct `TestCase` list from fixture input
- Maestro gen produces valid YAML from known TestCase
- Parse limits (file size, case count, step count) enforced correctly
- Status machine transitions: `QUEUED → PARSING → PARSED → RUNNING → DONE`

**Integration tests:**
- Full chain: upload test case file → `worker_parser` → `worker_dynamic` → `worker_report` → `DONE` in Celery eager mode
- `PARSE_FAILED` path: malformed file → run terminates before emulator touched

**Quality gates (unchanged):**
- `ruff` + `mypy` (Python)
- `eslint` + `tsc --noEmit` (TypeScript)
- `pytest -q` (unit; integration auto-skips without services)
- CI: Postgres + MinIO + migrate + pytest

---

## 18. Debugging quick reference

| Symptom | First look | Likely cause |
|---|---|---|
| Run stuck in `QUEUED` | `q.parse` worker alive? Redis reachable? | Worker down / broker connection |
| Run stuck in `PARSING` | `worker_parser` logs; Gemini key set? | NL file + no Gemini key; or large file |
| `PARSE_FAILED` | `parse_progress` WS event payload | Malformed file, unknown format, parse error |
| Selector misses everywhere | Framework fingerprint | Flutter/RN canvas → OCR/vision path needed |
| Run stuck in `RUNNING` | `emulator:lock` TTL, `worker_dynamic` logs | Crashed worker (lease auto-releases ≤5min) |
| Live frame not showing | WS connection; `latest-frame` REST fallback | Redis pubsub timeout → REST polling kicks in |
| Report empty | `worker_report` logs; `q.report` consumed? | Report worker not started |

---

## 19. Production deployment checklist

**Pre-deploy**
- [ ] `kvm-ok` confirms nested virt on GCP VM
- [ ] `alembic upgrade head` run against prod DB (migration `0002` applies cleanly)
- [ ] GCS bucket has `test-case-uploads/` prefix + lifecycle rules
- [ ] Gemini API key in Secret Manager
- [ ] nginx TLS terminating to web + gateway
- [ ] `worker_parser` service in `docker-compose.prod.yml`

**Deploy**
- [ ] `docker compose -f docker-compose.prod.yml up -d`
- [ ] Health checks green on gateway + worker_parser + worker_dynamic + worker_report
- [ ] Warm AVD booted and leasable

**Post-deploy smoke**
- [ ] Upload a debug APK → upload a `.feature` test case file → preview shows correct case count → run starts
- [ ] Live WS frames render in browser during execution
- [ ] All test cases show pass/fail in report
- [ ] PDF + JSON report downloads work
- [ ] Inject a crash in the APK → surfaces as CRITICAL finding

---

## 20. Cost optimization

- **LLM**: NL parsing fires once per file upload (not per run). Cache is not needed for parsing.
- **Vision self-heal**: last resort only, 7-day Redis cache means second run is free.
- **Scale emulator VM to zero** when idle — biggest cost lever.
- **`cost_cents` per run** tracked from day one.
- MVP cost envelope: idle ~$50–100/mo (scale-to-zero VM); active 10 runs/day ~$57/mo VM + ~$0.001/run Gemini (NL files only).

---

## 21. Recommended tools

Execution: `Maestro`, `Appium`+`UIAutomator2` (fine control) · Device: `ADB`, `avdmanager`, `sdkmanager` · Parsing: `lark`/`behave` (Gherkin), `PyYAML`, `openpyxl` · Self-heal: `Tesseract` (OCR), Gemini Vision · Backend: `Celery`+`Redis`, `FastAPI`, `SQLAlchemy`+`Alembic`, `MinIO`/GCS · PDF: `weasyprint` · Optional scan: `aapt2`, `apktool`, `MobSF`, `Androguard`.

---

## 22. Implementation status

**Previous work preserved:**
- v0.1 COMPLETE: gateway + worker_static + worker_aigen + worker_report + frontend (all kept, worker_aigen dormant)
- v0.2 COMPLETE: worker_dynamic (ADB, Maestro, self-heal, live streaming, crash detection)
- Phase 2 COMPLETE: self-heal locators, chaos suite, mitmproxy API interception
- Androguard enrichment COMPLETE (93 tests green)

**Next build — v1.0 MVP (new execution platform):**
- 🔜 `worker_parser` service (all 6 format parsers + Maestro gen)
- 🔜 DB migration `0002_test_case_uploads`
- 🔜 Gateway routes: `/uploads/test-cases`, `/uploads/test-cases/{id}/preview`, update `/runs`
- 🔜 Frontend Screen 1b (test case upload + preview)
- 🔜 Frontend Screen 2 update (pipeline strip labels, PARSE_FAILED state)
- 🔜 `qa_shared` enums + models update

**Implementation plan:** See `docs/superpowers/specs/2026-06-19-qa-execution-platform-redesign.md` and the writing-plans output.

---

*End of MASTERPLAN. Keep this document current — it is the source of truth.*
