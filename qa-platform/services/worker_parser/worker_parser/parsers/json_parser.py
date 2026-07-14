"""JSON test case parser.

JSON is a strict subset of YAML, so we validate it as JSON (to give a clear
error on malformed JSON) and then hand the bytes to the YAML parser. That gives
JSON full feature parity for free: the `test_cases` / `cases` wrappers, the
module-grouped `suite.modules` layout, alternative key names (`scenario`),
plain-string steps, word priorities ("High"/"Medium"), and test-data injection.
"""

from __future__ import annotations

import json

from worker_parser.parsers.yaml_parser import parse_yaml


def parse_json(data: bytes) -> tuple[list[dict], list[str]]:
    text = data.decode("utf-8", errors="replace")
    try:
        json.loads(text)  # validate → friendly error on malformed JSON
    except json.JSONDecodeError as exc:
        return [], [f"Invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"]
    return parse_yaml(data)
