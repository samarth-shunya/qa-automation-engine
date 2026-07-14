# AI-Powered QA Automation Platform — Architecture & Build Plan

## 0. The one thing to internalize first

90% of teams that attempt this die on **emulator orchestration economics** and **cert-pinned API interception**, not on AI. The AI parts (test generation, self-healing, triage) are the *easy, cheap, differentiating* layer. The hard, expensive, unglamorous layer is running thousands of Android instances reliably and getting traffic + UI hierarchy out of arbitrary apps that actively resist you.

So the strategy is: **make static analysis your MVP wedge** (cheap, fast, safe, no devices), bolt AI on top of it immediately (high perceived value), and treat dynamic execution as a phased, capacity-gated capability you scale carefully.

---

## 1. System Architecture (text diagram)

```
                          ┌───────────────────────────────┐
                          │        Next.js Frontend         │
                          │  upload · dashboard · live view │
                          └───────────────┬─────────────────┘
                                          │ HTTPS / WSS
                          ┌───────────────▼─────────────────┐
                          │      API Gateway (FastAPI)        │  ← stateless, horizontal
                          │  auth · presigned uploads · WS    │
                          │  job submission · report serving  │
                          └───┬──────────────┬──────────┬─────┘
                              │              │          │
                  enqueue ▼   │      pub/sub │          │ read/write
              ┌──────────────────────┐  ┌────▼────┐  ┌──▼──────────────┐
              │   Redis (broker +     │  │ Redis   │  │  PostgreSQL      │
              │   Celery queues)      │  │ pubsub  │  │  (system of      │
              └──────────┬────────────┘  └─────────┘  │  record)         │
                         │                             └──────────────────┘
        ┌────────────────┼───────────────────────────────────┐
        ▼                ▼                ▼                    ▼
 ┌─────────────┐  ┌──────────────┐  ┌──────────────┐   ┌──────────────┐
 │ Static      │  │ AI Test-Gen   │  │ Dynamic Exec  │   │ Report       │
 │ Analysis    │  │ Worker        │  │ Worker         │   │ Builder      │
 │ Worker      │  │ (LLM calls)   │  │ (owns 1 device)│   │ Worker       │
 │ apktool/jadx│  │               │  │                │   │ pdf/json     │
 │ aapt2/MobSF │  │               │  │  ┌──────────┐  │   └──────────────┘
 └──────┬──────┘  └──────┬───────┘  │  │ Appium    │  │
        │                │           │  │ +UIA2     │  │
        │                │           │  │ +mitmproxy│  │
        │                │           │  │ +Frida    │  │
        ▼                ▼           │  │ +emulator │  │
   ┌──────────────────────────┐     │  └──────────┘  │
   │   Object Storage (S3/     │◄────┤  └────────────┘
   │   MinIO): apks, dumps,    │     │ (KVM node pool,
   │   screenshots, videos,    │     │  autoscaled)
   │   HAR, traces, reports    │     └────────────────┘
   └──────────────────────────┘
```

**Two control planes, deliberately separated:**
- **Light plane** (gateway + static + AI + report workers): cheap, stateless, scales trivially.
- **Heavy plane** (dynamic execution workers): expensive, stateful (each owns a device), needs KVM/bare-metal, autoscaled independently and aggressively scaled-to-zero.

---

## 2. Data Flow (end to end)

```
1. UI requests presigned PUT URL  →  uploads APK directly to S3 (gateway never proxies bytes)
2. UI calls POST /runs {apk_key}  →  Run row created (status=QUEUED), static job enqueued
3. Static worker:
     pulls APK → aapt2 badging → apktool decode → jadx (selective) → MobSF scan
     emits: manifest.json, permissions, activities, deeplinks, sdk_fingerprint,
            endpoints_static[], secrets_found[], risk_static
     writes artifacts to S3, rows to DB, publishes "static.done" to Redis pubsub
4. AI test-gen worker (triggered by static.done):
     builds grounded prompt from static facts → LLM → TestPlan (cases + steps + oracles)
     persists TestCase rows; status=PLAN_READY
5. (Gated) Dynamic exec worker leases a device:
     install APK → start mitmproxy + Frida → run Maestro/Appium flows from TestPlan
     per step: dump UI hierarchy + screenshot; on selector miss → self-heal loop
     captures: video, logcat, HAR, API traces, ANR/crash dumps
     streams frames + step events over Redis pubsub → gateway WS → UI live view
6. Bug detection runs inline + post-hoc: classifiers + LLM triage → Finding rows
7. Report worker assembles PDF/JSON/Jira payload from artifacts; status=DONE
```

Everything heavy is **artifact-by-reference** (S3 keys in Postgres), never blobs in the DB.

---

## 3. Monorepo Structure

```
qa-platform/
├── apps/
│   ├── web/                      # Next.js + TS + Tailwind + shadcn
│   │   ├── app/(dashboard)/runs/[id]/   # live view, findings, reports
│   │   └── lib/api.ts, lib/ws.ts
│   └── gateway/                  # FastAPI control plane
│       ├── routers/ (runs, uploads, reports, ws, auth)
│       ├── deps.py, settings.py
│       └── main.py
├── services/
│   ├── worker_static/           # apktool/jadx/aapt2/MobSF wrappers
│   │   └── pipeline/ (badging.py, decode.py, manifest.py, endpoints.py)
│   ├── worker_aigen/            # LLM test planning (LangGraph)
│   │   └── graph/ (nodes.py, prompts/, schemas.py)
│   ├── worker_dynamic/          # device-bound execution
│   │   ├── device/ (lease.py, emulator.py, adb.py)
│   │   ├── drivers/ (appium_driver.py, maestro_runner.py)
│   │   ├── intercept/ (mitm.py, frida_scripts/)
│   │   ├── selfheal/ (locator.py, vision.py, ocr.py)
│   │   └── detectors/ (crash.py, anr.py, layout.py, latency.py)
│   └── worker_report/           # pdf/json/jira builders
├── packages/
│   ├── shared/                  # Pydantic models shared across services
│   │   └── schemas/ (run.py, testcase.py, finding.py, events.py)
│   ├── db/                      # SQLAlchemy models + Alembic migrations
│   └── ai/                      # LLM client, prompt registry, token budgeter
├── infra/
│   ├── docker/ (Dockerfile.* per service)
│   ├── k8s/ (deployments, hpa, kvm-nodepool, kustomize overlays)
│   └── terraform/
├── tests/                       # pytest for the platform itself
├── docker-compose.yml           # full local stack incl. MinIO + 1 emulator
└── pnpm-workspace.yaml / uv workspace
```

Use **uv** (Python) + **pnpm** (JS). Shared Pydantic schemas in `packages/shared` are the contract between gateway and every worker — generate TS types from them (`datamodel-codegen` → `pydantic2ts`) so the frontend never drifts.

---

## 4. Database Schema (PostgreSQL, abbreviated DDL)

```sql
-- ownership / legal attestation lives at upload time
create table app_uploads (
  id            uuid primary key default gen_random_uuid(),
  org_id        uuid not null references orgs(id),
  apk_s3_key    text not null,
  sha256        text not null,
  package_name  text,
  version_name  text,
  version_code  int,
  ownership_attested boolean not null default false,  -- legal gate
  created_at    timestamptz not null default now()
);

create table runs (
  id            uuid primary key default gen_random_uuid(),
  org_id        uuid not null,
  upload_id     uuid not null references app_uploads(id),
  status        text not null,   -- QUEUED|STATIC|PLAN_READY|RUNNING|DONE|FAILED|CANCELLED
  mode          text not null,   -- STATIC_ONLY | FULL
  device_profile jsonb,          -- {api_level, abi, screen, locale}
  risk_score    int,
  cost_cents    int default 0,   -- track $ per run for unit economics
  created_at    timestamptz default now(),
  finished_at   timestamptz
);

create table static_findings (
  id uuid primary key default gen_random_uuid(),
  run_id uuid references runs(id),
  category text,                 -- permission|secret|exported_component|insecure_config
  severity text,                 -- CRITICAL|HIGH|MEDIUM|LOW
  detail jsonb
);

create table endpoints (
  id uuid primary key default gen_random_uuid(),
  run_id uuid references runs(id),
  source text,                   -- STATIC | RUNTIME
  method text, url_template text, host text,
  auth_type text, sample_request jsonb, sample_response jsonb,
  observed_status int, latency_ms int
);

create table test_cases (
  id uuid primary key default gen_random_uuid(),
  run_id uuid references runs(id),
  suite text,                    -- smoke|functional|edge|chaos|api|a11y
  title text, rationale text,    -- LLM's "why this matters"
  steps jsonb,                   -- ordered [{action,target,oracle}]
  priority int, generated_by text -- llm model id
);

create table executions (
  id uuid primary key default gen_random_uuid(),
  test_case_id uuid references test_cases(id),
  run_id uuid references runs(id),
  status text,                   -- PASS|FAIL|BLOCKED|FLAKY
  device_id text,
  video_s3_key text, logcat_s3_key text, har_s3_key text,
  duration_ms int
);

create table findings (
  id uuid primary key default gen_random_uuid(),
  run_id uuid references runs(id),
  execution_id uuid references executions(id),
  type text,                     -- crash|anr|layout|latency|api_error|security|a11y|dead_click
  severity text,
  title text, root_cause text, repro_steps jsonb, suggested_fix text,
  screenshot_s3_key text, dedupe_hash text   -- crash signature for grouping
);

create table step_events (   -- append-only, drives live view + timeline
  id bigserial primary key,
  execution_id uuid, ts timestamptz default now(),
  kind text, payload jsonb
);
```

Index `findings.dedupe_hash` and `endpoints (run_id, host)`. Partition `step_events` by month — it grows fastest.

---

## 5. Backend API (FastAPI examples)

```python
# Presigned upload — gateway never touches APK bytes
@router.post("/uploads")
def create_upload(body: CreateUpload, org=Depends(current_org)):
    key = f"apks/{org.id}/{uuid4()}.apk"
    url = s3.generate_presigned_put(key, content_type="application/vnd.android.package-archive")
    upload = uploads.create(org_id=org.id, apk_s3_key=key)
    return {"upload_id": upload.id, "put_url": url}

@router.post("/runs", status_code=202)
def create_run(body: CreateRun, org=Depends(current_org)):
    upload = uploads.get_attested(body.upload_id, org.id)  # 403 if ownership not attested
    run = runs.create(org_id=org.id, upload_id=upload.id, mode=body.mode)
    static_analyze.delay(run_id=str(run.id))   # Celery
    return {"run_id": run.id, "status": run.status}

@router.get("/runs/{run_id}")
def get_run(run_id: UUID, org=Depends(current_org)):
    return runs.detail(run_id, org.id)   # status, suites, finding counts by severity

# Live view: subscribe to this run's Redis channel, relay to client
@router.websocket("/runs/{run_id}/stream")
async def stream(ws: WebSocket, run_id: UUID):
    await ws.accept()
    async for msg in redis_subscribe(f"run:{run_id}"):
        await ws.send_json(msg)   # {kind:"frame"|"step"|"finding", ...}
```

---

## 6. Queue Architecture

```
Celery queues (Redis broker, separate concurrency per queue):

  q.static    →  CPU-bound, concurrency=N_cores, autoscale on queue depth
  q.aigen     →  IO-bound (LLM), high concurrency, rate-limited by token budgeter
  q.dynamic   →  concurrency = number of available devices (HARD CAP), 1 task = 1 device
  q.report    →  light, low concurrency

Key rule: q.dynamic concurrency is bounded by physical capacity, NOT by load.
Backpressure: if no device free, task waits in queue; UI shows "position N in queue".
Use a device-lease semaphore in Redis (SET NX + TTL heartbeat) so a crashed
worker auto-releases its device after lease expiry.
```

Don't put dynamic execution behind the same autoscaler logic as static — it scales on *device availability*, not CPU.

---

## 7. APK Analysis Pipeline (the MVP wedge)

```
APK ──aapt2 badging──► package, versions, perms, launchable-activity, SDK hints
   ──apktool d────────► smali + decoded AndroidManifest.xml + res/
   ──jadx (selective)─► Java sources for endpoint/string mining (cap: top N classes)
   ──MobSF (headless API)─► security score, insecure config, exported components
   ──regex/AST miners──► URLs, deeplink schemes, hardcoded secrets, Firebase configs

Output → StaticReport:
  { activities[], exported_components[], permissions[], deeplinks[],
    endpoints_static[], secrets[], sdk_fingerprint{retrofit?,okhttp?,flutter?,rn?},
    risk_static }
```

**Practical notes:**
- `aapt2` is fast and never fails — run it first, always succeeds, gives you 60% of value.
- `jadx` on a large APK can take minutes and OOM. **Don't decompile everything** — decompile selectively (classes matching network/SDK signatures) with a hard timeout + memory cap.
- **Framework detection changes everything downstream:** Flutter/React Native apps render to a single canvas → the accessibility tree is nearly empty → you *must* fall back to OCR + vision for UI automation. Detect this early; it determines the automation strategy.
- MobSF runs as a container with an HTTP API — wrap it, don't reimplement it.

---

## 8. AI Agent Workflows (LangGraph)

### 8a. Test Generation (grounded, deterministic-ish)

```
[static_report] → (summarize_app) → (per_screen_intent) ──► (generate_cases)
                                                              │  fan-out per suite
                                          ┌──────────┬────────┼─────────┬─────────┐
                                       smoke    functional   edge     api      a11y
                                          └──────────┴────────┴─────────┴─────────┘
                                                              ▼
                                                       (validate_schema)  ← reject bad JSON, retry
                                                              ▼
                                                       (dedupe + prioritize) → TestPlan
```

The prompt is **grounded in extracted facts** (activity names, button strings from `res/values/strings.xml`, deeplink schemes), not free imagination — this is what keeps cases realistic. Force structured output (tool/JSON mode) against the `TestCase` Pydantic schema.

### 8b. Self-Healing Locator (the real AI differentiator)

```
need element "Login button"
   ├─ try cached/primary locator (resource-id) ────────────► found? use it
   ├─ MISS → dump accessibility tree
   │     └─ fuzzy match by text/content-desc/class ────────► candidate?
   ├─ still MISS → screenshot
   │     ├─ OCR (find "Login" text bbox)
   │     └─ vision LLM ("return bbox of the login button") ─► tap by coordinate
   └─ on success → write new locator back to cache (the "healing")
```

Cost control: vision LLM is the *last* resort (expensive). Cache healed locators per (package, version, screen-signature) so the second run is cheap.

### 8c. Autonomous Exploration (advanced, gated)

A bounded agent loop: observe (UI dump) → reason (LLM picks next action toward an unexplored state) → act → detect novelty (screen-signature hashing) → stop on budget/loop-detection. **Hard caps required** (max steps, max LLM calls, max wallclock) or it burns money exploring a settings menu forever.

### 8d. Failure Triage

Crash/ANR/log bundle → LLM → `{severity, root_cause, repro_steps, suggested_fix}` + a `dedupe_hash` from the stack signature so 500 instances of one crash collapse into one finding.

---

## 9. API Interception System

```
emulator ──all traffic──► mitmproxy (transparent) ──► upstream
                              │
                              ├─ writes HAR + structured trace per request
                              ├─ extracts auth headers/tokens, infers schema
                              └─ feeds endpoint discovery (RUNTIME source)

Then API-test engine replays from HAR:
   schema validation · fuzz payloads · authz swaps (token A → resource B)
   · invalid/expired token · rate-limit · SQLi/XSS string probes · latency benchmark
   · auto-export Postman/OpenAPI collection
```

**The blunt truth about interception:**
- Plain HTTPS: install mitmproxy CA into the emulator system store (possible on rooted/userdebug emulator images). Works for most apps.
- **Certificate pinning will defeat you.** Options: (a) **Frida** script to unpin at runtime (`okhttp`/`TrustManager` hooks) — invasive, app-version-fragile; (b) `objection`; (c) just *detect* pinning statically and report "API interception unavailable — app uses cert pinning" rather than fighting it. For an MVP, **degrade gracefully** instead of guaranteeing capture.
- This is also a **legal surface** — intercepting third-party API traffic of an app you don't own is exactly the kind of thing that needs the ownership attestation gate.

---

## 10. Emulator / Device Orchestration (the cost center)

```
Device pool options (cost/fidelity tradeoff):
  A. Cloud Android emulators on KVM-enabled nodes (cheapest, lowest fidelity)
     - REQUIRES nested virt / bare-metal: GCP n2 w/ nested-virt, AWS .metal, or Genymotion SaaS
     - emulators do NOT run usefully without KVM — plain k8s nodes won't cut it
  B. Genymotion Cloud / AWS Device Farm (managed, pay-per-minute, less ops)
  C. Real device farm (highest fidelity, highest ops burden) — phase 3+

Lifecycle per execution:
  lease device (Redis semaphore) → cold/warm boot → install APK → run → teardown/wipe
  → release lease.  Keep a WARM POOL of N booted emulators (boot takes 30–90s; you
  can't pay that per test).

Scaling: HPA on q.dynamic depth, but capped by node pool size. Scale node pool to
ZERO when idle (emulator nodes are your biggest bill).
```

**Bottlenecks, stated plainly:**
- Emulator boot time (30–90s) → mandatory warm pool.
- KVM requirement → you cannot run this on a generic managed k8s; you need metal/nested-virt nodes, which are pricey and slower to autoscale.
- One device = one test at a time → throughput is *linear in spend*. This is the wall.

---

## 11. Bug Detection (how each is actually caught)

| Bug type | Detection mechanism |
|---|---|
| Crash | logcat `FATAL EXCEPTION` + tombstone parse |
| ANR | logcat `ANR in` + `/data/anr/` trace |
| UI overlap / broken layout | view-hierarchy bbox overlap analysis + vision diff |
| Infinite loader / dead click | tap → no UI hierarchy change within timeout |
| Slow render / latency | frame timing (`gfxinfo`), API latency from HAR |
| API failures | mitmproxy status ≥ 400 / schema mismatch |
| Memory leak | `dumpsys meminfo` trend across actions |
| A11y violations | accessibility-tree audit (missing content-desc, contrast via vision) |
| Security | MobSF static + runtime authz/token probes |

Severity = rules-first (a crash is always CRITICAL), LLM only for nuance + explanation. Dedupe everything by signature.

---

## 12. Reporting Dashboard

- **Live view:** WS stream of `{frame, step, finding}` events; emulator frames via scrcpy/WebRTC (MVP: throttled JPEG screenshots over WS — cheaper, good enough).
- **Run report:** severity-grouped findings, each with screenshot + repro + suggested fix; coverage (screens visited / total), API coverage, crash analytics, device matrix.
- **Exports:** JSON (canonical), PDF (report worker, `weasyprint`/`playwright print`), Jira (issue payloads via REST), JUnit XML for CI gating.

---

## 13. Security & Legal Architecture (do not skip)

- **Ownership attestation gate** at upload: user must affirm they own or are authorized to test the app. Decompiling/instrumenting third-party APKs can violate DMCA, app-store ToS, and CFAA-adjacent law. This is a *product requirement*, not a checkbox.
- **Sandbox the analysis.** You are running untrusted, possibly malicious APKs. Static workers and emulators run in isolated, network-egress-restricted containers (uploaded APKs may try to exfiltrate or attack your infra). gVisor/Kata for static workers; locked-down VPC for emulator nodes.
- **Secrets found in APKs are sensitive** — encrypt at rest, redact in UI by default, short retention.
- **Tenant isolation:** per-org S3 prefixes, row-level org scoping on every query, signed URLs with short TTL.
- **Anti-tamper / emulator-detection note:** many real apps detect emulators/Frida (SafetyNet/Play Integrity, root checks, Frida-port scans) and refuse to run or alter behavior. Bypasses exist (MagiskHide-style, Frida stealth, hardware-backed-attestation spoofing) but are an **arms race, fragile, and legally/ethically loaded**. For MVP: **detect and report** "app refuses to run under instrumentation" rather than promising universal bypass. Reserve bypass work for apps the customer owns and explicitly authorizes.

---

## 14. MVP vs Advanced (ruthless separation)

**MVP (4–8 weeks, no devices needed for v0.1):**
- APK upload → static analysis (aapt2/apktool/MobSF) → AI test-case generation → static findings report (PDF/JSON). This alone is a sellable product and costs almost nothing to run.
- Add **one** warm emulator + Maestro smoke run + crash detection + live screenshot view for v0.2.

**Phase 2:** self-healing locators, mitmproxy API discovery + replay, edge/chaos suite, parallel devices (small pool), Jira/CI exports.

**Phase 3:** autonomous exploration agent, cert-pinning bypass (owned apps), real-device farm, multi-API-level matrix, WebRTC live streaming, GraphQL/WS testing.

**Phase 4 (scale):** horizontal device farm, cost-optimized scale-to-zero, contract testing, accessibility deep audit, on-prem option.

---

## 15. Cost Optimization

- **Static-first** keeps most runs device-free (≈$0 compute).
- **Scale emulator node pool to zero** when idle; warm pool sized to p50 demand, queue the spikes.
- **LLM budgeter:** cache test plans per (package, version_code); vision LLM only on locator miss; cheap model for triage, premium model only for exploration reasoning. Track `cost_cents` per run — you must know unit economics from day one.
- **Spot/preemptible** for static + aigen workers (idempotent, retryable). **Never** spot for an in-flight dynamic device test (loses state).

---

## 16. CI/CD & Testing Strategy

- Trunk-based, PR checks: ruff+mypy (py), eslint+tsc (web), pytest, contract tests on shared schemas.
- Per-service Docker builds; deploy via Kustomize overlays (dev/stage/prod).
- **Platform self-tests:** a fixture set of small open-source APKs with known crashes/screens as golden regression cases for the analysis + automation engine.
- Ship JUnit-XML export so *customers* can gate *their* CI on your runs.

---

## 17. Recommended Open-Source Tools

`aapt2`, `apktool`, `jadx`, `MobSF` (analysis) · `Appium` + `UIAutomator2`, `Maestro` (automation — Maestro is dramatically simpler for MVP) · `mitmproxy`, `Frida`, `objection` (interception/instrumentation) · `scrcpy` (live view) · `LangGraph` (agent orchestration) · `Tesseract`/`PaddleOCR` (OCR) · `Celery`+`Redis`, `FastAPI`, `SQLAlchemy`+`Alembic`, `MinIO`/S3 · `weasyprint`/`playwright` (PDF).

> Maestro vs Appium: start with **Maestro** for MVP flows (YAML, resilient, fast to author), keep **Appium+UIA2** for cases needing fine control + your self-healing layer.

---

## 18. Step-by-Step Implementation Guide

1. Monorepo skeleton + shared Pydantic schemas + Postgres/Alembic + MinIO via docker-compose.
2. Gateway: auth, presigned upload, `POST /runs`, `GET /runs/{id}`.
3. Static worker: aapt2 → apktool → MobSF wrapper → `StaticReport` persisted.
4. AI-gen worker: LangGraph grounded test-plan generation → `TestCase` rows.
5. Frontend: upload → run status → static report + generated cases. **Ship this. It's a product.**
6. Add docker-compose emulator + Maestro smoke run + logcat crash detector + screenshot WS live view.
7. mitmproxy sidecar → runtime endpoint discovery → API replay/fuzz engine.
8. Self-healing locator (a11y → OCR → vision, with cache).
9. Edge/chaos suite (adb-driven: airplane mode, rotation, background/foreground, low-mem).
10. Report worker (PDF/Jira/JUnit) + findings dedupe + severity triage.
11. K8s: split light plane (HPA on CPU/queue) from heavy plane (KVM node pool, device-lease semaphore, scale-to-zero).
12. Cost telemetry, multi-device parallelism, then Phase-3 features.

---

## Biggest risks, ranked

1. **Emulator economics + KVM ops** — your real moat and your real bill.
2. **Cert pinning / emulator detection** — degrade gracefully, don't over-promise.
3. **Legal exposure** on third-party APKs — gate with attestation + sandboxing.
4. **Flaky automation** eroding trust — self-healing + dedupe + flaky-retry classification are not optional.
5. **LLM cost creep** — cache + budget caps + cheap-model-first from day one.
