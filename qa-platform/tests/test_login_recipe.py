"""Phase F3: the generic, app-agnostic login engine (worker_dynamic/login.py).

Device I/O is stubbed. A mutable `state["present"]` set models what's on screen;
`ui_has` matches against it, so tests drive login/logged-in transitions explicitly.
"""

from __future__ import annotations

import pytest

from worker_dynamic import login


@pytest.fixture
def env(monkeypatch):
    state = {"present": set()}
    for name in ("dismiss_anr_dialog", "force_stop", "grant_runtime_permissions",
                 "launch_main_activity"):
        monkeypatch.setattr(login.adb, name, lambda *a, **k: None)
    monkeypatch.setattr(login.time, "sleep", lambda *_: None)
    monkeypatch.setattr(login.calibrator, "_dismiss_overlays", lambda: None)
    executed: list = []
    monkeypatch.setattr(login.step_executor, "execute_steps",
                        lambda steps: executed.append(steps[0]) or True)
    monkeypatch.setattr(login.step_executor, "ui_has",
                        lambda *needles: any(n in state["present"] for n in needles))
    return state, executed


def test_idempotent_when_already_logged_in(env):
    state, executed = env
    state["present"] = {"Home"}  # already logged in
    ok = login.run_login_recipe("com.x", {
        "steps": [{"action": "tap", "target": "English", "optional": False}],
        "success_markers": ["Home"],
    })
    assert ok is True
    assert executed == []  # up-front check saw success → no login steps run


def test_runs_steps_then_succeeds(env, monkeypatch):
    state, executed = env
    state["present"] = {"English"}  # on the login screen
    def _exec(steps):               # completing a step logs us in
        executed.append(steps[0])
        state["present"] = {"Home"}
        return True
    monkeypatch.setattr(login.step_executor, "execute_steps", _exec)
    ok = login.run_login_recipe("com.x", {
        "steps": [{"action": "input", "target": "English", "value": "x", "optional": False}],
        "success_markers": ["Home"],
    })
    assert ok is True
    assert len(executed) == 1


def test_optional_step_skipped_when_target_absent(env, monkeypatch):
    state, executed = env
    state["present"] = {"phone"}    # login screen shows 'phone', not 'English'
    def _exec(steps):
        executed.append(steps[0])
        state["present"] = {"Home"}
        return True
    monkeypatch.setattr(login.step_executor, "execute_steps", _exec)
    ok = login.run_login_recipe("com.x", {
        "steps": [
            {"action": "tap", "target": "English", "optional": True},              # absent → skip
            {"action": "input", "target": "phone", "value": "1", "optional": False},  # present → run
        ],
        "success_markers": ["Home"],
    })
    assert ok is True
    assert [s["target"] for s in executed] == ["phone"]  # optional absent step skipped


def test_returns_false_when_never_logged_in(env):
    state, executed = env
    state["present"] = {"English"}  # stuck on the login screen forever
    ok = login.run_login_recipe("com.x", {
        "steps": [{"action": "tap", "target": "English", "optional": False}],
        "success_markers": ["Home"],
    })
    assert ok is False


def test_ensure_logged_in_falls_back_to_legacy_when_no_recipe(monkeypatch):
    called = {}
    monkeypatch.setattr(login.calibrator, "ensure_logged_in",
                        lambda pkg: called.update(pkg=pkg) or True)
    ok = login.ensure_logged_in("com.x", None)
    assert ok is True
    assert called["pkg"] == "com.x"
