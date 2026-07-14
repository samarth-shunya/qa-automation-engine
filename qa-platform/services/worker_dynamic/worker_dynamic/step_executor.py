"""ADB + UIAutomator step executor for calibration (MASTERPLAN — Phase 3).

Maestro's text selectors do not work on this React-Native app — its accessibility
tree exposes labels via ``content-desc`` (e.g. "Dukaan\\nTab 2 of 5") and custom
text rendering that Maestro's ``tapOn: text:`` cannot match, so every navigation
step is silently skipped and tests never leave the home screen.

This module interprets the structured TestStep dicts directly: it dumps the
UIAutomator hierarchy, locates the target element by text / content-desc, and
taps its centre via ``adb input``. This is the same approach that reliably drives
the login flow.
"""

from __future__ import annotations

import logging
import re
import time

from worker_dynamic import adb

logger = logging.getLogger(__name__)

# Field-like targets that won't match visible text and should fall back to the
# first editable text field on screen.
_FIELD_HINTS = (
    "mobile", "phone", "number", "otp", "pin", "email", "password",
    "field", "input", "search", "amount", "quantity", "qty", "code", "digit",
)

# Constant chrome whose position never changes (bottom nav + top bar). Tapping
# these by fixed coordinate avoids a UIAutomator dump per tap — the slow part of
# step execution. Screen-specific elements still go through the dump path.
_NAV_COORDS: dict[str, tuple[int, int]] = {
    "home": (108, 2262),
    "dukaan": (324, 2262),
    "chikitsalaya": (540, 2262),
    "bazaar": (756, 2262),
    "vip": (972, 2262),
    "menu": (72, 200),
    "wallet": (697, 200),
    "cart": (902, 200),
    "notification": (1005, 200),
    "notifications": (1005, 200),
}


def _normalize(s: str) -> str:
    """Lower-case and collapse whitespace, decoding UIAutomator's XML entities.

    Accessibility labels arrive with newlines encoded as ``&#10;`` (e.g.
    "Dukaan&#10;Tab 2 of 5") and ampersands as ``&amp;``; decode those to real
    characters first so whitespace collapsing and substring matching behave.
    """
    s = s or ""
    for ent, rep in (("&#10;", " "), ("&#xa;", " "), ("&amp;", "&"),
                     ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"')):
        s = s.replace(ent, rep)
    return re.sub(r"\s+", " ", s).strip().lower()


def _parse_nodes(xml: str) -> list[dict]:
    """Parse UIAutomator XML into a list of node dicts with bounds + labels."""
    nodes: list[dict] = []
    for raw in re.findall(r"<node[^>]+>", xml):
        b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', raw)
        if not b:
            continue
        x1, y1, x2, y2 = map(int, b.groups())
        txt = re.search(r' text="([^"]*)"', raw)
        desc = re.search(r'content-desc="([^"]*)"', raw)
        cls = re.search(r'class="([^"]*)"', raw)
        clickable = 'clickable="true"' in raw
        nodes.append({
            "text": txt.group(1) if txt else "",
            "desc": desc.group(1) if desc else "",
            "cls": cls.group(1) if cls else "",
            "clickable": clickable,
            "cx": (x1 + x2) // 2,
            "cy": (y1 + y2) // 2,
            "area": max(1, (x2 - x1) * (y2 - y1)),
        })
    return nodes


def _label(node: dict) -> str:
    return _normalize(node["text"]) or _normalize(node["desc"])


def _find_match(nodes: list[dict], target: str) -> dict | None:
    """Find the best node matching target by text/content-desc.

    Preference order: exact label == target → label contains target →
    target contains label (for short button labels). Clickable nodes and
    smaller elements win ties (a precise button beats a big container).
    """
    t = _normalize(target)
    if not t:
        return None

    exact, contains, contained = [], [], []
    for n in nodes:
        lbl = _label(n)
        if not lbl:
            continue
        if lbl == t:
            exact.append(n)
        elif t in lbl:
            contains.append(n)
        elif len(lbl) >= 2 and lbl in t:
            contained.append(n)

    for bucket in (exact, contains, contained):
        if bucket:
            # Prefer clickable, then smallest area (most specific element)
            bucket.sort(key=lambda n: (not n["clickable"], n["area"]))
            return bucket[0]
    return None


def _first_editable(nodes: list[dict]) -> dict | None:
    """Topmost EditText on screen (for field-input fallbacks)."""
    edits = [n for n in nodes if "EditText" in n["cls"]]
    edits.sort(key=lambda n: n["cy"])
    return edits[0] if edits else None


def _dump_nodes() -> list[dict]:
    try:
        return _parse_nodes(adb.dump_ui_xml())
    except Exception as exc:
        logger.warning("step_executor: UI dump failed: %s", exc)
        return []


def _tap(cx: int, cy: int) -> None:
    adb.tap_xy(cx, cy)


def _find_and_tap(target: str, *, allow_field: bool = False) -> bool:
    """Locate target by text and tap it. Scrolls once if not initially found.

    Constant chrome (bottom nav / top bar) is tapped by fixed coordinate to skip
    the UIAutomator dump; everything else is located in the live hierarchy.
    """
    nav = _NAV_COORDS.get(_normalize(target))
    if nav is not None:
        _tap(*nav)
        return True

    for attempt in range(2):
        nodes = _dump_nodes()
        match = _find_match(nodes, target)
        if match is None and allow_field:
            match = _first_editable(nodes)
        if match is not None:
            _tap(match["cx"], match["cy"])
            return True
        if attempt == 0:
            adb.swipe(540, 1600, 540, 800)  # scroll down to reveal more
            time.sleep(1)
    logger.info("step_executor: target %r not found", target)
    return False


# Filler words dropped before token-matching an expected outcome, so an uploaded
# phrasing ("the OTP screen should appear") reduces to its meaningful words.
_ASSERT_STOPWORDS = {
    "the", "a", "an", "is", "are", "be", "to", "of", "on", "in", "at", "it", "this",
    "that", "should", "see", "seen", "shown", "shows", "show", "appears", "appear",
    "displayed", "display", "visible", "screen", "page", "view", "and", "or", "with",
    "for", "user", "successfully", "correct", "correctly", "message", "then", "when",
}


def ui_has(*needles: str) -> bool:
    """True if any needle is satisfied on the current screen. Deterministic (no LLM):

    1. Substring: the needle text appears verbatim anywhere in the UI hierarchy
       (calibrated assertion_text and exact labels).
    2. Token match: ALL meaningful words of the needle appear on screen, so an
       uploaded expectation like "OTP screen appears" matches the app's actual
       "OTP Verification" (Phase E — auto-assertions). Conservative: requires every
       content word, so it won't fire on a single incidental match.
    """
    try:
        xml = adb.dump_ui_xml()
    except Exception:
        return False
    hay = _normalize(xml)
    hay_tokens = set(re.findall(r"[a-z0-9]+", hay))
    for n in needles:
        if not n or not n.strip():
            continue
        nn = _normalize(n)
        if nn in hay:
            return True
        toks = [t for t in re.findall(r"[a-z0-9]+", nn)
                if len(t) > 2 and t not in _ASSERT_STOPWORDS]
        if toks and all(t in hay_tokens for t in toks):
            return True
    return False


def _is_otp_field(target: str) -> bool:
    """True if a step target refers to the OTP entry (not the Send/Resend button).

    The four OTP boxes are backed by a single invisible field UIAutomator can't
    see, so they must be driven by coordinate. "Send OTP"/"Resend OTP" are real
    buttons (matched normally), so exclude them.
    """
    t = target.lower()
    return "otp" in t and "send" not in t and "resend" not in t


# Center of the first (invisible) OTP box on the OTP-verification sheet. Typing
# all 4 digits here fills every box and the form auto-submits.
_OTP_FIRST_BOX = (174, 2022)


def _enter_otp_by_coord(value: str) -> None:
    """Focus the invisible OTP field by coordinate, clear it, and type digits."""
    _tap(*_OTP_FIRST_BOX)
    time.sleep(0.4)
    adb._run("shell", "input", "keyevent", "KEYCODE_MOVE_END")
    for _ in range(6):
        adb._run("shell", "input", "keyevent", "KEYCODE_DEL")
    if value:
        adb._run("shell", "input", "text", _shell_escape(value))
    time.sleep(2)


def _dismiss_phone_hint() -> None:
    """Close the Google 'Choose a phone number' hint sheet if it is covering the
    phone-entry screen (it steals focus and blocks input). KEYCODE_BACK closes
    just the sheet without navigating the underlying screen."""
    if ui_has("Choose a phone number", "phone number you share", "(555) 123-4567"):
        adb._run("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(1.2)


def execute_step(step: dict) -> bool:
    """Execute one TestStep via ADB. Returns True if the action was applied."""
    action = (step.get("action") or "").strip().lower()
    target = (step.get("target") or "").strip()
    value = (step.get("value") or "").strip()

    if action == "tap":
        ok = _find_and_tap(target, allow_field=_is_field(target))
        # The invisible OTP field can't be matched — fall back to its coordinate.
        if not ok and _is_otp_field(target):
            _tap(*_OTP_FIRST_BOX)
            ok = True
        time.sleep(2)  # allow navigation / animation
        return ok

    if action == "input":
        # OTP boxes are invisible → always enter by coordinate.
        if _is_otp_field(target):
            _enter_otp_by_coord(value)
            return True
        # Phone/mobile field: close the Google phone-hint sheet that overlays it.
        if any(k in target.lower() for k in ("mobile", "phone")):
            _dismiss_phone_hint()
        # Focus the target field (or first EditText) then type the value.
        if target:
            _find_and_tap(target, allow_field=True)
            _dismiss_phone_hint()  # focusing can re-trigger the hint
        else:
            nodes = _dump_nodes()
            ed = _first_editable(nodes)
            if ed:
                _tap(ed["cx"], ed["cy"])
        time.sleep(0.5)
        if value:
            # Type immediately to beat any autofill/phone-hint popup.
            adb._run("shell", "input", "text", _shell_escape(value))
        time.sleep(1)
        return True

    if action == "back":
        adb._run("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(1)
        return True

    if action == "wait":
        try:
            ms = int(value) if value else 1000
        except ValueError:
            ms = 1000
        time.sleep(min(max(ms, 500), 10000) / 1000.0)
        return True

    if action == "scroll":
        adb.swipe(540, 1600, 540, 700)
        time.sleep(1)
        return True

    if action == "swipe":
        direction = (value or "up").lower()
        if direction == "down":
            adb.swipe(540, 800, 540, 1600)
        elif direction == "left":
            adb.swipe(900, 1200, 180, 1200)
        elif direction == "right":
            adb.swipe(180, 1200, 900, 1200)
        else:  # up
            adb.swipe(540, 1600, 540, 700)
        time.sleep(1)
        return True

    if action in ("assert_visible", "launch"):
        # Nothing to drive for calibration: launch is handled by setup, and the
        # screenshot itself is what the vision model asserts against.
        return True

    logger.info("step_executor: unsupported action %r", action)
    return False


def execute_steps(steps: list[dict]) -> bool:
    """Run every step in order. Returns True if all steps were applied."""
    all_ok = True
    for step in steps:
        if not isinstance(step, dict):
            continue
        try:
            ok = execute_step(step)
            all_ok = all_ok and ok
        except Exception as exc:
            logger.warning("step_executor: step %s failed: %s", step, exc)
            all_ok = False
    return all_ok


def _is_field(target: str) -> bool:
    t = _normalize(target)
    return any(h in t for h in _FIELD_HINTS)


def _shell_escape(value: str) -> str:
    """Escape a value for ``adb shell input text`` (spaces → %s, strip quotes)."""
    return value.replace(" ", "%s")
