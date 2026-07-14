"""Format dispatcher — route file bytes to the correct parser by extension."""

from __future__ import annotations


def parse_file(filename: str, data: bytes) -> tuple[list[dict], list[str]]:
    """Parse a test case file. Returns (cases, warnings).

    Each case dict has keys: title, suite, steps, priority, rationale.
    Each step dict has keys: action, target, value, oracle.
    All action values are valid StepAction strings.
    Raises ValueError for unrecognised formats.
    """
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "feature":
        from worker_parser.parsers.gherkin import parse_gherkin
        return parse_gherkin(data)
    if ext in ("yaml", "yml"):
        from worker_parser.parsers.yaml_parser import parse_yaml
        return parse_yaml(data)
    if ext == "json":
        from worker_parser.parsers.json_parser import parse_json
        return parse_json(data)
    if ext == "csv":
        from worker_parser.parsers.csv_parser import parse_csv
        return parse_csv(data)
    if ext in ("xlsx", "xls"):
        from worker_parser.parsers.excel_parser import parse_excel
        return parse_excel(data)
    if ext in ("txt", "md"):
        from worker_parser.parsers.nl_parser import parse_nl
        return parse_nl(data)
    raise ValueError(
        f"Unsupported format '.{ext}'. Accepted: .feature .yaml .yml .json .csv .xlsx .xls .txt .md"
    )


def extract_credentials(filename: str, data: bytes) -> dict[str, str]:
    """Global login credentials from an uploaded file. YAML via app.test_credentials;
    xlsx/xls via `credential` rows on a dedicated 'login' sheet. {} otherwise.
    Used at parse time to store per-run login creds (FLUTTER_ENGINE_PLAN.md Phase F2/F3).
    Never raises — an unreadable file simply yields no credentials.
    """
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("yaml", "yml", "json"):  # json is a YAML subset → same app.test_credentials block
        from worker_parser.parsers.yaml_parser import extract_credentials as _yaml_creds
        return _yaml_creds(data)
    if ext in ("xlsx", "xls"):
        from worker_parser.parsers.excel_parser import extract_credentials as _xl_creds
        return _xl_creds(data)
    return {}


def extract_login_recipe(filename: str, data: bytes) -> dict | None:
    """The app.login recipe from an uploaded file. YAML via the app.login block;
    xlsx/xls via a dedicated 'login' sheet. None otherwise.
    See FLUTTER_ENGINE_PLAN.md Phase F3."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("yaml", "yml", "json"):  # json is a YAML subset → same app.login block
        from worker_parser.parsers.yaml_parser import extract_login_recipe as _y
        return _y(data)
    if ext in ("xlsx", "xls"):
        from worker_parser.parsers.excel_parser import extract_login_recipe as _xl
        return _xl(data)
    return None


def _is_login_recipe_case(case: dict) -> bool:
    """A parsed test case that IS the login recipe (universal marker, any format):
    login_state mode 'recipe', or a case whose title/module is exactly 'login'."""
    setup = case.get("setup") or {}
    if setup.get("mode") == "recipe":
        return True
    return any((case.get(k) or "").strip().lower() == "login" for k in ("title", "module"))


def split_login_case(cases: list[dict]) -> tuple[list[dict], dict | None]:
    """Split a parsed case list into (graded_cases, recipe).

    Universal login recipe support for EVERY format: the first case marked as the
    login recipe (see _is_login_recipe_case) is converted to a recipe
    ({steps, success_markers}) and removed from the graded set. Its `assert_visible`
    steps become success_markers; the rest become login steps (values inline).
    Returns (cases_unchanged, None) when there is no login case.
    See FLUTTER_ENGINE_PLAN.md Phase F3.
    """
    recipe: dict | None = None
    graded: list[dict] = []
    for case in cases:
        if recipe is None and _is_login_recipe_case(case):
            steps, markers = [], []
            for s in case.get("steps", []):
                if s.get("action") == "assert_visible" and s.get("target"):
                    markers.append(s["target"])
                else:
                    steps.append(s)
            if steps:
                recipe = {"steps": steps, "success_markers": markers}
                continue  # drop the login case from the graded set
        graded.append(case)
    return graded, recipe
