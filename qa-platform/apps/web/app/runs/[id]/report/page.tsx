"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Download,
  ChevronDown,
  ChevronUp,
  Shield,
  Zap,
  AlertCircle,
  Loader2,
  ExternalLink,
} from "lucide-react";
import { clsx } from "clsx";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { RunStatusBadge } from "@/components/RunStatusBadge";
import {
  getRun,
  getFindings,
  getTestCases,
  reportPdfUrl,
  reportJsonUrl,
  type RunSummary,
  type FindingView,
  type TestCaseView,
  type Suite,
  type Severity,
} from "@/lib/api";

const SEVERITY_ORDER: Severity[] = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];

const SEVERITY_VARIANT = {
  CRITICAL: "critical",
  HIGH: "high",
  MEDIUM: "medium",
  LOW: "low",
} as const;

const SUITE_LABEL: Record<Suite, string> = {
  smoke: "Smoke",
  functional: "Functional",
  edge: "Edge",
  api: "API",
  a11y: "Accessibility",
  chaos: "Chaos",
};

function SeverityCard({
  label,
  count,
  color,
  ringColor,
}: {
  label: string;
  count: number;
  color: string;
  ringColor: string;
}) {
  return (
    <Card className={clsx("text-center py-4 border", ringColor)}>
      <p className={clsx("text-3xl font-bold", color)}>{count}</p>
      <p className="text-xs text-[#6a7b8a] mt-1 font-medium uppercase tracking-wider">
        {label}
      </p>
    </Card>
  );
}

function FindingRow({ finding }: { finding: FindingView }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="border border-[#e2e9ed] rounded-xl overflow-hidden">
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center gap-3 p-4 bg-[#ffffff] hover:bg-[#ffffff] transition-colors text-left"
      >
        <Badge variant={SEVERITY_VARIANT[finding.severity]}>
          {finding.severity}
        </Badge>
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium text-ink truncate">
            {finding.title}
          </p>
          {finding.root_cause && !expanded && (
            <p className="text-xs text-[#6a7b8a] truncate mt-0.5">
              {finding.root_cause}
            </p>
          )}
        </div>
        <span className="text-xs text-[#94a3b0] flex-shrink-0">
          {finding.type}
        </span>
        {expanded ? (
          <ChevronUp className="w-4 h-4 text-[#94a3b0] flex-shrink-0" />
        ) : (
          <ChevronDown className="w-4 h-4 text-[#94a3b0] flex-shrink-0" />
        )}
      </button>

      {expanded && (
        <div className="p-4 border-t border-[#e2e9ed] bg-[#f2f6f5] space-y-3">
          {finding.root_cause && (
            <div>
              <p className="text-xs font-semibold text-[#6a7b8a] uppercase tracking-wider mb-1">
                Root Cause
              </p>
              <p className="text-sm text-[#40566a]">{finding.root_cause}</p>
            </div>
          )}

          {finding.repro_steps.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-[#6a7b8a] uppercase tracking-wider mb-1">
                Repro Steps
              </p>
              <ol className="space-y-1">
                {finding.repro_steps.map((step, i) => (
                  <li key={i} className="text-sm text-[#40566a] flex gap-2">
                    <span className="text-[#94a3b0] flex-shrink-0 min-w-[1rem]">
                      {i + 1}.
                    </span>
                    {step}
                  </li>
                ))}
              </ol>
            </div>
          )}

          {finding.suggested_fix && (
            <div>
              <p className="text-xs font-semibold text-[#6a7b8a] uppercase tracking-wider mb-1">
                Suggested Fix
              </p>
              <p className="text-sm text-leaf-300/90">{finding.suggested_fix}</p>
            </div>
          )}

          {finding.screenshot_url && (
            <div>
              <p className="text-xs font-semibold text-[#6a7b8a] uppercase tracking-wider mb-1">
                Screenshot
              </p>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={finding.screenshot_url}
                alt="Finding screenshot"
                className="rounded-lg max-h-48 object-cover border border-[#e2e9ed]"
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function ReportPage({
  params,
}: {
  params: { id: string };
}) {
  const { id: runId } = params;

  const [run, setRun] = useState<RunSummary | null>(null);
  const [findings, setFindings] = useState<FindingView[]>([]);
  const [testCases, setTestCases] = useState<TestCaseView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [severityFilter, setSeverityFilter] = useState<Severity | "ALL">(
    "ALL"
  );

  useEffect(() => {
    Promise.all([getRun(runId), getFindings(runId), getTestCases(runId)])
      .then(([runData, finds, cases]) => {
        setRun(runData);
        setFindings(
          finds.sort(
            (a, b) =>
              SEVERITY_ORDER.indexOf(a.severity) -
              SEVERITY_ORDER.indexOf(b.severity)
          )
        );
        setTestCases(cases);
      })
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Failed to load report")
      );
  }, [runId]);

  if (error) {
    return (
      <div className="max-w-2xl mx-auto px-6 py-12 text-center">
        <AlertCircle className="w-8 h-8 text-red-600 mx-auto mb-3" />
        <p className="text-sm text-red-600">{error}</p>
        <Link
          href={`/runs/${runId}`}
          className="text-xs text-brand-400 hover:text-brand-300 mt-3 inline-block"
        >
          ← Back to run
        </Link>
      </div>
    );
  }

  if (!run) {
    return (
      <div className="max-w-2xl mx-auto px-6 py-12 flex items-center justify-center gap-3 text-[#6a7b8a]">
        <Loader2 className="w-5 h-5 animate-spin" />
        <span className="text-sm">Loading report…</span>
      </div>
    );
  }

  const casesBySuite = testCases.reduce<Record<string, TestCaseView[]>>(
    (acc, tc) => {
      (acc[tc.suite] ??= []).push(tc);
      return acc;
    },
    {}
  );

  const filteredFindings =
    severityFilter === "ALL"
      ? findings
      : findings.filter((f) => f.severity === severityFilter);

  const totalFindings = findings.length;

  return (
    <div className="max-w-4xl mx-auto px-6 py-8 space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Link
              href={`/runs/${runId}`}
              className="text-[#6a7b8a] hover:text-ink transition-colors"
            >
              <ArrowLeft className="w-4 h-4" />
            </Link>
            <h1 className="text-lg font-semibold text-ink">
              Report{" "}
              <span className="font-mono text-[#6a7b8a] text-base">
                {runId.slice(0, 8)}
              </span>
            </h1>
          </div>
          <div className="flex items-center gap-2 pl-6">
            <RunStatusBadge status={run.status} />
            {run.finished_at && (
              <span className="text-xs text-[#6a7b8a]">
                Finished {new Date(run.finished_at).toLocaleString()}
              </span>
            )}
            {run.cost_cents > 0 && (
              <span className="text-xs text-[#6a7b8a]">
                · ${(run.cost_cents / 100).toFixed(3)} AI cost
              </span>
            )}
          </div>
        </div>

        {/* Downloads */}
        <div className="flex items-center gap-2 flex-shrink-0">
          <a
            href={reportJsonUrl(runId)}
            target="_blank"
            rel="noopener noreferrer"
          >
            <Button variant="secondary">
              <Download className="w-4 h-4" />
              JSON
              <ExternalLink className="w-3 h-3 opacity-50" />
            </Button>
          </a>
          <a
            href={reportPdfUrl(runId)}
            target="_blank"
            rel="noopener noreferrer"
          >
            <Button>
              <Download className="w-4 h-4" />
              PDF
              <ExternalLink className="w-3 h-3 opacity-50" />
            </Button>
          </a>
        </div>
      </div>

      {/* Summary cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <SeverityCard
          label="Critical"
          count={run.finding_counts.critical}
          color="text-red-600"
          ringColor="border-red-500/20"
        />
        <SeverityCard
          label="High"
          count={run.finding_counts.high}
          color="text-orange-600"
          ringColor="border-orange-500/20"
        />
        <SeverityCard
          label="Medium"
          count={run.finding_counts.medium}
          color="text-amber-600"
          ringColor="border-amber-500/20"
        />
        <SeverityCard
          label="Low"
          count={run.finding_counts.low}
          color="text-brand-600"
          ringColor="border-blue-500/20"
        />
      </div>

      {/* Metadata row */}
      {(() => {
        const passed = testCases.filter((t) => t.result === "PASS").length;
        const failed = testCases.filter((t) => t.result === "FAIL").length;
        const ran = passed + failed;
        return (
          <div className="grid grid-cols-4 gap-3">
            <Card className="text-center py-3">
              <p className="text-xl font-bold text-ink">{totalFindings}</p>
              <p className="text-xs text-[#6a7b8a] mt-1">Total Findings</p>
            </Card>
            <Card className="text-center py-3">
              <p className="text-xl font-bold text-ink">{testCases.length}</p>
              <p className="text-xs text-[#6a7b8a] mt-1">Test Cases</p>
            </Card>
            <Card className="text-center py-3">
              <p className="text-xl font-bold">
                {ran > 0 ? (
                  <>
                    <span className="text-leaf-400">{passed}</span>
                    <span className="text-[#94a3b0] text-base"> / </span>
                    <span className="text-red-600">{failed}</span>
                  </>
                ) : (
                  <span className="text-[#94a3b0]">—</span>
                )}
              </p>
              <p className="text-xs text-[#6a7b8a] mt-1">Pass / Fail</p>
            </Card>
            <Card className="text-center py-3">
              <p
                className={clsx(
                  "text-xl font-bold",
                  run.risk_score != null && run.risk_score >= 70
                    ? "text-red-600"
                    : run.risk_score != null && run.risk_score >= 40
                    ? "text-amber-600"
                    : "text-leaf-400"
                )}
              >
                {run.risk_score ?? "—"}
              </p>
              <p className="text-xs text-[#6a7b8a] mt-1">Risk Score</p>
            </Card>
          </div>
        );
      })()}

      {/* Findings */}
      {findings.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Shield className="w-4 h-4 text-amber-600" />
              Findings ({filteredFindings.length}
              {severityFilter !== "ALL" && ` of ${totalFindings}`})
            </CardTitle>

            {/* Severity filter */}
            <div className="flex gap-1">
              {(["ALL", ...SEVERITY_ORDER] as const).map((sev) => (
                <button
                  key={sev}
                  onClick={() => setSeverityFilter(sev)}
                  className={clsx(
                    "px-2 py-1 rounded-md text-xs font-medium transition-colors",
                    severityFilter === sev
                      ? "bg-brand-500/20 text-brand-300"
                      : "text-[#6a7b8a] hover:text-ink"
                  )}
                >
                  {sev === "ALL" ? "All" : sev.charAt(0) + sev.slice(1).toLowerCase()}
                </button>
              ))}
            </div>
          </CardHeader>

          <div className="space-y-2">
            {filteredFindings.length === 0 ? (
              <p className="text-sm text-[#6a7b8a] text-center py-4">
                No {severityFilter.toLowerCase()} findings
              </p>
            ) : (
              filteredFindings.map((f) => (
                <FindingRow key={f.id} finding={f} />
              ))
            )}
          </div>
        </Card>
      )}

      {findings.length === 0 && (
        <Card className="text-center py-8">
          <Shield className="w-8 h-8 text-leaf-400 mx-auto mb-2" />
          <p className="text-sm font-medium text-ink">No findings</p>
          <p className="text-xs text-[#6a7b8a] mt-1">
            Static analysis found no issues
          </p>
        </Card>
      )}

      {/* Test cases */}
      {testCases.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Zap className="w-4 h-4 text-brand-400" />
              Test Cases ({testCases.length})
            </CardTitle>
          </CardHeader>
          <div className="space-y-5">
            {Object.entries(casesBySuite).map(([suite, cases]) => (
              <div key={suite}>
                <div className="flex items-center gap-2 mb-2">
                  <p className="text-xs font-semibold text-[#6a7b8a] uppercase tracking-wider">
                    {SUITE_LABEL[suite as Suite] ?? suite}
                  </p>
                  <span className="text-xs text-[#94a3b0]">
                    {cases.length}
                  </span>
                </div>
                <div className="space-y-1">
                  {cases.map((tc) => (
                    <div
                      key={tc.id}
                      className="flex items-start gap-3 p-2.5 rounded-lg hover:bg-black/[0.02] transition-colors"
                    >
                      <span className="text-xs text-[#94a3b0] w-5 text-right flex-shrink-0 pt-0.5">
                        {tc.priority}
                      </span>
                      <div className="flex-1 min-w-0">
                        <p className="text-sm text-ink">{tc.title}</p>
                        <p className="text-xs text-[#6a7b8a] mt-0.5 line-clamp-2">
                          {tc.rationale}
                        </p>
                        {tc.steps.length > 0 && (
                          <p className="text-xs text-[#94a3b0] mt-0.5">
                            {tc.steps.length} step{tc.steps.length !== 1 && "s"}
                          </p>
                        )}
                      </div>
                      {tc.result && (
                        <span
                          className={clsx(
                            "text-xs font-semibold px-2 py-0.5 rounded flex-shrink-0",
                            tc.result === "PASS"
                              ? "bg-leaf-500/15 text-leaf-400"
                              : "bg-red-500/15 text-red-600"
                          )}
                        >
                          {tc.result}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Bottom download strip */}
      <div className="flex gap-3 pb-8">
        <a
          href={reportPdfUrl(runId)}
          target="_blank"
          rel="noopener noreferrer"
          className="flex-1"
        >
          <Button className="w-full justify-center">
            <Download className="w-4 h-4" />
            Download PDF Report
          </Button>
        </a>
        <a
          href={reportJsonUrl(runId)}
          target="_blank"
          rel="noopener noreferrer"
          className="flex-1"
        >
          <Button variant="secondary" className="w-full justify-center">
            <Download className="w-4 h-4" />
            Download JSON Report
          </Button>
        </a>
      </div>
    </div>
  );
}
