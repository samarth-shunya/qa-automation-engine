"""YAML test case parser.

Supported schemas:

  Standard (our native format):
    test_cases:
      - title: Login
        suite: smoke
        steps:
          - action: tap
            target: Login button

  Alternative key names:
    - "cases" instead of "test_cases"
    - "scenario" instead of "title"
    - steps as plain strings ("Tap Login button")
    - priority as string ("Critical", "High", "Medium", "Low")

  Module-grouped format (e.g. exported QA sheets):
    suite:
      modules:
        - name: Login & OTP
          test_cases:
            - id: LOG-001
              scenario: Login with valid mobile
              steps:
                - Enter mobile number
                - Tap Send OTP

  Top-level list also accepted (no wrapper key).
"""

from __future__ import annotations

import re

import yaml

from worker_parser.parsers.gherkin import _map_step as _map_string_step

_PRIORITY_MAP = {
    "critical": 1, "blocker": 1, "highest": 1, "urgent": 1, "p0": 1, "p1": 2,
    "high": 2, "major": 2, "medium": 3, "med": 3, "normal": 3, "moderate": 3,
    "p2": 3, "low": 4, "minor": 4, "p3": 4, "lowest": 5, "trivial": 5, "p4": 5,
}


def coerce_priority(raw, default: int = 3) -> int:
    """Turn any priority value into an int 1..5. Accepts ints, numeric strings,
    words ('High', 'Medium'), and mixed labels ('P1', '2 - High'). Forgiving by
    design so no format ever fails just because priority isn't a bare number."""
    if raw is None or isinstance(raw, bool):
        return default
    if isinstance(raw, (int, float)):
        return int(raw) or default
    s = str(raw).strip().lower()
    if not s:
        return default
    if s in _PRIORITY_MAP:
        return _PRIORITY_MAP[s]
    m = re.search(r"\d+", s)
    if m:
        return int(m.group())
    for word, num in _PRIORITY_MAP.items():
        if word in s:
            return num
    return default


def _creds_from_obj(obj) -> dict[str, str]:
    """Global test credentials from a parsed YAML object (app.test_credentials,
    e.g. {mobile, otp}), lower-cased. Empty dict if absent/malformed."""
    if isinstance(obj, dict) and isinstance(obj.get("app"), dict):
        raw_creds = obj["app"].get("test_credentials") or {}
        if isinstance(raw_creds, dict):
            return {str(k).lower(): str(v) for k, v in raw_creds.items()}
    return {}


def extract_credentials(data: bytes) -> dict[str, str]:
    """Just the global login credentials from a YAML file, without parsing cases.

    Used at parse time to store per-run login creds so the dynamic worker's login
    flow can use the uploaded account instead of the deployment default
    (FLUTTER_ENGINE_PLAN.md Phase F2). Returns {} on any parse error or if absent.
    """
    try:
        obj = yaml.safe_load(data.decode("utf-8", errors="replace"))
    except yaml.YAMLError:
        return {}
    return _creds_from_obj(obj)


def extract_login_recipe(data: bytes) -> dict | None:
    """The app.login recipe from a YAML file: {"steps": [...], "success_markers":
    [...]}, with test_credentials injected into its input steps (reusing F2's
    _inject_test_data). None if absent or malformed. See FLUTTER_ENGINE_PLAN.md
    Phase F3."""
    try:
        obj = yaml.safe_load(data.decode("utf-8", errors="replace"))
    except yaml.YAMLError:
        return None
    if not (isinstance(obj, dict) and isinstance(obj.get("app"), dict)):
        return None
    login = obj["app"].get("login")
    if not isinstance(login, dict):
        return None
    steps = _parse_steps(login.get("steps") or [], "app.login", [])
    steps = _inject_test_data(steps, [], _creds_from_obj(obj))
    if not steps:
        return None
    markers = login.get("success_markers") or []
    if isinstance(markers, str):
        markers = [markers]
    return {"steps": steps, "success_markers": [str(m) for m in markers]}


# fresh/current/auto = per-test pre-state; recipe = this case IS the login recipe
# (universal, all formats — its steps become the login flow, excluded from grading).
_VALID_LOGIN_MODES = {"auto", "fresh", "current", "recipe"}


def _parse_login_state(raw) -> dict | None:
    """Normalise a per-test login_state to {"mode": ...} or None (== 'auto').

    Accepts a mapping (YAML/JSON: ``{mode: fresh}``) or a plain string (a tabular
    ``login_state`` cell: ``fresh``). Unknown/empty/auto → None.
    See FLUTTER_ENGINE_PLAN.md Phase F3."""
    if isinstance(raw, dict):
        mode = str(raw.get("mode", "auto")).lower().strip()
    elif isinstance(raw, str):
        mode = raw.lower().strip()
    else:
        return None
    if mode not in _VALID_LOGIN_MODES or mode == "auto":
        return None
    return {"mode": mode}


def parse_yaml(data: bytes) -> tuple[list[dict], list[str]]:
    obj = yaml.safe_load(data.decode("utf-8", errors="replace"))
    warnings: list[str] = []

    # Extract global test credentials (e.g. app.test_credentials.mobile / .otp)
    global_creds = _creds_from_obj(obj)

    if isinstance(obj, list):
        raw_cases = obj
    elif isinstance(obj, dict):
        if "test_cases" in obj:
            raw_cases = obj["test_cases"]
        elif "cases" in obj:
            raw_cases = obj["cases"]
        elif isinstance(obj.get("suite"), dict) and "modules" in obj["suite"]:
            # Module-grouped format: suite.modules[].test_cases[]
            raw_cases = []
            for module in obj["suite"].get("modules", []):
                module_name = module.get("name", "functional")
                module_suite = _slugify(module_name)
                for tc in module.get("test_cases", []):
                    tc = dict(tc)
                    tc.setdefault("suite", module_suite)
                    tc.setdefault("module", module_name)  # human-readable group
                    raw_cases.append(tc)
        else:
            return [], ["YAML must have a 'test_cases', 'cases', or 'suite.modules' key"]
    else:
        return [], ["YAML root must be a list or a mapping"]

    cases = []
    for i, raw in enumerate(raw_cases):
        if not isinstance(raw, dict):
            warnings.append(f"Skipping non-dict item at index {i}")
            continue
        title = str(raw.get("title") or raw.get("scenario") or f"Test case {i + 1}").strip()
        suite = str(raw.get("suite", "functional")).strip()
        priority = coerce_priority(raw.get("priority"), 3)
        steps = _parse_steps(raw.get("steps", []), title, warnings)
        steps = _inject_test_data(steps, raw.get("test_data") or [], global_creds)
        cases.append({"title": title, "suite": suite, "steps": steps,
                      "priority": priority, "rationale": "",
                      "module": raw.get("module"),
                      "setup": _parse_login_state(raw.get("login_state"))})

    return cases, warnings


def _parse_test_data(test_data: list) -> tuple[dict[str, str], list[str]]:
    """Parse test_data list into (keyword_dict, positional_list).

    'Mobile: 9555608522' → keyword_dict={'mobile': '9555608522'}, positional=['9555608522']
    '955560852'          → positional=['955560852']
    """
    keyword: dict[str, str] = {}
    positional: list[str] = []
    for item in test_data:
        s = str(item).strip()
        m = re.match(r"^([A-Za-z][A-Za-z0-9 ]{0,20}):\s*(.+)$", s)
        if m:
            key = m.group(1).strip().lower()
            val = m.group(2).strip()
            keyword[key] = val
            positional.append(val)
        else:
            positional.append(s)
    return keyword, positional


def _inject_test_data(
    steps: list[dict],
    test_data: list,
    global_creds: dict[str, str],
) -> list[dict]:
    """Fill value=None on input steps using test_data and global credentials."""
    keyword, positional = _parse_test_data(test_data)
    # Global creds act as a fallback; per-case test_data takes priority
    merged = {**global_creds, **keyword}

    pos_idx = 0
    result = []
    for step in steps:
        if step["action"] == "input" and step.get("value") is None:
            target_lower = (step.get("target") or "").lower()
            injected: str | None = None
            # Keyword match: target contains a known key or vice-versa
            for key, val in merged.items():
                if key in target_lower or target_lower in key:
                    injected = val
                    break
            # Positional fallback
            if injected is None and pos_idx < len(positional):
                injected = positional[pos_idx]
                pos_idx += 1
            if injected is not None:
                step = {**step, "value": injected}
        result.append(step)
    return result


def _parse_steps(raw_steps: list, title: str, warnings: list[str]) -> list[dict]:
    steps = []
    for s in (raw_steps or []):
        if isinstance(s, str):
            # Plain string step — use Gherkin heuristic mapper
            steps.append(_map_string_step(s.strip(), warnings))
        elif isinstance(s, dict):
            action = str(s.get("action", "tap")).lower().strip()
            if action not in _VALID_ACTIONS:
                warnings.append(f"[{title}] Unknown action '{action}' — using 'tap'")
                action = "tap"
            steps.append({
                "action": action,
                "target": s.get("target"),
                "value": str(s["value"]) if s.get("value") is not None else None,
                "oracle": s.get("oracle"),
                "optional": bool(s.get("optional", False)),
            })
    return steps


def _slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "functional"


_VALID_ACTIONS = {"launch", "tap", "input", "swipe", "back", "wait",
                  "assert_visible", "scroll"}
