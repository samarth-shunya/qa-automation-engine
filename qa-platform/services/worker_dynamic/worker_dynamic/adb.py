"""ADB subprocess wrappers for device interaction (MASTERPLAN §11).

All commands respect the ANDROID_SERIAL env var. When running inside Docker and
the emulator is on the host, call connect() first with ADB_HOST / ADB_PORT.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time

logger = logging.getLogger(__name__)

_ADB = "adb"


def _base_cmd() -> list[str]:
    cmd = [_ADB]
    serial = os.environ.get("ANDROID_SERIAL")
    if serial:
        cmd += ["-s", serial]
    return cmd


def _run(*args: str, timeout: int = 30) -> str:
    """Run an adb subcommand and return stdout. Raises on non-zero exit."""
    cmd = _base_cmd() + list(args)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f"adb {args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def connect(host: str, port: int = 5555) -> bool:
    """Connect to a remote device over TCP (e.g. host emulator from Docker)."""
    result = subprocess.run(
        [_ADB, "connect", f"{host}:{port}"],
        capture_output=True, text=True, timeout=10,
    )
    connected = "connected" in result.stdout.lower()
    if connected:
        os.environ["ANDROID_SERIAL"] = f"{host}:{port}"
    return connected


def is_device_available() -> bool:
    try:
        out = subprocess.run([_ADB, "devices"], capture_output=True, text=True, timeout=5).stdout
        lines = [
            ln for ln in out.strip().splitlines()[1:]
            if ln.strip() and "offline" not in ln and "unauthorized" not in ln
        ]
        return len(lines) > 0
    except Exception:
        return False


def probe(timeout_s: int = 8) -> bool:
    """True only if the device actually responds to a shell command. `adb devices`
    still lists a half-open TCP link as "device" long after the emulator went
    away — that stale link is what makes every later call hang and wedges the
    worker. A bounded `shell true` catches it."""
    try:
        return _run("shell", "true", timeout=timeout_s) is not None
    except Exception:
        return False


def reset_connection(host: str, port: int = 5555) -> bool:
    """Force a clean reconnect: drop a possibly half-open link, then reconnect."""
    try:
        subprocess.run([_ADB, "disconnect", f"{host}:{port}"],
                       capture_output=True, text=True, timeout=10)
    except Exception:
        pass
    return connect(host, port)


def ensure_connected(host: str, port: int = 5555) -> bool:
    """Connect if needed and verify the device truly responds; if a listed device
    is unresponsive (half-open), reset the link. Call before each run so a
    rebooted emulator re-attaches instead of hanging the task."""
    connect(host, port)
    if is_device_available() and probe():
        return True
    logger.warning("adb: device unresponsive — resetting connection to %s:%s", host, port)
    reset_connection(host, port)
    return is_device_available() and probe()


def start_keepalive(host: str, port: int = 5555, interval_s: int = 20) -> None:
    """Background daemon that keeps the ADB link to a host emulator healthy: it
    only resets the connection when the device stops responding, so it never
    disrupts a healthy in-flight run but auto-recovers a rebooted emulator or a
    dropped link. Self-healing wiring (see celery_entry)."""
    import threading

    def _loop() -> None:
        while True:
            try:
                if not (is_device_available() and probe(timeout_s=8)):
                    logger.warning("adb keepalive: device unresponsive — reattaching %s:%s", host, port)
                    reset_connection(host, port)
            except Exception as exc:
                logger.warning("adb keepalive error: %s", exc)
            time.sleep(interval_s)

    threading.Thread(target=_loop, name="adb-keepalive", daemon=True).start()
    logger.info("adb keepalive started (%s:%s every %ds)", host, port, interval_s)


def install(apk_path: str) -> None:
    _run("install", "-r", apk_path, timeout=300)


def is_installed(package: str) -> bool:
    try:
        out = _run("shell", "pm", "list", "packages", "-3")
        return any(
            package == line.removeprefix("package:").strip()
            for line in out.splitlines()
        )
    except Exception:
        return False


def force_stop(package: str) -> None:
    """Force-stop a package so the next test starts from a completely fresh state."""
    try:
        _run("shell", "am", "force-stop", package)
    except Exception as exc:
        logger.warning("force_stop %s: %s", package, exc)


def launch(package: str, activity: str) -> None:
    _run("shell", "am", "start", "-n", f"{package}/{activity}")


def launch_default(package: str) -> None:
    """Launch a package by MAIN/LAUNCHER intent without needing the activity name."""
    _run(
        "shell", "am", "start",
        "-a", "android.intent.action.MAIN",
        "-c", "android.intent.category.LAUNCHER",
        "-p", package,
    )


def launch_main_activity(package: str) -> None:
    """Launch a package by finding its MAIN/LAUNCHER activity via pm dump.

    More reliable than launch_default() over TCP ADB where the LAUNCHER intent
    resolution sometimes fails. Falls back to launch_default() if the activity
    name cannot be parsed.
    """
    import re
    activity: str | None = None
    try:
        out = _run("shell", "dumpsys", "package", package, timeout=20)
        lines = out.splitlines()
        for i, line in enumerate(lines):
            m = re.search(rf"{re.escape(package)}/(\S+)\s+filter", line)
            if m:
                snippet = "\n".join(lines[i : i + 5])
                if (
                    "android.intent.action.MAIN" in snippet
                    and "android.intent.category.LAUNCHER" in snippet
                ):
                    activity = m.group(1)
                    break
    except Exception as exc:
        logger.warning("launch_main_activity: pm dump failed: %s", exc)

    if activity:
        logger.info("launch_main_activity: starting %s/%s", package, activity)
        _run("shell", "am", "start", "-n", f"{package}/{activity}")
    else:
        logger.warning("launch_main_activity: activity not found, falling back to launch_default")
        launch_default(package)


def monkey_launch(package: str) -> None:
    """Launch a package via monkey to avoid triggering onboarding/language flows.

    monkey -p sends MAIN/LAUNCHER event through the event dispatcher rather than
    am start, which avoids the fresh-start checks some apps use to show onboarding.
    """
    try:
        subprocess.run(
            _base_cmd() + ["shell", "monkey", "-p", package, "1"],
            capture_output=True, text=True, timeout=15,
        )
    except Exception as exc:
        logger.warning("monkey_launch %s: %s", package, exc)


def screenshot() -> bytes:
    cmd = _base_cmd() + ["exec-out", "screencap", "-p"]
    result = subprocess.run(cmd, capture_output=True, timeout=10)
    if result.returncode != 0:
        raise RuntimeError(f"screencap failed: {result.stderr.decode('utf-8', errors='replace')}")
    return result.stdout


def logcat_dump() -> str:
    return _run("logcat", "-d", timeout=15)


def clear_logcat() -> None:
    try:
        _run("logcat", "-c")
    except Exception as exc:
        logger.warning("clear_logcat: %s", exc)


# ── Phase 2: UI interaction ────────────────────────────────────────────────────

def dump_ui_xml() -> str:
    """Dump UIAutomator hierarchy XML. Returns empty string on failure.

    Dumps to a file on the device then cats it back. Over TCP ADB
    ``uiautomator dump /dev/stdout`` does NOT pipe the XML to the client (it
    only prints "UI hierchary dumped to: /dev/stdout"), so the file round-trip
    is required for the worker container to read the hierarchy.
    """
    # UIAutomator can transiently time out or return a "null root node" on a
    # busy/slow emulator — retry a few times with a longer timeout before giving up.
    for attempt in range(3):
        try:
            dump = subprocess.run(
                _base_cmd() + ["shell", "uiautomator", "dump", "/sdcard/window_dump.xml"],
                capture_output=True, text=True, timeout=30,
            )
            if "dumped to" not in (dump.stdout + dump.stderr):
                time.sleep(1.5)  # null root / not ready — let the UI settle, retry
                continue
            result = subprocess.run(
                _base_cmd() + ["shell", "cat", "/sdcard/window_dump.xml"],
                capture_output=True, text=True, timeout=30,
            )
            if result.stdout.strip():
                return result.stdout
        except Exception as exc:
            logger.warning("dump_ui_xml (attempt %d): %s", attempt + 1, exc)
        time.sleep(1.5)
    return ""


def tap_xy(x: int, y: int) -> None:
    """Tap at absolute screen coordinates (used by self-heal chain)."""
    _run("shell", "input", "tap", str(x), str(y))


def press_home() -> None:
    _run("shell", "input", "keyevent", "KEYCODE_HOME")


def swipe(x1: int, y1: int, x2: int, y2: int, duration_ms: int = 400) -> None:
    """Swipe/scroll from (x1,y1) to (x2,y2) over duration_ms milliseconds."""
    _run("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms))


# ── Phase 2: Chaos / edge commands ───────────────────────────────────────────

def set_airplane_mode(enabled: bool) -> None:
    """Toggle airplane mode and broadcast the intent so the system picks it up."""
    val = "1" if enabled else "0"
    _run("shell", "settings", "put", "global", "airplane_mode_on", val)
    _run(
        "shell", "am", "broadcast",
        "-a", "android.intent.action.AIRPLANE_MODE",
        "--ez", "state", "true" if enabled else "false",
    )


def disable_auto_rotate() -> None:
    _run("shell", "settings", "put", "system", "accelerometer_rotation", "0")


def set_orientation(orientation: int) -> None:
    """0 = portrait, 1 = landscape. Call disable_auto_rotate() first."""
    _run("shell", "settings", "put", "system", "user_rotation", str(orientation))


def trim_memory(package: str) -> None:
    """Send TRIM_MEMORY_RUNNING_CRITICAL to the package process."""
    _run("shell", "am", "send-trim-memory", package, "RUNNING_CRITICAL")


def _tap_by_resource_id(res_id: str) -> bool:
    """Tap a UI element found by resource-id via UIAutomator dump. Returns True if tapped."""
    import re as _re
    try:
        xml = dump_ui_xml()
        m = _re.search(
            rf'resource-id="{_re.escape(res_id)}"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"',
            xml,
        )
        if not m:
            return False
        cx = (int(m.group(1)) + int(m.group(3))) // 2
        cy = (int(m.group(2)) + int(m.group(4))) // 2
        subprocess.run(
            _base_cmd() + ["shell", "input", "tap", str(cx), str(cy)],
            capture_output=True, timeout=5,
        )
        return True
    except Exception as exc:
        logger.warning("_tap_by_resource_id(%s): %s", res_id, exc)
        return False


def dismiss_anr_dialog() -> None:
    """Dismiss any ANR / 'isn't responding' dialog by tapping Wait via UIAutomator."""
    import time as _time
    for _ in range(3):
        try:
            out = subprocess.run(
                _base_cmd() + ["shell", "dumpsys", "window", "windows"],
                capture_output=True, text=True, timeout=10,
            ).stdout
            lower = out.lower()
            has_anr = (
                "AppNotRespondingDialog" in out
                or "AnrDialog" in out
                or "not responding" in lower
                or "isn't responding" in lower
            )
            if not has_anr:
                return
            # Use UIAutomator to find and tap the Wait button by resource-id
            tapped = _tap_by_resource_id("android:id/aerr_wait")
            if not tapped:
                # Fallback: tap aerr_close to at least clear the dialog
                _tap_by_resource_id("android:id/aerr_close")
            _time.sleep(2)
        except Exception as exc:
            logger.warning("dismiss_anr_dialog: %s", exc)
            return


def grant_runtime_permissions(package: str) -> None:
    """Pre-grant common runtime permissions so their dialogs never appear.

    The Shunya app requests location on reaching home and notifications on
    launch.  Granting these up-front keeps the permission dialogs from
    polluting calibration screenshots or blocking Maestro flows.  pm clear
    revokes them, so this must be re-run after any fresh_login reset.
    """
    perms = [
        "android.permission.ACCESS_FINE_LOCATION",
        "android.permission.ACCESS_COARSE_LOCATION",
        "android.permission.POST_NOTIFICATIONS",
    ]
    for perm in perms:
        try:
            _run("shell", "pm", "grant", package, perm)
        except Exception as exc:
            # Not all perms are grantable on every app/API level — ignore.
            logger.debug("grant_runtime_permissions %s: %s", perm, exc)


def dismiss_permission_dialogs() -> None:
    """Dismiss any system permission dialogs (notifications, location, etc.) by tapping Deny/Don't allow."""
    import time as _time
    deny_ids = [
        "com.android.permissioncontroller:id/permission_deny_button",
        "com.android.permissioncontroller:id/permission_deny_and_dont_ask_again_button",
    ]
    for res_id in deny_ids:
        try:
            tapped = _tap_by_resource_id(res_id)
            if tapped:
                logger.info("dismiss_permission_dialogs: tapped %s", res_id)
                _time.sleep(1)
        except Exception as exc:
            logger.warning("dismiss_permission_dialogs: %s", exc)
