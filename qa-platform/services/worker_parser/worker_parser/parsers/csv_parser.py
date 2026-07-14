"""CSV test case parser — supports two layouts, auto-detected.

Layout A — ONE ROW PER TEST CASE (recommended, non-developer friendly):

    Title,Steps,Expected,Priority,Module
    Login with valid number,"Open the app
    Enter mobile number
    Tap Send OTP",OTP screen is shown,High,Login

  The Steps cell holds one plain-English step per line (newlines), or steps
  separated by ';', or numbered "1. 2. 3.". Each line is mapped to a device
  action automatically (tap / input / assert…). The Expected column, if present,
  becomes an on-screen "is visible" check.

Layout B — ONE ROW PER STEP (advanced, precise control):

    Title,Suite,step_action,step_target,step_value
    Login test,smoke,tap,Login button,
    Login test,smoke,input,Email field,test@example.com

Column names are case-insensitive and accept common aliases (Name / Scenario /
"Test Case" → title, Description → steps, "Expected Result" → expected,
Feature / Group → module, Severity → priority). Priority accepts numbers OR
words ("High", "Medium", "P1"). Rows above the header (e.g. a sheet title) are
skipped automatically.
"""

from __future__ import annotations

import csv
import io
import re

from worker_parser.parsers.gherkin import _map_step
from worker_parser.parsers.yaml_parser import _VALID_ACTIONS, _parse_login_state, coerce_priority

# header text (lowercased/stripped) → canonical field name
_ALIASES = {
    # title (the human-readable name of the test case)
    "title": "title", "name": "title", "test case": "title", "testcase": "title",
    "test case name": "title", "test_case": "title", "test case title": "title",
    "scenario": "title", "test scenario": "title", "case": "title",
    "summary": "title", "test name": "title", "use case": "title",
    "feature / scenario": "title", "feature/scenario": "title",
    "scenario / feature": "title", "feature scenario": "title",
    "test case description": "title", "test case scenario": "title",
    # id (only used as a title fallback when there is no name column)
    "id": "id", "test case id": "id", "tc id": "id", "case id": "id",
    "test id": "id", "testcase id": "id", "s.no": "id", "sr no": "id",
    "sr. no.": "id", "s no": "id", "sno": "id", "#": "id",
    # steps (plain-English, one per line) — Layout A
    "steps": "steps", "step": "steps", "test steps": "steps", "teststeps": "steps",
    "description": "steps", "test description": "steps", "instructions": "steps",
    "test steps / description": "steps",
    # expected result → on-screen visible check
    "expected": "expected", "expected result": "expected", "expected_result": "expected",
    "expected results": "expected", "expected outcome": "expected", "result": "expected",
    "assertion": "expected", "expected behaviour": "expected", "expected behavior": "expected",
    # meta
    "priority": "priority", "severity": "priority", "prio": "priority",
    "suite": "suite", "type": "suite", "category": "suite",
    "module": "module", "feature": "module", "group": "module", "section": "module",
    # per-test login pre-state (Phase F3): fresh | current | auto
    "login_state": "login_state", "login state": "login_state", "setup": "login_state",
    # Layout B — one row per step
    "step_action": "step_action", "step action": "step_action",
    "step_target": "step_target", "step target": "step_target",
    "step_value": "step_value", "step value": "step_value",
    "oracle": "oracle",
}


def parse_csv(data: bytes) -> tuple[list[dict], list[str]]:
    text = data.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    warnings: list[str] = []
    if not any(any(str(c or "").strip() for c in r) for r in rows):
        return [], ["File is empty"]

    header_idx = _find_header_row(rows)
    if header_idx is None:
        return [], [
            "Could not find a header row. The first row should name the columns, "
            "e.g. 'Title, Steps, Expected, Priority'."
        ]

    canon = [_ALIASES.get(str(h or "").strip().lower(), str(h or "").strip().lower())
             for h in rows[header_idx]]
    body = rows[header_idx + 1:]

    if "step_action" in canon:
        return _parse_per_step(canon, body, warnings)
    return _parse_per_case(canon, body, warnings)


# canonical fields that mark a row as a real header (a summary/notes row won't
# hit two of these).
_KNOWN_FIELDS = {"title", "id", "steps", "expected", "priority", "module",
                 "suite", "step_action", "step_target", "step_value"}


def _find_header_row(rows: list[list]) -> int | None:
    """First row (within the first 20) that looks like a column header: it names
    a title/step_action column, or names at least two known fields (Module,
    Steps, Expected, Priority…). Robust to a sheet title/notes above the header."""
    for i, row in enumerate(rows[:20]):
        fields = [_ALIASES.get(str(c or "").strip().lower(), "") for c in row]
        known = {f for f in fields if f in _KNOWN_FIELDS}
        if "step_action" in known or "title" in known or len(known) >= 2:
            return i
    return None


def _col_index(canon: list[str]) -> dict[str, int]:
    """Map each canonical field to the first column that provides it."""
    idx: dict[str, int] = {}
    for j, field in enumerate(canon):
        idx.setdefault(field, j)
    return idx


def _cell(row: list, idx: dict[str, int], field: str) -> str:
    j = idx.get(field)
    if j is None or j >= len(row):
        return ""
    return str(row[j] if row[j] is not None else "").strip()


def _split_steps(cell: str) -> list[str]:
    """Split a Steps cell into individual step lines."""
    if not cell:
        return []
    parts = re.split(r"[\r\n]+", cell)
    if len(parts) <= 1:
        parts = re.split(r"\s*;\s*", cell)
    if len(parts) <= 1:
        parts = re.split(r"(?=\b\d+[.)]\s)", cell)  # inline "1. .. 2. .."
    steps = []
    for p in parts:
        p = re.sub(r"^\s*(?:\d+[.):\-]\s*|[-*•]\s*)", "", p).strip()
        if p:
            steps.append(p)
    return steps


def _parse_per_case(canon: list[str], body: list[list], warnings: list[str]) -> tuple[list[dict], list[str]]:
    idx = _col_index(canon)
    if "steps" not in idx:
        warnings.append(
            "No 'Steps' column found — add a Steps column with one plain-English "
            "step per line (e.g. 'Tap Login', 'Enter email')."
        )
    cases = []
    for row in body:
        if not any(str(c or "").strip() for c in row):
            continue
        title = _cell(row, idx, "title") or _cell(row, idx, "id")
        if not title:
            continue
        step_texts = _split_steps(_cell(row, idx, "steps"))
        steps = [_map_step(s, warnings) for s in step_texts]
        expected = _cell(row, idx, "expected")
        if expected:
            steps.append({"action": "assert_visible", "target": expected,
                          "value": None, "oracle": None})
        if not steps:
            warnings.append(f"'{title}': no steps found — this test case will be empty.")
        cases.append({
            "title": title,
            "suite": _cell(row, idx, "suite") or "functional",
            "module": _cell(row, idx, "module") or None,
            "priority": coerce_priority(_cell(row, idx, "priority"), 3),
            "steps": steps,
            "rationale": "",
            "setup": _parse_login_state(_cell(row, idx, "login_state") or None),
        })
    return cases, warnings


def _parse_per_step(canon: list[str], body: list[list], warnings: list[str]) -> tuple[list[dict], list[str]]:
    idx = _col_index(canon)
    cases_map: dict[str, dict] = {}
    order: list[str] = []
    for row_num, row in enumerate(body, start=2):
        if not any(str(c or "").strip() for c in row):
            continue
        title = _cell(row, idx, "title") or _cell(row, idx, "id")
        if not title:
            warnings.append(f"Row {row_num}: missing 'title' — skipped")
            continue
        if title not in cases_map:
            cases_map[title] = {
                "title": title,
                "suite": _cell(row, idx, "suite") or "functional",
                "module": _cell(row, idx, "module") or None,
                "priority": coerce_priority(_cell(row, idx, "priority"), 3),
                "steps": [],
                "rationale": "",
                "setup": _parse_login_state(_cell(row, idx, "login_state") or None),
            }
            order.append(title)
        action = (_cell(row, idx, "step_action") or "tap").lower()
        if action not in _VALID_ACTIONS:
            warnings.append(f"Row {row_num}: unknown action '{action}' — using 'tap'")
            action = "tap"
        cases_map[title]["steps"].append({
            "action": action,
            "target": _cell(row, idx, "step_target") or None,
            "value": _cell(row, idx, "step_value") or None,
            "oracle": _cell(row, idx, "oracle") or None,
        })
    return [cases_map[t] for t in order], warnings
