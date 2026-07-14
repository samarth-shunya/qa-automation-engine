"""Excel (.xlsx/.xls) test case parser.

Reuses the CSV parser, so Excel supports the same two layouts: the simple
one-row-per-test-case sheet (Title / Steps / Expected / Priority / Module) and
the advanced one-row-per-step sheet. Multi-line Steps cells are preserved. Rows
above the header (a sheet title, notes) are skipped by the CSV header detector.
If the first worksheet has no recognisable header, the other sheets are tried.
"""

from __future__ import annotations

import csv
import io

import openpyxl

from worker_parser.parsers.csv_parser import parse_csv

# A worksheet with one of these names holds the app.login recipe (+ credentials),
# not test cases (Phase F3). See _read_login_sheet.
_LOGIN_SHEET_NAMES = {"login", "app", "app.login", "app_login"}


def _sheet_to_csv_bytes(ws) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    for row in ws.iter_rows(values_only=True):
        writer.writerow(["" if v is None else str(v) for v in row])
    return out.getvalue().encode("utf-8")


def parse_excel(data: bytes) -> tuple[list[dict], list[str]]:
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sheets = list(wb.worksheets)
    if not sheets:
        return [], ["Excel file has no worksheets"]

    # Parse every sheet and keep the one with the MOST test cases. Real QA
    # workbooks often lead with a "Test Summary"/dashboard sheet before the
    # actual "Functional Test Cases" sheet, so "first non-empty" isn't enough.
    best: tuple[list[dict], list[str]] | None = None
    last_warnings: list[str] = ["Excel file is empty"]
    for ws in sheets:
        if (ws.title or "").strip().lower() in _LOGIN_SHEET_NAMES:
            continue  # the login recipe sheet is not a test-case sheet
        cases, warnings = parse_csv(_sheet_to_csv_bytes(ws))
        if cases and (best is None or len(cases) > len(best[0])):
            best = (cases, warnings)
        if not cases:
            last_warnings = warnings
    if best is not None:
        return best
    return [], last_warnings


_TRUE_WORDS = {"1", "true", "yes", "y", "x", "optional"}


def _read_login_sheet(data: bytes) -> tuple[dict | None, dict]:
    """Read a dedicated 'login' worksheet into (recipe, credentials).

    Layout — one table with columns action/target/value/optional:
      credential | mobile       | 9555608522 |
      credential | otp          | 1234       |
      success    | Dukaan       |            |
      tap        | English      |            | yes
      input      | mobile       |            |
    `credential` rows → credentials; `success`/`success_marker` rows →
    success_markers; every other row → a recipe step (blank `input` values are
    filled from the credentials). Returns (None, {}) when there is no login sheet.
    See FLUTTER_ENGINE_PLAN.md Phase F3.
    """
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        return None, {}
    ws = next((s for s in wb.worksheets
               if (s.title or "").strip().lower() in _LOGIN_SHEET_NAMES), None)
    if ws is None:
        return None, {}
    rows = [[("" if v is None else str(v)).strip() for v in r]
            for r in ws.iter_rows(values_only=True)]

    cols: dict[str, int] | None = None
    header_at = 0
    for i, r in enumerate(rows):
        low = [c.lower() for c in r]
        if "action" in low and "target" in low:
            cols = {c.lower(): j for j, c in enumerate(r) if c}
            header_at = i
            break
    if cols is None:
        return None, {}

    def cell(r: list, name: str) -> str:
        j = cols.get(name)
        return r[j].strip() if (j is not None and j < len(r)) else ""

    creds: dict[str, str] = {}
    markers: list[str] = []
    steps: list[dict] = []
    for r in rows[header_at + 1:]:
        if not any(r):
            continue
        action = cell(r, "action").lower()
        target = cell(r, "target")
        value = cell(r, "value")
        optional = cell(r, "optional").lower() in _TRUE_WORDS
        if action == "credential":
            if target:
                creds[target.lower()] = value
        elif action in ("success", "success_marker"):
            if target:
                markers.append(target)
        elif action:
            steps.append({"action": action, "target": target or None,
                          "value": value or None, "oracle": None, "optional": optional})

    if not steps:
        return None, creds
    # Inject credentials into input steps that left `value` blank (same as YAML).
    from worker_parser.parsers.yaml_parser import _inject_test_data
    steps = _inject_test_data(steps, [], creds)
    return {"steps": steps, "success_markers": markers}, creds


def extract_login_recipe(data: bytes) -> dict | None:
    """The app.login recipe from a workbook's 'login' sheet (Phase F3)."""
    recipe, _ = _read_login_sheet(data)
    return recipe


def extract_credentials(data: bytes) -> dict:
    """Login credentials from a workbook's 'login' sheet (Phase F3)."""
    _, creds = _read_login_sheet(data)
    return creds
