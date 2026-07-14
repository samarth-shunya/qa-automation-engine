"""Transparent HTTP(S) proxy controller for dynamic test execution.

Phase 2 Week 10 — mitmproxy API interception (MASTERPLAN §12).

Usage::

    with MitmContext("com.example.app") as ctx:
        adb.launch(package_name, activity)
        # ... run smoke suite ...
    # ctx.har_entries is now populated with captured flows

After the context exits, call ``parse_endpoints(ctx.har_entries)`` to get
structured endpoint dicts suitable for inserting into the ``endpoints`` table.

All failures are silent — if mitmproxy is not installed or the device does not
cooperate, ``har_entries`` is empty and execution continues normally.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import signal
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_MITM_PORT = 8080
_ADDON_PATH = Path(__file__).parent / "mitm_addon.py"
_MITM_CA_DIR = Path.home() / ".mitmproxy"
_MITM_CA_CERT = _MITM_CA_DIR / "mitmproxy-ca-cert.pem"

# Content-type prefixes treated as non-API (skip endpoint extraction)
_ASSET_PREFIXES = ("image/", "audio/", "video/", "font/", "text/css")


class MitmContext:
    """Context manager: runs mitmproxy and configures the Android proxy.

    Attributes:
        har_entries: list of HAR entry dicts populated after ``__exit__``.
    """

    def __init__(self, package: str) -> None:
        self.package = package
        self._proc: subprocess.Popen | None = None
        self._har_path: str = ""
        self.har_entries: list[dict] = []

    def __enter__(self) -> MitmContext:
        try:
            fd, self._har_path = tempfile.mkstemp(suffix=".har")
            os.close(fd)

            env = os.environ.copy()
            env["MITM_HAR_PATH"] = self._har_path

            self._proc = subprocess.Popen(
                [
                    "mitmdump",
                    "-p", str(_MITM_PORT),
                    "--quiet",
                    "-s", str(_ADDON_PATH),
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(2)  # let mitmdump initialise and write CA cert

            _install_ca_cert()
            _set_proxy(f"127.0.0.1:{_MITM_PORT}")
            logger.info("mitm: proxy started on port %d", _MITM_PORT)
        except Exception as exc:
            logger.warning("mitm: startup failed (proxy disabled): %s", exc)
            self._proc = None
        return self

    def __exit__(self, *_: Any) -> None:
        # Stop mitmproxy first so it can flush the HAR file before we clear the proxy.
        if self._proc is not None:
            try:
                self._proc.send_signal(signal.SIGTERM)
                self._proc.wait(timeout=5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

        try:
            _clear_proxy()
        except Exception as exc:
            logger.debug("mitm: proxy clear failed: %s", exc)

        if self._har_path:
            try:
                raw = Path(self._har_path).read_text()
                self.har_entries = json.loads(raw).get("log", {}).get("entries", [])
                logger.info("mitm: captured %d HAR entries", len(self.har_entries))
            except Exception as exc:
                logger.debug("mitm: HAR read failed: %s", exc)
            finally:
                try:
                    Path(self._har_path).unlink(missing_ok=True)
                except Exception:
                    pass


# ── Endpoint extraction ───────────────────────────────────────────────────────

def parse_endpoints(har_entries: list[dict]) -> list[dict]:
    """Return structured endpoint dicts from HAR entries for DB insertion.

    Deduplicates by (method, host, url_template). Skips asset-like content
    types and entries with no host.
    """
    seen: set[str] = set()
    endpoints: list[dict] = []

    for entry in har_entries:
        try:
            req = entry.get("request", {})
            resp = entry.get("response", {})
            url = req.get("url", "")
            method = req.get("method", "GET")
            parsed = urlparse(url)
            host = parsed.netloc
            if not host:
                continue

            template = _url_template(parsed.path)
            key = f"{method}:{host}:{template}"
            if key in seen:
                continue
            seen.add(key)

            endpoints.append({
                "source": "RUNTIME",
                "method": method,
                "url_template": f"{parsed.scheme}://{host}{template}",
                "host": host,
                "auth_type": _detect_auth(req.get("headers", [])),
                "observed_status": resp.get("status"),
                "latency_ms": int(entry.get("time") or 0),
            })
        except Exception:
            continue

    return endpoints


def _url_template(path: str) -> str:
    """Replace UUID and numeric path segments with ``{id}`` for grouping."""
    path = re.sub(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        "{id}",
        path,
        flags=re.IGNORECASE,
    )
    path = re.sub(r"(?<=/)\d+(?=/|$)", "{id}", path)
    return path


def _detect_auth(headers: list[dict]) -> str | None:
    for h in headers:
        name = h.get("name", "").lower()
        val = h.get("value", "")
        if name == "authorization":
            v = val.lower()
            if v.startswith("bearer"):
                return "bearer"
            if v.startswith("basic"):
                return "basic"
            return "other"
        if name == "x-api-key":
            return "api_key"
    return None


# ── ADB proxy helpers ─────────────────────────────────────────────────────────

def _set_proxy(proxy: str) -> None:
    from worker_dynamic import adb

    try:
        adb._run("shell", "settings", "put", "global", "http_proxy", proxy)
    except Exception as exc:
        logger.debug("mitm: set http_proxy failed: %s", exc)


def _clear_proxy() -> None:
    from worker_dynamic import adb

    try:
        adb._run("shell", "settings", "delete", "global", "http_proxy")
    except Exception as exc:
        logger.debug("mitm: clear http_proxy failed: %s", exc)


# ── CA certificate installation ───────────────────────────────────────────────

def _install_ca_cert() -> None:
    """Push mitmproxy CA cert into the emulator's system trust store.

    Requires a userdebug/eng image where ``adb root`` + ``adb remount`` work.
    Fails silently on production images — HTTP traffic is still captured.
    """
    if not _MITM_CA_CERT.exists():
        logger.debug("mitm: CA cert not yet at %s — HTTPS capture disabled", _MITM_CA_CERT)
        return

    try:
        from worker_dynamic import adb

        cert_hash = _legacy_hash(_MITM_CA_CERT)
        remote = f"/system/etc/security/cacerts/{cert_hash}.0"

        adb._run("root")
        time.sleep(1)
        adb._run("remount")
        adb._run("push", str(_MITM_CA_CERT), remote)
        adb._run("shell", "chmod", "644", remote)
        logger.info("mitm: CA cert installed → %s", remote)
    except Exception as exc:
        logger.debug("mitm: CA cert install failed (HTTP-only capture): %s", exc)


def _legacy_hash(cert_path: Path) -> str:
    """Compute the legacy OpenSSL subject hash used for Android CA filenames.

    Android names CA certs ``{hash}.0`` where hash is the first 4 bytes of
    the MD5 of the DER-encoded subject, interpreted as a little-endian uint32.
    The ``cryptography`` package (mitmproxy dep) provides the DER subject.
    """
    try:
        from cryptography.x509 import load_pem_x509_certificate

        cert_pem = cert_path.read_bytes()
        cert = load_pem_x509_certificate(cert_pem)
        subject_der = cert.subject.public_bytes()
        md5 = hashlib.md5(subject_der).digest()
        hash_int = struct.unpack("<I", md5[:4])[0]
        return f"{hash_int:08x}"
    except Exception:
        return "00000000"
