"""Basic API replayer and fuzzer (Phase 2 Week 10).

Runs lightweight fuzz probes against captured HAR entries to surface common
API security / robustness issues without needing a full penetration-testing
framework.

Probes per unique endpoint:
  1. **auth** — replace the Authorization / X-Api-Key header with an invalid
     token and check whether the server returns 401 or 403.  Any other 2xx/3xx
     response is flagged as HIGH severity.
  2. **body** — send an empty body to mutating methods (POST/PUT/PATCH) that
     returned a success response.  Expect 400 or 422; anything else is flagged
     as MEDIUM severity.

Returns a list of finding dicts compatible with ``_save_finding()`` in
``tasks.py``.
"""
from __future__ import annotations

import logging
import urllib.error
import urllib.request
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_PROBE_TIMEOUT = 5  # seconds per request
_INVALID_TOKEN = "Bearer invalid_token_qa_fuzz_0000"
# HTTP status codes that unambiguously mean "auth was checked"
_AUTH_OK_CODES = {401, 403}
# HTTP status codes that mean "validation ran"
_VALIDATION_OK_CODES = {400, 422, 415, 411}


def fuzz(har_entries: list[dict]) -> list[dict]:
    """Probe each unique captured API endpoint and return findings."""
    findings: list[dict] = []
    seen: set[str] = set()

    for entry in har_entries:
        req = entry.get("request", {})
        url = req.get("url", "")
        method = req.get("method", "GET")

        parsed = urlparse(url)
        if not parsed.scheme.startswith("http"):
            continue

        key = f"{method}:{url}"
        if key in seen:
            continue
        seen.add(key)

        orig_headers = {h["name"]: h["value"] for h in req.get("headers", [])}
        orig_status = entry.get("response", {}).get("status", 0)

        # ── Probe 1: invalid auth token ────────────────────────────────────────
        if _has_auth(orig_headers):
            bad_headers = {**orig_headers, "Authorization": _INVALID_TOKEN}
            bad_headers.pop("X-Api-Key", None)
            result = _probe(method, url, bad_headers)
            if result is not None and result not in _AUTH_OK_CODES:
                findings.append({
                    "type": "api_error",
                    "severity": "HIGH",
                    "title": (
                        f"[fuzz:auth] {method} {_short_url(url)}"
                        f" — invalid token returned HTTP {result}"
                    ),
                    "root_cause": (
                        f"Endpoint accepted an invalid Bearer token (HTTP {result}). "
                        "Expected 401 or 403."
                    ),
                    "repro_steps": [
                        f"Send {method} {url}",
                        f"Set Authorization: {_INVALID_TOKEN}",
                        f"Observed HTTP {result} (expected 401 or 403)",
                    ],
                    "suggested_fix": (
                        "Validate and reject expired / invalid tokens at the API "
                        "gateway before routing to the backend."
                    ),
                })

        # ── Probe 2: empty body on mutating endpoints ──────────────────────────
        mutating = method in ("POST", "PUT", "PATCH")
        if mutating and isinstance(orig_status, int) and orig_status < 400:
            result = _probe(method, url, orig_headers, body=b"")
            if result is not None and result not in _VALIDATION_OK_CODES:
                findings.append({
                    "type": "api_error",
                    "severity": "MEDIUM",
                    "title": (
                        f"[fuzz:body] {method} {_short_url(url)}"
                        f" — empty body returned HTTP {result}"
                    ),
                    "root_cause": (
                        f"Endpoint returned HTTP {result} for an empty request body. "
                        "Expected 400 or 422."
                    ),
                    "repro_steps": [
                        f"Send {method} {url} with Content-Length: 0",
                        f"Observed HTTP {result} (expected 400 or 422)",
                    ],
                    "suggested_fix": (
                        "Add input validation that returns 400 / 422 for missing "
                        "or empty request bodies."
                    ),
                })

    return findings


def _has_auth(headers: dict[str, str]) -> bool:
    return any(k.lower() in ("authorization", "x-api-key") for k in headers)


def _probe(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None = None,
) -> int | None:
    """Send one HTTP probe and return the status code, or None on network error."""
    try:
        # Strip hop-by-hop headers that would confuse urllib
        safe = {
            k: v
            for k, v in headers.items()
            if k.lower() not in ("host", "content-length", "transfer-encoding", "connection")
        }
        data = body  # None → GET body omitted; b"" → empty body
        req = urllib.request.Request(url, data=data, headers=safe, method=method)
        with urllib.request.urlopen(req, timeout=_PROBE_TIMEOUT) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception as exc:
        logger.debug("fuzz probe %s %s: %s", method, url, exc)
        return None


def _short_url(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.netloc}{parsed.path}"[:60]
