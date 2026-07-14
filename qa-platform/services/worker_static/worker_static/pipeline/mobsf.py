"""MobSF headless API client. Optional — degrades on timeout/unavailability."""

from __future__ import annotations

import logging

import requests
from qa_core.settings import get_settings

logger = logging.getLogger(__name__)


def scan(apk_path: str) -> dict:
    """Upload + scan via MobSF REST API. Returns {} on any failure (degrade)."""
    settings = get_settings()
    if not settings.mobsf_api_key:
        return {"_note": "MobSF API key not configured; skipped"}

    headers = {"Authorization": settings.mobsf_api_key}
    timeout = settings.mobsf_timeout_s
    try:
        with open(apk_path, "rb") as fh:
            up = requests.post(
                f"{settings.mobsf_url}/api/v1/upload",
                files={"file": fh},
                headers=headers,
                timeout=timeout,
            )
        up.raise_for_status()
        scan_hash = up.json()["hash"]

        requests.post(
            f"{settings.mobsf_url}/api/v1/scan",
            data={"hash": scan_hash},
            headers=headers,
            timeout=timeout,
        ).raise_for_status()

        report = requests.post(
            f"{settings.mobsf_url}/api/v1/report_json",
            data={"hash": scan_hash},
            headers=headers,
            timeout=timeout,
        )
        report.raise_for_status()
        data = report.json()
        return {
            "risk_static": int(data.get("appsec", {}).get("security_score", 0) or 0),
            "raw": {
                "permissions": list(data.get("permissions", {}).keys()),
                "trackers": data.get("trackers", {}).get("detected_trackers"),
            },
        }
    except (requests.RequestException, KeyError, ValueError) as exc:
        logger.warning("MobSF scan failed/skipped: %s", exc)
        return {"_note": f"MobSF unavailable: {exc}"}
