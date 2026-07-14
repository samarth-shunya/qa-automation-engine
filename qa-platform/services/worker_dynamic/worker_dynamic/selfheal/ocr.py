"""Tesseract OCR fallback for self-healing locator (Phase 2, step 2).

Runs `tesseract` CLI (must be installed in the container — see Dockerfile.dynamic)
against a screenshot PNG and returns the center coordinates of text matching
the target label. Returns None if tesseract is not installed or text not found.
"""

from __future__ import annotations

import os
import subprocess
import tempfile


def find_text(screenshot_bytes: bytes, target: str) -> tuple[int, int] | None:
    """Find `target` text in `screenshot_bytes` via Tesseract TSV output.

    Returns (center_x, center_y) or None.
    Requires: `tesseract` binary in PATH (added to Dockerfile.dynamic).
    """
    img_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(screenshot_bytes)
            img_path = f.name

        result = subprocess.run(
            ["tesseract", img_path, "stdout", "--psm", "11", "tsv"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            return None

        return _parse_tsv(result.stdout, target)
    except FileNotFoundError:
        # tesseract not installed — skip silently, vision LLM is the next fallback
        return None
    except subprocess.TimeoutExpired:
        return None
    finally:
        if img_path and os.path.exists(img_path):
            os.unlink(img_path)


def _parse_tsv(tsv: str, target: str) -> tuple[int, int] | None:
    """Scan Tesseract word-level TSV output for the target text.

    TSV columns: level page_num block_num par_num line_num word_num
                 left top width height conf text
    """
    if not target:
        return None
    target_lower = target.lower()
    lines = tsv.strip().splitlines()
    if len(lines) < 2:
        return None

    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) < 12:
            continue
        word = parts[11].strip().lower()
        if not word:
            continue
        try:
            conf = float(parts[10])
        except ValueError:
            conf = 0.0
        if conf < 50.0:
            continue

        if target_lower in word or word in target_lower:
            try:
                left = int(parts[6])
                top = int(parts[7])
                width = int(parts[8])
                height = int(parts[9])
                return left + width // 2, top + height // 2
            except ValueError:
                continue

    return None
