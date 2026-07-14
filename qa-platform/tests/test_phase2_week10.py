"""Unit tests for Phase 2 Week 10 — mitmproxy API interception.

All tests are device-free (no ADB, no mitmproxy process, no network calls).
"""
from __future__ import annotations

from worker_dynamic.intercept.mitm import _detect_auth, _url_template, parse_endpoints
from worker_dynamic.intercept.replayer import _has_auth, _short_url, fuzz

# ── _url_template ─────────────────────────────────────────────────────────────

def test_url_template_plain_path():
    assert _url_template("/api/v1/login") == "/api/v1/login"


def test_url_template_replaces_uuid():
    path = "/users/550e8400-e29b-41d4-a716-446655440000/profile"
    assert _url_template(path) == "/users/{id}/profile"


def test_url_template_replaces_numeric_segment():
    assert _url_template("/orders/42/items") == "/orders/{id}/items"


def test_url_template_replaces_trailing_numeric():
    assert _url_template("/items/99") == "/items/{id}"


def test_url_template_preserves_non_numeric_slugs():
    assert _url_template("/products/new-arrivals") == "/products/new-arrivals"


# ── _detect_auth ──────────────────────────────────────────────────────────────

def test_detect_auth_bearer():
    headers = [{"name": "Authorization", "value": "Bearer eyJhbGci"}]
    assert _detect_auth(headers) == "bearer"


def test_detect_auth_basic():
    headers = [{"name": "Authorization", "value": "Basic dXNlcjpwYXNz"}]
    assert _detect_auth(headers) == "basic"


def test_detect_auth_api_key():
    headers = [{"name": "X-Api-Key", "value": "secret123"}]
    assert _detect_auth(headers) == "api_key"


def test_detect_auth_none():
    headers = [{"name": "Content-Type", "value": "application/json"}]
    assert _detect_auth(headers) is None


# ── parse_endpoints ───────────────────────────────────────────────────────────

def _make_entry(
    method: str = "GET",
    url: str = "https://api.example.com/v1/users",
    status: int = 200,
    latency: int = 120,
    auth: str | None = None,
) -> dict:
    headers = []
    if auth:
        headers.append({"name": "Authorization", "value": f"Bearer {auth}"})
    return {
        "startedDateTime": "2026-06-16T10:00:00.000Z",
        "time": latency,
        "request": {"method": method, "url": url, "headers": headers},
        "response": {"status": status, "statusText": "OK"},
        "timings": {"send": 0, "wait": latency, "receive": 0},
    }


def test_parse_endpoints_single():
    entries = [_make_entry()]
    eps = parse_endpoints(entries)
    assert len(eps) == 1
    assert eps[0]["source"] == "RUNTIME"
    assert eps[0]["method"] == "GET"
    assert eps[0]["host"] == "api.example.com"
    assert eps[0]["observed_status"] == 200


def test_parse_endpoints_deduplicates():
    entries = [_make_entry(), _make_entry()]
    eps = parse_endpoints(entries)
    assert len(eps) == 1


def test_parse_endpoints_different_methods_not_deduped():
    entries = [_make_entry("GET"), _make_entry("POST")]
    eps = parse_endpoints(entries)
    assert len(eps) == 2


def test_parse_endpoints_skips_no_host():
    entry = _make_entry(url="not-a-url")
    eps = parse_endpoints([entry])
    assert eps == []


def test_parse_endpoints_captures_auth_type():
    entry = _make_entry(auth="tok123")
    eps = parse_endpoints([entry])
    assert eps[0]["auth_type"] == "bearer"


def test_parse_endpoints_uuid_templating():
    url = "https://api.example.com/orders/550e8400-e29b-41d4-a716-446655440000/status"
    entry = _make_entry(url=url)
    eps = parse_endpoints([entry])
    assert "{id}" in eps[0]["url_template"]


# ── replayer: _has_auth / _short_url ─────────────────────────────────────────

def test_has_auth_true():
    assert _has_auth({"Authorization": "Bearer tok"}) is True


def test_has_auth_api_key():
    assert _has_auth({"X-Api-Key": "secret"}) is True


def test_has_auth_false():
    assert _has_auth({"Content-Type": "application/json"}) is False


def test_short_url_truncates():
    long_url = "https://api.example.com/" + "x" * 100
    result = _short_url(long_url)
    assert len(result) <= 60


# ── fuzz: findings generation (mocked HTTP) ───────────────────────────────────

def _auth_entry(status: int = 200) -> dict:
    return {
        "request": {
            "method": "GET",
            "url": "https://api.example.com/v1/data",
            "headers": [{"name": "Authorization", "value": "Bearer real_token"}],
        },
        "response": {"status": status},
    }


def test_fuzz_invalid_auth_flags_200(monkeypatch):
    """If invalid token gets HTTP 200, that's a HIGH finding."""
    monkeypatch.setattr(
        "worker_dynamic.intercept.replayer._probe",
        lambda method, url, headers, body=None: 200,
    )
    findings = fuzz([_auth_entry(200)])
    assert any("fuzz:auth" in f["title"] for f in findings)
    assert findings[0]["severity"] == "HIGH"


def test_fuzz_invalid_auth_no_finding_on_401(monkeypatch):
    """If invalid token gets HTTP 401, no finding — that's correct behaviour."""
    monkeypatch.setattr(
        "worker_dynamic.intercept.replayer._probe",
        lambda method, url, headers, body=None: 401,
    )
    findings = fuzz([_auth_entry(200)])
    assert not any("fuzz:auth" in f["title"] for f in findings)


def test_fuzz_empty_body_flags_200(monkeypatch):
    """POST with empty body returning 200 should be flagged as MEDIUM."""
    post_entry = {
        "request": {
            "method": "POST",
            "url": "https://api.example.com/v1/items",
            "headers": [],
            "postData": {"mimeType": "application/json", "text": '{"name":"x"}'},
        },
        "response": {"status": 201},
    }
    monkeypatch.setattr(
        "worker_dynamic.intercept.replayer._probe",
        lambda method, url, headers, body=None: 200,
    )
    findings = fuzz([post_entry])
    assert any("fuzz:body" in f["title"] for f in findings)
    assert findings[0]["severity"] == "MEDIUM"


def test_fuzz_skips_non_http_urls(monkeypatch):
    entry = {
        "request": {"method": "GET", "url": "ws://example.com/socket", "headers": []},
        "response": {"status": 101},
    }
    probe_called = []
    monkeypatch.setattr(
        "worker_dynamic.intercept.replayer._probe",
        lambda *a, **kw: probe_called.append(1) or 200,
    )
    fuzz([entry])
    assert probe_called == []


def test_fuzz_no_duplicate_probes(monkeypatch):
    """Same URL seen twice should only trigger one probe."""
    calls: list[str] = []
    monkeypatch.setattr(
        "worker_dynamic.intercept.replayer._probe",
        lambda method, url, headers, body=None: calls.append(url) or 401,
    )
    entry = _auth_entry(200)
    fuzz([entry, entry])
    assert calls.count("https://api.example.com/v1/data") == 1
