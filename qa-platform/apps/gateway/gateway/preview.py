"""Lightweight test-case file preview — counts cases and extracts titles.

No full step parsing; just enough to show the user a summary before they commit
to a run (the heavy parse happens in worker_parser). It must, however, AGREE
with worker_parser on which rows/sheets are test cases — so the tabular
(CSV/Excel) detection here mirrors worker_parser/parsers/csv_parser.py:
header-row detection, column aliases, and "pick the sheet with the most cases".
"""

from __future__ import annotations

import csv
import io
import json
import re

# header text (lowercased/stripped) → canonical field. Mirror of csv_parser._ALIASES.
_ALIASES = {
    # title
    "title": "title", "name": "title", "test case": "title", "testcase": "title",
    "test case name": "title", "test_case": "title", "test case title": "title",
    "scenario": "title", "test scenario": "title", "case": "title", "summary": "title",
    "test name": "title", "use case": "title",
    "feature / scenario": "title", "feature/scenario": "title",
    "scenario / feature": "title", "feature scenario": "title",
    "test case description": "title", "test case scenario": "title",
    # id (title fallback)
    "id": "id", "test case id": "id", "tc id": "id", "case id": "id", "test id": "id",
    "testcase id": "id", "s.no": "id", "sr no": "id", "sr. no.": "id", "s no": "id",
    "sno": "id", "#": "id",
    # steps
    "steps": "steps", "step": "steps", "test steps": "steps", "teststeps": "steps",
    "description": "steps", "test description": "steps", "instructions": "steps",
    # expected
    "expected": "expected", "expected result": "expected", "expected_result": "expected",
    "expected results": "expected", "expected outcome": "expected", "result": "expected",
    # meta
    "priority": "priority", "severity": "priority", "prio": "priority",
    "suite": "suite", "type": "suite", "category": "suite",
    "module": "module", "feature": "module", "group": "module", "section": "module",
    # per-step layout
    "step_action": "step_action", "step action": "step_action",
    "step_target": "step_target", "step target": "step_target",
    "step_value": "step_value", "step value": "step_value",
}
_KNOWN = {"title", "id", "steps", "expected", "priority", "module", "suite",
          "step_action", "step_target", "step_value"}

_EMPTY = {"test_case_count": 0, "suite_names": [], "sample_titles": [], "warnings": []}


def preview_bytes(filename: str, data: bytes) -> dict:
    """Return {test_case_count, suite_names, sample_titles, warnings}."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    try:
        if ext == "feature":
            return _preview_gherkin(data)
        if ext in ("yaml", "yml"):
            return _preview_yaml(data)
        if ext == "json":
            return _preview_json(data)
        if ext == "csv":
            return _preview_csv(data)
        if ext in ("xlsx", "xls"):
            return _preview_excel(data)
        if ext in ("txt", "md"):
            return _preview_nl(data)
    except Exception as exc:
        return {"test_case_count": 0, "suite_names": [], "sample_titles": [],
                "warnings": [f"Could not preview file: {exc}"]}
    supported = ".feature .yaml .json .csv .xlsx .txt .md"
    return {"test_case_count": 0, "suite_names": [], "sample_titles": [],
            "warnings": [f"Unknown format '.{ext}' — supported: {supported}"]}


# ─── tabular (CSV / Excel) — shared with the real parser ─────────────────────

def _canon(row) -> list[str]:
    return [_ALIASES.get(str(c or "").strip().lower(), "") for c in row]


def _find_header(rows: list) -> int | None:
    for i, row in enumerate(rows[:20]):
        known = {f for f in _canon(row) if f in _KNOWN}
        if "step_action" in known or "title" in known or len(known) >= 2:
            return i
    return None


def _summarize_rows(rows: list) -> dict:
    hi = _find_header(rows)
    if hi is None:
        return dict(_EMPTY)
    canon = _canon(rows[hi])
    idx: dict[str, int] = {}
    for j, f in enumerate(canon):
        idx.setdefault(f, j)

    def cell(row, field: str) -> str:
        j = idx.get(field)
        if j is None or j >= len(row) or row[j] is None:
            return ""
        return str(row[j]).strip()

    per_step = "step_action" in canon
    titles: list[str] = []
    seen: set[str] = set()
    suites: list[str] = []
    for row in rows[hi + 1:]:
        if not any(str(c or "").strip() for c in row):
            continue
        t = cell(row, "title") or cell(row, "id")
        if not t:
            continue
        grp = cell(row, "module") or cell(row, "suite")
        if grp and grp not in suites:
            suites.append(grp)
        if per_step:
            if t not in seen:
                seen.add(t)
                titles.append(t)
        else:
            titles.append(t)
    return {"test_case_count": len(titles), "suite_names": suites[:10],
            "sample_titles": titles[:3], "warnings": []}


def _preview_csv(data: bytes) -> dict:
    text = data.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    return _summarize_rows(rows)


def _preview_excel(data: bytes) -> dict:
    try:
        import openpyxl
    except ImportError:
        return {"test_case_count": 0, "suite_names": [], "sample_titles": [],
                "warnings": ["openpyxl not installed — Excel preview unavailable"]}
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    best: dict | None = None
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        summary = _summarize_rows(rows)
        if summary["test_case_count"] and (
            best is None or summary["test_case_count"] > best["test_case_count"]
        ):
            best = summary
    return best or dict(_EMPTY)


# ─── other formats ───────────────────────────────────────────────────────────

def _preview_gherkin(data: bytes) -> dict:
    text = data.decode("utf-8", errors="replace")
    scenarios = re.findall(r"^\s*Scenario(?:\s+Outline)?:\s*(.+)$", text, re.MULTILINE)
    suites = re.findall(r"^\s*Feature:\s*(.+)$", text, re.MULTILINE)
    return {
        "test_case_count": len(scenarios),
        "suite_names": [s.strip() for s in suites],
        "sample_titles": [s.strip() for s in scenarios[:3]],
        "warnings": [],
    }


def _preview_yaml(data: bytes) -> dict:
    import yaml  # PyYAML — available in gateway env
    obj = yaml.safe_load(data.decode("utf-8", errors="replace"))
    if isinstance(obj, list):
        cases = obj
    elif isinstance(obj, dict):
        if "test_cases" in obj:
            cases = obj["test_cases"]
        elif "cases" in obj:
            cases = obj["cases"]
        elif isinstance(obj.get("suite"), dict) and "modules" in obj["suite"]:
            cases = []
            for module in obj["suite"].get("modules", []):
                suite_name = module.get("name", "")
                for tc in module.get("test_cases", []):
                    if isinstance(tc, dict):
                        tc = dict(tc)
                        tc.setdefault("suite", suite_name)
                        tc.setdefault("title", tc.get("scenario", ""))
                        cases.append(tc)
        else:
            cases = []
    else:
        cases = []
    titles = [c.get("title") or c.get("scenario") or "" for c in cases[:3] if isinstance(c, dict)]
    suites = list({c.get("module") or c.get("suite", "") for c in cases
                   if isinstance(c, dict) and (c.get("module") or c.get("suite"))})
    return {"test_case_count": len(cases), "suite_names": suites,
            "sample_titles": [t for t in titles if t], "warnings": []}


def _preview_json(data: bytes) -> dict:
    # JSON is a subset of YAML — reuse the YAML previewer so module-grouped and
    # alt-key JSON count the same way the real parser does.
    return _preview_yaml(data)


def _preview_nl(data: bytes) -> dict:
    text = data.decode("utf-8", errors="replace").strip()
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    titles = []
    for block in blocks[:3]:
        first_line = block.splitlines()[0].strip()
        titles.append(first_line[:80])
    return {"test_case_count": len(blocks), "suite_names": [],
            "sample_titles": titles,
            "warnings": ["Plain-English files use AI parsing — the final count may differ"]}
