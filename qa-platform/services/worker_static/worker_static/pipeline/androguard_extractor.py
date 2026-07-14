"""Androguard-based APK bytecode extractor (PLAN_ANDROGUARD step 2).

Extracts four data structures that worker_static cannot get from apktool alone:
  - activity_graph          : which Activity starts which (from startActivity calls)
  - permission_to_activities: which Activity calls requestPermissions for each perm
  - activity_input_types    : what input field types exist on each Activity's screen
  - class_strings           : UI-looking string constants referenced per Activity class

All extraction is fail-safe: any exception returns empty structures + a note string.
Never raises. Never modifies the APK.
"""

from __future__ import annotations

import logging
import re

import defusedxml.ElementTree as ET

logger = logging.getLogger(__name__)

# inputType flag values from Android SDK (android.text.InputType)
_INPUT_TYPE_MAP: dict[int, str] = {
    0x00000001: "text",
    0x00000061: "textEmailAddress",
    0x00000081: "textPassword",
    0x00000091: "numberPassword",
    0x00000012: "number",
    0x00000003: "phone",
    0x00000004: "datetime",
    0x00000014: "numberDecimal",
    0x000000d1: "textVisiblePassword",
    0x00000021: "textMultiLine",
}

# Strings that look like class/package names — not useful as UI labels
_PACKAGE_RE = re.compile(r"^([a-z][a-z0-9_]*\.){2,}")
# Strings that look like URLs
_URL_RE = re.compile(r"^https?://|^www\.")
# Strings that look like resource IDs or hex
_RESOURCE_RE = re.compile(r"^[0-9a-fA-F]{4,}$|^0x[0-9a-fA-F]+$")


def extract(apk_path: str) -> dict:
    """Return enriched static data from APK bytecode.

    Keys: activity_graph, permission_to_activities, activity_input_types,
    class_strings, _note (present only on error).
    """
    empty = {
        "activity_graph": [],
        "permission_to_activities": {},
        "activity_input_types": {},
        "class_strings": {},
    }
    try:
        from androguard.misc import AnalyzeAPK
        a, d, dx = AnalyzeAPK(apk_path)
        result = {
            "activity_graph": _extract_activity_graph(a, dx),
            "permission_to_activities": _extract_permission_map(a, dx),
            "activity_input_types": _extract_input_types(a),
            "class_strings": _extract_class_strings(a, dx),
        }
        logger.info(
            "androguard: %d edges, %d permission mappings, %d activities with inputs, "
            "%d activities with strings",
            len(result["activity_graph"]),
            len(result["permission_to_activities"]),
            len(result["activity_input_types"]),
            len(result["class_strings"]),
        )
        return result
    except ImportError:
        msg = "androguard not installed — bytecode extraction skipped"
        logger.warning(msg)
        return {**empty, "_note": msg}
    except Exception as exc:
        msg = f"androguard extraction failed: {exc}"
        logger.warning(msg)
        return {**empty, "_note": msg}


# ── Activity graph ─────────────────────────────────────────────────────────────

def _extract_activity_graph(a, dx) -> list[dict]:
    """Find startActivity / startActivityForResult call sites and map src → dst."""
    edges: list[dict] = []
    seen: set[tuple] = set()

    # Collect declared activity class names for filtering
    declared = {_normalise_class(act) for act in (a.get_activities() or [])}

    _INTENT_METHODS = {
        "startActivity",
        "startActivityForResult",
        "startActivityIfNeeded",
    }

    for cls in dx.get_classes():
        src_name = _normalise_class(cls.name)
        if not _is_activity(src_name, declared):
            continue
        for meth in cls.get_methods():
            for _, call, _ in meth.get_xref_to():
                if call.name not in _INTENT_METHODS:
                    continue
                # Try to find a setComponent / explicit class target nearby
                dst = _resolve_intent_target(meth, declared)
                key = (src_name, dst)
                if key not in seen:
                    seen.add(key)
                    edges.append({
                        "from": src_name,
                        "to": dst,
                        "label": None,
                    })

    return edges


def _resolve_intent_target(meth_analysis, declared: set[str]) -> str | None:
    """Scan method bytecode for a const-string that matches a declared activity."""
    try:
        for inst in meth_analysis.get_method().get_instructions():
            if inst.get_name() in ("const-string", "const-string/jumbo"):
                val = inst.get_output().split(",")[-1].strip().strip("'\"")
                normalised = _normalise_class(val)
                if normalised in declared:
                    return normalised
    except Exception:
        pass
    return None


# ── Permission → activity map ──────────────────────────────────────────────────

def _extract_permission_map(a, dx) -> dict[str, list[str]]:
    """Map each runtime permission to the Activity classes that request it."""
    result: dict[str, list[str]] = {}
    declared = {_normalise_class(act) for act in (a.get_activities() or [])}

    _PERM_METHODS = {
        "checkSelfPermission",
        "requestPermissions",
        "checkAndRequestPermissions",
        "shouldShowRequestPermissionRationale",
    }

    for cls in dx.get_classes():
        cls_name = _normalise_class(cls.name)
        if not _is_activity(cls_name, declared):
            continue
        for meth in cls.get_methods():
            for _, call, _ in meth.get_xref_to():
                if call.name not in _PERM_METHODS:
                    continue
                # Scan backwards for the permission string constant
                try:
                    for inst in meth.get_method().get_instructions():
                        if inst.get_name() in ("const-string", "const-string/jumbo"):
                            val = inst.get_output().split(",")[-1].strip().strip("'\"")
                            if val.startswith("android.permission."):
                                result.setdefault(val, [])
                                if cls_name not in result[val]:
                                    result[val].append(cls_name)
                except Exception:
                    continue

    return result


# ── Input types per activity ───────────────────────────────────────────────────

def _extract_input_types(a) -> dict[str, list[str]]:
    """Parse layout XML files for android:inputType attributes.

    Returns dict keyed by layout file name (e.g. "activity_login") when we
    can't resolve to a class, or by activity class name when we can.
    """
    result: dict[str, list[str]] = {}

    _ANDROID_NS = "http://schemas.android.com/apk/res/android"

    for fname in (a.get_files() or []):
        if not fname.startswith("res/layout/"):
            continue
        layout_name = fname.split("/")[-1].replace(".xml", "")
        try:
            raw = a.get_file(fname)
            if not raw:
                continue
            # Layout XMLs in APKs are binary XML — try plain text first (edge case)
            try:
                root = ET.fromstring(raw.decode("utf-8", errors="replace"))
            except ET.ParseError:
                continue

            types: list[str] = []
            for elem in root.iter():
                it_attr = (
                    elem.attrib.get(f"{{{_ANDROID_NS}}}inputType")
                    or elem.attrib.get("android:inputType")
                )
                if it_attr:
                    types.append(_parse_input_type(it_attr))

            if types:
                result[layout_name] = types
        except Exception:
            continue

    return result


def _parse_input_type(raw: str) -> str:
    """Convert hex or pipe-separated inputType to a readable string."""
    # Try hex int first
    try:
        val = int(raw, 16)
        return _INPUT_TYPE_MAP.get(val, f"inputType:0x{val:x}")
    except ValueError:
        pass
    # Already a string like "textEmailAddress|textNoSuggestions"
    return raw.split("|")[0].strip()


# ── String constants per activity class ───────────────────────────────────────

def _extract_class_strings(a, dx) -> dict[str, list[str]]:
    """Collect UI-looking string constants per Activity class (max 15 per class)."""
    result: dict[str, list[str]] = {}
    declared = {_normalise_class(act) for act in (a.get_activities() or [])}

    for cls in dx.get_classes():
        cls_name = _normalise_class(cls.name)
        if not _is_activity(cls_name, declared):
            continue

        strings: list[str] = []
        seen_strs: set[str] = set()

        for meth in cls.get_methods():
            try:
                for inst in meth.get_method().get_instructions():
                    if inst.get_name() not in ("const-string", "const-string/jumbo"):
                        continue
                    raw = inst.get_output().split(",")[-1].strip().strip("'\"")
                    if _is_ui_string(raw) and raw not in seen_strs:
                        seen_strs.add(raw)
                        strings.append(raw)
                        if len(strings) >= 15:
                            break
            except Exception:
                continue
            if len(strings) >= 15:
                break

        if strings:
            result[cls_name] = strings

    return result


# ── Helpers ────────────────────────────────────────────────────────────────────

def _normalise_class(name: str) -> str:
    """Convert Dalvik descriptor (Lcom/example/Foo;) to dotted name."""
    if name.startswith("L") and name.endswith(";"):
        name = name[1:-1].replace("/", ".")
    return name


def _is_activity(cls_name: str, declared: set[str]) -> bool:
    return cls_name in declared


def _is_ui_string(s: str) -> bool:
    """Return True if the string looks like a visible UI label."""
    if len(s) < 3 or len(s) > 60:
        return False
    if _PACKAGE_RE.match(s):
        return False
    if _URL_RE.match(s):
        return False
    if _RESOURCE_RE.match(s):
        return False
    # Must contain at least one letter
    if not any(c.isalpha() for c in s):
        return False
    return True
