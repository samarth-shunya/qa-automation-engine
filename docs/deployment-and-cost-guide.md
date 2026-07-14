# Deployment & Cost Guide — QA Execution Platform

> How to make the platform live, what it costs, and how to scale emulators without burning money.

---

## Table of Contents

1. [How to Go Live](#1-how-to-go-live)
2. [Full Cost Breakdown](#2-full-cost-breakdown)
3. [Emulator Scaling — Time vs Cost](#3-emulator-scaling--time-vs-cost)
4. [Hosting Tiers (Cheap → Expensive)](#4-hosting-tiers-cheap--expensive)
5. [Recommended Option](#5-recommended-option)
6. [Scale-to-Zero (The Cost Killer)](#6-scale-to-zero-the-cost-killer)
7. [AWS vs GCP vs Self-Hosted](#7-aws-vs-gcp-vs-self-hosted)

---

## 1. How to Go Live

### What you need before deploying

- [ ] GCP account with billing enabled
- [ ] Domain name (~$12/year, e.g. Namecheap or Google Domains)
- [ ] Gemini API key (for natural language test case parsing)
- [ ] GitHub repo with the platform code

### Step-by-step deployment

```
Step 1 — Provision the GCP VM
  GCP Console → Compute Engine → Create Instance
  Machine type:  n2-standard-8  (8 vCPU, 32 GB RAM)
  Region:        us-central1  (cheapest US region)
  OS:            Ubuntu 22.04 LTS
  Disk:          200 GB SSD (balanced persistent disk)
  Networking:    Allow HTTP + HTTPS traffic
  Advanced → CPU platform: Enable nested virtualization ← CRITICAL
  (Without this, Android emulators will not run)

Step 2 — Provision Cloud SQL (PostgreSQL)
  GCP Console → Cloud SQL → Create Instance
  Engine:        PostgreSQL 15
  Tier:          db-g1-small  ($7/mo)
  Region:        Same as VM  (no cross-region egress cost)
  Connections:   Private IP (same VPC as VM)

Step 3 — Create GCS bucket
  GCP Console → Cloud Storage → Create Bucket
  Name:          your-platform-artifacts
  Region:        Same as VM
  Storage class: Standard
  Folders to create: apks/  test-case-uploads/  artifacts/  reports/
  Lifecycle rules:
    apks/ → delete after 30 days
    artifacts/ → delete after 60 days
    reports/ → delete after 90 days

Step 4 — SSH into the VM and run the startup script
  gcloud compute ssh your-vm-name --zone=us-central1-a

  # On the VM:
  sudo apt-get update && sudo apt-get install -y git
  git clone https://github.com/your-org/qa-platform.git
  cd qa-platform
  bash infra/gcp/startup.sh   ← this installs Docker, KVM, Android SDK, runs migrations

Step 5 — Set environment variables
  Create /etc/qa-platform.env with:

    DATABASE_URL=postgresql+psycopg://qa:pass@10.x.x.x:5432/qa
    REDIS_URL=redis://localhost:6379/0
    S3_ENDPOINT_URL=https://storage.googleapis.com
    S3_BUCKET_NAME=your-platform-artifacts
    GOOGLE_APPLICATION_CREDENTIALS=/etc/gcp-sa-key.json
    GEMINI_API_KEY=your-key-here
    GATEWAY_HOST=https://your-domain.com

Step 6 — Set up domain + SSL
  Point your domain's A record to the VM's external IP
  On the VM:
    sudo apt install nginx certbot python3-certbot-nginx
    # Create nginx config (see MASTERPLAN §4 for nginx template)
    sudo certbot --nginx -d your-domain.com
    # Certbot auto-renews every 90 days

Step 7 — Start the platform
  cd qa-platform
  docker compose -f docker-compose.prod.yml up -d

  # Verify everything is running:
  docker compose ps
  curl https://your-domain.com/healthz    ← should return {"status": "ok"}

Step 8 — Boot the Android emulator
  emulator -avd qa_avd -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect &
  adb wait-for-device
  adb shell "while [ \"$(getprop sys.boot_completed)\" != '1' ]; do sleep 2; done"
  echo "Emulator ready"

Step 9 — Smoke test
  Open https://your-domain.com
  Upload a debug APK + a .feature test case file
  Verify the run reaches DONE with pass/fail results
```

**Total time to deploy from scratch: ~2–3 hours** (most of it waiting for VM provisioning and emulator boot).

---

## 2. Full Cost Breakdown

Costs in USD/month. Calculated for **GCP us-central1** (cheapest US region).

### Compute — the biggest line item

The emulator VM must support KVM (hardware virtualisation). Only **N2, N2D, C2, C2D** machine families on GCP support nested virtualisation. Budget E2 machines do NOT work.

| Machine | vCPU | RAM | $/hr | $/mo (always-on) | Max emulators |
|---|---|---|---|---|---|
| n2-standard-4 | 4 | 16 GB | $0.19 | ~$137 | 1 (tight) |
| **n2-standard-8** | **8** | **32 GB** | **$0.38** | **~$273** | **1–2** |
| n2-standard-16 | 16 | 64 GB | $0.76 | ~$547 | 3–4 |
| n2-standard-32 | 32 | 128 GB | $1.52 | ~$1,094 | 5–7 |
| n2-standard-64 | 64 | 256 GB | $3.04 | ~$2,189 | 10–12 |

> **Why RAM matters more than CPU:** Each Android 14 emulator takes ~3 GB RAM actively during test execution plus ~1 GB for QEMU overhead. A 32 GB machine has ~26 GB usable after OS + services → 1–2 emulators comfortably. A 64 GB machine → ~56 GB usable → 4–5 emulators.

### Database — cheap

| Option | $/mo | Notes |
|---|---|---|
| db-f1-micro | ~$7 | Dev/hobby only — no guaranteed CPU, shared hardware |
| **db-g1-small** | **~$14** | **MVP recommended — dedicated, 1.7 GB RAM** |
| db-n1-standard-1 | ~$46 | Production with room to grow |
| db-n1-standard-2 + HA | ~$185 | High availability, automatic failover |

### Object Storage (GCS) — almost free at this scale

| Item | Estimate | Cost/mo |
|---|---|---|
| APKs stored (50 runs/mo, ~100 MB avg, 30-day retention) | ~5 GB | ~$0.10 |
| Test case files | < 50 MB | ~$0.001 |
| Screenshots (20 per run × 1 MB) | ~1 GB | ~$0.02 |
| Videos (50 MB per run) | ~2.5 GB | ~$0.05 |
| Reports (PDF + JSON) | < 100 MB | ~$0.002 |
| Egress (downloads, live streaming frames) | ~2 GB | ~$0.16 |
| **Total** | | **~$0.33 – $2/mo** |

### Redis — free at MVP (runs on same VM)

| Option | $/mo | Notes |
|---|---|---|
| Docker container on VM | $0 | MVP approach — shares VM resources |
| GCP Memorystore (1 GB) | ~$29 | Managed, HA, separate from VM |

### AI (Gemini) — almost negligible

| Use | Tokens per call | Calls/mo (50 runs) | Cost/mo |
|---|---|---|---|
| NL test case parsing | ~1,500 | ~10 (20% of runs use NL files) | ~$0.001 |
| Self-heal vision fallback | ~500 | ~20 (40% of runs hit a miss) | ~$0.001 |
| Failure triage | ~2,000 | ~15 (30% of runs have a crash) | ~$0.001 |
| **Total** | | | **< $0.01/mo** |

Gemini Flash pricing: $0.075/1M input tokens · $0.30/1M output tokens. Even at 500 runs/mo, AI costs stay under $0.10/mo.

### Domain + SSL

| Item | Cost |
|---|---|
| Domain (.com) | ~$12/year (~$1/mo) |
| SSL certificate | Free (Let's Encrypt, auto-renews) |
| Cloud DNS | ~$0.20/mo per zone |

### Nginx / Load Balancer

| Option | $/mo | Notes |
|---|---|---|
| nginx on VM | $0 | MVP — nginx runs as a container on the same VM |
| GCP HTTP Load Balancer | ~$18 + $0.008/GB | Needed only for multi-VM setup |

### Monitoring

| Option | $/mo | Notes |
|---|---|---|
| Cloud Monitoring (basic) | Free | Covers metrics, logs, basic alerting |
| Grafana Cloud free tier | Free | Dashboards, 14-day retention |
| Uptime Robot | Free | 5-minute uptime checks |

---

### Total monthly cost summary (50 runs/month, 1 emulator)

| Component | Always-on | Scale-to-zero (5hr active/day) |
|---|---|---|
| VM n2-standard-8 | $273 | ~$57 |
| Cloud SQL db-g1-small | $14 | $14 |
| GCS | $1 | $1 |
| Redis (on VM) | $0 | $0 |
| Gemini AI | <$0.01 | <$0.01 |
| Domain + DNS | $1.20 | $1.20 |
| **Total** | **~$289/mo** | **~$73/mo** |

---

## 3. Emulator Scaling — Time vs Cost

### How long does one run take?

Each test case on a single emulator:
- App launch: ~10 seconds (first case) / ~5 seconds (subsequent, app stays running between cases)
- Per step execution: ~3–5 seconds (tap, input, scroll, assert)
- Average steps per test case: 8–12 steps
- Estimated time per test case: **45–75 seconds** (call it ~1 minute)

| Test Cases | 1 Emulator | 2 Emulators | 3 Emulators | 5 Emulators |
|---|---|---|---|---|
| 10 | ~10 min | ~5 min | ~4 min | ~2 min |
| 25 | ~25 min | ~13 min | ~9 min | ~5 min |
| 50 | ~50 min | ~25 min | ~17 min | ~10 min |
| 100 (max) | ~100 min | ~50 min | ~34 min | ~20 min |

> **Parallelism note:** Test cases are distributed across emulators by suite. Each emulator gets its own device lease and runs its assigned suite independently. There's no shared state between emulators.

### Cost per additional emulator

Adding each emulator requires:
1. A larger VM (more RAM is the constraint, not CPU)
2. More disk (~2–4 GB per AVD, system image shared)
3. A warm pool slot (keep emulator booted)

| Config | VM needed | VM $/mo (always-on) | VM $/mo (scale-to-zero) | Time for 100 cases | Cost per minute saved |
|---|---|---|---|---|---|
| 1 emulator | n2-standard-8 | $273 | $57 | ~100 min | — (baseline) |
| 2 emulators | n2-standard-8* | $273 | $57 | ~50 min | ~$0/min saved (same VM) |
| 3 emulators | n2-standard-16 | $547 | $114 | ~34 min | ~$2.10/min saved |
| 5 emulators | n2-standard-32 | $1,094 | $228 | ~20 min | ~$5.50/min saved |
| 8 emulators | n2-standard-64 | $2,189 | $456 | ~13 min | ~$8.40/min saved |

*2 emulators can squeeze onto an n2-standard-8 if RAM is carefully managed (26 GB usable, 2 emulators × 3 GB = 6 GB, leaving 20 GB for OS + services). Tight but functional.

### The diminishing returns curve

```
Time to run 100 test cases

100 min │ ●
        │   \
 50 min │    ●
        │      \
 34 min │        ●
        │            \
 20 min │                ●
 13 min │                        ●
        └────────────────────────────
          1     2     3     5     8
                   Emulators
```

Going from 1 → 2 emulators halves your time for free (same VM size).
Going from 2 → 3 costs $274/mo more and saves 16 minutes per 100-case run.
Beyond 5 emulators, you're paying a lot for diminishing gains.

**The sweet spot is 2–3 emulators on an n2-standard-16** — most teams get there.

---

## 4. Hosting Tiers (Cheap → Expensive)

---

### Tier 1 — Hobby / Internal Tool

**Best for:** Solo developer, internal team use, < 5 runs/day

| Component | Choice | $/mo |
|---|---|---|
| VM | n2-standard-8 + scale-to-zero | ~$57 |
| Database | db-f1-micro (shared, dev-grade) | ~$7 |
| Storage | GCS Standard | ~$1 |
| Redis | Docker on VM | $0 |
| SSL | Let's Encrypt | $0 |
| **Total** | | **~$65/mo** |

**Tradeoffs:**
- ✅ Very cheap
- ✅ Sufficient for low volume
- ❌ db-f1-micro has no guaranteed CPU — DB queries can be slow under load
- ❌ No high availability — VM down = platform down
- ❌ Scale-to-zero means 3–5 min cold start on first run of the day
- ❌ Single emulator = queued runs during busy periods
- ❌ Not suitable for external users

---

### Tier 2 — Small Team / Startup (Recommended MVP)

**Best for:** Small QA team, 10–30 runs/day, a few external users

| Component | Choice | $/mo |
|---|---|---|
| VM | n2-standard-8 (always-on) | ~$273 |
| Database | db-g1-small | ~$14 |
| Storage | GCS Standard | ~$2 |
| Redis | Docker on VM | $0 |
| SSL | Let's Encrypt | $0 |
| Domain + DNS | — | ~$1.20 |
| **Total** | | **~$290/mo** |

**Tradeoffs:**
- ✅ Reliable — always-on VM, no cold start
- ✅ db-g1-small handles production load for small teams
- ✅ 1 emulator, sequential execution — plenty for 10–30 runs/day
- ✅ Simple single-VM setup — easy to debug and maintain
- ❌ Single point of failure (VM or emulator crash = platform down until manual restart)
- ❌ 1 emulator means queuing if multiple people submit runs at once
- ❌ No auto-recovery from emulator crashes

---

### Tier 3 — Growing Team / Multi-Emulator

**Best for:** 30–100 runs/day, multiple QA engineers, time-sensitive runs

| Component | Choice | $/mo |
|---|---|---|
| VM | n2-standard-16 (always-on) | ~$547 |
| Database | db-n1-standard-1 | ~$46 |
| Storage | GCS Standard + Nearline for old reports | ~$5 |
| Redis | Docker on VM (or Memorystore) | $0–$29 |
| SSL + Domain | — | ~$1.20 |
| Monitoring | Grafana Cloud free / Cloud Monitoring | $0 |
| **Total** | | **~$600–630/mo** |

**Emulator config:** 3 emulators on the same VM. Queue depth shown in UI. 100 test cases → ~34 min.

**Tradeoffs:**
- ✅ 3x throughput vs single emulator
- ✅ db-n1-standard-1 handles 50–100 concurrent connections easily
- ✅ Good balance of cost and performance
- ❌ Still single VM — a VM crash stops all execution
- ❌ Emulator crashes require manual ADB reconnect (add watchdog script to mitigate)
- ❌ $600/mo is meaningful spend — needs paying users to justify

---

### Tier 4 — Production / Robust

**Best for:** SaaS product, 100+ runs/day, paying customers, uptime matters

| Component | Choice | $/mo |
|---|---|---|
| VM | n2-standard-32 (always-on) | ~$1,094 |
| Database | db-n1-standard-2 + HA replica | ~$185 |
| Storage | GCS Standard + lifecycle rules | ~$10 |
| Redis | GCP Memorystore (1 GB, HA) | ~$58 |
| Load balancer | GCP HTTP(S) LB | ~$18 |
| SSL | Managed certificate via LB | $0 |
| Monitoring | Cloud Monitoring + alerting | ~$10 |
| Domain + DNS | — | ~$1.20 |
| **Total** | | **~$1,376/mo** |

**Emulator config:** 5 emulators. 100 test cases → ~20 min. Queue position shown in UI.

**Tradeoffs:**
- ✅ High availability DB (automatic failover, < 1 min recovery)
- ✅ Managed Redis — no memory pressure from Redis on the execution VM
- ✅ Load balancer handles SSL termination cleanly, enables future multi-VM
- ✅ 5 emulators with meaningful parallelism
- ❌ $1,376/mo requires real revenue to justify
- ❌ Still single execution VM — emulator crashes can still cause queuing
- ❌ Managed Redis adds latency vs local Redis (typically 1–3ms, acceptable)

---

### Tier 5 — Enterprise / High Volume

**Best for:** Multiple teams, 500+ runs/day, SLA commitments

| Component | Choice | $/mo |
|---|---|---|
| 2× n2-standard-32 VMs | Execution VMs (10 emulators total) | ~$2,188 |
| Database | db-n1-standard-4 + HA + read replica | ~$460 |
| Storage | GCS + CDN for report delivery | ~$30 |
| Redis | Memorystore (5 GB) | ~$145 |
| GKE cluster | For gateway + workers (light plane) | ~$300 |
| Load balancer + CDN | — | ~$50 |
| **Total** | | **~$3,173/mo** |

**Tradeoffs:**
- ✅ 10 emulators — 100 test cases in ~10 min
- ✅ Multi-VM redundancy — one VM can fail without stopping all execution
- ✅ GKE for light plane enables auto-scaling gateway and workers independently
- ❌ Complex to operate — requires proper DevOps
- ❌ $3,000+/mo needs strong revenue justification
- ❌ k8s adds ops complexity that is not worth it until you hit this volume

---

## 5. Recommended Option

### For MVP (first production deploy): **Tier 2**

**n2-standard-8 + db-g1-small + GCS + scale-to-zero for nights/weekends**

- Cost: ~$150–290/mo depending on usage hours
- 1 emulator, sequential runs, sufficient for internal teams and early customers
- Simple — one VM, docker-compose, nginx, Let's Encrypt
- Easy to debug when something goes wrong
- Can scale to Tier 3 by resizing the VM and spinning up 2 more emulators (no code changes)

### When to move to Tier 3

Move when **any** of these are true:
- Runs are consistently queued > 10 minutes during business hours
- More than 3 QA engineers are blocked waiting for results
- You have paying customers with time expectations

### When NOT to jump ahead

Do not provision Tier 4 or 5 until you have paying customers that justify the spend. A $1,400/mo infrastructure bill with zero revenue is a startup killer. The architecture is designed to scale — upgrading the VM and adding emulators takes ~15 minutes.

---

## 6. Scale-to-Zero (The Cost Killer)

The biggest cost lever is **not running the VM when it isn't needed.**

### How it works

```
11:00 PM — Last run of the day finishes
           Cron job checks: queue empty for 30 min?
           Yes → send shutdown signal
           VM stops → $0/hr

 8:00 AM — First run of the day queued by a user
           GCP instance schedule (or a lightweight trigger VM) wakes the VM
           VM boots: ~90 seconds
           Docker services start: ~30 seconds
           Emulator boots: ~60 seconds (or ~10s from snapshot)
           Total cold start: ~3–5 minutes
           Run executes
```

### Two scale-to-zero strategies

**Strategy A — GCP Instance Schedules (simplest)**
- GCP Console → VM → Edit → Schedule
- Start: 8:00 AM weekdays
- Stop: 8:00 PM weekdays
- Weekends: stopped
- Active hours: ~12hr/day × 22 weekdays = 264 hrs/mo
- n2-standard-8: 264 × $0.38 = **~$100/mo** (vs $273 always-on)

**Strategy B — Queue-triggered start/stop (smarter)**
- A tiny always-on `e2-micro` ($6/mo) runs a queue watcher
- When a job is queued → it calls GCP API to start the execution VM
- 30 min after last job → VM stops
- Active only when jobs are actually running
- At 10 runs/day × 30 min avg = 5hr/day active
- n2-standard-8: 150hr/mo × $0.38 = **~$57/mo** + $6 watcher = **$63/mo**

### Tradeoffs of scale-to-zero

| Tradeoff | Impact |
|---|---|
| Cold start delay | User waits 3–5 min before their run starts |
| Emulator snapshot | Reduce to ~90s boot if AVD is snapshotted (`-snapshot qa_snapshot`) |
| Complexity | Queue-watcher needs to handle GCP API calls + retry on failure |
| Risk | If watcher crashes, VM never starts. Fallback: GCP instance schedule as safety net |

**Recommended:** Use Strategy A (instance schedule) for MVP. Implement Strategy B when you want to optimize further.

---

## 7. AWS vs GCP vs Self-Hosted

### GCP (recommended)

| Pro | Con |
|---|---|
| N2 machines with nested virt — well documented | More expensive than bare metal |
| Cloud SQL is excellent managed Postgres | Nested virt requires specific machine families |
| GCS is S3-compatible — same code as local MinIO | No `metal` instances for highest density |
| Startup scripts work out of the box | — |

**Best for:** Easiest path, best documentation for KVM + Android emulators.

---

### AWS

| Pro | Con |
|---|---|
| `.metal` instances give bare-metal KVM access | `.metal` is overkill and very expensive |
| Largest ecosystem | No straightforward "enable nested virt" toggle |
| RDS Postgres is mature | Must use `c5.metal` ($4.08/hr, ~$2,938/mo) for reliable KVM |

**Cheapest viable AWS option:** `c5.metal` (96 vCPU, 192 GB) at $4.08/hr = ~$2,938/mo — runs ~20 emulators, but very expensive for small scale. AWS is not recommended unless you're already locked into AWS.

---

### Self-hosted / On-prem

| Pro | Con |
|---|---|
| Lowest cost per emulator once hardware is paid | Upfront hardware cost ($2,000–10,000) |
| Full KVM access, no nested virt overhead | You manage power, cooling, networking |
| Great for 10+ emulators | No auto-scaling |
| Mac Mini M4 (~$600) runs 2–3 emulators well | Single point of failure unless redundant |

**Best for:** Established teams with a dedicated Mac Mini or Linux server. Excellent cost efficiency at scale. Not recommended for early-stage where flexibility matters more.

---

### Genymotion Cloud / AWS Device Farm / BrowserStack

| Pro | Con |
|---|---|
| Zero infrastructure to manage | Pay-per-minute — expensive at volume |
| iOS + Android | $1–5 per device-minute |
| Managed, reliable uptime | At 50 runs/mo × 30 min = 1,500 min × $1/min = $1,500/mo |

**Best for:** Occasional runs, iOS testing, or teams that can't manage infrastructure. Not cost-effective for > 20 runs/month.

---

## Quick Reference — Monthly Cost at a Glance

| Scenario | Setup | $/mo | Time for 100 cases |
|---|---|---|---|
| MVP internal tool (scale-to-zero) | n2-std-8 + db-f1-micro | ~$65 | ~100 min |
| MVP always-on (recommended) | n2-std-8 + db-g1-small | ~$290 | ~100 min |
| Small team, 3 emulators | n2-std-16 + db-n1-std-1 | ~$600 | ~34 min |
| Production, 5 emulators | n2-std-32 + HA DB + Memorystore | ~$1,380 | ~20 min |
| Enterprise, 10 emulators | 2× n2-std-32 + GKE light plane | ~$3,200 | ~10 min |
| Self-hosted (Mac Mini M4) | 1 Mac Mini, 2 emulators | ~$50/mo (amortised) | ~50 min |
| Genymotion Cloud | Managed | ~$1,500 at 50 runs | Any |

---

*Start with Tier 2. Grow into Tier 3 when queue wait times hurt your team. Everything above that is a revenue justification problem, not a technical one.*
