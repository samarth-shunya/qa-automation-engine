"""TestCase / TestPlan — a structured test case parsed from an uploaded test file.

The LLM is forced to emit JSON conforming to these models (function-calling /
structured output). Bad JSON is rejected and regenerated with a stricter prompt.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from qa_shared.enums import StepAction, Suite


class TestStep(BaseModel):
    """One ordered action with an oracle (the assertion that says it worked)."""

    action: StepAction
    target: str | None = None  # human-meaningful element label, e.g. "Login button"
    value: str | None = None  # text to input, swipe direction, wait ms, etc.
    oracle: str | None = None  # expected post-condition, e.g. "Home screen visible"


class TestCase(BaseModel):
    suite: Suite
    title: str
    rationale: str = ""          # optional — LLM path fills it; user-upload path leaves blank
    steps: list[TestStep] = Field(default_factory=list)
    priority: int = Field(default=3, ge=1, le=5)  # 1 = highest
    source: str = "user_uploaded"   # "user_uploaded" | "ai_generated"


class TestPlan(BaseModel):
    """The full deduped, prioritized plan persisted as TestCase rows."""

    cases: list[TestCase] = Field(default_factory=list)
    generated_by: str  # model id, e.g. "gemini-1.5-flash"

    def suites_covered(self) -> set[Suite]:
        return {c.suite for c in self.cases}
