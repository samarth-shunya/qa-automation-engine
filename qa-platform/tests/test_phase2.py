"""Unit tests for Phase 2 features (no device required).

Covers:
- selfheal/a11y: UIAutomator XML parsing + bounds-to-center calculation
- selfheal/ocr: Tesseract TSV output parsing
- selfheal/vision: coordinate JSON extraction from LLM text
- chaos_runner: finding tagging, scenario output structure
- tasks: _run_step_with_selfheal logic (mocked ADB + Maestro)
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from worker_dynamic.chaos_runner import _tag
from worker_dynamic.selfheal import a11y, ocr, vision

# ── a11y: UIAutomator XML parsing ─────────────────────────────────────────────

HIERARCHY_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout"
        bounds="[0,0][1080,2400]">
    <node index="0" text="Login" resource-id="com.example.app:id/btn_login"
          content-desc="" class="android.widget.Button"
          bounds="[200,800][880,920]" />
    <node index="1" text="Sign Up" resource-id="com.example.app:id/btn_signup"
          content-desc="" class="android.widget.Button"
          bounds="[200,960][880,1080]" />
    <node index="2" text="" resource-id=""
          content-desc="Search icon" class="android.widget.ImageView"
          bounds="[950,50][1080,180]" />
  </node>
</hierarchy>
"""

HIERARCHY_EMPTY = '<?xml version="1.0" encoding="UTF-8"?><hierarchy rotation="0"></hierarchy>'


def test_a11y_exact_text_match():
    coords = a11y.find_element(HIERARCHY_XML, "Login")
    assert coords is not None
    x, y = coords
    # bounds [200,800][880,920] → center (540, 860)
    assert x == 540
    assert y == 860


def test_a11y_content_desc_match():
    coords = a11y.find_element(HIERARCHY_XML, "Search icon")
    assert coords is not None
    x, y = coords
    # bounds [950,50][1080,180] → center (1015, 115)
    assert x == 1015
    assert y == 115


def test_a11y_fuzzy_substring():
    coords = a11y.find_element(HIERARCHY_XML, "Sign")
    assert coords is not None  # "Sign Up" contains "Sign"


def test_a11y_no_match():
    coords = a11y.find_element(HIERARCHY_XML, "Nonexistent Button")
    assert coords is None


def test_a11y_empty_hierarchy():
    coords = a11y.find_element(HIERARCHY_EMPTY, "Login")
    assert coords is None


def test_a11y_empty_string():
    coords = a11y.find_element("", "Login")
    assert coords is None


def test_a11y_malformed_xml():
    coords = a11y.find_element("<not valid xml", "Login")
    assert coords is None


def test_a11y_bounds_center():
    from worker_dynamic.selfheal.a11y import _bounds_center
    assert _bounds_center("[0,0][100,200]") == (50, 100)
    assert _bounds_center("[200,800][880,920]") == (540, 860)
    assert _bounds_center("bad") is None
    assert _bounds_center("") is None


# ── ocr: Tesseract TSV parsing ────────────────────────────────────────────────

TESSERACT_TSV = """\
level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext
5\t1\t1\t1\t1\t1\t100\t200\t80\t30\t95\tLogin
5\t1\t1\t1\t2\t1\t200\t300\t120\t30\t88\tPassword
5\t1\t1\t1\t3\t1\t300\t400\t60\t30\t10\tNoise
5\t1\t1\t1\t4\t1\t400\t500\t90\t30\t-1\t
"""


def test_ocr_parse_tsv_exact():
    from worker_dynamic.selfheal.ocr import _parse_tsv
    coords = _parse_tsv(TESSERACT_TSV, "Login")
    assert coords is not None
    # left=100, top=200, width=80, height=30 → center (140, 215)
    assert coords == (140, 215)


def test_ocr_parse_tsv_case_insensitive():
    from worker_dynamic.selfheal.ocr import _parse_tsv
    coords = _parse_tsv(TESSERACT_TSV, "login")
    assert coords is not None


def test_ocr_parse_tsv_low_confidence_skipped():
    from worker_dynamic.selfheal.ocr import _parse_tsv
    coords = _parse_tsv(TESSERACT_TSV, "Noise")  # conf=10, below threshold
    assert coords is None


def test_ocr_parse_tsv_empty_text_skipped():
    from worker_dynamic.selfheal.ocr import _parse_tsv
    coords = _parse_tsv(TESSERACT_TSV, "")
    assert coords is None


def test_ocr_parse_tsv_no_match():
    from worker_dynamic.selfheal.ocr import _parse_tsv
    coords = _parse_tsv(TESSERACT_TSV, "SubmitButton")
    assert coords is None


def test_ocr_find_text_no_tesseract():
    """If tesseract is not installed, find_text returns None (no crash)."""
    with patch("subprocess.run", side_effect=FileNotFoundError):
        result = ocr.find_text(b"fake_png_bytes", "Login")
    assert result is None


# ── vision: LLM response JSON parsing ────────────────────────────────────────

def test_vision_parse_coords_valid():
    from worker_dynamic.selfheal.vision import _parse_coords
    assert _parse_coords('{"x": 540, "y": 860}') == (540, 860)
    assert _parse_coords('Sure! {"x": 100, "y": 200} here you go') == (100, 200)


def test_vision_parse_coords_null():
    from worker_dynamic.selfheal.vision import _parse_coords
    assert _parse_coords('{"x": null, "y": null}') is None


def test_vision_parse_coords_bad_json():
    from worker_dynamic.selfheal.vision import _parse_coords
    assert _parse_coords("I cannot find the element") is None
    assert _parse_coords("") is None


def test_vision_skip_when_no_api_key():
    """vision.find_element returns None gracefully when no GEMINI key is set."""
    with patch("qa_core.settings.get_settings") as mock_settings:
        mock_settings.return_value = MagicMock(gemini_api_key="")
        result = vision.find_element(b"fake_png", "Login")
    assert result is None


# ── chaos_runner: finding tagging ────────────────────────────────────────────

def test_chaos_tag_adds_scenario_prefix():
    findings = [
        {
            "type": "crash",
            "severity": "CRITICAL",
            "title": "NullPointerException",
            "repro_steps": ["Step 1"],
        },
    ]
    tagged = _tag(findings, "chaos:rotation")
    assert tagged[0]["title"] == "[chaos:rotation] NullPointerException"
    assert tagged[0]["repro_steps"][0] == "Scenario: chaos:rotation"
    assert tagged[0]["repro_steps"][1] == "Step 1"


def test_chaos_tag_empty_repro():
    findings = [
        {"type": "anr", "severity": "HIGH", "title": "ANR in com.example", "repro_steps": []},
    ]
    tagged = _tag(findings, "chaos:airplane_mode")
    assert tagged[0]["repro_steps"] == ["Scenario: chaos:airplane_mode"]


def test_chaos_tag_empty_list():
    assert _tag([], "chaos:rotation") == []


# ── tasks: _run_step_with_selfheal (mocked) ───────────────────────────────────

def test_step_passes_on_first_try():
    with patch("worker_dynamic.maestro_runner.run_flow", return_value=(True, "ok")):
        from worker_dynamic.tasks import _run_step_with_selfheal
        passed, healed = _run_step_with_selfheal(
            {"action": "tap", "target": "Login", "value": ""},
            "com.example.app",
        )
    assert passed is True
    assert healed is False


def test_step_healed_via_selfheal():
    with (
        patch("worker_dynamic.maestro_runner.run_flow", return_value=(False, "fail")),
        patch("worker_dynamic.selfheal.locator.heal_tap", return_value=(True, (540, 860))),
        patch("worker_dynamic.adb.tap_xy"),
    ):
        from worker_dynamic.tasks import _run_step_with_selfheal
        passed, healed = _run_step_with_selfheal(
            {"action": "tap", "target": "Login", "value": ""},
            "com.example.app",
        )
    assert passed is True
    assert healed is True


def test_step_fails_when_selfheal_exhausted():
    with (
        patch("worker_dynamic.maestro_runner.run_flow", return_value=(False, "fail")),
        patch("worker_dynamic.selfheal.locator.heal_tap", return_value=(False, None)),
    ):
        from worker_dynamic.tasks import _run_step_with_selfheal
        passed, healed = _run_step_with_selfheal(
            {"action": "tap", "target": "Ghost Button", "value": ""},
            "com.example.app",
        )
    assert passed is False
    assert healed is False


def test_non_tap_step_not_healed():
    """Self-heal chain is NOT attempted for non-tap actions."""
    with patch("worker_dynamic.maestro_runner.run_flow", return_value=(False, "fail")):
        from worker_dynamic.tasks import _run_step_with_selfheal
        passed, healed = _run_step_with_selfheal(
            {"action": "scroll", "target": "", "value": ""},
            "com.example.app",
        )
    assert passed is False
    assert healed is False
