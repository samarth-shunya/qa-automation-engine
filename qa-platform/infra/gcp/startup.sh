#!/usr/bin/env bash
# GCP VM startup script — run once after provisioning the n2-standard-8 instance.
# Prerequisites: nested virtualisation enabled on the VM (--enable-nested-virtualization).
#
# This script:
#   1. Installs Docker + Docker Compose
#   2. Verifies KVM access
#   3. Clones the repo (or pulls latest if already present)
#   4. Boots one warm Android AVD (API 30, x86_64) inside the worker_dynamic container
#   5. Starts all services (light plane always-on + dynamic plane)
#
# Run as root or with sudo.

set -euo pipefail

REPO_DIR="/opt/qa-platform"
COMPOSE_FILE="docker-compose.yml"
COMPOSE_PROD_FILE="docker-compose.prod.yml"
REPO_URL="${REPO_URL:-}"   # set via VM metadata or env before running

# ── 1. System packages ────────────────────────────────────────────────────────
apt-get update -qq
apt-get install -y --no-install-recommends \
    ca-certificates curl gnupg lsb-release git qemu-kvm

# ── 2. Docker ────────────────────────────────────────────────────────────────
if ! command -v docker &>/dev/null; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/debian/gpg \
        | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    echo \
        "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
        https://download.docker.com/linux/debian \
        $(lsb_release -cs) stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update -qq
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
    systemctl enable --now docker
fi

# ── 3. KVM check ─────────────────────────────────────────────────────────────
if ! kvm-ok &>/dev/null; then
    echo "ERROR: KVM not available. Enable nested virtualisation on this GCP VM." >&2
    exit 1
fi
echo "KVM OK"

# ── 4. Clone or pull repo ────────────────────────────────────────────────────
if [[ -z "$REPO_URL" ]]; then
    echo "ERROR: REPO_URL not set — set it in VM metadata or export it before running." >&2
    exit 1
fi

if [[ -d "$REPO_DIR/.git" ]]; then
    git -C "$REPO_DIR" pull --ff-only
else
    git clone "$REPO_URL" "$REPO_DIR"
fi
cd "$REPO_DIR/qa-platform"

# ── 5. Validate required env vars ────────────────────────────────────────────
required_vars=(DATABASE_URL REDIS_URL GCS_BUCKET GCS_HMAC_ACCESS_KEY GCS_HMAC_SECRET_KEY GEMINI_API_KEY)
for v in "${required_vars[@]}"; do
    if [[ -z "${!v:-}" ]]; then
        echo "ERROR: env var $v is required but not set." >&2
        exit 1
    fi
done

# ── 6. Migrate DB schema ──────────────────────────────────────────────────────
docker compose \
    -f "$COMPOSE_FILE" -f "$COMPOSE_PROD_FILE" \
    run --rm migrate

# ── 7. Start all services (light plane + dynamic plane) ───────────────────────
docker compose \
    -f "$COMPOSE_FILE" -f "$COMPOSE_PROD_FILE" \
    --profile dynamic \
    up -d --build

echo ""
echo "All services started. Health check:"
curl -sf http://localhost:8000/healthz && echo " gateway OK" || echo " gateway NOT READY (try again in 10s)"
