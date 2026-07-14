# F3 — Data-driven login for any app — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the hardcoded Shunya login out of engine code and into an uploaded `app.login` recipe + per-test `login_state`, so the engine logs in to any app with zero app-specific code — while the legacy Shunya path stays as a fallback when no recipe is uploaded.

**Architecture:** A flat login recipe (`{steps, success_markers}`) is extracted from the uploaded YAML at parse time, credentials injected (reusing F2), and stored in Redis `run:{id}:login_recipe`. A new app-agnostic `worker_dynamic/login.py` runs it via the existing `step_executor`; when no recipe is present it delegates to the legacy `calibrator` login. Per-test `login_state` (`auto`/`fresh`/`current`) replaces the hardcoded setup-category title-lists.

**Tech Stack:** Python 3.11, Celery, SQLAlchemy + Alembic (Postgres/JSONB), Redis, pytest. Spec: `docs/superpowers/specs/2026-07-09-f3-data-driven-login-design.md`.

---

## File structure

- **Modify** `services/worker_parser/worker_parser/parsers/yaml_parser.py` — `extract_login_recipe`, `_parse_login_state`, carry `optional` through `_parse_steps`, emit `setup` on cases.
- **Modify** `services/worker_parser/worker_parser/parsers/__init__.py` — `extract_login_recipe` dispatcher (YAML-only).
- **Modify** `services/worker_parser/worker_parser/tasks.py` — store recipe in Redis, write `setup` on `TestCase`.
- **Modify** `packages/core/qa_core/pubsub.py` — `set_run_login_recipe` / `get_run_login_recipe`.
- **Modify** `packages/db/qa_db/models.py` — `TestCase.setup` JSONB column.
- **Create** `packages/db/qa_db/migrations/versions/0004_test_case_setup.py` — additive migration.
- **Create** `services/worker_dynamic/worker_dynamic/login.py` — generic login engine.
- **Modify** `services/worker_dynamic/worker_dynamic/tasks.py` — load recipe, recipe-vs-legacy setup branching, `setup` in the smoke_cases dict.
- **(Deferred)** `services/worker_dynamic/worker_dynamic/calibrator.py` — recipe-wiring `run_calibration` is a follow-up, not part of F3 core (see Task 8). No F3 code change here; the legacy path stays as the calibration fallback.
- **Test** `tests/test_parsers.py`, **Create** `tests/test_login_recipe.py`.

> Path note: the git root is the user's home dir, so all `git add` commands below use explicit file paths (never `-A`/`.`). If a commit fails with `index.lock`, run `rm -f /Users/samarthchatli/.git/index.lock` (a known stale lock) and retry.

> Run tests with the repo venv from `qa-platform/`: `.venv/bin/python -m pytest ...`.

---

## Task 1: Parser — carry `optional` + `extract_login_recipe`

**Files:**
- Modify: `services/worker_parser/worker_parser/parsers/yaml_parser.py`
- Modify: `services/worker_parser/worker_parser/parsers/__init__.py`
- Test: `tests/test_parsers.py`

- [ ] **Step 1: Write failing tests** (append to `tests/test_parsers.py`)

```python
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
    # credentials injected into input steps (reuses F2 _inject_test_data)
    by_target = {s["target"]: s for s in recipe["steps"]}
    assert by_target["mobile"]["value"] == "9998887777"
    assert by_target["otp"]["value"] == "4321"
    # optional flag preserved
    assert by_target["English"]["optional"] is True
    assert by_target["Send OTP"]["optional"] is False


def test_extract_login_recipe_absent_returns_none():
    assert extract_login_recipe("tests.yaml", YAML_DATA) is None


def test_extract_login_recipe_non_yaml_returns_none():
    assert extract_login_recipe("cases.csv", CSV_DATA) is None


def test_extract_login_recipe_bad_yaml_returns_none():
    assert extract_login_recipe("tests.yaml", b"::: not valid :::") is None
```

Also update the import at the top of `tests/test_parsers.py`:

```python
from worker_parser.parsers import extract_credentials, extract_login_recipe, parse_file
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_parsers.py -k login_recipe -q`
Expected: FAIL — `ImportError: cannot import name 'extract_login_recipe'`.

- [ ] **Step 3: Carry `optional` through `_parse_steps`**

In `yaml_parser.py`, in `_parse_steps`, extend the dict-step branch to preserve `optional`:

```python
            steps.append({
                "action": action,
                "target": s.get("target"),
                "value": str(s["value"]) if s.get("value") is not None else None,
                "oracle": s.get("oracle"),
                "optional": bool(s.get("optional", False)),
            })
```

- [ ] **Step 4: Add `extract_login_recipe` to `yaml_parser.py`**

Add after the existing `extract_credentials` function:

```python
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
```

- [ ] **Step 5: Add the dispatcher to `parsers/__init__.py`**

Append after the existing `extract_credentials` dispatcher:

```python
def extract_login_recipe(filename: str, data: bytes) -> dict | None:
    """The app.login recipe from an uploaded file (YAML-only). None otherwise.
    See FLUTTER_ENGINE_PLAN.md Phase F3."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("yaml", "yml"):
        from worker_parser.parsers.yaml_parser import extract_login_recipe as _y
        return _y(data)
    return None
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_parsers.py -q`
Expected: PASS (all existing + 4 new login-recipe tests).

- [ ] **Step 7: Commit**

```bash
rm -f /Users/samarthchatli/.git/index.lock 2>/dev/null
git add "untitled folder/qa-automation-engine-product/qa-platform/services/worker_parser/worker_parser/parsers/yaml_parser.py" "untitled folder/qa-automation-engine-product/qa-platform/services/worker_parser/worker_parser/parsers/__init__.py" "untitled folder/qa-automation-engine-product/qa-platform/tests/test_parsers.py"
git commit -m "feat: F3 parser extract_login_recipe + optional step flag"
```

---

## Task 2: Parser — per-test `login_state`

**Files:**
- Modify: `services/worker_parser/worker_parser/parsers/yaml_parser.py`
- Test: `tests/test_parsers.py`

- [ ] **Step 1: Write failing tests** (append to `tests/test_parsers.py`)

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_parsers.py -k login_state -q`
Expected: FAIL — `KeyError: 'setup'`.

- [ ] **Step 3: Add `_parse_login_state` + emit `setup`**

In `yaml_parser.py`, add near the other module helpers:

```python
_VALID_LOGIN_MODES = {"auto", "fresh", "current"}


def _parse_login_state(raw) -> dict | None:
    """Normalise a per-test login_state to {"mode": ...} or None (== 'auto').
    Unknown modes fall back to auto (None). See FLUTTER_ENGINE_PLAN.md Phase F3."""
    if not isinstance(raw, dict):
        return None
    mode = str(raw.get("mode", "auto")).lower().strip()
    if mode not in _VALID_LOGIN_MODES or mode == "auto":
        return None
    return {"mode": mode}
```

Then in `parse_yaml`, add `"setup"` to the emitted case dict (the `cases.append({...})` call):

```python
        cases.append({"title": title, "suite": suite, "steps": steps,
                      "priority": priority, "rationale": "",
                      "module": raw.get("module"),
                      "setup": _parse_login_state(raw.get("login_state"))})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_parsers.py -k login_state -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
rm -f /Users/samarthchatli/.git/index.lock 2>/dev/null
git add "untitled folder/qa-automation-engine-product/qa-platform/services/worker_parser/worker_parser/parsers/yaml_parser.py" "untitled folder/qa-automation-engine-product/qa-platform/tests/test_parsers.py"
git commit -m "feat: F3 parse per-test login_state into case.setup"
```

---

## Task 3: DB — `TestCase.setup` column + migration

**Files:**
- Modify: `packages/db/qa_db/models.py:128-133`
- Create: `packages/db/qa_db/migrations/versions/0004_test_case_setup.py`

- [ ] **Step 1: Add the column to the model**

In `models.py`, in `class TestCase`, after the `module` column:

```python
    # Per-test setup declaration for data-driven login (Phase F3): {"mode":
    # "fresh"|"current"}. NULL ⇒ "auto" (establish/ensure the session first).
    setup: Mapped[dict | None] = mapped_column(JSONB)
```

(`JSONB` is already imported in this module — it is used by `Run.static_report`.)

- [ ] **Step 2: Create the migration**

Create `packages/db/qa_db/migrations/versions/0004_test_case_setup.py`:

```python
"""add test_cases.setup for data-driven login (Phase F3)

Revision ID: 0004_test_case_setup
Revises: 0003_assertion_text
Create Date: 2026-07-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_test_case_setup"
down_revision: str | None = "0003_assertion_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Idempotent: 0001's create_all() already adds this column on fresh DBs.
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tc_cols = {c["name"] for c in insp.get_columns("test_cases")}
    if "setup" not in tc_cols:
        op.add_column(
            "test_cases",
            sa.Column("setup", postgresql.JSONB(), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("test_cases", "setup")
```

- [ ] **Step 3: Verify the model imports and the column exists**

Run: `.venv/bin/python -c "from qa_db import TestCase; assert hasattr(TestCase, 'setup'); print('setup column OK')"`
Expected: prints `setup column OK`.

- [ ] **Step 4: Verify the migration chains from the current head**

Run: `.venv/bin/python -c "import ast,pathlib; p=pathlib.Path('packages/db/qa_db/migrations/versions/0004_test_case_setup.py'); ns={}; exec(compile(p.read_text(),str(p),'exec'),ns); assert ns['revision']=='0004_test_case_setup' and ns['down_revision']=='0003_assertion_text'; print('migration chain OK')"`
Expected: prints `migration chain OK`.

- [ ] **Step 5: Commit**

```bash
rm -f /Users/samarthchatli/.git/index.lock 2>/dev/null
git add "untitled folder/qa-automation-engine-product/qa-platform/packages/db/qa_db/models.py" "untitled folder/qa-automation-engine-product/qa-platform/packages/db/qa_db/migrations/versions/0004_test_case_setup.py"
git commit -m "feat: F3 add test_cases.setup JSONB column + migration 0004"
```

---

## Task 4: pubsub — `set/get_run_login_recipe`

**Files:**
- Modify: `packages/core/qa_core/pubsub.py` (after `get_run_credentials`)

- [ ] **Step 1: Add the helpers**

Append after `get_run_credentials` (reuses the existing `_CREDENTIALS_TTL_S` and `_json`):

```python
def set_run_login_recipe(run_id: str, recipe: dict) -> None:
    """Store the per-run login recipe (from the uploaded app.login block) so the
    dynamic worker's login engine can run it. Mirrors run:{id}:credentials.
    See FLUTTER_ENGINE_PLAN.md Phase F3."""
    if not recipe:
        return
    _sync_client().set(
        f"run:{run_id}:login_recipe",
        _json.dumps(recipe),
        ex=_CREDENTIALS_TTL_S,
    )


def get_run_login_recipe(run_id: str) -> dict | None:
    raw = _sync_client().get(f"run:{run_id}:login_recipe")
    if not raw:
        return None
    try:
        val = _json.loads(raw)
    except (ValueError, TypeError):
        return None
    return val if isinstance(val, dict) else None
```

- [ ] **Step 2: Verify import**

Run: `.venv/bin/python -c "from qa_core.pubsub import set_run_login_recipe, get_run_login_recipe; print('pubsub helpers OK')"`
Expected: prints `pubsub helpers OK`.

- [ ] **Step 3: Commit**

```bash
rm -f /Users/samarthchatli/.git/index.lock 2>/dev/null
git add "untitled folder/qa-automation-engine-product/qa-platform/packages/core/qa_core/pubsub.py"
git commit -m "feat: F3 pubsub set/get_run_login_recipe"
```

---

## Task 5: worker_parser — store recipe + write `setup`

**Files:**
- Modify: `services/worker_parser/worker_parser/tasks.py`

- [ ] **Step 1: Update imports**

Change the parsers import to include `extract_login_recipe`:

```python
from worker_parser.parsers import extract_credentials, extract_login_recipe, parse_file
```

Change the pubsub import to include `set_run_login_recipe`:

```python
from qa_core.pubsub import (
    publish_event,
    set_run_credentials,
    set_run_login_recipe,
    try_claim_dynamic_enqueue,
)
```

- [ ] **Step 2: Store the recipe (in the `5b` block)**

Immediately after the existing `set_run_credentials` block (the "5b. Store per-run login credentials" section), add:

```python
    # Phase F3: store the app.login recipe (if any) so the dynamic worker logs in
    # generically instead of via the hardcoded Shunya path.
    try:
        recipe = extract_login_recipe(filename, raw)
        if recipe:
            set_run_login_recipe(run_id, recipe)
            logger.info("parser: stored login recipe for run_id=%s (%d steps)",
                        run_id, len(recipe.get("steps", [])))
    except Exception as exc:
        logger.warning("parser: could not store login recipe for run_id=%s: %s", run_id, exc)
```

- [ ] **Step 3: Write `setup` on each `TestCase`**

In the `TestCase(...)` constructor in the "Write TestCase rows" block, add:

```python
                    setup=case.get("setup"),
```

- [ ] **Step 4: Verify it imports and compiles**

Run: `.venv/bin/python -m py_compile services/worker_parser/worker_parser/tasks.py && echo "compile OK"`
Expected: prints `compile OK`.

- [ ] **Step 5: Commit**

```bash
rm -f /Users/samarthchatli/.git/index.lock 2>/dev/null
git add "untitled folder/qa-automation-engine-product/qa-platform/services/worker_parser/worker_parser/tasks.py"
git commit -m "feat: F3 parser stores login recipe + test_cases.setup"
```

---

## Task 6: `worker_dynamic/login.py` — generic login engine

**Files:**
- Create: `services/worker_dynamic/worker_dynamic/login.py`
- Test: `tests/test_login_recipe.py`

- [ ] **Step 1: Write failing tests** — create `tests/test_login_recipe.py`

```python
"""Phase F3: the generic, app-agnostic login engine (worker_dynamic/login.py)."""

from __future__ import annotations

import pytest

from worker_dynamic import login


@pytest.fixture
def stub(monkeypatch):
    """Neutralise all device I/O; tests drive ui_has / execute_steps behaviour."""
    monkeypatch.setattr(login.time, "sleep", lambda *_: None)
    monkeypatch.setattr(login.adb, "dismiss_anr_dialog", lambda: None)
    monkeypatch.setattr(login.adb, "launch_main_activity", lambda *_: None)
    monkeypatch.setattr(login.calibrator, "_dismiss_overlays", lambda: None)
    executed: list = []
    monkeypatch.setattr(login.step_executor, "execute_steps",
                        lambda steps: executed.append(steps) or True)
    return executed


def test_idempotent_when_already_logged_in(stub, monkeypatch):
    monkeypatch.setattr(login.step_executor, "ui_has", lambda *n: True)
    ok = login.run_login_recipe("com.x", {
        "steps": [{"action": "tap", "target": "English", "optional": False}],
        "success_markers": ["Home"],
    })
    assert ok is True
    assert stub == []  # already logged in → no steps run


def test_runs_steps_then_succeeds(stub, monkeypatch):
    # not logged in on the first check, logged in after steps run
    seq = iter([False, True, True])
    monkeypatch.setattr(login.step_executor, "ui_has", lambda *n: next(seq, True))
    ok = login.run_login_recipe("com.x", {
        "steps": [{"action": "input", "target": "otp", "value": "1234", "optional": False}],
        "success_markers": ["Home"],
    })
    assert ok is True
    assert len(stub) == 1  # the one step ran once


def test_optional_step_skipped_when_target_absent(stub, monkeypatch):
    # success check False, then target-present check False (skip), then logged in
    calls = {"n": 0}
    def ui_has(*needles):
        calls["n"] += 1
        # 1st call: success markers (not logged in). 2nd: optional target absent.
        # 3rd: post-steps success (logged in).
        return calls["n"] >= 3
    monkeypatch.setattr(login.step_executor, "ui_has", ui_has)
    ok = login.run_login_recipe("com.x", {
        "steps": [{"action": "tap", "target": "English", "optional": True}],
        "success_markers": ["Home"],
    })
    assert ok is True
    assert stub == []  # optional step skipped (target absent) → nothing executed


def test_returns_false_when_never_logged_in(stub, monkeypatch):
    monkeypatch.setattr(login.step_executor, "ui_has", lambda *n: False)
    ok = login.run_login_recipe("com.x", {
        "steps": [{"action": "tap", "target": "X", "optional": False}],
        "success_markers": ["Home"],
    })
    assert ok is False


def test_ensure_logged_in_falls_back_to_legacy_when_no_recipe(monkeypatch):
    called = {}
    monkeypatch.setattr(login.calibrator, "ensure_logged_in",
                        lambda pkg: called.setdefault("pkg", pkg) or True)
    ok = login.ensure_logged_in("com.x", None)
    assert ok is True
    assert called["pkg"] == "com.x"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_login_recipe.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'worker_dynamic.login'`.

- [ ] **Step 3: Create `services/worker_dynamic/worker_dynamic/login.py`**

```python
"""Data-driven login for any app (FLUTTER_ENGINE_PLAN.md Phase F3).

A login recipe = {"steps": [...], "success_markers": [...]} authored per app and
carried on the run (Redis run:{id}:login_recipe, set by the parser). This module
runs it generically through step_executor. When no recipe exists, ensure_logged_in
delegates to the legacy Shunya path in calibrator, so existing uploads are
unchanged.
"""

from __future__ import annotations

import logging
import time

from worker_dynamic import adb, calibrator, step_executor

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3          # whole-recipe retries
_STEP_PAUSE_S = 1.0        # settle time after each step


def load_login_recipe(run_id: str) -> dict | None:
    """Load this run's login recipe from Redis (set by the parser). None when
    absent or Redis is unreachable → the caller falls back to the legacy path."""
    try:
        from qa_core.pubsub import get_run_login_recipe
        return get_run_login_recipe(run_id)
    except Exception as exc:
        logger.warning("login: could not load recipe for %s: %s", run_id, exc)
        return None


def _logged_in(success_markers: list[str]) -> bool:
    return bool(success_markers) and step_executor.ui_has(*success_markers)


def run_login_recipe(package: str, recipe: dict) -> bool:
    """Drive the app to a logged-in state using the recipe. Idempotent: returns
    immediately if a success marker is already visible."""
    steps = recipe.get("steps") or []
    success = recipe.get("success_markers") or []

    adb.dismiss_anr_dialog()
    adb.launch_main_activity(package)
    time.sleep(6)

    for _ in range(_MAX_ATTEMPTS):
        calibrator._dismiss_overlays()
        if _logged_in(success):
            return True
        for step in steps:
            calibrator._dismiss_overlays()
            target = step.get("target") or ""
            # Optional step: skip when its target is not on the current screen
            # (handles conditional screens like a language picker on first run).
            if step.get("optional") and target and not step_executor.ui_has(target):
                continue
            try:
                step_executor.execute_steps([step])
            except Exception as exc:
                logger.warning("login: step %s failed: %s", step, exc)
            time.sleep(_STEP_PAUSE_S)
        calibrator._dismiss_overlays()
        if _logged_in(success):
            return True

    logger.warning("login: recipe did not reach success_markers for %s", package)
    return False


def ensure_logged_in(package: str, recipe: dict | None) -> bool:
    """Recipe present → run it (idempotent). Recipe None → legacy Shunya path."""
    if recipe is None:
        return calibrator.ensure_logged_in(package)
    return run_login_recipe(package, recipe)


def prepare_fresh(package: str) -> None:
    """Put the app in a logged-out fresh-install state (for login-screen tests).
    App-agnostic: pm clear + launch; the test's own steps take over from the
    first screen."""
    adb.dismiss_anr_dialog()
    try:
        adb._run("shell", "pm", "clear", package)
    except Exception as exc:
        logger.warning("login: pm clear failed for %s: %s", package, exc)
    time.sleep(1)
    try:
        adb.grant_runtime_permissions(package)
    except Exception:
        pass
    adb.launch_main_activity(package)
    time.sleep(5)
    calibrator._dismiss_overlays()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_login_recipe.py -q`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
rm -f /Users/samarthchatli/.git/index.lock 2>/dev/null
git add "untitled folder/qa-automation-engine-product/qa-platform/services/worker_dynamic/worker_dynamic/login.py" "untitled folder/qa-automation-engine-product/qa-platform/tests/test_login_recipe.py"
git commit -m "feat: F3 worker_dynamic/login.py generic login engine"
```

---

## Task 7: worker_dynamic/tasks.py — wire recipe login + per-test `login_state`

**Files:**
- Modify: `services/worker_dynamic/worker_dynamic/tasks.py` (imports; smoke_cases dict ~L103-113; once-at-start login ~L397-405; per-test setup ~L419-446)

- [ ] **Step 1: Add `login` to the worker imports**

Change the import line:

```python
from worker_dynamic import adb, calibrator, chaos_runner, login, maestro_runner, step_executor
```

- [ ] **Step 2: Carry `setup` onto the smoke_cases dict**

In the `smoke_cases = [ { ... } for tc in _all_tc ]` comprehension, add a `setup` key:

```python
                "expected": _expected_from_steps(tc.steps),
                "setup": tc.setup,   # Phase F3 per-test login_state ({"mode": ...} or None)
```

- [ ] **Step 3: Load the recipe + use it for the once-at-start login**

Find the existing block (added in F2):

```python
        try:
            calibrator.load_run_credentials(run_id)
        except Exception as exc:
            logger.warning("dynamic: load_run_credentials: %s", exc)
        try:
            if not calibrator.ensure_logged_in(package_name):
                logger.warning("dynamic: could not confirm login for run_id=%s", run_id)
        except Exception as exc:
            logger.warning("dynamic: ensure_logged_in: %s", exc)
```

Replace it with (loads the recipe once; falls back to legacy inside `login.ensure_logged_in`):

```python
        try:
            calibrator.load_run_credentials(run_id)
        except Exception as exc:
            logger.warning("dynamic: load_run_credentials: %s", exc)
        # Phase F3: load this run's app.login recipe (None ⇒ legacy Shunya path).
        login_recipe = login.load_login_recipe(run_id)
        try:
            if not login.ensure_logged_in(package_name, login_recipe):
                logger.warning("dynamic: could not confirm login for run_id=%s", run_id)
        except Exception as exc:
            logger.warning("dynamic: ensure_logged_in: %s", exc)
```

- [ ] **Step 4: Branch the per-test setup on recipe presence**

Replace the per-test setup block (the `category = calibrator._setup_category(...)` through `prev_category = category` section) with:

```python
                # Per-test setup. Phase F3: when a login recipe is present, use the
                # test's login_state (auto/fresh/current); otherwise keep the legacy
                # Shunya category behaviour byte-for-byte.
                category = calibrator._setup_category(tc["title"] or "")  # legacy + ordering
                setup = tc.get("setup") or {}
                mode = setup.get("mode")
                try:
                    if login_recipe is not None:
                        if mode == "fresh":
                            login.prepare_fresh(package_name)
                        elif mode == "current":
                            pass  # run as-is (e.g. logout tests)
                        else:  # auto (default): ensure the session (idempotent)
                            login.ensure_logged_in(package_name, login_recipe)
                    else:
                        if prev_category == "fresh_login" and category != "fresh_login":
                            calibrator._restore_login_after_fresh(package_name)
                        if category == "fresh_login":
                            calibrator._setup_fresh_login(package_name, tc["title"] or "")
                        elif category == "cart":
                            calibrator._setup_cart(package_name)
                        elif category == "logout":
                            calibrator._setup_logout(package_name)
                        else:
                            calibrator._setup_normal(package_name)
                except Exception as exc:
                    logger.warning("dynamic: setup failed for %s: %s", tc_id, exc)
                prev_category = category
```

- [ ] **Step 5: Verify it compiles**

Run: `.venv/bin/python -m py_compile services/worker_dynamic/worker_dynamic/tasks.py && echo "compile OK"`
Expected: prints `compile OK`.

- [ ] **Step 6: Run the full unit suite (no regressions)**

Run: `.venv/bin/python -m pytest tests/ --ignore=tests/integration -q`
Expected: the F2/F3 tests pass; only the 3 known pre-existing failures remain (`test_maestro_wait_step`, `test_maestro_multi_step_ordering`, `test_generated_by_is_heuristic_v1`).

- [ ] **Step 7: Commit**

```bash
rm -f /Users/samarthchatli/.git/index.lock 2>/dev/null
git add "untitled folder/qa-automation-engine-product/qa-platform/services/worker_dynamic/worker_dynamic/tasks.py"
git commit -m "feat: F3 wire recipe login + per-test login_state in dynamic worker"
```

---

## Task 8: Calibration wiring — deferred (rationale below)

The spec (§6.6) mentioned wiring the recipe into `calibrator.run_calibration` too. On inspection,
`run_calibration` has **no** once-at-start `ensure_logged_in` to swap — it establishes login through
the **same per-category setup loop** as the dynamic worker (`category = _setup_category(title)` →
`_setup_fresh_login` / `_setup_cart` / `_setup_logout` / `_setup_normal`, plus
`_restore_login_after_fresh`). Recipe-wiring it would mean duplicating Task 7's per-test branching
into that loop **and** threading `setup` into calibration's `tc_data`.

**Decision: defer to a follow-up.** Rationale:
- `run_calibration` is the optional AI-vision **assertion-calibration** path, not the "upload an app
  and run its tests" flow — that flow is entirely the dynamic worker (Task 7).
- With no recipe uploaded, calibration uses the legacy path **unchanged** → no regression.
- The only gap is: for a *new* app *with* a recipe, calibration would run without a recipe-driven
  login. Since calibration is a separate, opt-in action (not the core run), this is an acceptable,
  documented limitation to close in a follow-up once Task 7 is validated on-device.

- [ ] **Step 1: Record the deferral** — add a one-line note to `FLUTTER_ENGINE_PLAN.md` Phase F that
  calibration recipe-wiring is a follow-up (mirror Task 7's per-test branching in `run_calibration`
  and add `setup` to calibration's `tc_data`). No code change in this task.

---

## Task 9 (milestone, infra-gated): Shunya recipe authoring + on-device parity

> Not a code task — a validation gate. Requires the Mac worker + emulator + SSH tunnel up (see `FLUTTER_ENGINE_PLAN.md` gotchas). Do this only after Tasks 1–8 land and the worker image is rebuilt/redeployed.

- [ ] **Step 1: Author a Shunya `app.login` recipe** in a copy of the Shunya YAML upload, mirroring the legacy flow: `success_markers` = the authenticated-home markers (e.g. "My Subscription"), `steps` = language → onboarding-skip (optional) → input mobile → Send OTP → input otp. Put the real Shunya test number/OTP in `test_credentials`.

- [ ] **Step 2: Convert the Shunya login-screen tests** to `login_state: { mode: fresh }` and make them self-contained (each writes its own navigation to the phone/OTP screen); convert the two logout tests to `login_state: { mode: current }`.

- [ ] **Step 3: Rebuild + redeploy the Mac worker** (per `FLUTTER_ENGINE_PLAN.md`: `docker compose ... --force-recreate worker_dynamic`) and apply the `0004` migration to the cloud DB.

- [ ] **Step 4: Run the recipe-driven Shunya suite** and record pass/fail per test.

- [ ] **Step 5: Compare to a legacy (no-recipe) run of the same suite.** Success = the recipe-driven run matches the legacy run's pass/fail outcomes (parity). Note any divergence and root-cause (recipe authoring vs. engine).

- [ ] **Step 6: On green parity**, update `FLUTTER_ENGINE_PLAN.md` (F3/F4/F5 ✓) and the project memory; open a follow-up to delete the now-dead Shunya login hardcoding from `calibrator.py`.

---

## Notes / deferred

- **Ordering optimization** (group same-`mode` tests to minimize re-logins) is intentionally out of scope; the existing `_exec_order` sort is left as-is (harmless for recipe uploads). Add later only if runtime is a problem.
- **`cart` generalization** is out of scope (commerce-specific; inert for non-Shunya apps). Same "named setup" pattern can extend to it later.
- **Deleting legacy Shunya login code** is a follow-up after parity (Task 9.6), not part of landing F3.
