# Tech Stack & Requirements

Every library, service, and tool used in this project — what it is and exactly why we use it.

---

## Infrastructure Services (Docker)

| Service | Version | Why |
|---|---|---|
| **PostgreSQL** | 15 | Primary database. Holds run metadata, findings, test cases, and storage keys. Never holds binary blobs — columns are `*_key` references to object storage. |
| **Redis** | 7 | Two jobs: (1) Celery message broker — routes tasks between gateway and workers; (2) pub/sub channel — streams live run events (`frame`, `step`, `finding`) from workers to the gateway WebSocket. |
| **MinIO** | latest | S3-compatible local object storage. APK files, report JSON, and PDFs are stored here by key. In production this is replaced by GCS — the abstraction in `storage.py` handles both. |
| **MobSF** | opensecurity/mobile-security-framework-mobsf | Android security scanner. Does manifest analysis, permission auditing, code pattern detection, and produces a structured JSON report. The static worker calls its REST API. |

---

## Python Backend

### Language & Tooling

| Tool | Version | Why |
|---|---|---|
| **Python** | ≥ 3.11 | Required for `tomllib` stdlib, `match` statements, and type hint improvements used across the codebase. |
| **uv** | latest | Fast Python package manager with native workspace support. `uv sync --all-packages` installs every workspace member. Replaces pip + virtualenv. |
| **hatchling** | (build backend) | Build backend for each workspace package. Lets each package (`qa-shared`, `qa-core`, etc.) be a proper installable with its own `pyproject.toml`. |

### Shared Contract (`packages/shared`)

| Library | Version | Why |
|---|---|---|
| **pydantic** | ≥ 2.8 | Data validation and serialisation. Every message that crosses a service boundary (run events, static reports, test cases, findings) is a Pydantic model. Single source of truth for types. |

### Core Utilities (`packages/core`)

| Library | Version | Why |
|---|---|---|
| **pydantic-settings** | ≥ 2.4 | Reads env vars into a typed `Settings` model. Cached with `lru_cache` so the config is loaded once per process. |
| **boto3** | ≥ 1.34 | AWS SDK — used to talk to MinIO (and GCS in prod) via the S3 API. Two clients: `_client()` for internal ops using the Docker-internal endpoint, `_presign_client()` for generating presigned URLs using the browser-reachable `S3_PUBLIC_URL`. |
| **redis** | ≥ 5.0 | Python Redis client. Used in `pubsub.py` for publishing run events that the gateway WebSocket endpoint subscribes to. |
| **celery** | ≥ 5.4 | Distributed task queue. Workers register tasks; the gateway enqueues them via `enqueue()`. No worker imports another — they chain by task name through Celery. |

### Database (`packages/db`)

| Library | Version | Why |
|---|---|---|
| **sqlalchemy** | ≥ 2.0 | ORM for `Run`, `Finding`, `TestCase`, `StepEvent` models. Uses the 2.0 async API with typed sessions. |
| **alembic** | ≥ 1.13 | Schema migrations. CI runs `alembic upgrade head` against a real Postgres before tests. |
| **psycopg[binary]** | ≥ 3.2 | Postgres driver (psycopg3, not psycopg2). The `[binary]` extra bundles the pre-compiled C extension. |

### AI Client (`packages/ai`)

| Library | Version | Why |
|---|---|---|
| **google-generativeai** | ≥ 0.7 | Official Gemini SDK. Used for structured output generation — the LLM returns a typed JSON response directly (no regex parsing). The worker falls back to a heuristic plan if no API key is set. |

### Gateway (`apps/gateway`)

| Library | Version | Why |
|---|---|---|
| **fastapi** | ≥ 0.114 | HTTP + WebSocket framework. Provides the REST API (uploads, runs, findings, reports) and the WS endpoint that streams live events to the browser. |
| **uvicorn[standard]** | ≥ 0.30 | ASGI server that runs FastAPI. `[standard]` includes `uvloop` (faster event loop) and `websockets`. |
| **python-multipart** | ≥ 0.0.9 | Required by FastAPI for `multipart/form-data` parsing. Needed for any endpoint that accepts file uploads (even though we use presigned URLs, some form fields still use multipart). |

### Static Analysis Worker (`services/worker_static`)

| Library | Version | Why |
|---|---|---|
| **celery** | ≥ 5.4 | Task runner. The worker process registers the `run_static_analysis` task. |
| **requests** | ≥ 2.32 | HTTP client for calling the MobSF REST API. Sync is fine here because the worker runs in a Celery process, not an async context. |
| **aapt2** | (Android SDK, in Docker image) | Parses the APK manifest — package name, permissions, activities, services, receivers. First stage of the pipeline. |
| **apktool** | (in Docker image) | Decompiles the APK to smali + resources. Enables string-level mining (endpoints, crypto patterns, tracker SDKs). 2min timeout, 512MB cap, degrades gracefully. |
| **jadx** | (in Docker image) | Java decompiler. Produces more readable source than smali. OOM-safe with selective decompile. |

### AI Test Gen Worker (`services/worker_aigen`)

| Library | Version | Why |
|---|---|---|
| **celery** | ≥ 5.4 | Task runner. |
| **qa-ai** | workspace | Gemini structured output client + heuristic fallback. |

### Report Worker (`services/worker_report`)

| Library | Version | Why |
|---|---|---|
| **celery** | ≥ 5.4 | Task runner. |
| **weasyprint** | ≥ 62.0 | HTML → PDF renderer. Takes a Jinja2-rendered HTML report and produces the downloadable PDF. Pure Python, no headless Chrome needed. |
| **jinja2** | ≥ 3.1 | HTML templating for the PDF report. Separates the report layout from the data assembly logic. |

---

## JavaScript / TypeScript Frontend (`apps/web`)

### Framework & Language

| Library | Version | Why |
|---|---|---|
| **next** | ^14.2.30 | React framework with App Router, file-based routing, and built-in API routes. v14 specifically — v15 changes `params` to a Promise which requires `use(params)` in client components. |
| **react** / **react-dom** | ^18.3 | UI library. Next.js 14 requires React 18. |
| **typescript** | ^5.7 | Static typing across all frontend code. `tsc --noEmit` runs as part of CI. |

### UI & Styling

| Library | Version | Why |
|---|---|---|
| **tailwindcss** | ^3.4 | Utility-first CSS. All component styles are Tailwind classes — no separate CSS files. |
| **autoprefixer** | ^10.4 | PostCSS plugin required by Tailwind for vendor-prefixed CSS output. |
| **postcss** | ^8.5 | CSS transformation pipeline. Required by Tailwind's build process. |
| **lucide-react** | ^0.511 | Icon library. Provides all icons used across upload, run status, and report screens (Shield, Zap, Loader2, etc.). |
| **clsx** | ^2.1 | Utility for conditionally joining Tailwind class names. Used everywhere for conditional styling (e.g. severity colour variants). |

### Development Tooling

| Tool | Why |
|---|---|
| **eslint** + **eslint-config-next** | Linting. `next/core-web-vitals` ruleset catches Next.js-specific issues (e.g. `<img>` vs `<Image>`, missing `key` props). |
| **@types/node**, **@types/react**, **@types/react-dom** | TypeScript type definitions for Node.js and React APIs. |

---

## Developer Tooling (Python)

| Tool | Version | Why |
|---|---|---|
| **ruff** | ≥ 0.6 | Linter + formatter. Replaces flake8, isort, and pyupgrade in one fast tool. Runs in CI on every PR. |
| **mypy** | ≥ 1.11 | Static type checker. Config disables `union-attr` and `untyped-decorator` to avoid noise from SQLAlchemy and Celery decorators. |
| **pytest** | ≥ 8.0 | Test runner for unit and integration tests. Integration tests are gated behind a marker and auto-skip without live Postgres + MinIO. |
| **pytest-asyncio** | ≥ 0.24 | Async test support. All DB and HTTP tests use `async def`. `asyncio_mode = "auto"` in config so no decorator needed per test. |
| **httpx** | ≥ 0.27 | Async HTTP client used in gateway integration tests to hit FastAPI endpoints. |

---

## External Android Tools (in Docker image — v0.2+)

| Tool | Why |
|---|---|
| **Maestro** | Mobile UI test orchestration. Runs YAML-defined flows on an Android emulator. The `worker_dynamic` will drive it for FULL-mode runs. |
| **ADB** (Android Debug Bridge) | Device communication. Install APK, capture screenshots, pull logs. |
| **Android emulator** | x86_64 Android 30 AVD. Requires KVM on the host — won't run on generic CI nodes without nested virtualisation. |
| **mitmproxy** | HTTP/S interception proxy. Sits between the emulator and the internet to capture API calls. Phase 2 only — cert pinning defeats it on hardened apps. |

---

## Key Architectural Decisions

**Why Celery + Redis over something simpler (e.g. FastAPI background tasks)?**
Background tasks die when the server restarts; Celery tasks are durable, retryable, and routable to specific worker queues (`q.static`, `q.aigen`, `q.report`, `q.dynamic`). The queue separation is what lets us scale each stage independently and cap `q.dynamic` concurrency to device count.

**Why MinIO locally and GCS in production?**
MinIO speaks the S3 API exactly. The boto3 abstraction in `storage.py` works against both with a single endpoint env var swap. In production, GCS has native CORS support — the upload-proxy workaround in `apps/web` is not needed there.

**Why weasyprint and not headless Chrome for PDF?**
Headless Chrome is heavy (~300 MB) and requires extra sandbox flags in Docker. weasyprint produces identical output for report-style documents (tables, text, severity colours) with zero extra infrastructure.

**Why Google Gemini Flash and not GPT-4?**
Flash is cheap, fast, and supports structured output (direct JSON schema response) natively. The grounded prompting approach — injecting actual manifest data — compensates for the smaller context window. A fallback heuristic plan means the pipeline never blocks on the LLM being unavailable.

**Why Next.js App Router API routes for the upload proxy?**
MinIO's ARM build doesn't implement the `PutBucketCors` S3 API, so the browser can't PUT presigned URLs directly (CORS preflight fails). A same-origin Next.js route at `/api/upload-proxy` acts as a streaming pass-through — the browser sees same-origin, MinIO sees a server-to-server request with no CORS constraint. In production with GCS this route is bypassed.
