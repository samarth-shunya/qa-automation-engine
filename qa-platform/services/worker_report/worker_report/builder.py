"""Assemble JSON + PDF reports from persisted run data (MASTERPLAN §12)."""

from __future__ import annotations

import json
import logging
import tempfile
from html import escape

from qa_db import Endpoint, Execution, Finding, Run, StaticFinding, TestCase

logger = logging.getLogger(__name__)

_HTML_TEMPLATE = """<!doctype html><html><head><meta charset="utf-8">
<style>
body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:32px;color:#1a1a1a}
h1{font-size:22px} h2{font-size:16px;margin-top:24px;border-bottom:1px solid #ddd}
.sev{display:inline-block;padding:2px 8px;border-radius:4px;color:#fff;font-size:11px}
.CRITICAL{background:#c0392b} .HIGH{background:#e67e22}
.MEDIUM{background:#f1c40f;color:#000} .LOW{background:#7f8c8d}
table{border-collapse:collapse;width:100%;font-size:12px}
td,th{border:1px solid #eee;padding:6px;text-align:left}
.card{display:inline-block;margin:6px;padding:10px 16px;border:1px solid #eee;border-radius:6px}
.PASS{color:#27ae60;font-weight:bold} .FAIL{color:#c0392b;font-weight:bold}
</style></head><body>
<h1>QA Report — __PACKAGE__</h1>
<p>Run __RUN_ID__ · status __STATUS__ · risk __RISK__ · est. cost __COST__¢</p>
<div>
  <span class="card">Critical __CRITICAL__</span>
  <span class="card">High __HIGH__</span>
  <span class="card">Medium __MEDIUM__</span>
  <span class="card">Low __LOW__</span>
</div>
<h2>Findings</h2>__FINDINGS_HTML__
<h2>Test Plan (__N_CASES__ cases)</h2>__CASES_HTML__
<h2>Discovered Endpoints</h2>__ENDPOINTS_HTML__
</body></html>"""


def build_json(session, run: Run) -> dict:
    static_findings = session.query(StaticFinding).filter(StaticFinding.run_id == run.id).all()
    findings = session.query(Finding).filter(Finding.run_id == run.id).all()
    cases = (
        session.query(TestCase)
        .filter(TestCase.run_id == run.id)
        .order_by(TestCase.priority.asc())
        .all()
    )
    endpoints = session.query(Endpoint).filter(Endpoint.run_id == run.id).all()

    # Build result maps from per-case Execution rows
    exec_rows = (
        session.query(Execution)
        .filter(Execution.run_id == run.id, Execution.test_case_id.isnot(None))
        .all()
    )
    tc_result_map = {e.test_case_id: e.status for e in exec_rows if e.test_case_id and e.status}
    exec_to_tc_id = {e.id: e.test_case_id for e in exec_rows if e.test_case_id}
    tc_title_map = {c.id: c.title for c in cases}

    return {
        "run_id": str(run.id),
        "status": run.status,
        "mode": run.mode,
        "risk_score": run.risk_score,
        "cost_cents": run.cost_cents,
        "static_report": run.static_report,
        "static_findings": [
            {"category": f.category, "severity": f.severity, "detail": f.detail}
            for f in static_findings
        ],
        "findings": [
            {
                "type": f.type,
                "severity": f.severity,
                "title": f.title,
                "root_cause": f.root_cause,
                "repro_steps": f.repro_steps,
                "suggested_fix": f.suggested_fix,
                "execution_id": str(f.execution_id) if f.execution_id else None,
                "linked_test_case": tc_title_map.get(exec_to_tc_id.get(f.execution_id)) if f.execution_id else None,
            }
            for f in findings
        ],
        "test_cases": [
            {
                "suite": c.suite,
                "title": c.title,
                "rationale": c.rationale,
                "priority": c.priority,
                "steps": c.steps,
                "result": tc_result_map.get(c.id),
            }
            for c in cases
        ],
        "endpoints": [
            {"source": e.source, "method": e.method, "url": e.url_template, "host": e.host}
            for e in endpoints
        ],
    }


def render_pdf(report: dict, dest_path: str) -> bool:
    """Render JSON report to PDF. Returns False on failure (JSON-only fallback)."""
    try:
        from weasyprint import HTML
    except Exception as exc:  # missing system libs, etc.
        logger.warning("weasyprint unavailable: %s", exc)
        return False

    sr = report.get("static_report") or {}
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for f in report["findings"] + report["static_findings"]:
        sev = (f.get("severity") or "").lower()
        if sev in counts:
            counts[sev] += 1

    def _finding_html(f: dict) -> str:
        sev = escape(str(f.get("severity") or ""))
        title = escape(str(f.get("title") or f.get("category") or ""))
        raw_detail = f.get("root_cause") or f.get("detail") or ""
        detail = escape(str(raw_detail) if not isinstance(raw_detail, str) else raw_detail)
        linked = f.get("linked_test_case")
        tc_line = f'<br><small>Test case: {escape(str(linked))}</small>' if linked else ""
        return (
            f'<p><span class="sev {sev}">{sev}</span> <b>{title}</b>'
            f'{tc_line}<br>{detail}</p>'
        )

    findings_html = "".join(
        _finding_html(f)
        for f in report["findings"] + report["static_findings"]
    ) or "<p>No findings.</p>"

    def _result_cell(result: str | None) -> str:
        if result == "PASS":
            return '<td class="PASS">PASS</td>'
        if result == "FAIL":
            return '<td class="FAIL">FAIL</td>'
        return "<td>—</td>"

    cases_html = "<table><tr><th>Suite</th><th>Title</th><th>Result</th><th>Why</th></tr>" + "".join(
        f'<tr><td>{escape(c["suite"])}</td><td>{escape(c["title"])}</td>'
        f'{_result_cell(c.get("result"))}'
        f'<td>{escape(c.get("rationale") or "")}</td></tr>'
        for c in report["test_cases"]
    ) + "</table>"

    endpoints_html = "<table><tr><th>Source</th><th>Host</th><th>URL</th></tr>" + "".join(
        f'<tr><td>{escape(e["source"])}</td><td>{escape(e.get("host") or "")}</td><td>{escape(e["url"])}</td></tr>'
        for e in report["endpoints"]
    ) + "</table>" if report["endpoints"] else "<p>None discovered.</p>"

    html = (
        _HTML_TEMPLATE
        .replace("__PACKAGE__", escape(str(sr.get("package_name") or "unknown")))
        .replace("__RUN_ID__", escape(str(report["run_id"])))
        .replace("__STATUS__", escape(str(report["status"])))
        .replace("__RISK__", escape(str(report.get("risk_score"))))
        .replace("__COST__", escape(str(report.get("cost_cents", 0))))
        .replace("__CRITICAL__", str(counts["critical"]))
        .replace("__HIGH__", str(counts["high"]))
        .replace("__MEDIUM__", str(counts["medium"]))
        .replace("__LOW__", str(counts["low"]))
        .replace("__FINDINGS_HTML__", findings_html)
        .replace("__N_CASES__", str(len(report["test_cases"])))
        .replace("__CASES_HTML__", cases_html)
        .replace("__ENDPOINTS_HTML__", endpoints_html)
    )
    try:
        HTML(string=html).write_pdf(dest_path)
        return True
    except Exception as exc:
        logger.warning("PDF render failed: %s", exc)
        return False


def write_json_tempfile(report: dict) -> str:
    fd, path = tempfile.mkstemp(suffix=".json")
    import os

    with os.fdopen(fd, "w") as fh:
        json.dump(report, fh, indent=2, default=str)
    return path
