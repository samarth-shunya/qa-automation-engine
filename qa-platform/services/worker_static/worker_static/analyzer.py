"""Orchestrates the static pipeline into a StaticReport (MASTERPLAN §9).

Order: aapt2 (always) → apktool decode → manifest parse → miners → MobSF (optional).
Every stage degrades gracefully; aapt2 alone still produces a useful report.
"""

from __future__ import annotations

import logging
import os
import tempfile

from qa_shared.enums import Severity, StaticCategory
from qa_shared.static_report import ActivityEdge, StaticFindingItem, StaticReport

from worker_static.pipeline import androguard_extractor, badging, decode, miners, mobsf

logger = logging.getLogger(__name__)

_DANGEROUS_PERMISSIONS = {
    "android.permission.READ_SMS",
    "android.permission.SEND_SMS",
    "android.permission.READ_CONTACTS",
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.RECORD_AUDIO",
    "android.permission.READ_EXTERNAL_STORAGE",
    "android.permission.CAMERA",
}


def analyze(apk_path: str) -> StaticReport:
    report = StaticReport()

    # 1. aapt2 badging — always
    try:
        b = badging.run_badging(apk_path)
        report.package_name = b.get("package_name")
        report.version_name = b.get("version_name")
        report.version_code = b.get("version_code")
        report.min_sdk = b.get("min_sdk")
        report.target_sdk = b.get("target_sdk")
        report.launchable_activity = b.get("launchable_activity")
        report.permissions = b.get("permissions", [])
        if "_note" in b:
            report.notes.append(b["_note"])
    except Exception as exc:  # never let one stage kill the report
        report.notes.append(f"badging failed: {exc}")

    # 2 + 3. apktool decode → manifest + strings + miners
    with tempfile.TemporaryDirectory() as tmp:
        decoded = os.path.join(tmp, "decoded")
        if decode.decode_apk(apk_path, decoded):
            manifest = decode.parse_manifest(decoded)
            report.activities = manifest.get("activities", [])
            report.exported_components = manifest.get("exported_components", [])
            report.deeplinks = manifest.get("deeplinks", [])
            report.ui_strings = decode.extract_strings(decoded)
            # fallback: aapt2 is an x86_64 binary that crashes on arm64 hosts
            if not report.package_name:
                report.package_name = manifest.get("package_name")
            if not report.launchable_activity:
                report.launchable_activity = manifest.get("launchable_activity")

            mined = miners.mine_sources(decoded)
            report.endpoints_static = mined["endpoints_static"]
            report.secrets = mined["secrets"]
            report.sdk_fingerprint = mined["sdk_fingerprint"]
            report.cert_pinning_detected = mined["cert_pinning_detected"]
        else:
            report.notes.append("apktool unavailable; manifest/miners skipped")

    # 3b. Reliable package_name/launchable fallback via androguard's pure-Python
    # APK parser. aapt2 is an x86_64 binary that crashes on arm64 hosts, and the
    # apktool→manifest fallback is flaky; androguard reads the manifest straight
    # from the APK and works on arm64, so it plugs the intermittent gap.
    if not report.package_name or not report.launchable_activity:
        try:
            from androguard.core.apk import APK

            _apk = APK(apk_path)
            if not report.package_name:
                report.package_name = _apk.get_package()
            if not report.launchable_activity:
                report.launchable_activity = _apk.get_main_activity()
        except Exception as exc:
            report.notes.append(f"androguard package fallback failed: {exc}")

    # 4. Androguard bytecode analysis — heavy full-DEX disassembly. It only feeds
    # the legacy AI-test-generation flow; the test-case-upload flow never uses it,
    # and on large APKs / small instances it hangs for hours and blocks the
    # single-concurrency static queue (so new runs never get a package_name).
    # Skippable via QA_STATIC_SKIP_BYTECODE=1 (set on the cloud deployment).
    if os.environ.get("QA_STATIC_SKIP_BYTECODE", "0") != "1":
        ag = androguard_extractor.extract(apk_path)
        report.activity_graph = [
            ActivityEdge(**e) for e in ag["activity_graph"] if e.get("to")
        ]
        report.permission_to_activities = ag["permission_to_activities"]
        report.activity_input_types = ag["activity_input_types"]
        report.class_strings = ag["class_strings"]
        if ag.get("_note"):
            report.notes.append(ag["_note"])
    else:
        report.notes.append("bytecode analysis skipped (QA_STATIC_SKIP_BYTECODE=1)")

    # 5. MobSF — optional
    ms = mobsf.scan(apk_path)
    if "risk_static" in ms:
        report.risk_static = ms["risk_static"]
    if "_note" in ms:
        report.notes.append(ms["_note"])

    report.findings = _derive_findings(report)
    return report


def _derive_findings(report: StaticReport) -> list[StaticFindingItem]:
    out: list[StaticFindingItem] = []
    for perm in report.permissions:
        if perm in _DANGEROUS_PERMISSIONS:
            out.append(
                StaticFindingItem(
                    category=StaticCategory.PERMISSION,
                    severity=Severity.MEDIUM,
                    detail={"permission": perm},
                )
            )
    for comp in report.exported_components:
        out.append(
            StaticFindingItem(
                category=StaticCategory.EXPORTED_COMPONENT,
                severity=Severity.HIGH,
                detail={"component": comp},
            )
        )
    for secret in report.secrets:
        out.append(
            StaticFindingItem(
                category=StaticCategory.SECRET,
                severity=Severity.CRITICAL,
                detail={"kind": secret.kind, "location": secret.location},
            )
        )
    if report.cert_pinning_detected:
        out.append(
            StaticFindingItem(
                category=StaticCategory.INSECURE_CONFIG,
                severity=Severity.LOW,
                detail={
                    "note": (
                        "cert pinning detected — runtime API interception "
                        "may be unavailable"
                    )
                },
            )
        )
    return out
