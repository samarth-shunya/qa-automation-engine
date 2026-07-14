"""apktool decode → manifest + resources. Degrades if apktool is unavailable."""

from __future__ import annotations

import os
import re
import shutil
import subprocess

import defusedxml.ElementTree as ET

_ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


def decode_apk(apk_path: str, out_dir: str) -> bool:
    """Decode APK into out_dir. Returns True on success."""
    if shutil.which("apktool") is None:
        return False
    proc = subprocess.run(
        ["apktool", "d", "-f", "-o", out_dir, apk_path],
        capture_output=True,
        text=True,
        timeout=180,
    )
    return proc.returncode == 0


def parse_manifest(decoded_dir: str) -> dict:
    """Extract activities, exported components, deeplink schemes from manifest."""
    manifest = os.path.join(decoded_dir, "AndroidManifest.xml")
    if not os.path.exists(manifest):
        return {}

    result: dict = {"activities": [], "exported_components": [], "deeplinks": []}
    try:
        tree = ET.parse(manifest)
    except ET.ParseError:
        return result

    root = tree.getroot()
    # package attribute lives on the root <manifest> element (no namespace)
    if pkg := root.get("package"):
        result["package_name"] = pkg

    for comp_tag in ("activity", "service", "receiver", "provider"):
        for comp in root.iter(comp_tag):
            name = comp.get(f"{_ANDROID_NS}name")
            if not name:
                continue
            if comp_tag == "activity":
                result["activities"].append(name)
                # detect the launcher activity
                for intent_filter in comp.iter("intent-filter"):
                    actions = {
                        a.get(f"{_ANDROID_NS}name")
                        for a in intent_filter.iter("action")
                    }
                    categories = {
                        c.get(f"{_ANDROID_NS}name")
                        for c in intent_filter.iter("category")
                    }
                    if (
                        "android.intent.action.MAIN" in actions
                        and "android.intent.category.LAUNCHER" in categories
                    ):
                        result["launchable_activity"] = name
            if comp.get(f"{_ANDROID_NS}exported") == "true":
                result["exported_components"].append(name)
            for data in comp.iter("data"):
                scheme = data.get(f"{_ANDROID_NS}scheme")
                if scheme:
                    result["deeplinks"].append(scheme)

    result["deeplinks"] = sorted(set(result["deeplinks"]))
    result["exported_components"] = sorted(set(result["exported_components"]))
    return result


def extract_strings(decoded_dir: str, cap: int = 500) -> list[str]:
    """Pull user-facing strings from res/values/strings.xml for AI grounding."""
    strings_path = os.path.join(decoded_dir, "res", "values", "strings.xml")
    if not os.path.exists(strings_path):
        return []
    try:
        tree = ET.parse(strings_path)
    except ET.ParseError:
        return []
    out: list[str] = []
    for node in tree.getroot().iter("string"):
        text = (node.text or "").strip()
        if text and not re.fullmatch(r"[\W_]+", text):
            out.append(text)
        if len(out) >= cap:
            break
    return out
