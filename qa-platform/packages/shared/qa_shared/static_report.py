"""StaticReport — the structured output of worker_static (MASTERPLAN §9).

This is the grounding fact-base the AI test generator consumes. Every field here
is something we extracted from the APK, not something an LLM imagined.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from qa_shared.enums import Severity, StaticCategory


class SdkFingerprint(BaseModel):
    """Detected frameworks/SDKs. Drives the automation strategy downstream.

    Flutter / React Native render to a single canvas → the a11y tree is nearly
    empty → the dynamic worker must fall back to OCR + vision.
    """

    retrofit: bool = False
    okhttp: bool = False
    flutter: bool = False
    react_native: bool = False
    other: list[str] = Field(default_factory=list)

    @property
    def is_canvas_rendered(self) -> bool:
        """True when UI automation cannot rely on the accessibility tree."""
        return self.flutter or self.react_native


class StaticEndpoint(BaseModel):
    method: str | None = None
    url_template: str
    host: str | None = None
    auth_type: str | None = None


class SecretFinding(BaseModel):
    kind: str  # e.g. "firebase_url", "api_key", "aws_key"
    value_redacted: str  # never store the raw secret in plaintext in the report
    location: str | None = None


class StaticFindingItem(BaseModel):
    category: StaticCategory
    severity: Severity
    detail: dict = Field(default_factory=dict)


class ActivityEdge(BaseModel):
    """A directed navigation edge between two Activity classes."""
    from_activity: str
    to_activity: str | None = None   # None = dynamic intent, target unresolvable
    label: str | None = None


class StaticReport(BaseModel):
    package_name: str | None = None
    version_name: str | None = None
    version_code: int | None = None
    min_sdk: int | None = None
    target_sdk: int | None = None

    activities: list[str] = Field(default_factory=list)
    launchable_activity: str | None = None
    exported_components: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    deeplinks: list[str] = Field(default_factory=list)
    ui_strings: list[str] = Field(default_factory=list)  # from res/values/strings.xml

    endpoints_static: list[StaticEndpoint] = Field(default_factory=list)
    secrets: list[SecretFinding] = Field(default_factory=list)
    findings: list[StaticFindingItem] = Field(default_factory=list)

    sdk_fingerprint: SdkFingerprint = Field(default_factory=SdkFingerprint)
    cert_pinning_detected: bool = False
    risk_static: int = 0  # 0-100, MobSF-derived where available

    # Androguard-derived (bytecode-level, richer than apktool)
    activity_graph: list[ActivityEdge] = Field(default_factory=list)
    permission_to_activities: dict[str, list[str]] = Field(default_factory=dict)
    activity_input_types: dict[str, list[str]] = Field(default_factory=dict)
    class_strings: dict[str, list[str]] = Field(default_factory=dict)

    # degradation notes: which stages were skipped (jadx OOM, MobSF timeout, ...)
    notes: list[str] = Field(default_factory=list)
