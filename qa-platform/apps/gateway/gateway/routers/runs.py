"""Run routes — submit, list, detail, findings, test cases, report links, cancel."""

from __future__ import annotations

import io
import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from qa_core.celery_app import TASK_DYNAMIC, TASK_PARSE, TASK_STATIC, enqueue
from qa_core.pubsub import _sync_client, get_latest_frame
from qa_core.storage import presign_get
from qa_db import (
    AppUpload,
    Endpoint,
    Execution,
    Finding,
    Run,
    StaticFinding,
    TestCase,
    TestCaseUpload,
    session_scope,
)
from qa_shared import (
    CreateRunRequest,
    CreateRunResponse,
    EndpointView,
    FindingView,
    RunMode,
    RunStatus,
    Severity,
    SeverityCounts,
    Suite,
    TestCaseView,
)
from qa_shared.api import RunSummary

router = APIRouter(prefix="/runs", tags=["runs"])


def _counts(session, run_id: UUID) -> SeverityCounts:
    counts = SeverityCounts()
    all_findings = (
        session.query(Finding).filter(Finding.run_id == run_id).all()
        + session.query(StaticFinding).filter(StaticFinding.run_id == run_id).all()
    )
    for f in all_findings:
        sev = (f.severity or "").lower()
        if hasattr(counts, sev):
            setattr(counts, sev, getattr(counts, sev) + 1)
    return counts


@router.post("", response_model=CreateRunResponse, status_code=202)
def create_run(body: CreateRunRequest) -> CreateRunResponse:
    with session_scope() as session:
        upload = session.get(AppUpload, body.upload_id)
        if upload is None:
            raise HTTPException(status_code=404, detail="APK upload not found")

        tc_upload = session.get(TestCaseUpload, body.test_case_upload_id)
        if tc_upload is None:
            raise HTTPException(status_code=404, detail="Test case upload not found")

        if not (body.ownership_attested or upload.ownership_attested):
            raise HTTPException(
                status_code=403,
                detail=(
                    "Ownership attestation required — check the box confirming"
                    " you own or are authorized to test this app"
                ),
            )
        if body.ownership_attested:
            upload.ownership_attested = True

        run = Run(
            upload_id=upload.id,
            test_case_upload_id=tc_upload.id,
            status=RunStatus.QUEUED.value,
            mode="FULL",
        )
        session.add(run)
        session.flush()
        run_id = run.id

    enqueue(TASK_STATIC, run_id=str(run_id))  # extracts package_name for the emulator
    enqueue(TASK_PARSE, run_id=str(run_id))
    return CreateRunResponse(run_id=run_id, status=RunStatus.QUEUED)


@router.get("", response_model=list[RunSummary])
def list_runs(limit: int = Query(50, le=200)) -> list[RunSummary]:
    with session_scope() as session:
        rows = session.query(Run).order_by(Run.created_at.desc()).limit(limit).all()
        return [_to_summary(session, r) for r in rows]


@router.get("/{run_id}", response_model=RunSummary)
def get_run(run_id: UUID) -> RunSummary:
    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return _to_summary(session, run)


def _to_summary(session, run: Run) -> RunSummary:
    had_execution = (
        session.query(Execution).filter(Execution.run_id == run.id).count() > 0
    )
    runtime_ep_count = (
        session.query(Endpoint)
        .filter(Endpoint.run_id == run.id, Endpoint.source == "RUNTIME")
        .count()
    )
    return RunSummary(
        run_id=run.id,
        status=RunStatus(run.status),
        mode=RunMode(run.mode),
        risk_score=run.risk_score,
        cost_cents=run.cost_cents,
        created_at=run.created_at,
        finished_at=run.finished_at,
        finding_counts=_counts(session, run.id),
        had_execution=had_execution,
        error_detail=run.error_detail,
        runtime_endpoint_count=runtime_ep_count,
    )


@router.get("/{run_id}/findings", response_model=list[FindingView])
def get_findings(
    run_id: UUID,
    severity: str | None = None,
    type: str | None = None,
) -> list[FindingView]:
    with session_scope() as session:
        q = session.query(Finding).filter(Finding.run_id == run_id)
        if severity:
            q = q.filter(Finding.severity == severity.upper())
        if type:
            q = q.filter(Finding.type == type)
        runtime = [
            FindingView(
                id=f.id,
                execution_id=f.execution_id,
                type=f.type or "",
                severity=Severity(f.severity) if f.severity else Severity.LOW,
                title=f.title or "",
                root_cause=f.root_cause,
                repro_steps=f.repro_steps or [],
                suggested_fix=f.suggested_fix,
                screenshot_url=presign_get(f.screenshot_key) if f.screenshot_key else None,
            )
            for f in q.all()
        ]

        sq = session.query(StaticFinding).filter(StaticFinding.run_id == run_id)
        if severity:
            sq = sq.filter(StaticFinding.severity == severity.upper())
        static = [
            FindingView(
                id=f.id,
                execution_id=None,
                type=f.category or "",
                severity=Severity(f.severity) if f.severity else Severity.LOW,
                title=" ".join(w.capitalize() for w in (f.category or "").split("_")),
                root_cause=str(f.detail) if f.detail else None,
                repro_steps=[],
                suggested_fix=None,
                screenshot_url=None,
            )
            for f in sq.all()
        ]

        return static + runtime


@router.get("/{run_id}/test-cases", response_model=list[TestCaseView])
def get_test_cases(run_id: UUID) -> list[TestCaseView]:
    with session_scope() as session:
        rows = (
            session.query(TestCase)
            .filter(TestCase.run_id == run_id)
            .order_by(TestCase.priority.asc())
            .all()
        )
        # Build a map of test_case_id → execution status (most recent execution wins)
        exec_rows = (
            session.query(Execution)
            .filter(Execution.run_id == run_id, Execution.test_case_id.isnot(None))
            .all()
        )
        result_map: dict = {}
        for e in exec_rows:
            if e.test_case_id and e.status:
                result_map[e.test_case_id] = e.status

        return [
            TestCaseView(
                id=t.id,
                suite=Suite(t.suite) if t.suite else Suite.SMOKE,
                title=t.title or "",
                rationale=t.rationale or "",
                priority=t.priority,
                steps=t.steps or [],
                result=result_map.get(t.id),
                assertion_text=t.assertion_text,
                module=t.module,
            )
            for t in rows
        ]


def _expected_of(tc: TestCase) -> str:
    """The oracle text for a test case: calibrated assertion_text, else the last
    assert_visible step's target (Phase E auto-assertion)."""
    if tc.assertion_text:
        return tc.assertion_text
    for s in reversed(tc.steps or []):
        if isinstance(s, dict) and s.get("action") == "assert_visible" and s.get("target"):
            return str(s["target"])
    return ""


def _steps_text(tc: TestCase) -> str:
    parts = []
    for s in tc.steps or []:
        if not isinstance(s, dict):
            continue
        act = s.get("action") or ""
        tgt = s.get("target") or s.get("value") or ""
        parts.append(f"{act} {tgt}".strip())
    return "\n".join(parts)


@router.get("/{run_id}/export.xlsx")
def export_results(run_id: UUID) -> StreamingResponse:
    """Download the run's test cases with execution results filled in, as an xlsx
    (the executed version of the uploaded suite — one row per test case)."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        tcs = (
            session.query(TestCase)
            .filter(TestCase.run_id == run_id)
            .order_by(TestCase.module.asc(), TestCase.priority.asc())
            .all()
        )
        exec_rows = (
            session.query(Execution)
            .filter(Execution.run_id == run_id, Execution.test_case_id.isnot(None))
            .all()
        )
        status_map: dict = {}
        dur_map: dict = {}
        exec_tc: dict = {}
        for e in exec_rows:
            exec_tc[e.id] = e.test_case_id
            if e.test_case_id and e.status:
                status_map[e.test_case_id] = e.status
            if e.test_case_id and e.duration_ms:
                dur_map[e.test_case_id] = e.duration_ms
        remark_map: dict = {}
        for f in session.query(Finding).filter(Finding.run_id == run_id).all():
            tcid = exec_tc.get(f.execution_id)
            if tcid and tcid not in remark_map and (f.title or f.root_cause):
                remark_map[tcid] = f.title or f.root_cause

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Results"
        hdr = ["Test Case ID", "Module", "Feature / Scenario", "Test Steps",
               "Expected Result", "Status", "Duration (ms)", "Remarks"]
        ws.append(hdr)
        hfont = Font(bold=True, color="FFFFFF")
        hfill = PatternFill("solid", fgColor="374151")
        for c in ws[1]:
            c.font = hfont
            c.fill = hfill
        status_fill = {
            "PASS": PatternFill("solid", fgColor="DCFCE7"),
            "FAIL": PatternFill("solid", fgColor="FEE2E2"),
            "BLOCKED": PatternFill("solid", fgColor="FEF9C3"),
            "FLAKY": PatternFill("solid", fgColor="FEF9C3"),
        }
        r = 2
        for t in tcs:
            title = t.title or ""
            if " · " in title:
                tid, scen = title.split(" · ", 1)
            else:
                tid, scen = "", title
            status = status_map.get(t.id, "Not Run")
            ws.append([tid, t.module or "", scen, _steps_text(t), _expected_of(t),
                       status, dur_map.get(t.id, ""), remark_map.get(t.id, "")])
            fill = status_fill.get(status)
            if fill:
                ws.cell(row=r, column=6).fill = fill
            r += 1
        for col, w in {"A": 12, "B": 24, "C": 34, "D": 40, "E": 30,
                       "F": 10, "G": 12, "H": 40}.items():
            ws.column_dimensions[col].width = w
        ws.freeze_panes = "A2"

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

    fname = f"results_{str(run_id)[:8]}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/{run_id}/endpoints", response_model=list[EndpointView])
def get_endpoints(run_id: UUID, source: str | None = None) -> list[EndpointView]:
    with session_scope() as session:
        q = session.query(Endpoint).filter(Endpoint.run_id == run_id)
        if source:
            q = q.filter(Endpoint.source == source.upper())
        return [
            EndpointView(
                id=ep.id,
                source=ep.source or "",
                method=ep.method,
                url_template=ep.url_template,
                host=ep.host,
                auth_type=ep.auth_type,
                observed_status=ep.observed_status,
                latency_ms=ep.latency_ms,
            )
            for ep in q.order_by(Endpoint.host).all()
        ]


@router.get("/{run_id}/latest-frame")
def get_latest_frame_url(run_id: UUID) -> dict[str, str | None]:
    """REST fallback for live screenshot when WebSocket is unavailable."""
    key = get_latest_frame(str(run_id))
    if not key:
        return {"url": None, "key": None}
    return {"url": presign_get(key), "key": key}


@router.delete("/{run_id}", status_code=202)
def cancel_run(run_id: UUID) -> dict[str, str]:
    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        if run.status in (RunStatus.DONE.value, RunStatus.FAILED.value):
            raise HTTPException(status_code=409, detail="Run already finished")
        run.status = RunStatus.CANCELLED.value
    return {"run_id": str(run_id), "status": RunStatus.CANCELLED.value}


@router.post("/{run_id}/rerun", status_code=202)
def rerun_run(run_id: UUID) -> dict[str, str]:
    """Re-execute this run's dynamic test suite on the device.

    Reuses the run's existing test cases and their calibrated assertion_text as
    the pass/fail oracle. Clears prior execution artifacts (executions, dynamic
    findings, step events) for a clean re-run, resets status, drops the stale
    enqueue-gate + device-lease keys, then enqueues the dynamic task directly.
    """
    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        tc_count = session.query(TestCase).filter(TestCase.run_id == run_id).count()
        if tc_count == 0:
            raise HTTPException(status_code=409, detail="Run has no test cases to run")
        # Wipe prior execution results so the re-run starts clean.
        rid = str(run_id)
        session.execute(
            text(
                "DELETE FROM step_events WHERE execution_id IN "
                "(SELECT id FROM executions WHERE run_id = :rid)"
            ),
            {"rid": rid},
        )
        session.execute(text("DELETE FROM findings WHERE run_id = :rid"), {"rid": rid})
        session.execute(text("DELETE FROM executions WHERE run_id = :rid"), {"rid": rid})
        run.status = RunStatus.PARSED.value
        run.error_detail = None

    # Drop stale coordination keys so the task can start immediately. Also clear
    # any prior test-selection filter so a plain re-run executes the full suite.
    try:
        _sync_client().delete(
            f"run:{run_id}:dynamic_enqueued",
            "emulator:lock",
            f"run:{run_id}:only_test_ids",
        )
    except Exception:
        pass

    enqueue(TASK_DYNAMIC, run_id=str(run_id))
    return {"run_id": str(run_id), "status": "queued"}


@router.post("/{run_id}/run-selected", status_code=202)
def run_selected(run_id: UUID, body: dict) -> dict[str, str]:
    """Re-run only a chosen subset of this run's test cases.

    Body accepts ``{"modules": [...]}`` and/or ``{"test_case_ids": [...]}``. The
    union is resolved to a set of test-case ids, stashed in Redis
    (``run:{id}:only_test_ids``) for the dynamic worker to filter on, prior
    execution artifacts are cleared, and the dynamic task is enqueued.
    """
    modules = {str(m) for m in (body.get("modules") or [])}
    wanted_ids = {str(x) for x in (body.get("test_case_ids") or [])}
    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        rows = session.query(TestCase).filter(TestCase.run_id == run_id).all()
        selected = [
            str(t.id)
            for t in rows
            if str(t.id) in wanted_ids or (t.module is not None and t.module in modules)
        ]
        if not selected:
            raise HTTPException(status_code=409, detail="No test cases matched the selection")
        rid = str(run_id)
        session.execute(
            text(
                "DELETE FROM step_events WHERE execution_id IN "
                "(SELECT id FROM executions WHERE run_id = :rid)"
            ),
            {"rid": rid},
        )
        session.execute(text("DELETE FROM findings WHERE run_id = :rid"), {"rid": rid})
        session.execute(text("DELETE FROM executions WHERE run_id = :rid"), {"rid": rid})
        run.status = RunStatus.PARSED.value
        run.error_detail = None

    try:
        client = _sync_client()
        client.delete(f"run:{run_id}:dynamic_enqueued", "emulator:lock")
        client.set(f"run:{run_id}:only_test_ids", json.dumps(selected), ex=3600)
    except Exception:
        pass

    enqueue(TASK_DYNAMIC, run_id=str(run_id))
    return {"run_id": str(run_id), "status": "queued", "selected": str(len(selected))}


@router.get("/{run_id}/calibration-sources")
def calibration_sources(run_id: UUID) -> list[dict]:
    """List prior runs (any app) that carry calibration, to copy into this run.

    Calibration is app-specific, so each entry is labelled with its app package
    and date. Runs for the SAME package as this run are flagged and sorted first
    (the obvious default), but any calibration can be chosen. Excludes this run.
    """
    with session_scope() as session:
        target = session.get(Run, run_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Run not found")
        target_pkg = target.upload.package_name if target.upload else None
        cal_run_ids = [
            r[0]
            for r in session.query(TestCase.run_id)
            .filter(TestCase.assertion_text.isnot(None))
            .distinct()
            .all()
        ]
        out: list[dict] = []
        for rid in cal_run_ids:
            if rid == run_id:
                continue
            r = session.get(Run, rid)
            if r is None:
                continue
            calibrated = (
                session.query(TestCase)
                .filter(TestCase.run_id == rid, TestCase.assertion_text.isnot(None))
                .count()
            )
            total = session.query(TestCase).filter(TestCase.run_id == rid).count()
            pkg = r.upload.package_name if r.upload else None
            out.append(
                {
                    "run_id": str(rid),
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "package_name": pkg,
                    "calibrated": calibrated,
                    "total": total,
                    "same_app": bool(target_pkg and pkg == target_pkg),
                }
            )
        # Same-app first, then most-recent first.
        out.sort(key=lambda x: (x["same_app"], x["created_at"] or ""), reverse=True)
        return out


@router.post("/{run_id}/apply-calibration")
def apply_calibration(run_id: UUID, body: dict) -> dict[str, str | int]:
    """Copy calibration (assertion_text + steps + module) from a chosen source run
    into this run's test cases, matched by test title. Returns how many were updated."""
    source_id = body.get("source_run_id")
    if not source_id:
        raise HTTPException(status_code=400, detail="source_run_id required")
    try:
        src_uuid = UUID(str(source_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid source_run_id")
    with session_scope() as session:
        if session.get(Run, run_id) is None:
            raise HTTPException(status_code=404, detail="Run not found")
        src_cases = session.query(TestCase).filter(TestCase.run_id == src_uuid).all()
        by_title: dict[str, TestCase] = {}
        for t in src_cases:
            key = (t.title or "").strip().lower()
            if key and key not in by_title:
                by_title[key] = t
        updated = 0
        for t in session.query(TestCase).filter(TestCase.run_id == run_id).all():
            src = by_title.get((t.title or "").strip().lower())
            if src is not None and src.assertion_text is not None:
                t.assertion_text = src.assertion_text
                t.steps = src.steps
                t.module = src.module
                updated += 1
    return {"updated": updated, "source_run_id": str(source_id)}
