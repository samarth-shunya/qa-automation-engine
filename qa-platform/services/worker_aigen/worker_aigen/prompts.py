"""Grounded prompt construction for test generation (MASTERPLAN §10).

The prompt is grounded ONLY in extracted facts (activities, UI strings, deeplinks,
endpoints) — never free imagination — so generated cases map to real app surface.
"""

from __future__ import annotations

from qa_shared.static_report import StaticReport

SYSTEM = (
    "You are a senior Android QA engineer. You generate concrete, executable test "
    "cases grounded strictly in the provided static-analysis facts about an APK. "
    "Never invent screens, buttons, or endpoints that are not implied by the facts. "
    "Return ONLY JSON conforming to the requested schema."
)

_SCHEMA_HINT = """
Return JSON of shape:
{
  "generated_by": "<model-id>",
  "cases": [
    {
      "suite": "smoke|functional|edge|api|a11y",
      "title": "short title",
      "rationale": "why this matters, referencing a concrete fact",
      "priority": 1,
      "steps": [
        {"action":"launch|tap|input|swipe|back|wait|assert_visible|scroll",
         "target":"human label or null",
         "value":"text/dir/ms or null",
         "oracle":"expected post-condition or null"}
      ]
    }
  ]
}
Generate at least 10 cases spanning at least 3 suites. Always include a smoke case
that launches the app and asserts the launchable activity is visible.
"""


def build_prompt(report: StaticReport, model_id: str) -> str:
    facts = {
        "package_name": report.package_name,
        "launchable_activity": report.launchable_activity,
        "activities": report.activities[:40],
        "ui_strings": report.ui_strings[:60],
        "deeplinks": report.deeplinks,
        "permissions": report.permissions,
        "endpoints": [e.url_template for e in report.endpoints_static[:30]],
        "framework": {
            "flutter": report.sdk_fingerprint.flutter,
            "react_native": report.sdk_fingerprint.react_native,
        },
    }
    return (
        f"APK static facts:\n{facts}\n\n"
        f"model_id to record: {model_id}\n"
        f"{_SCHEMA_HINT}"
    )
