# Shunya QA Automation Platform

AI-assisted Android QA. **Upload an APK and a plain-text test file, and the engine
installs the app on a real emulator, drives the UI, and reports pass/fail per test
— plus crashes and ANRs.** There is no per-test automation code: the engine finds
buttons and grades results entirely from the text in your test file, as long as
that text is real on-screen text. The only per-app setup is a **login recipe**.

> The whole project lives in [`qa-platform/`](qa-platform) (a `uv` monorepo).
> Start with [`qa-platform/README.md`](qa-platform/README.md).

## What it does

```
APK  +  test cases (.yaml / .xlsx / .json / .csv / .feature)
                      │
   ┌──────────────────┼───────────────────────────────────────────┐
   │  static analysis │  parse test cases → login recipe           │
   └──────────────────┼───────────────────────────────────────────┘
                      ▼
        install on emulator → log in → run each case → detect crashes
                      │
                      ▼
        report (pass/fail per case, findings)  +  results workbook
```

## Apps under test

| App | Package | Login | Suite |
|---|---|---|---|
| **Shunya Customer** | `com.shunya.shunya1` | phone + OTP | 166 cases (124 runnable) |
| **Shunya Core** | `live.shunya.core.sit` | username + password | 183 cases (171 runnable) |

Both suites are **grounded** on real screens (every label captured live from the
app) and ship as `.xlsx` + `.yaml`, downloadable from the web UI.

## Architecture — a hybrid split

- **Cloud (control plane):** the web UI, API gateway, Postgres, Redis, and the
  static / parse / report workers. Stateless enough for a small VM.
- **Local machine (device plane):** the execution engine (`worker_dynamic`) **plus
  the Android emulator**. It reaches the cloud's Redis + Postgres over an SSH
  tunnel and drives the emulator over ADB.

Both planes share one Redis (Celery broker + pub/sub) and one Postgres, and use
S3-compatible object storage for APKs, reports and artifacts.

## Repository layout

```
qa-platform/          the monorepo (all code)
  apps/web            Next.js frontend
  apps/gateway        FastAPI API
  services/           Celery workers: static · parser · dynamic (engine) · report
  packages/           shared contracts · core infra · db · ai
  infra/docker        Dockerfiles
  docs/               tech stack, architecture, test-case authoring, generators
  docker-compose*.yml base + cloud + device overrides
README.md             (this file)
```

## Quick start (local dev)

```bash
cd qa-platform
uv sync --all-packages                 # install the workspace
docker compose up -d --build           # Postgres + Redis + MinIO + gateway + workers
#   gateway  → http://localhost:8000/docs
#   web      → run `npm run dev` in apps/web (or the web compose service)
```

See [`qa-platform/README.md`](qa-platform/README.md) for the full dev guide, and
[`qa-platform/docs/`](qa-platform/docs) for architecture, tech stack, deployment
and test-case authoring.
