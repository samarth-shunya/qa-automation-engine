"""Generate Maestro YAML flows from TestPlan steps and execute them (MASTERPLAN §11).

Maestro YAML format:
    appId: com.example.app
    ---
    - launchApp:
        appId: com.example.app
    - tapOn:
        text: "Login"
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import tempfile

import defusedxml.ElementTree as ET
import yaml
from qa_shared.enums import StepAction

logger = logging.getLogger(__name__)

_ACTION_MAP: dict[str, str] = {
    StepAction.LAUNCH: "launchApp",
    StepAction.TAP: "tapOn",
    StepAction.INPUT: "inputText",
    StepAction.BACK: "pressKey",
    StepAction.WAIT: "delay",
    StepAction.ASSERT_VISIBLE: "assertVisible",
    StepAction.SCROLL: "scroll",
    StepAction.SWIPE: "swipe",
}

_MAESTRO_ENV = {
    **os.environ,
    "MAESTRO_DRIVER_STARTUP_TIMEOUT": "30000",
    "MAESTRO_CLI_NO_ANALYTICS": "1",
}


def _step_to_maestro(step: dict, package: str) -> list[dict] | dict | None:
    """Convert a TestStep dict to one or more Maestro flow command dicts."""
    action = step.get("action", "")
    target = step.get("target") or ""
    value = step.get("value") or ""

    if action == StepAction.LAUNCH:
        return {"launchApp": {"appId": package}}
    if action == StepAction.TAP:
        return {"tapOn": {"text": target, "optional": True}} if target else None
    if action == StepAction.INPUT:
        # Tap the target field first to focus it, then type the value.
        # Without the tap, inputText types into whatever currently has focus.
        cmds: list[dict] = []
        if target:
            cmds.append({"tapOn": {"text": target, "optional": True}})
        if value:
            cmds.append({"inputText": value})
        return cmds if cmds else None
    if action == StepAction.BACK:
        return {"pressKey": "Back"}
    if action == StepAction.WAIT:
        try:
            ms = int(value) if value else 0
        except ValueError:
            ms = 0
        if ms >= 500:
            return {"waitForAnimationToEnd": {"timeout": ms}}
        return None
    if action == StepAction.ASSERT_VISIBLE:
        # Hard assertion — if the element isn't visible the flow fails → FAIL result.
        # optional=True would make every test pass regardless of app state.
        return {"assertVisible": {"text": target}} if target else None
    if action == StepAction.SCROLL:
        return {"scroll": None}
    if action == StepAction.SWIPE:
        direction = value.upper() if value else "UP"
        return {"swipe": {"direction": direction}}
    return None


def generate_flow(package: str, steps: list[dict], *, reset_state: bool = True) -> str:
    """Build a Maestro YAML string from a list of TestStep dicts.

    reset_state=True (default): prepend stopApp + launchApp so every test starts
    from a clean slate regardless of what the YAML steps say. Use this for full
    test-case flows (both batch and individual).

    reset_state=False: original behaviour — no forced prepend. Only adds launchApp
    if the steps list produces zero commands. Use this for single-step self-heal
    flows where the app is already running and we don't want to restart it.
    """
    if not package:
        raise ValueError("package name is required — cannot generate a Maestro flow without it")

    if reset_state:
        # stopApp resets state between tests when running in a shared Maestro session
        # (batch mode). launchApp opens the app fresh. Skip explicit LAUNCH steps in
        # the input — they're already covered by the prepended launchApp.
        commands: list[dict] = [
            {"stopApp": {"appId": package}},
            {"launchApp": {"appId": package}},
        ]
        for step in steps:
            if step.get("action") == StepAction.LAUNCH:
                continue
            cmd = _step_to_maestro(step, package)
            if cmd is None:
                continue
            if isinstance(cmd, list):
                commands.extend(cmd)
            else:
                commands.append(cmd)
    else:
        # Single-step self-heal path: don't restart the app, just run the step.
        commands = []
        for step in steps:
            cmd = _step_to_maestro(step, package)
            if cmd is None:
                continue
            if isinstance(cmd, list):
                commands.extend(cmd)
            else:
                commands.append(cmd)
        if not commands:
            commands = [{"launchApp": {"appId": package}}]

    header = f"appId: {package}\n---\n"
    body = yaml.dump(commands, default_flow_style=False, allow_unicode=True)
    return header + body


def run_batch_flows(
    flows_by_id: dict[str, str],
    timeout: int = 600,
) -> dict[str, tuple[bool, str]]:
    """Run all flows in a single Maestro JVM session — the main speedup over run_flow().

    Starts Maestro once, runs every flow in sequence, returns per-test results from
    the JUnit XML that Maestro writes. For 84 tests this saves ~80 JVM startups
    (~5–8s each) = several minutes off total runtime.

    flows_by_id: {tc_id: yaml_string}
    Returns:     {tc_id: (passed, error_snippet)}
    """
    if not flows_by_id:
        return {}

    tmpdir = tempfile.mkdtemp(prefix="maestro_batch_")
    results_xml = os.path.join(tmpdir, "results.xml")
    flows_dir = os.path.join(tmpdir, "flows")
    os.makedirs(flows_dir)
    proc = None

    try:
        # Write each flow as <tc_id>.yaml so we can map filenames back to IDs.
        for tc_id, yaml_str in flows_by_id.items():
            flow_path = os.path.join(flows_dir, f"{tc_id}.yaml")
            with open(flow_path, "w", encoding="utf-8") as f:
                f.write(yaml_str)

        serial = os.environ.get("ANDROID_SERIAL", "")
        cmd = ["maestro", "test", "--format", "JUNIT", "--output", results_xml]
        if serial:
            cmd += ["--udid", serial]
        cmd.append(flows_dir)

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env=_MAESTRO_ENV,
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
            proc.communicate()
            logger.error("maestro batch timed out after %ds", timeout)
            return {tc_id: (False, "batch timeout") for tc_id in flows_by_id}

        combined = (
            stdout.decode("utf-8", errors="replace")
            + "\n"
            + stderr.decode("utf-8", errors="replace")
        ).strip()
        logger.info("maestro batch exit=%d output_tail=%s", proc.returncode, combined[-500:])

        results: dict[str, tuple[bool, str]] = {}
        if os.path.exists(results_xml):
            try:
                tree = ET.parse(results_xml)
                root = tree.getroot()
                for tc_elem in root.findall(".//testcase"):
                    # Maestro uses the flow filename (possibly with .yaml) as name
                    raw = tc_elem.get("name", "")
                    tc_id_parsed = raw.removesuffix(".yaml")
                    if tc_id_parsed not in flows_by_id:
                        continue
                    failure = tc_elem.find("failure")
                    passed = failure is None
                    snippet = ""
                    if failure is not None:
                        snippet = (failure.text or failure.get("message", ""))[-3000:]
                    results[tc_id_parsed] = (passed, snippet)
            except Exception as exc:
                logger.warning("batch: JUnit XML parse failed: %s", exc)
        else:
            logger.warning("batch: no JUnit XML produced — Maestro may have crashed")

        # Any test not in the XML failed (Maestro aborted before reaching it)
        for tc_id in flows_by_id:
            if tc_id not in results:
                results[tc_id] = (False, combined[-1000:] if combined else "no result recorded")

        return results

    except FileNotFoundError:
        logger.error("maestro binary not found — install Maestro CLI")
        return {tc_id: (False, "maestro not installed") for tc_id in flows_by_id}
    except Exception as exc:
        logger.error("maestro run_batch_flows: %s", exc)
        return {tc_id: (False, str(exc)) for tc_id in flows_by_id}
    finally:
        if proc is not None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
        shutil.rmtree(tmpdir, ignore_errors=True)


def run_flow(flow_yaml: str, timeout: int = 90) -> tuple[bool, str]:
    """Write flow to a temp file and run it with Maestro CLI.

    Returns (passed, combined_output). Never raises — caller handles failures.

    Uses a new process group (start_new_session=True) so that when the timeout
    fires we can kill the entire group — including the Java subprocess that
    Maestro spawns. Without this, Java keeps the stdout pipe open after maestro
    is killed, causing communicate() to block forever.
    """
    path = None
    proc = None
    try:
        with tempfile.NamedTemporaryFile(
            suffix=".yaml", mode="w", delete=False, encoding="utf-8"
        ) as f:
            f.write(flow_yaml)
            path = f.name

        serial = os.environ.get("ANDROID_SERIAL", "")
        cmd = ["maestro", "test"]
        if serial:
            cmd += ["--udid", serial]
        cmd.append(path)

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env=_MAESTRO_ENV,
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
            proc.communicate()
            logger.error("maestro flow timed out after %ds", timeout)
            return False, "timeout"

        output = (stdout.decode("utf-8", errors="replace") + "\n" + stderr.decode("utf-8", errors="replace")).strip()
        passed = proc.returncode == 0
        if not passed:
            logger.warning("maestro flow failed:\n%s", output[-2000:])
        return passed, output
    except FileNotFoundError:
        logger.error("maestro binary not found — install Maestro CLI")
        return False, "maestro not installed"
    except Exception as exc:
        logger.error("maestro run_flow: %s", exc)
        return False, str(exc)
    finally:
        if proc is not None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
        if path and os.path.exists(path):
            os.unlink(path)
