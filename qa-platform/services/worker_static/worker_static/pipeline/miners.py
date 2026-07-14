"""Regex miners: URLs, deeplink schemes, secrets, framework fingerprint.

Walks the decoded smali/resources. Secrets are redacted before they ever leave
this function (MASTERPLAN §13: secrets are sensitive).
"""

from __future__ import annotations

import os
import re

from qa_shared.static_report import SdkFingerprint, SecretFinding, StaticEndpoint

_URL_RE = re.compile(r"https?://[a-zA-Z0-9._~:/?#\[\]@!$&'()*+,;=%-]+")
_FIREBASE_RE = re.compile(r"https://[a-z0-9-]+\.firebaseio\.com")
_SECRET_PATTERNS = {
    "google_api_key": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "generic_bearer": re.compile(r"(?i)bearer\s+[a-z0-9._-]{20,}"),
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"),
}
_FRAMEWORK_HINTS = {
    "flutter": ("libflutter.so", "io/flutter"),
    "react_native": ("libreactnativejni.so", "com/facebook/react"),
    "retrofit": ("retrofit2",),
    "okhttp": ("okhttp3",),
}
_PINNING_HINTS = ("CertificatePinner", "network_security_config", "TrustManagerImpl")


def _redact(value: str) -> str:
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}…{value[-4:]}"


def mine_sources(decoded_dir: str, *, max_files: int = 4000) -> dict:
    urls: set[str] = set()
    secrets: list[SecretFinding] = []
    fingerprint = SdkFingerprint()
    cert_pinning = False
    scanned = 0

    for base, _dirs, files in os.walk(decoded_dir):
        for fname in files:
            if scanned >= max_files:
                break
            if not fname.endswith((".smali", ".xml", ".json", ".js", ".dart", ".txt")):
                continue
            path = os.path.join(base, fname)
            scanned += 1
            try:
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    content = fh.read()
            except OSError:
                continue

            urls.update(_URL_RE.findall(content))

            for kind, pat in _SECRET_PATTERNS.items():
                for match in pat.findall(content):
                    secrets.append(
                        SecretFinding(
                            kind=kind,
                            value_redacted=_redact(match if isinstance(match, str) else match[0]),
                            location=os.path.relpath(path, decoded_dir),
                        )
                    )

            lowered = content.lower()
            if any(h in content or h.lower() in lowered for h in _PINNING_HINTS):
                cert_pinning = True

    # framework fingerprint from file tree + lib names
    all_paths = []
    for base, _dirs, files in os.walk(decoded_dir):
        for f in files:
            all_paths.append(os.path.join(base, f))
    tree_blob = "\n".join(all_paths)
    if "io/flutter" in tree_blob or "libflutter.so" in tree_blob:
        fingerprint.flutter = True
    if "com/facebook/react" in tree_blob or "libreactnativejni.so" in tree_blob:
        fingerprint.react_native = True
    if "retrofit2" in tree_blob:
        fingerprint.retrofit = True
    if "okhttp3" in tree_blob:
        fingerprint.okhttp = True

    endpoints = [
        StaticEndpoint(url_template=u, host=_host_of(u)) for u in sorted(urls)[:200]
    ]
    return {
        "endpoints_static": endpoints,
        "secrets": _dedupe_secrets(secrets),
        "sdk_fingerprint": fingerprint,
        "cert_pinning_detected": cert_pinning,
    }


def _host_of(url: str) -> str | None:
    m = re.match(r"https?://([^/]+)", url)
    return m.group(1) if m else None


def _dedupe_secrets(secrets: list[SecretFinding]) -> list[SecretFinding]:
    seen: set[tuple[str, str]] = set()
    out: list[SecretFinding] = []
    for s in secrets:
        key = (s.kind, s.value_redacted)
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out
