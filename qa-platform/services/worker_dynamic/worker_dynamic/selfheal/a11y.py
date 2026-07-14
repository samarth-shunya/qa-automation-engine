"""UIAutomator hierarchy dump + fuzzy element matching (Phase 2 self-heal step 1).

Parses the XML output of `adb shell uiautomator dump /dev/stdout` and finds
the screen coordinates of a UI element by text / content-desc / resource-id.
No Appium required — pure ADB + stdlib XML.
"""

from __future__ import annotations

import re

import defusedxml.ElementTree as ET


def find_element(xml_str: str, target: str) -> tuple[int, int] | None:
    """Return (center_x, center_y) for the element closest to `target`, or None.

    Match priority:
      1. Exact text or content-desc match (case-insensitive)
      2. Exact resource-id suffix match (last segment after '/')
      3. Substring match (target contained in text/desc)
    """
    if not xml_str or not xml_str.strip():
        return None

    try:
        root = ET.fromstring(xml_str.strip())
    except ET.ParseError:
        return None

    target_lower = target.lower()
    fuzzy_match: tuple[int, int] | None = None

    for node in root.iter("node"):
        text = (node.get("text") or "").lower()
        desc = (node.get("content-desc") or "").lower()
        res_id = (node.get("resource-id") or "").split("/")[-1].lower()
        bounds = node.get("bounds") or ""

        center = _bounds_center(bounds)
        if center is None:
            continue

        # Priority 1 & 2: exact
        if target_lower in (text, desc, res_id):
            return center

        # Priority 3: substring (keep first hit as fallback)
        if fuzzy_match is None and (target_lower in text or target_lower in desc):
            fuzzy_match = center

    return fuzzy_match


def _bounds_center(bounds: str) -> tuple[int, int] | None:
    """Parse '[x1,y1][x2,y2]' → (center_x, center_y)."""
    pairs = re.findall(r"\[(\d+),(\d+)\]", bounds)
    if len(pairs) == 2:
        x1, y1 = int(pairs[0][0]), int(pairs[0][1])
        x2, y2 = int(pairs[1][0]), int(pairs[1][1])
        return (x1 + x2) // 2, (y1 + y2) // 2
    return None
