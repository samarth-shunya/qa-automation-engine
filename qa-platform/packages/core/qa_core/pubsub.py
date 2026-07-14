"""Redis pub/sub for live-view events (MASTERPLAN §6).

Workers publish RunEvent JSON to channel run:{run_id}. The gateway WS subscribes
and relays to the browser. Also hosts the device-lease semaphore (MASTERPLAN §8).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator

import redis
import redis.asyncio as aredis
from qa_shared.events import RunEvent

from qa_core.settings import get_settings


def _sync_client() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, decode_responses=True)


def publish_event(event: RunEvent) -> None:
    """Worker-side: publish a live event."""
    client = _sync_client()
    client.publish(RunEvent.channel(event.run_id), event.model_dump_json())


async def subscribe_events(run_id: str) -> AsyncIterator[str]:
    """Gateway-side: async-iterate JSON messages for a run's channel.

    A live run can go many seconds between frames. The blocking ``pubsub.listen()``
    iterator surfaced those idle gaps as ``TimeoutError: Timeout reading from
    redis`` and killed the WebSocket. Instead we poll ``get_message`` with a short
    timeout (returns None when idle — never raises on its own), enable periodic
    health-check PINGs + TCP keepalive so the connection is not reaped, and treat
    transient connection/timeout errors as recoverable rather than fatal.
    """
    client = aredis.Redis.from_url(
        get_settings().redis_url,
        decode_responses=True,
        health_check_interval=30,
        socket_keepalive=True,
        socket_timeout=None,
    )
    pubsub = client.pubsub()
    await pubsub.subscribe(RunEvent.channel(run_id))
    try:
        while True:
            try:
                message = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=5.0
                )
            except (redis.ConnectionError, redis.TimeoutError):
                # Transient redis hiccup — keep the stream alive and retry.
                await asyncio.sleep(0.5)
                continue
            if message and message.get("type") == "message":
                yield message["data"]
            else:
                await asyncio.sleep(0)  # idle window; yield control, keep polling
    finally:
        try:
            await pubsub.unsubscribe(RunEvent.channel(run_id))
            await pubsub.aclose()
        except Exception:
            pass


# ---- device lease semaphore (MASTERPLAN §8) --------------------------------
DEVICE_LOCK_KEY = "emulator:lock"
LEASE_TTL_S = 300  # 5 min; worker refreshes every 30s while running


def acquire_device(token: str, ttl_s: int = LEASE_TTL_S) -> bool:
    """SET NX + TTL. Returns True if this worker won the single MVP device."""
    return bool(_sync_client().set(DEVICE_LOCK_KEY, token, nx=True, ex=ttl_s))


_REFRESH_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('expire', KEYS[1], ARGV[2])
else
    return 0
end
"""

_RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else
    return 0
end
"""


def refresh_device(token: str, ttl_s: int = LEASE_TTL_S) -> bool:
    """Heartbeat: atomically extend TTL only if we still own the lease."""
    client = _sync_client()
    result = client.eval(_REFRESH_SCRIPT, 1, DEVICE_LOCK_KEY, token, ttl_s)
    return bool(result)


def release_device(token: str) -> None:
    """Atomically release the lease only if we still own it."""
    client = _sync_client()
    client.eval(_RELEASE_SCRIPT, 1, DEVICE_LOCK_KEY, token)


def wait_for_device(token: str, timeout_s: int = 600, poll_s: float = 2.0) -> bool:
    """Block until the device is free or timeout. Backpressure for q.dynamic."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if acquire_device(token):
            return True
        time.sleep(poll_s)
    return False


# ---- dynamic task enqueue gate (prevents double-enqueue race) ---------------

def try_claim_dynamic_enqueue(run_id: str) -> bool:
    """Atomic gate: only the first of static/parser to call this wins.

    Both workers check if the other is done, but without coordination they can
    both see the other as done and double-enqueue TASK_DYNAMIC. This SET NX
    key ensures exactly one worker enqueues the task per run.
    """
    key = f"run:{run_id}:dynamic_enqueued"
    return bool(_sync_client().set(key, "1", nx=True, ex=3600))


# ---- emulator agent signal --------------------------------------------------
EMULATOR_AGENT_CHANNEL = "qa:emulator_agent"


def signal_emulator_start(run_id: str) -> None:
    """Publish to the host-side emulator agent channel so it can auto-start the AVD."""
    _sync_client().publish(EMULATOR_AGENT_CHANNEL, run_id)


# ---- latest-frame cache (REST fallback for WS-dropped clients) --------------
_FRAME_TTL_S = 3600  # keep for 1 h so replay works after run completes


def set_latest_frame(run_id: str, screenshot_key: str) -> None:
    """Store the MinIO key of the latest screenshot for this run."""
    _sync_client().set(f"run:{run_id}:latest_frame", screenshot_key, ex=_FRAME_TTL_S)


def get_latest_frame(run_id: str) -> str | None:
    """Return the MinIO key of the latest screenshot, or None."""
    return _sync_client().get(f"run:{run_id}:latest_frame")


# ---- calibration state ------------------------------------------------------
import json as _json

_CALIBRATION_TTL_S = 7 * 24 * 3600  # keep results for 7 days


def set_calibration_status(run_id: str, status: str) -> None:
    _sync_client().set(f"calibration:{run_id}:status", status, ex=_CALIBRATION_TTL_S)


def get_calibration_status(run_id: str) -> str | None:
    return _sync_client().get(f"calibration:{run_id}:status")


def set_calibration_results(run_id: str, results: list[dict]) -> None:
    _sync_client().set(
        f"calibration:{run_id}:results",
        _json.dumps(results),
        ex=_CALIBRATION_TTL_S,
    )


def get_calibration_results(run_id: str) -> list[dict] | None:
    raw = _sync_client().get(f"calibration:{run_id}:results")
    return _json.loads(raw) if raw else None


# Per-run login credentials (FLUTTER_ENGINE_PLAN.md Phase F2). Written by the
# parser from the uploaded file's app.test_credentials; read by the dynamic
# worker's login flow. Mirrors run:{id}:only_test_ids. Written at parse time and
# read when the run actually executes (which can be a while later if the run
# pauses at "Tests Ready"), so the TTL is generous; if it expires the login
# flow gracefully falls back to the deployment env/default account.
_CREDENTIALS_TTL_S = 24 * 3600


def set_run_credentials(run_id: str, credentials: dict) -> None:
    if not credentials:
        return
    _sync_client().set(
        f"run:{run_id}:credentials",
        _json.dumps(credentials),
        ex=_CREDENTIALS_TTL_S,
    )


def get_run_credentials(run_id: str) -> dict:
    raw = _sync_client().get(f"run:{run_id}:credentials")
    if not raw:
        return {}
    try:
        val = _json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return val if isinstance(val, dict) else {}


def set_run_login_recipe(run_id: str, recipe: dict) -> None:
    """Store the per-run login recipe (from the uploaded app.login block) so the
    dynamic worker's login engine can run it. Mirrors run:{id}:credentials.
    See FLUTTER_ENGINE_PLAN.md Phase F3."""
    if not recipe:
        return
    _sync_client().set(
        f"run:{run_id}:login_recipe",
        _json.dumps(recipe),
        ex=_CREDENTIALS_TTL_S,
    )


def get_run_login_recipe(run_id: str) -> dict | None:
    raw = _sync_client().get(f"run:{run_id}:login_recipe")
    if not raw:
        return None
    try:
        val = _json.loads(raw)
    except (ValueError, TypeError):
        return None
    return val if isinstance(val, dict) else None
