"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Circle,
  Loader2,
  XCircle,
  AlertCircle,
  FileText,
  ChevronRight,
  Shield,
  Cpu,
  Zap,
  ArrowLeft,
  Smartphone,
  Activity,
  WifiOff,
  Bug,
  Wrench,
  FlaskConical,
  Network,
  Sparkles,
  RotateCw,
  Download,
} from "lucide-react";
import { clsx } from "clsx";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { RunStatusBadge } from "@/components/RunStatusBadge";
import {
  getRun,
  getTestCases,
  getFindings,
  getEndpoints,
  getLatestFrame,
  cancelRun,
  rerunRun,
  runSelectedModules,
  runSelectedTests,
  getCalibrationSources,
  applyCalibration,
  API_BASE,
  type CalibrationSource,
  type RunSummary,
  type TestCaseView,
  type FindingView,
  type EndpointView,
  type RunStatus,
  type Suite,
} from "@/lib/api";
import { connectRunStream } from "@/lib/ws";

const PIPELINE_STAGES: { status: RunStatus; label: string }[] = [
  { status: "QUEUED", label: "Queued" },
  { status: "PARSING", label: "Parsing Test Cases" },
  { status: "PARSED", label: "Tests Ready" },
  { status: "RUNNING", label: "Running on Emulator" },
  { status: "DONE", label: "Report Ready" },
];

const STATUS_ORDER: RunStatus[] = [
  "QUEUED",
  "PARSING",
  "PARSED",
  "RUNNING",
  "DONE",
];

function stageIndex(status: RunStatus): number {
  return STATUS_ORDER.indexOf(status);
}

function isActive(status: RunStatus): boolean {
  return !["DONE", "FAILED", "CANCELLED", "PARSE_FAILED"].includes(status);
}

// Actively moving through the pipeline (vs. paused at "Tests Ready" / finished).
// Test selection + run actions are available whenever NOT in one of these states.
function isExecuting(status: RunStatus): boolean {
  return ["QUEUED", "PARSING", "RUNNING"].includes(status);
}

const SUITE_LABEL: Record<Suite, string> = {
  smoke: "Smoke",
  functional: "Functional",
  edge: "Edge",
  api: "API",
  a11y: "Accessibility",
  chaos: "Chaos",
};

const SEVERITY_VARIANT = {
  CRITICAL: "critical",
  HIGH: "high",
  MEDIUM: "medium",
  LOW: "low",
} as const;

interface LiveStep {
  index: number;
  action: string;
  status: string;
  healed: boolean;
}

export default function RunPage({
  params,
}: {
  params: { id: string };
}) {
  const { id: runId } = params;

  const [run, setRun] = useState<RunSummary | null>(null);
  const [testCases, setTestCases] = useState<TestCaseView[]>([]);
  const [findings, setFindings] = useState<FindingView[]>([]);
  const [runtimeEndpoints, setRuntimeEndpoints] = useState<EndpointView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [expandedCase, setExpandedCase] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [selectedModules, setSelectedModules] = useState<Set<string>>(new Set());
  const [runningSelected, setRunningSelected] = useState(false);
  const [calibrationSources, setCalibrationSources] = useState<CalibrationSource[]>([]);
  const [selectedSource, setSelectedSource] = useState<string>("");
  const [applyingCalibration, setApplyingCalibration] = useState(false);
  const [calibrationApplied, setCalibrationApplied] = useState<number | null>(null);
  const [selectedTestIds, setSelectedTestIds] = useState<Set<string>>(new Set());
  const [runningTests, setRunningTests] = useState(false);
  // Bumped after an action (apply calibration / run) to restart the status
  // poll + re-fetch data in place — instead of a full page reload that would
  // wipe the user's module/test selection.
  const [refreshNonce, setRefreshNonce] = useState(0);

  // Live view state (FULL mode, during RUNNING)
  const [liveFrame, setLiveFrame] = useState<string | null>(null);
  const [liveSteps, setLiveSteps] = useState<LiveStep[]>([]);
  const [parseInfo, setParseInfo] = useState<{ count: number; suites: string[]; warnings: string[] } | null>(null);
  const wsCleanup = useRef<(() => void) | null>(null);
  const wsFrameReceived = useRef(false);

  const casesBySuite = testCases.reduce<Record<string, TestCaseView[]>>(
    (acc, tc) => {
      (acc[tc.suite] ??= []).push(tc);
      return acc;
    },
    {}
  );

  // Polling for run status
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;

    async function poll() {
      try {
        const runData = await getRun(runId);
        if (cancelled) return;
        setRun(runData);
        setError(null);

        // Load test cases (and findings/endpoints) whenever they may exist —
        // i.e. any time after parsing has produced them. This also covers
        // CANCELLED/PARSED/RUNNING so the test list, PASS/FAIL badges, and the
        // Re-run button are available on those runs too.
        if (
          runData.status !== "QUEUED" &&
          runData.status !== "PARSING" &&
          runData.status !== "PARSE_FAILED"
        ) {
          const [cases, finds, eps] = await Promise.all([
            getTestCases(runId),
            getFindings(runId),
            getEndpoints(runId, "RUNTIME"),
          ]);
          if (!cancelled) {
            setTestCases(cases);
            setFindings(finds);
            setRuntimeEndpoints(eps);
          }
        }

        if (isActive(runData.status)) {
          timer = setTimeout(poll, 2500);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load run");
          timer = setTimeout(poll, 5000);
        }
      }
    }

    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [runId, refreshNonce]);

  // Open WebSocket when run goes RUNNING. No cleanup here — the WS stays open
  // through DONE so late-arriving events (frame, step-complete) aren't dropped.
  useEffect(() => {
    if (!run || run.mode !== "FULL" || !isActive(run.status) || wsCleanup.current) return;

    wsCleanup.current = connectRunStream(runId, (event) => {
      if (event.kind === "frame" && event.frame?.image_b64) {
        wsFrameReceived.current = true;
        setLiveFrame(`data:image/png;base64,${event.frame.image_b64}`);
      }
      if (event.kind === "step" && event.step) {
        const step = event.step;
        setLiveSteps((prev) => {
          const next = [...prev];
          const existing = next.findIndex((s) => s.index === step.index);
          const entry: LiveStep = {
            index: step.index,
            action: step.action,
            status: step.status,
            healed: step.healed ?? false,
          };
          if (existing >= 0) next[existing] = entry;
          else next.push(entry);
          return next;
        });
      }
      if (event.kind === "parse_progress" && event.parse_progress) {
        const pp = event.parse_progress;
        if (pp.test_case_count > 0) {
          setParseInfo({ count: pp.test_case_count, suites: pp.suite_names, warnings: pp.warnings });
        }
      }
    });
  }, [run?.mode, run?.status, runId]);

  // Close WS only on component unmount — never on status change.
  useEffect(() => {
    return () => {
      wsCleanup.current?.();
      wsCleanup.current = null;
    };
  }, []);

  // REST fallback: poll /latest-frame every 2s when WS hasn't delivered a frame.
  // Keeps the live view working even when Redis pub/sub times out.
  useEffect(() => {
    if (!run || run.mode !== "FULL" || !isActive(run.status)) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;

    async function pollFrame() {
      if (cancelled) return;
      if (!wsFrameReceived.current) {
        try {
          const { url } = await getLatestFrame(runId);
          if (url && !cancelled) setLiveFrame(url);
        } catch {
          // silent — WS path may still deliver
        }
      }
      timer = setTimeout(pollFrame, 2000);
    }

    timer = setTimeout(pollFrame, 2000);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [run?.mode, run?.status, runId]);

  // After the run reaches a terminal state, wait 3 s for any in-flight WS
  // events to land, then resolve steps still stuck in "running".
  // Use PASS when the run had execution with no device findings (clean run),
  // so the UI doesn't show false red X when WS events were dropped.
  useEffect(() => {
    if (!run || isActive(run.status)) return;
    const cleanRun = run.had_execution && run.finding_counts &&
      run.finding_counts.critical === 0 && run.finding_counts.high === 0;
    const timer = setTimeout(() => {
      setLiveSteps((prev) => {
        if (!prev.some((s) => s.status === "running")) return prev;
        return prev.map((s) =>
          s.status === "running" ? { ...s, status: cleanRun ? "PASS" : "fail" } : s
        );
      });
    }, 3000);
    return () => clearTimeout(timer);
  }, [run?.status, run?.had_execution, run?.finding_counts]);

  // When run finishes (DONE/FAILED) and we have no screenshot yet, fetch the
  // last captured frame from the REST endpoint. This covers the case where the
  // run completed before the 2s polling interval fired, or the WS was dropped.
  useEffect(() => {
    if (!run || run.mode !== "FULL" || !run.had_execution) return;
    if (isActive(run.status)) return;
    if (liveFrame) return;
    getLatestFrame(runId).then(({ url }) => {
      if (url) setLiveFrame(url);
    }).catch(() => {});
  }, [run?.status, run?.mode, run?.had_execution, runId, liveFrame]);

  const handleCancel = async () => {
    setCancelling(true);
    try {
      await cancelRun(runId);
    } catch {
      // next poll reflects state
    } finally {
      setCancelling(false);
    }
  };

  const handleRerun = async () => {
    setRerunning(true);
    try {
      await rerunRun(runId);
      setSelectedModules(new Set());
      setSelectedTestIds(new Set());
      setRefreshNonce((n) => n + 1); // restart polling → picks up the fresh run
    } catch (err) {
      alert(err instanceof Error ? err.message : "Re-run failed");
    } finally {
      setRerunning(false);
    }
  };

  // Test cases grouped by their functional module, for the module selector.
  const moduleGroups = testCases.reduce<Record<string, TestCaseView[]>>(
    (acc, tc) => {
      const m = tc.module || "Other";
      (acc[m] = acc[m] || []).push(tc);
      return acc;
    },
    {}
  );
  const moduleNames = Object.keys(moduleGroups).sort();

  const toggleModule = (m: string) => {
    setSelectedModules((prev) => {
      const next = new Set(prev);
      next.has(m) ? next.delete(m) : next.add(m);
      return next;
    });
  };

  const selectedCaseCount = moduleNames
    .filter((m) => selectedModules.has(m))
    .reduce((sum, m) => sum + moduleGroups[m].length, 0);

  const handleRunSelected = async () => {
    if (selectedModules.size === 0) return;
    setRunningSelected(true);
    try {
      await runSelectedModules(runId, Array.from(selectedModules));
      setRefreshNonce((n) => n + 1); // restart polling → shows the run going live
    } catch (err) {
      alert(err instanceof Error ? err.message : "Run selected failed");
    } finally {
      setRunningSelected(false);
    }
  };

  // Load calibrations that can be copied into this run (other calibrated runs).
  useEffect(() => {
    getCalibrationSources(runId)
      .then(setCalibrationSources)
      .catch(() => setCalibrationSources([]));
  }, [runId]);

  const handleApplyCalibration = async () => {
    if (!selectedSource) return;
    setApplyingCalibration(true);
    try {
      const res = await applyCalibration(runId, selectedSource);
      setCalibrationApplied(res.updated);
      // Re-fetch test cases in place (updated modules/assertions) WITHOUT a full
      // reload, so the user's module/test selection is preserved.
      setRefreshNonce((n) => n + 1);
    } catch (err) {
      alert(err instanceof Error ? err.message : "Apply calibration failed");
    } finally {
      setApplyingCalibration(false);
    }
  };

  const toggleTest = (id: string) => {
    setSelectedTestIds((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  };

  const handleRunSelectedTests = async () => {
    if (selectedTestIds.size === 0) return;
    setRunningTests(true);
    try {
      await runSelectedTests(runId, Array.from(selectedTestIds));
      setRefreshNonce((n) => n + 1); // restart polling → shows the run going live
    } catch (err) {
      alert(err instanceof Error ? err.message : "Run selected tests failed");
    } finally {
      setRunningTests(false);
    }
  };

  if (error && !run) {
    return (
      <div className="max-w-2xl mx-auto px-6 py-12 text-center">
        <AlertCircle className="w-8 h-8 text-red-600 mx-auto mb-3" />
        <p className="text-sm text-red-600">{error}</p>
        <Link href="/" className="text-xs text-brand-400 hover:text-brand-300 mt-3 inline-block">
          ← Back to upload
        </Link>
      </div>
    );
  }

  if (!run) {
    return (
      <div className="max-w-2xl mx-auto px-6 py-12 flex items-center justify-center gap-3 text-[#6a7b8a]">
        <Loader2 className="w-5 h-5 animate-spin" />
        <span className="text-sm">Loading run…</span>
      </div>
    );
  }

  const currentIdx = stageIndex(run.status);
  const isFullMode = run.mode === "FULL";
  const isRunning = run.status === "RUNNING";
  const isDone = run.status === "DONE";
  const isFailed = run.status === "FAILED";
  const isCancelled = run.status === "CANCELLED";
  // Device error detail — present when FULL run had no execution (install/ABI/no-device)
  const deviceError = isFullMode && !run.had_execution ? run.error_detail : null;
  const isAbiError = !!deviceError?.includes("NO_MATCHING_ABIS");
  const isNoDevice = !deviceError || deviceError.includes("No Android device");
  // isDynamicFailed: a real device error (not just "no device found at startup")
  const isDynamicFailed = !!deviceError && !isNoDevice;
  // For pipeline display: FULL FAILED runs completed static+aigen, treat as stuck at RUNNING
  const effectiveIdx = isFailed && isFullMode ? stageIndex("RUNNING") : currentIdx;

  // Split findings: static (no execution_id) vs device (has execution_id)
  const staticFindings = findings.filter((f) => !f.execution_id);
  const allDeviceFindings = findings.filter((f) => !!f.execution_id);
  // Chaos findings are tagged [chaos:scenario_name] by chaos_runner.py
  const chaosFindings = allDeviceFindings.filter((f) => f.title.startsWith("[chaos:"));
  const deviceFindings = allDeviceFindings.filter((f) => !f.title.startsWith("[chaos:"));
  // Cases actually run on device: smoke + functional (matches worker_dynamic execution set)
  const executedCases = testCases.filter((tc) => tc.suite === "smoke" || tc.suite === "functional").slice(0, 6);

  // For STATIC_ONLY, hide the RUNNING stage from the pipeline display
  const visibleStages = isFullMode
    ? PIPELINE_STAGES
    : PIPELINE_STAGES.filter((s) => s.status !== "RUNNING");

  return (
    <div className="max-w-3xl mx-auto px-6 py-8 space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Link href="/" className="text-[#6a7b8a] hover:text-ink transition-colors">
              <ArrowLeft className="w-4 h-4" />
            </Link>
            <h1 className="text-lg font-semibold text-ink">
              Run{" "}
              <span className="font-mono text-[#6a7b8a] text-base">{runId.slice(0, 8)}</span>
            </h1>
            <span
              className={clsx(
                "text-xs px-2 py-0.5 rounded-full font-medium",
                isFullMode
                  ? "bg-brand-500/20 text-brand-300 border border-brand-500/30"
                  : "bg-[#e2e9ed] text-[#6a7b8a] border border-[#e2e9ed]"
              )}
            >
              {isFullMode ? "Full + Emulator" : "Static Only"}
            </span>
          </div>
          <div className="flex items-center gap-2 pl-6">
            <RunStatusBadge status={run.status} />
            <span className="text-xs text-[#6a7b8a]">
              {new Date(run.created_at).toLocaleString()}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-shrink-0">
          {testCases.length > 0 && !isExecuting(run.status) && (
            <Button variant="secondary" onClick={handleRerun} disabled={rerunning}>
              {rerunning ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <RotateCw className="w-4 h-4" />
              )}
              {run.had_execution ? "Re-run all tests" : "Run all tests"}
            </Button>
          )}
          {((isDone && isFullMode && run.had_execution) || testCases.length > 0) && (
            <Link href={`/runs/${runId}/calibrate`}>
              <Button variant="secondary">
                <Sparkles className="w-4 h-4" />
                Calibrate Assertions
              </Button>
            </Link>
          )}
          {testCases.length > 0 && (
            <a href={`${API_BASE}/runs/${runId}/export.xlsx`} download>
              <Button variant="secondary">
                <Download className="w-4 h-4" />
                Results (.xlsx)
              </Button>
            </a>
          )}
          {isDone && (
            <Link href={`/runs/${runId}/report`}>
              <Button>
                <FileText className="w-4 h-4" />
                View Report
              </Button>
            </Link>
          )}
          {isActive(run.status) && run.status !== "CANCELLED" && (
            <Button variant="danger" onClick={handleCancel} disabled={cancelling}>
              {cancelling ? <Loader2 className="w-4 h-4 animate-spin" /> : <XCircle className="w-4 h-4" />}
              Cancel
            </Button>
          )}
        </div>
      </div>

      {/* Pipeline: hide for cancelled; show for DONE, active, and FULL FAILED (static+aigen completed) */}
      {!isCancelled && (!isFailed || isFullMode) && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Cpu className="w-4 h-4 text-brand-400" />
              Pipeline
            </CardTitle>
            {isActive(run.status) && (
              <span className="text-xs text-[#6a7b8a] flex items-center gap-1">
                <Loader2 className="w-3 h-3 animate-spin" />
                Live
              </span>
            )}
          </CardHeader>

          <div className="space-y-2">
            {visibleStages.map((stage, idx) => {
              const stageIdx = stageIndex(stage.status);
              const stageFailed = isDynamicFailed && stage.status === "RUNNING";
              const done = isDone || effectiveIdx > stageIdx;
              const active = !isDone && !isFailed && effectiveIdx === stageIdx;

              return (
                <div key={stage.status} className="flex items-center gap-3">
                  <div className="flex-shrink-0">
                    {stageFailed ? (
                      <XCircle className="w-4 h-4 text-red-600" />
                    ) : done ? (
                      <CheckCircle2 className="w-4 h-4 text-leaf-400" />
                    ) : active ? (
                      <Loader2 className="w-4 h-4 text-brand-400 animate-spin" />
                    ) : (
                      <Circle className="w-4 h-4 text-[#e2e9ed]" />
                    )}
                  </div>
                  <span
                    className={clsx(
                      "text-sm",
                      stageFailed
                        ? "text-red-600"
                        : done
                        ? "text-ink"
                        : active
                        ? "text-brand-300 font-medium"
                        : "text-[#94a3b0]"
                    )}
                  >
                    {stage.label}
                  </span>
                  {stage.status === "PARSING" && active && parseInfo && (
                    <span className="ml-auto text-xs text-brand-300">
                      {parseInfo.count} cases found…
                    </span>
                  )}
                  {stage.status === "RUNNING" && active && (
                    <span className="ml-auto text-xs text-brand-300 flex items-center gap-1">
                      <Smartphone className="w-3 h-3" />
                      Emulator running
                    </span>
                  )}
                  {stage.status === "RUNNING" && done && isFullMode && (
                    <span className="ml-auto text-xs flex items-center gap-1">
                      {run.had_execution ? (
                        <span className="text-leaf-400 flex items-center gap-1">
                          <Smartphone className="w-3 h-3" />
                          Device ran
                        </span>
                      ) : (
                        <span className="text-amber-600 flex items-center gap-1">
                          <WifiOff className="w-3 h-3" />
                          No device
                        </span>
                      )}
                    </span>
                  )}
                  {done && idx === 2 && run.risk_score != null && (
                    <span className="ml-auto text-xs text-[#6a7b8a]">
                      Risk score:{" "}
                      <span
                        className={clsx(
                          "font-medium",
                          run.risk_score >= 70
                            ? "text-red-600"
                            : run.risk_score >= 40
                            ? "text-amber-600"
                            : "text-leaf-400"
                        )}
                      >
                        {run.risk_score}
                      </span>
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {/* ── Live emulator view (FULL mode — live during RUNNING, last-frame replay when DONE) ── */}
      {/* Show while RUNNING (needs live data), or when DONE with device execution (always) */}
      {isFullMode && (isRunning || (isDone && run.had_execution)) && (
        <Card className={clsx("border", isRunning ? "border-brand-500/30 bg-brand-500/5" : "border-[#e2e9ed]")}>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Smartphone className={clsx("w-4 h-4", isRunning ? "text-brand-400" : "text-[#6a7b8a]")} />
              {isRunning ? "Live Emulator" : "Execution Replay"}
              {isRunning ? (
                <span className="ml-auto flex items-center gap-1 text-xs text-brand-300 font-normal">
                  <Activity className="w-3 h-3 animate-pulse" />
                  Streaming
                </span>
              ) : (
                <span className="ml-auto text-xs text-[#94a3b0] font-normal">last frame captured</span>
              )}
            </CardTitle>
          </CardHeader>
          <div className="flex gap-4">
            <div className="flex-shrink-0 w-40">
              {liveFrame ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={liveFrame}
                  alt="Live emulator screen"
                  className="w-full rounded-lg border border-[#e2e9ed] object-contain"
                />
              ) : (
                <div className="w-full aspect-[9/16] rounded-lg border border-[#e2e9ed] bg-[#f2f6f5] flex items-center justify-center">
                  {isRunning ? (
                    <Loader2 className="w-5 h-5 text-[#94a3b0] animate-spin" />
                  ) : (
                    <span className="text-[9px] text-[#e2e9ed] text-center px-2">no screenshot</span>
                  )}
                </div>
              )}
            </div>
            <div className="flex-1 min-w-0 space-y-1.5">
              {liveSteps.length === 0 ? (
                <p className="text-xs text-[#94a3b0] pt-1">{isRunning ? "Waiting for first step…" : "No steps recorded"}</p>
              ) : (
                liveSteps.map((step) => (
                  <div key={step.index} className="flex items-center gap-2 text-xs">
                    {step.status === "running" ? (
                      <Loader2 className="w-3 h-3 text-brand-400 animate-spin flex-shrink-0" />
                    ) : step.status === "PASS" ? (
                      <CheckCircle2 className="w-3 h-3 text-leaf-400 flex-shrink-0" />
                    ) : (
                      <XCircle className="w-3 h-3 text-red-600 flex-shrink-0" />
                    )}
                    <span
                      className={clsx(
                        "truncate",
                        step.status === "running"
                          ? "text-brand-300"
                          : step.status === "PASS"
                          ? "text-ink"
                          : "text-red-600"
                      )}
                    >
                      {step.action}
                    </span>
                    {step.healed && (
                      <span className="ml-auto flex items-center gap-0.5 text-amber-600 flex-shrink-0">
                        <Wrench className="w-2.5 h-2.5" />
                        <span className="text-[10px]">Healed</span>
                      </span>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        </Card>
      )}

      {/* ── Device Execution summary (FULL mode, after DONE or while FAILED) ── */}
      {isFullMode && (isDone || isFailed) && (
        <Card
          className={clsx(
            "border",
            isDynamicFailed
              ? "border-red-500/30 bg-red-500/5"
              : run.had_execution
              ? deviceFindings.length > 0
                ? "border-red-500/30 bg-red-500/5"
                : "border-leaf-500/30 bg-leaf-500/5"
              : "border-amber-500/30 bg-amber-500/5"
          )}
        >
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Smartphone
                className={clsx(
                  "w-4 h-4",
                  isDynamicFailed
                    ? "text-red-600"
                    : run.had_execution
                    ? "text-brand-400"
                    : "text-amber-600"
                )}
              />
              Device Execution
              <span
                className={clsx(
                  "ml-auto text-xs font-normal px-2 py-0.5 rounded-full",
                  isDynamicFailed
                    ? "bg-red-500/20 text-red-600"
                    : run.had_execution
                    ? deviceFindings.length > 0
                      ? "bg-red-500/20 text-red-600"
                      : "bg-leaf-500/20 text-leaf-300"
                    : "bg-amber-500/20 text-amber-600"
                )}
              >
                {isDynamicFailed
                  ? "Failed"
                  : run.had_execution
                  ? deviceFindings.length > 0
                    ? `${deviceFindings.length} issue${deviceFindings.length !== 1 ? "s" : ""} detected`
                    : "Clean"
                  : "Skipped"}
              </span>
            </CardTitle>
          </CardHeader>

          {isDynamicFailed ? (
            /* Install / ABI / device error */
            <div className="flex items-start gap-3 text-sm">
              <XCircle className="w-4 h-4 text-red-600 flex-shrink-0 mt-0.5" />
              <div className="space-y-2">
                {isAbiError ? (
                  <>
                    <p className="text-red-600 font-medium">APK architecture mismatch</p>
                    <p className="text-xs text-[#6a7b8a]">
                      The APK doesn&apos;t include <span className="text-ink font-mono">arm64-v8a</span> native
                      libraries. The emulator runs on arm64. Use an arm64 or universal APK.
                    </p>
                  </>
                ) : (
                  <>
                    <p className="text-red-600 font-medium">Device execution failed</p>
                    {run.error_detail && (
                      <code className="block text-xs font-mono text-red-600 bg-[#ffffff] rounded px-2 py-1.5 break-all">
                        {run.error_detail}
                      </code>
                    )}
                  </>
                )}
                <p className="text-xs text-[#6a7b8a]">
                  Static analysis and AI test generation completed — see findings and test cases below.
                </p>
              </div>
            </div>
          ) : !run.had_execution ? (
            /* No device was available */
            <div className="flex items-start gap-3 text-sm">
              <WifiOff className="w-4 h-4 text-amber-600 flex-shrink-0 mt-0.5" />
              <div className="space-y-1">
                <p className="text-amber-600 font-medium">No Android device responded</p>
                <p className="text-xs text-[#6a7b8a]">
                  The emulator worker started but found no device on ADB. Static analysis
                  and AI test generation ran successfully. To enable device execution, start
                  an Android emulator and run:
                </p>
                <code className="block text-xs font-mono text-brand-300 bg-[#ffffff] rounded px-2 py-1.5 mt-1">
                  docker compose --profile dynamic up worker_dynamic
                </code>
                <p className="text-xs text-[#6a7b8a] mt-1">
                  {executedCases.length} test{executedCases.length !== 1 ? "s" : ""} queued · will execute on next Full run with a device
                </p>
              </div>
            </div>
          ) : deviceFindings.length === 0 ? (
            /* Device ran, no issues */
            <div className="flex items-center gap-3">
              <CheckCircle2 className="w-5 h-5 text-leaf-400 flex-shrink-0" />
              <div>
                <p className="text-sm text-leaf-300 font-medium">
                  {executedCases.length} test{executedCases.length !== 1 ? "s" : ""} executed on device — no crashes or ANRs detected
                </p>
                <p className="text-xs text-[#6a7b8a] mt-0.5">
                  App launched and responded normally under test flows.
                </p>
              </div>
            </div>
          ) : (
            /* Device ran, found issues */
            <div className="space-y-2">
              <p className="text-xs text-[#6a7b8a] mb-3">
                Detected during {executedCases.length} test{executedCases.length !== 1 ? "s" : ""} on device:
              </p>
              {deviceFindings.map((f) => (
                <div
                  key={f.id}
                  className="flex items-center gap-3 p-2.5 rounded-lg bg-black/[0.02]"
                >
                  <Bug className="w-4 h-4 text-red-600 flex-shrink-0" />
                  <Badge variant={SEVERITY_VARIANT[f.severity]}>{f.severity}</Badge>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm text-ink truncate">{f.title}</p>
                    {f.root_cause && (
                      <p className="text-xs text-[#6a7b8a] truncate mt-0.5">{f.root_cause}</p>
                    )}
                  </div>
                  {f.screenshot_url && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={f.screenshot_url}
                      alt="screenshot"
                      className="w-12 h-20 object-cover rounded border border-[#e2e9ed] flex-shrink-0"
                    />
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* ── Chaos Testing results (Phase 2) — only when device ran + chaos produced findings ── */}
      {isFullMode && run.had_execution && (isDone || isFailed) && (
        <Card
          className={clsx(
            "border",
            chaosFindings.length > 0
              ? "border-amber-500/30 bg-amber-500/5"
              : "border-[#e2e9ed]"
          )}
        >
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FlaskConical
                className={clsx(
                  "w-4 h-4",
                  chaosFindings.length > 0 ? "text-amber-600" : "text-[#6a7b8a]"
                )}
              />
              Chaos Testing
              <span
                className={clsx(
                  "ml-auto text-xs font-normal px-2 py-0.5 rounded-full",
                  chaosFindings.length > 0
                    ? "bg-amber-500/20 text-amber-600"
                    : "bg-[#e2e9ed] text-[#6a7b8a]"
                )}
              >
                {chaosFindings.length > 0
                  ? `${chaosFindings.length} issue${chaosFindings.length !== 1 ? "s" : ""}`
                  : "All passed"}
              </span>
            </CardTitle>
          </CardHeader>
          {chaosFindings.length === 0 ? (
            <div className="flex items-center gap-3">
              <CheckCircle2 className="w-4 h-4 text-leaf-400 flex-shrink-0" />
              <p className="text-sm text-[#6a7b8a]">
                Airplane mode · rotation · background/foreground · low-memory — no crashes or ANRs
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-xs text-[#6a7b8a] mb-2">
                Issues found during destructive scenarios:
              </p>
              {chaosFindings.map((f) => (
                <div
                  key={f.id}
                  className="flex items-center gap-3 p-2.5 rounded-lg bg-black/[0.02]"
                >
                  <Bug className="w-4 h-4 text-amber-600 flex-shrink-0" />
                  <Badge variant={SEVERITY_VARIANT[f.severity]}>{f.severity}</Badge>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm text-ink truncate">{f.title}</p>
                    {f.root_cause && (
                      <p className="text-xs text-[#6a7b8a] truncate mt-0.5">{f.root_cause}</p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* ── API Discovery (Phase 2 Week 10) — mitmproxy RUNTIME endpoints ── */}
      {isFullMode && run.had_execution && (isDone || isFailed) && (
        <Card className={clsx("border", runtimeEndpoints.length > 0 ? "border-brand-500/30" : "border-[#e2e9ed]")}>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Network className={clsx("w-4 h-4", runtimeEndpoints.length > 0 ? "text-brand-400" : "text-[#6a7b8a]")} />
              API Discovery
              <span className={clsx(
                "ml-auto text-xs font-normal px-2 py-0.5 rounded-full",
                runtimeEndpoints.length > 0
                  ? "bg-brand-500/20 text-brand-300"
                  : "bg-[#e2e9ed] text-[#6a7b8a]"
              )}>
                {runtimeEndpoints.length > 0
                  ? `${runtimeEndpoints.length} endpoint${runtimeEndpoints.length !== 1 ? "s" : ""} captured`
                  : "No traffic captured"}
              </span>
            </CardTitle>
          </CardHeader>
          {runtimeEndpoints.length === 0 ? (
            <p className="text-xs text-[#94a3b0]">
              No HTTPS traffic was intercepted. The app may use cert pinning or send no API calls during smoke tests.
            </p>
          ) : (
            <div className="space-y-1.5">
              {runtimeEndpoints.slice(0, 12).map((ep) => (
                <div key={ep.id} className="flex items-center gap-2 text-xs font-mono">
                  <span className={clsx(
                    "flex-shrink-0 w-14 text-center rounded px-1 py-0.5 text-[10px] font-semibold",
                    ep.method === "GET" ? "bg-leaf-500/20 text-leaf-300" :
                    ep.method === "POST" ? "bg-brand-500/20 text-brand-300" :
                    ep.method === "PUT" || ep.method === "PATCH" ? "bg-amber-500/20 text-amber-600" :
                    "bg-[#e2e9ed] text-[#6a7b8a]"
                  )}>
                    {ep.method ?? "?"}
                  </span>
                  <span className="truncate text-[#40566a] flex-1">{ep.url_template ?? ep.host}</span>
                  {ep.auth_type && (
                    <span className="flex-shrink-0 text-[10px] text-brand-400 bg-brand-500/10 rounded px-1">
                      {ep.auth_type}
                    </span>
                  )}
                  {ep.observed_status && (
                    <span className={clsx(
                      "flex-shrink-0 text-[10px]",
                      ep.observed_status < 300 ? "text-leaf-400" :
                      ep.observed_status < 400 ? "text-amber-600" : "text-red-600"
                    )}>
                      {ep.observed_status}
                    </span>
                  )}
                </div>
              ))}
              {runtimeEndpoints.length > 12 && (
                <p className="text-xs text-[#6a7b8a] pt-1">+{runtimeEndpoints.length - 12} more — see full report</p>
              )}
            </div>
          )}
        </Card>
      )}

      {/* PARSE_FAILED */}
      {run.status === "PARSE_FAILED" && (
        <Card className="border-red-500/30 bg-red-500/5">
          <div className="space-y-2">
            <p className="text-sm font-medium text-red-600">Test case parsing failed</p>
            <p className="text-xs text-[#6a7b8a]">{run.error_detail ?? "Check your test case file format and try again."}</p>
            <a href="/" className="text-xs text-brand-400 underline hover:text-brand-300">
              ← Re-upload test cases
            </a>
          </div>
        </Card>
      )}

      {/* Failed / Cancelled — suppress for FULL FAILED runs (Device Execution card handles those) */}
      {(isCancelled || (isFailed && !isFullMode)) && (
        <Card className="border-red-500/30 bg-red-500/5">
          <div className="flex items-center gap-3">
            <AlertCircle className="w-5 h-5 text-red-600" />
            <div>
              <p className="text-sm font-medium text-red-600">
                Run {isCancelled ? "cancelled" : "failed"}
              </p>
              <p className="text-xs text-[#6a7b8a] mt-0.5">
                {run.error_detail ?? "Check worker logs for details"}
              </p>
            </div>
            <Link href="/" className="ml-auto">
              <Button variant="secondary">
                <ArrowLeft className="w-4 h-4" />
                New run
              </Button>
            </Link>
          </div>
        </Card>
      )}

      {/* Severity summary counts */}
      {(run.status === "PLAN_READY" || isDone || (isFailed && isFullMode)) && run.finding_counts && (
        <div className="grid grid-cols-4 gap-3">
          {(
            [
              ["CRITICAL", run.finding_counts.critical, "text-red-600"],
              ["HIGH", run.finding_counts.high, "text-orange-600"],
              ["MEDIUM", run.finding_counts.medium, "text-amber-600"],
              ["LOW", run.finding_counts.low, "text-brand-600"],
            ] as const
          ).map(([sev, count, color]) => (
            <Card key={sev} className="text-center py-3">
              <p className={clsx("text-2xl font-bold", color)}>{count}</p>
              <p className="text-xs text-[#6a7b8a] mt-1">{sev}</p>
            </Card>
          ))}
        </div>
      )}

      {/* Static findings */}
      {staticFindings.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Shield className="w-4 h-4 text-amber-600" />
              Static Findings ({staticFindings.length})
            </CardTitle>
          </CardHeader>
          <div className="space-y-2">
            {staticFindings.slice(0, 10).map((f) => (
              <div
                key={f.id}
                className="flex items-center gap-3 p-2.5 rounded-lg bg-black/[0.02] hover:bg-black/[0.03] transition-colors"
              >
                <Badge variant={SEVERITY_VARIANT[f.severity]}>{f.severity}</Badge>
                <div className="min-w-0 flex-1">
                  <p className="text-sm text-ink truncate">{f.title}</p>
                  {f.root_cause && (
                    <p className="text-xs text-[#6a7b8a] truncate mt-0.5">{f.root_cause}</p>
                  )}
                </div>
                <span className="text-xs text-[#94a3b0] flex-shrink-0">{f.type}</span>
              </div>
            ))}
            {staticFindings.length > 10 && (
              <p className="text-xs text-[#6a7b8a] text-center pt-1">
                +{staticFindings.length - 10} more — see full report
              </p>
            )}
          </div>
        </Card>
      )}

      {/* Apply calibration from another run */}
      {calibrationSources.length > 0 && !isExecuting(run.status) && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Zap className="w-4 h-4 text-amber-600" />
              Apply calibration
            </CardTitle>
          </CardHeader>
          <p className="text-xs text-zinc-400 mb-3">
            Copy calibrated assertions &amp; steps from a previous run into this one
            (matched by test title). Pick the calibration for the app under test.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <select
              value={selectedSource}
              onChange={(e) => setSelectedSource(e.target.value)}
              className="bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-2 text-sm text-zinc-200 min-w-[22rem]"
            >
              <option value="">Select a calibration…</option>
              {calibrationSources.map((s) => (
                <option key={s.run_id} value={s.run_id}>
                  {s.same_app ? "★ " : ""}
                  {s.package_name || "unknown app"} · {s.calibrated} calibrated ·{" "}
                  {s.created_at ? new Date(s.created_at).toLocaleDateString() : ""}
                  {s.same_app ? " (same app)" : ""}
                </option>
              ))}
            </select>
            <Button onClick={handleApplyCalibration} disabled={applyingCalibration || !selectedSource}>
              <Zap className={`w-4 h-4 ${applyingCalibration ? "animate-pulse" : ""}`} />
              {applyingCalibration ? "Applying…" : "Apply calibration"}
            </Button>
            {calibrationApplied !== null && (
              <span className="text-xs text-leaf-300 flex items-center gap-1">
                <CheckCircle2 className="w-4 h-4" />
                Applied to {calibrationApplied} test{calibrationApplied === 1 ? "" : "s"}
              </span>
            )}
          </div>
        </Card>
      )}

      {/* Run tests by module */}
      {testCases.length > 0 && moduleNames.length > 0 && !isExecuting(run.status) && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <RotateCw className="w-4 h-4 text-brand-400" />
              Run tests by module
            </CardTitle>
          </CardHeader>
          <p className="text-xs text-zinc-400 mb-3">
            Pick one or more modules and run only those test cases live on the emulator.
          </p>
          <div className="flex flex-wrap gap-2 mb-4">
            {moduleNames.map((m) => {
              const on = selectedModules.has(m);
              return (
                <button
                  key={m}
                  onClick={() => toggleModule(m)}
                  className={`px-3 py-1.5 rounded-full text-xs border transition-colors ${
                    on
                      ? "bg-brand-500/20 border-brand-400 text-brand-200"
                      : "bg-zinc-800/50 border-zinc-700 text-zinc-300 hover:border-zinc-500"
                  }`}
                >
                  {on ? "✓ " : ""}
                  {m} ({moduleGroups[m].length})
                </button>
              );
            })}
          </div>
          <div className="flex items-center gap-3">
            <Button onClick={handleRunSelected} disabled={runningSelected || selectedModules.size === 0}>
              <RotateCw className={`w-4 h-4 ${runningSelected ? "animate-spin" : ""}`} />
              {runningSelected
                ? "Starting…"
                : `Run selected (${selectedCaseCount} test${selectedCaseCount === 1 ? "" : "s"})`}
            </Button>
            {selectedModules.size > 0 && (
              <button
                onClick={() => setSelectedModules(new Set())}
                className="text-xs text-zinc-400 hover:text-zinc-200"
              >
                Clear
              </button>
            )}
          </div>
        </Card>
      )}

      {/* Test cases */}
      {testCases.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-brand-400" />
                Generated Test Cases ({testCases.length})
              </span>
              {!isExecuting(run.status) && (
                <span className="flex items-center gap-2">
                  {selectedTestIds.size > 0 && (
                    <button
                      onClick={() => setSelectedTestIds(new Set())}
                      className="text-xs text-zinc-400 hover:text-zinc-200"
                    >
                      Clear
                    </button>
                  )}
                  <Button
                    onClick={handleRunSelectedTests}
                    disabled={runningTests || selectedTestIds.size === 0}
                  >
                    <RotateCw className={`w-4 h-4 ${runningTests ? "animate-spin" : ""}`} />
                    {runningTests
                      ? "Starting…"
                      : `Run ${selectedTestIds.size} selected`}
                  </Button>
                </span>
              )}
            </CardTitle>
          </CardHeader>
          {!isExecuting(run.status) && (
            <p className="text-xs text-zinc-400 mb-3">
              Tick individual tests to run just those, or use the module chips above.
            </p>
          )}
          <div className="space-y-4">
            {Object.entries(casesBySuite).map(([suite, cases]) => (
              <div key={suite}>
                <div className="flex items-center gap-2 mb-2">
                  <p className="text-xs font-medium text-[#6a7b8a] uppercase tracking-wider">
                    {SUITE_LABEL[suite as Suite] ?? suite} ({cases.length})
                  </p>
                  {isFullMode && suite === "smoke" && (
                    <span
                      className={clsx(
                        "text-xs px-1.5 py-0.5 rounded font-medium",
                        run.had_execution
                          ? "bg-brand-500/20 text-brand-300"
                          : "bg-[#e2e9ed] text-[#6a7b8a]"
                      )}
                    >
                      {run.had_execution ? "Executed on device" : "Queued for device"}
                    </span>
                  )}
                </div>
                <div className="space-y-1">
                  {cases.map((tc) => (
                    <div key={tc.id}>
                      <div className="flex items-center gap-1">
                      {!isExecuting(run.status) && (
                        <input
                          type="checkbox"
                          checked={selectedTestIds.has(tc.id)}
                          onChange={() => toggleTest(tc.id)}
                          className="ml-1 w-4 h-4 accent-brand-500 flex-shrink-0 cursor-pointer"
                          title="Select this test to run"
                        />
                      )}
                      <button
                        onClick={() =>
                          setExpandedCase(expandedCase === tc.id ? null : tc.id)
                        }
                        className="w-full flex items-center gap-3 p-2.5 rounded-lg hover:bg-black/[0.025] transition-colors text-left"
                      >
                        <span className="text-xs text-[#94a3b0] w-5 text-right flex-shrink-0">
                          {tc.priority}
                        </span>
                        <span className="text-sm text-ink flex-1 truncate">{tc.title}</span>
                        {tc.result && (
                          <span
                            className={clsx(
                              "text-[10px] px-1.5 py-0.5 rounded font-semibold flex-shrink-0",
                              tc.result === "PASS"
                                ? "bg-leaf-500/20 text-leaf-300"
                                : "bg-red-500/20 text-red-600"
                            )}
                          >
                            {tc.result}
                          </span>
                        )}
                        <ChevronRight
                          className={clsx(
                            "w-3.5 h-3.5 text-[#94a3b0] transition-transform flex-shrink-0",
                            expandedCase === tc.id && "rotate-90"
                          )}
                        />
                      </button>
                      </div>

                      {expandedCase === tc.id && (
                        <div className="ml-8 mb-2 p-3 rounded-lg bg-black/[0.02] space-y-2">
                          <p className="text-xs text-[#6a7b8a]">{tc.rationale}</p>
                          {tc.assertion_text && (
                            <div className="flex items-start gap-2 text-xs">
                              <span className="text-[#6a7b8a] flex-shrink-0">Assertion:</span>
                              <code className="text-leaf-300 bg-leaf-500/10 px-1.5 py-0.5 rounded">
                                {tc.assertion_text}
                              </code>
                            </div>
                          )}
                          {tc.steps.length > 0 && (
                            <ol className="space-y-1 mt-2">
                              {tc.steps.map((step, i) => (
                                <li key={i} className="text-xs text-[#40566a] flex gap-2">
                                  <span className="text-[#94a3b0] flex-shrink-0">{i + 1}.</span>
                                  <span>
                                    {typeof step === "object"
                                      ? (step.description as string) ?? JSON.stringify(step)
                                      : String(step)}
                                  </span>
                                </li>
                              ))}
                            </ol>
                          )}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Report CTA */}
      {isDone && (
        <div className="flex gap-3">
          <Link href={`/runs/${runId}/report`} className="flex-1">
            <Button className="w-full justify-center">
              <FileText className="w-4 h-4" />
              Open Full Report
            </Button>
          </Link>
        </div>
      )}
    </div>
  );
}
