"""Enumerations shared across the platform.

Kept as str-backed enums so they serialize cleanly to JSON, JSONB, and the DB
text columns described in MASTERPLAN §7.
"""

from __future__ import annotations

from enum import StrEnum


class RunStatus(StrEnum):
    """Lifecycle of a single run. See MASTERPLAN §5 status machine."""

    QUEUED = "QUEUED"
    # ── new execution-platform statuses ───────────────────────────────────────
    PARSING = "PARSING"
    PARSED = "PARSED"
    PARSE_FAILED = "PARSE_FAILED"
    # ── legacy statuses (kept for backward compat with v0.1/v0.2 run rows) ───
    STATIC = "STATIC"
    STATIC_DONE = "STATIC_DONE"
    AIGEN = "AIGEN"
    PLAN_READY = "PLAN_READY"
    # ── execution ─────────────────────────────────────────────────────────────
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class RunMode(StrEnum):
    """STATIC_ONLY never touches a device; FULL proceeds to dynamic execution."""

    STATIC_ONLY = "STATIC_ONLY"
    FULL = "FULL"


class Severity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class StaticCategory(StrEnum):
    PERMISSION = "permission"
    SECRET = "secret"
    EXPORTED_COMPONENT = "exported_component"
    INSECURE_CONFIG = "insecure_config"


class Suite(StrEnum):
    SMOKE = "smoke"
    FUNCTIONAL = "functional"
    EDGE = "edge"
    API = "api"
    A11Y = "a11y"
    CHAOS = "chaos"


class EndpointSource(StrEnum):
    STATIC = "STATIC"
    RUNTIME = "RUNTIME"


class ExecutionStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    FLAKY = "FLAKY"


class FindingType(StrEnum):
    CRASH = "crash"
    ANR = "anr"
    LAYOUT = "layout"
    LATENCY = "latency"
    API_ERROR = "api_error"
    SECURITY = "security"
    A11Y = "a11y"
    DEAD_CLICK = "dead_click"
    FLOW_ERROR = "flow_error"


class EventKind(StrEnum):
    """WS / Redis pub-sub event kinds streamed to the live view."""

    FRAME = "frame"
    STEP = "step"
    FINDING = "finding"
    STATUS = "status"
    PARSE_PROGRESS = "parse_progress"


class StepAction(StrEnum):
    """Maestro-mappable actions a generated test step can request."""

    LAUNCH = "launch"
    TAP = "tap"
    INPUT = "input"
    SWIPE = "swipe"
    BACK = "back"
    WAIT = "wait"
    ASSERT_VISIBLE = "assert_visible"
    SCROLL = "scroll"
