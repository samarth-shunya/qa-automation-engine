"""Unit tests for worker_parser format parsers."""

from __future__ import annotations

import json

import pytest
import yaml

from worker_parser.parsers import extract_credentials, extract_login_recipe, parse_file


# ─── Gherkin ─────────────────────────────────────────────────────────────────

GHERKIN_FEATURE = b"""
Feature: Login

  Scenario: Login with valid credentials
    Given the app is open
    When I tap on "Login button"
    And I enter "test@example.com" in "Email field"
    Then I should see "Home screen"

  Scenario: Login with wrong password
    Given the app is open
    When I tap on "Login button"
    And I enter "bad" in "Password field"
    Then I should see "Error message"
"""

def test_gherkin_case_count():
    cases, warns = parse_file("suite.feature", GHERKIN_FEATURE)
    assert len(cases) == 2

def test_gherkin_titles():
    cases, _ = parse_file("suite.feature", GHERKIN_FEATURE)
    assert cases[0]["title"] == "Login with valid credentials"
    assert cases[1]["title"] == "Login with wrong password"

def test_gherkin_step_actions():
    cases, _ = parse_file("suite.feature", GHERKIN_FEATURE)
    actions = [s["action"] for s in cases[0]["steps"]]
    assert "tap" in actions
    assert "input" in actions
    assert "assert_visible" in actions


# ─── YAML ────────────────────────────────────────────────────────────────────

YAML_DATA = yaml.dump({"test_cases": [
    {"title": "Check home", "suite": "smoke", "steps": [
        {"action": "launch", "target": None},
        {"action": "assert_visible", "target": "Home"},
    ]},
    {"title": "Tap settings", "suite": "functional", "steps": [
        {"action": "tap", "target": "Settings"},
    ]},
]}).encode()

def test_yaml_case_count():
    cases, warns = parse_file("tests.yaml", YAML_DATA)
    assert len(cases) == 2, warns

def test_yaml_suites():
    cases, _ = parse_file("tests.yaml", YAML_DATA)
    assert cases[0]["suite"] == "smoke"
    assert cases[1]["suite"] == "functional"

def test_yaml_list_root():
    data = yaml.dump([{"title": "T1", "steps": [{"action": "tap", "target": "X"}]}]).encode()
    cases, _ = parse_file("t.yml", data)
    assert len(cases) == 1


def test_login_state_fresh_carried_onto_case():
    data = yaml.dump({"test_cases": [
        {"title": "Wrong OTP", "login_state": {"mode": "fresh"},
         "steps": [{"action": "input", "target": "otp", "value": "0000"}]},
    ]}).encode()
    cases, _ = parse_file("t.yaml", data)
    assert cases[0]["setup"] == {"mode": "fresh"}


def test_login_state_absent_is_none():
    cases, _ = parse_file("t.yaml", YAML_DATA)
    assert cases[0]["setup"] is None


def test_login_state_auto_normalized_to_none():
    data = yaml.dump({"test_cases": [
        {"title": "X", "login_state": {"mode": "auto"},
         "steps": [{"action": "launch"}]},
    ]}).encode()
    cases, _ = parse_file("t.yaml", data)
    assert cases[0]["setup"] is None  # auto is the default → store nothing


def test_login_state_unknown_mode_falls_back_to_none():
    data = yaml.dump({"test_cases": [
        {"title": "X", "login_state": {"mode": "bogus"},
         "steps": [{"action": "launch"}]},
    ]}).encode()
    cases, _ = parse_file("t.yaml", data)
    assert cases[0]["setup"] is None


# ─── JSON ────────────────────────────────────────────────────────────────────

JSON_DATA = json.dumps({"test_cases": [
    {"title": "Open app", "suite": "smoke", "steps": [{"action": "launch"}]},
]}).encode()

def test_json_case_count():
    cases, warns = parse_file("tests.json", JSON_DATA)
    assert len(cases) == 1, warns

def test_json_array_root():
    data = json.dumps([{"title": "T1", "steps": [{"action": "tap", "target": "X"}]}]).encode()
    cases, _ = parse_file("t.json", data)
    assert len(cases) == 1


# ─── CSV ─────────────────────────────────────────────────────────────────────

CSV_DATA = b"""title,suite,step_action,step_target,step_value
Login test,smoke,tap,Login button,
Login test,smoke,input,Email field,user@test.com
Login test,smoke,assert_visible,Home screen,
Settings test,functional,tap,Settings,
"""

def test_csv_case_count():
    cases, warns = parse_file("cases.csv", CSV_DATA)
    assert len(cases) == 2, warns

def test_csv_step_grouping():
    cases, _ = parse_file("cases.csv", CSV_DATA)
    assert len(cases[0]["steps"]) == 3
    assert cases[0]["steps"][1]["action"] == "input"
    assert cases[0]["steps"][1]["value"] == "user@test.com"


# ─── Unknown format ───────────────────────────────────────────────────────────

def test_unknown_format_raises():
    with pytest.raises(ValueError, match="Unsupported format"):
        parse_file("tests.xml", b"<xml/>")


# ─── Phase F2: per-run login credentials from app.test_credentials ────────────

def test_extract_credentials_from_yaml():
    data = yaml.dump({
        "app": {"test_credentials": {"mobile": "9998887777", "otp": "4321"}},
        "test_cases": [{"title": "T", "steps": [{"action": "launch"}]}],
    }).encode()
    creds = extract_credentials("tests.yaml", data)
    assert creds == {"mobile": "9998887777", "otp": "4321"}


def test_extract_credentials_yaml_without_creds():
    assert extract_credentials("tests.yaml", YAML_DATA) == {}


def test_extract_credentials_non_yaml_returns_empty():
    # Only YAML carries app-level credentials today.
    assert extract_credentials("cases.csv", CSV_DATA) == {}
    assert extract_credentials("tests.json", JSON_DATA) == {}


def test_extract_credentials_bad_yaml_returns_empty():
    assert extract_credentials("tests.yaml", b"::: not valid yaml :::") == {}


# ─── Phase F3: login recipe extraction ────────────────────────────────────────

def test_extract_login_recipe_basic():
    data = yaml.dump({
        "app": {
            "test_credentials": {"mobile": "9998887777", "otp": "4321"},
            "login": {
                "success_markers": ["My Subscription"],
                "steps": [
                    {"action": "tap", "target": "English", "optional": True},
                    {"action": "input", "target": "mobile"},
                    {"action": "tap", "target": "Send OTP"},
                    {"action": "input", "target": "otp"},
                ],
            },
        },
        "test_cases": [{"title": "T", "steps": [{"action": "launch"}]}],
    }).encode()
    recipe = extract_login_recipe("tests.yaml", data)
    assert recipe["success_markers"] == ["My Subscription"]
    by_target = {s["target"]: s for s in recipe["steps"]}
    assert by_target["mobile"]["value"] == "9998887777"
    assert by_target["otp"]["value"] == "4321"
    assert by_target["English"]["optional"] is True
    assert by_target["Send OTP"]["optional"] is False


def test_extract_login_recipe_absent_returns_none():
    assert extract_login_recipe("tests.yaml", YAML_DATA) is None


def test_extract_login_recipe_non_yaml_returns_none():
    assert extract_login_recipe("cases.csv", CSV_DATA) is None


def test_extract_login_recipe_bad_yaml_returns_none():
    assert extract_login_recipe("tests.yaml", b"::: not valid :::") is None


# ─── Phase F3 multi-format: CSV login_state column + Excel login sheet ─────────

CSV_LOGIN_STATE = b"""title,steps,expected,login_state
Wrong OTP,Enter wrong OTP,Invalid OTP,fresh
Home loads,Assert home,Dukaan,auto
Logout works,Tap logout,Login screen,current
"""


def test_csv_login_state_column():
    cases, _ = parse_file("t.csv", CSV_LOGIN_STATE)
    by_title = {c["title"]: c for c in cases}
    assert by_title["Wrong OTP"]["setup"] == {"mode": "fresh"}
    assert by_title["Logout works"]["setup"] == {"mode": "current"}
    assert by_title["Home loads"]["setup"] is None   # auto → None


def _make_xlsx(sheets: dict) -> bytes:
    import io as _io
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(title=name)
        for r in rows:
            ws.append(r)
    buf = _io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_XLSX_WITH_LOGIN = {
    "login": [
        ["action", "target", "value", "optional"],
        ["credential", "mobile", "9555608522", ""],
        ["credential", "otp", "1234", ""],
        ["success", "Dukaan", "", ""],
        ["success", "Chikitsalaya", "", ""],
        ["tap", "English", "", "yes"],
        ["input", "mobile", "", ""],
        ["tap", "Send OTP", "", ""],
        ["input", "otp", "", ""],
    ],
    "Tests": [
        ["title", "steps", "expected", "login_state"],
        ["Home loads", "Assert home", "Dukaan", "auto"],
        ["Wrong OTP", "Enter wrong OTP", "Invalid OTP", "fresh"],
    ],
}


def test_excel_login_sheet_recipe_and_creds():
    data = _make_xlsx(_XLSX_WITH_LOGIN)
    recipe = extract_login_recipe("suite.xlsx", data)
    assert recipe["success_markers"] == ["Dukaan", "Chikitsalaya"]
    by_t = {s["target"]: s for s in recipe["steps"]}
    assert by_t["mobile"]["value"] == "9555608522"   # injected from credential rows
    assert by_t["otp"]["value"] == "1234"
    assert by_t["English"]["optional"] is True
    assert by_t["Send OTP"]["optional"] is False
    assert extract_credentials("suite.xlsx", data) == {"mobile": "9555608522", "otp": "1234"}


def test_excel_test_sheet_excludes_login_and_reads_login_state():
    data = _make_xlsx(_XLSX_WITH_LOGIN)
    cases, _ = parse_file("suite.xlsx", data)
    by_title = {c["title"]: c for c in cases}
    assert set(by_title) == {"Home loads", "Wrong OTP"}   # 'login' sheet not parsed as tests
    assert by_title["Wrong OTP"]["setup"] == {"mode": "fresh"}
    assert by_title["Home loads"]["setup"] is None


def test_excel_without_login_sheet_returns_none():
    data = _make_xlsx({"Tests": [["title", "steps"], ["T", "Tap X"]]})
    assert extract_login_recipe("suite.xlsx", data) is None
    assert extract_credentials("suite.xlsx", data) == {}


# ─── Phase F3 all-formats: json block + universal login-case + gherkin tags ────

def test_json_login_recipe_and_state():
    data = json.dumps({
        "app": {"test_credentials": {"mobile": "9998887777", "otp": "4321"},
                "login": {"success_markers": ["Home"],
                          "steps": [{"action": "input", "target": "mobile"},
                                    {"action": "input", "target": "otp"}]}},
        "test_cases": [{"title": "Wrong OTP", "login_state": {"mode": "fresh"},
                        "steps": [{"action": "tap", "target": "X"}]}],
    }).encode()
    recipe = extract_login_recipe("t.json", data)
    by_t = {s["target"]: s for s in recipe["steps"]}
    assert by_t["mobile"]["value"] == "9998887777"     # injected
    assert recipe["success_markers"] == ["Home"]
    assert extract_credentials("t.json", data) == {"mobile": "9998887777", "otp": "4321"}
    cases, _ = parse_file("t.json", data)
    assert cases[0]["setup"] == {"mode": "fresh"}


def test_split_login_case_by_mode_recipe():
    from worker_parser.parsers import split_login_case
    cases = [
        {"title": "Login", "setup": {"mode": "recipe"},
         "steps": [{"action": "tap", "target": "English"},
                   {"action": "input", "target": "mobile", "value": "999"},
                   {"action": "assert_visible", "target": "Home"}]},
        {"title": "Real test", "steps": [{"action": "tap", "target": "X"}]},
    ]
    graded, recipe = split_login_case(cases)
    assert [c["title"] for c in graded] == ["Real test"]
    assert recipe["success_markers"] == ["Home"]
    assert len(recipe["steps"]) == 2   # assert_visible pulled out to a marker


def test_split_login_case_exact_title_only():
    from worker_parser.parsers import split_login_case
    cases = [
        {"title": "login", "steps": [{"action": "tap", "target": "A"}]},
        {"title": "Login with valid credentials",   # NOT exactly 'login' → stays graded
         "steps": [{"action": "tap", "target": "B"}]},
    ]
    graded, recipe = split_login_case(cases)
    assert [c["title"] for c in graded] == ["Login with valid credentials"]
    assert recipe is not None


def test_split_login_case_none():
    from worker_parser.parsers import split_login_case
    graded, recipe = split_login_case([{"title": "T", "steps": [{"action": "tap", "target": "X"}]}])
    assert recipe is None and len(graded) == 1


def test_gherkin_login_state_tag():
    feature = b"""Feature: Login
@fresh
Scenario: Wrong OTP
  When I enter "0000" in "otp"
  Then I should see "Invalid OTP"

Scenario: Normal
  Then I should see "Home"
"""
    cases, _ = parse_file("t.feature", feature)
    by_title = {c["title"]: c for c in cases}
    assert by_title["Wrong OTP"]["setup"] == {"mode": "fresh"}
    assert by_title["Normal"].get("setup") is None


def test_gherkin_login_recipe_via_split():
    from worker_parser.parsers import split_login_case
    feature = b"""Feature: App
@recipe
Scenario: login
  When I tap on "English"
  And I enter "9555608522" in "mobile"
  And I tap on "Send OTP"
  Then I should see "Home"
"""
    cases, _ = parse_file("t.feature", feature)
    graded, recipe = split_login_case(cases)
    assert graded == []   # only the login scenario
    assert recipe["success_markers"] == ["Home"]
    by_t = {s.get("target"): s for s in recipe["steps"]}
    assert by_t["mobile"]["value"] == "9555608522"


def test_csv_login_case_via_split():
    from worker_parser.parsers import split_login_case
    data = b"""title,steps,expected,login_state
login,Tap English,Home,recipe
Real,Do thing,Result,
"""
    cases, _ = parse_file("t.csv", data)
    graded, recipe = split_login_case(cases)
    assert [c["title"] for c in graded] == ["Real"]
    assert recipe["success_markers"] == ["Home"]
