"""aapt2 badging — fast, always succeeds, gives ~60% of value (MASTERPLAN §9)."""

from __future__ import annotations

import re
import shutil
import subprocess

_PKG_RE = re.compile(
    r"package: name='([^']+)'(?:.*versionCode='(\d+)')?(?:.*versionName='([^']+)')?"
)
_LAUNCH_RE = re.compile(r"launchable-activity: name='([^']+)'")
_PERM_RE = re.compile(r"uses-permission: name='([^']+)'")
_SDK_RE = re.compile(r"sdkVersion:'(\d+)'")
_TARGET_RE = re.compile(r"targetSdkVersion:'(\d+)'")


def run_badging(apk_path: str) -> dict:
    """Return parsed badging facts. Empty dict if aapt2 unavailable (degrade)."""
    if shutil.which("aapt2") is None:
        return {"_note": "aapt2 not available"}

    proc = subprocess.run(
        ["aapt2", "dump", "badging", apk_path],
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = proc.stdout
    result: dict = {
        "permissions": _PERM_RE.findall(out),
    }
    if m := _PKG_RE.search(out):
        result["package_name"] = m.group(1)
        result["version_code"] = int(m.group(2)) if m.group(2) else None
        result["version_name"] = m.group(3)
    if m := _LAUNCH_RE.search(out):
        result["launchable_activity"] = m.group(1)
    if m := _SDK_RE.search(out):
        result["min_sdk"] = int(m.group(1))
    if m := _TARGET_RE.search(out):
        result["target_sdk"] = int(m.group(1))
    return result
