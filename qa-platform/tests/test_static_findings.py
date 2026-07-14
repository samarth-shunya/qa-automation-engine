"""Static finding derivation + dedupe hashing."""

from __future__ import annotations

from qa_shared.enums import Severity, StaticCategory
from qa_shared.finding import Finding
from qa_shared.static_report import SecretFinding, StaticReport
from worker_static.analyzer import _derive_findings


def test_secret_yields_critical_finding():
    report = StaticReport(
        secrets=[SecretFinding(kind="google_api_key", value_redacted="AIza…1234")]
    )
    findings = _derive_findings(report)
    secret_findings = [f for f in findings if f.category == StaticCategory.SECRET]
    assert secret_findings
    assert secret_findings[0].severity == Severity.CRITICAL


def test_exported_component_is_high():
    report = StaticReport(exported_components=["com.x.PublicReceiver"])
    findings = _derive_findings(report)
    assert any(
        f.category == StaticCategory.EXPORTED_COMPONENT and f.severity == Severity.HIGH
        for f in findings
    )


def test_cert_pinning_detected_yields_note():
    report = StaticReport(cert_pinning_detected=True)
    findings = _derive_findings(report)
    assert any(f.category == StaticCategory.INSECURE_CONFIG for f in findings)


def test_dedupe_hash_is_stable_and_groups():
    h1 = Finding.make_dedupe_hash("NullPointerException", "MainActivity.onCreate")
    h2 = Finding.make_dedupe_hash("NullPointerException", "MainActivity.onCreate")
    h3 = Finding.make_dedupe_hash("IllegalStateException", "Other.run")
    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 16
