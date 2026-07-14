#!/usr/bin/env python3
"""
Host-side emulator agent — run this once per work session on your Mac.

Listens on Redis for signals from worker_dynamic. When a run is submitted
and no Android device is connected, worker_dynamic publishes to
qa:emulator_agent. This script auto-starts the AVD, waits for boot,
and connects ADB so the run proceeds without manual intervention.

Usage:
    python scripts/emulator_agent.py

Environment variables:
    REDIS_URL   — defaults to redis://localhost:6379/0
    AVD_NAME    — defaults to qa_avd
    ADB_PORT    — defaults to 5555
"""

import os
import subprocess
import sys
import time

import redis

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
CHANNEL = "qa:emulator_agent"
AVD_NAME = os.environ.get("AVD_NAME", "qa_avd")
ADB_PORT = int(os.environ.get("ADB_PORT", "5555"))
BOOT_TIMEOUT_S = 240


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


def is_device_connected() -> bool:
    result = _run(["adb", "devices"])
    lines = [l for l in result.stdout.splitlines() if l and not l.startswith("List")]
    return any("device" in l and "offline" not in l for l in lines)


def start_emulator() -> bool:
    if is_device_connected():
        print("[agent] device already connected — nothing to do")
        _run(["adb", "connect", f"localhost:{ADB_PORT}"])
        return True

    print(f"[agent] starting AVD '{AVD_NAME}'...")
    subprocess.Popen(
        ["emulator", "-avd", AVD_NAME, "-no-snapshot-load", "-no-audio", "-no-window"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    print(f"[agent] waiting for boot (up to {BOOT_TIMEOUT_S}s)...")
    deadline = time.time() + BOOT_TIMEOUT_S
    while time.time() < deadline:
        time.sleep(5)
        try:
            result = _run(
                ["adb", "shell", "getprop", "sys.boot_completed"],
                timeout=10,
            )
            if result.stdout.strip() == "1":
                print("[agent] emulator booted!")
                _run(["adb", "connect", f"localhost:{ADB_PORT}"])
                return True
        except subprocess.TimeoutExpired:
            pass

    print("[agent] emulator boot timed out")
    return False


def main() -> None:
    try:
        r = redis.from_url(REDIS_URL)
        r.ping()
    except Exception as exc:
        print(f"[agent] cannot connect to Redis at {REDIS_URL}: {exc}", file=sys.stderr)
        sys.exit(1)

    pubsub = r.pubsub()
    pubsub.subscribe(CHANNEL)
    print(f"[agent] listening on channel '{CHANNEL}' (Redis: {REDIS_URL})")
    print("[agent] submit a run in the UI — emulator will start automatically\n")

    _active = False
    for message in pubsub.listen():
        if message["type"] != "message":
            continue
        run_id = message["data"]
        print(f"[agent] signal received for run_id={run_id}")
        if _active:
            print("[agent] emulator start already in progress — skipping")
            continue
        _active = True
        try:
            start_emulator()
        finally:
            _active = False


if __name__ == "__main__":
    main()
