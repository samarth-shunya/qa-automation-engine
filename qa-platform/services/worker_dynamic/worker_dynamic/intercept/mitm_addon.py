"""mitmproxy addon — loaded via ``mitmdump -s mitm_addon.py``.

Captures HTTP(S) request/response pairs and writes a HAR 1.2 JSON file when
the proxy shuts down (``done()`` hook). The output path is read from the
``MITM_HAR_PATH`` environment variable set by the parent process (mitm.py).

Only API-like flows are recorded; binary / asset responses are skipped to
keep the HAR small and the endpoint list meaningful.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

_SKIP_CONTENT_PREFIXES = (
    "image/",
    "audio/",
    "video/",
    "font/",
    "text/css",
    "application/javascript",
    "application/x-javascript",
)


class HarCapture:
    def __init__(self) -> None:
        self._entries: list[dict] = []

    def response(self, flow) -> None:
        try:
            resp = flow.response
            ct = resp.headers.get("content-type", "")
            if any(ct.startswith(p) for p in _SKIP_CONTENT_PREFIXES):
                return

            req = flow.request
            latency_ms = max(0, round((resp.timestamp_end - req.timestamp_start) * 1000))

            entry: dict = {
                "startedDateTime": _iso_ms(req.timestamp_start),
                "time": latency_ms,
                "request": {
                    "method": req.method,
                    "url": req.pretty_url,
                    "headers": [
                        {"name": k, "value": v} for k, v in req.headers.items()
                    ],
                },
                "response": {
                    "status": resp.status_code,
                    "statusText": resp.reason or "",
                },
                "timings": {"send": 0, "wait": latency_ms, "receive": 0},
            }

            if req.method in ("POST", "PUT", "PATCH"):
                entry["request"]["postData"] = {
                    "mimeType": req.headers.get("content-type", ""),
                    "text": req.get_text(strict=False) or "",
                }

            self._entries.append(entry)
        except Exception:
            pass

    def done(self) -> None:
        output = os.environ.get("MITM_HAR_PATH", "/tmp/mitm_capture.har")
        har = {
            "log": {
                "version": "1.2",
                "creator": {"name": "qa-platform", "version": "0.2"},
                "entries": self._entries,
            }
        }
        Path(output).write_text(json.dumps(har, ensure_ascii=False))


def _iso_ms(ts: float) -> str:
    return (
        time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts))
        + f".{int(ts % 1 * 1000):03d}Z"
    )


addons = [HarCapture()]
