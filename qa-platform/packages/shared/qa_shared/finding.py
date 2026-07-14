"""Finding — a detected bug (MASTERPLAN §11).

Severity is rules-first (a crash is always CRITICAL); the LLM only adds nuance and
explanation. dedupe_hash collapses N instances of one crash into a single finding.
"""

from __future__ import annotations

import hashlib

from pydantic import BaseModel, Field

from qa_shared.enums import FindingType, Severity


class Finding(BaseModel):
    type: FindingType
    severity: Severity
    title: str
    root_cause: str | None = None
    repro_steps: list[str] = Field(default_factory=list)
    suggested_fix: str | None = None
    screenshot_key: str | None = None  # object-storage key, never a blob
    dedupe_hash: str | None = None

    @staticmethod
    def make_dedupe_hash(*signature_parts: str) -> str:
        """Stable signature hash so repeated instances of one bug group together.

        For crashes, pass the exception class + top stack frames; for layout
        issues, the screen signature + overlapping element ids.
        """
        joined = "||".join(p.strip() for p in signature_parts if p)
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]
