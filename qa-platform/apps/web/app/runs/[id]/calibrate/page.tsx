"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  CheckCircle2,
  XCircle,
  Loader2,
  AlertCircle,
  Eye,
  Save,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { clsx } from "clsx";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import {
  triggerCalibration,
  getCalibration,
  saveCalibration,
  type CalibrationResult,
} from "@/lib/api";

const CONFIDENCE_COLOR = {
  high: "text-leaf-400 bg-leaf-500/10",
  medium: "text-amber-600 bg-amber-500/10",
  low: "text-red-600 bg-red-500/10",
} as const;

export default function CalibratePage({
  params,
}: {
  params: { id: string };
}) {
  const { id: runId } = params;

  const [status, setStatus] = useState<"idle" | "running" | "done" | "failed">("idle");
  const [results, setResults] = useState<CalibrationResult[]>([]);
  // Editable assertion text per test case — keyed by tc_id
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Kick off polling for calibration state
  async function poll() {
    try {
      const data = await getCalibration(runId);
      setStatus(data.status);
      if (data.results) {
        setResults(data.results);
        // Seed edits with current assertion_text values (if not already edited)
        setEdits((prev) => {
          const next = { ...prev };
          for (const r of data.results!) {
            if (!(r.tc_id in next)) {
              next[r.tc_id] = r.assertion_text ?? "";
            }
          }
          return next;
        });
      }
      if (data.status === "running") {
        pollRef.current = setTimeout(poll, 3000);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load calibration");
    }
  }

  useEffect(() => {
    poll();
    return () => {
      if (pollRef.current) clearTimeout(pollRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  async function handleStart() {
    setError(null);
    setSaved(false);
    try {
      await triggerCalibration(runId);
      setStatus("running");
      pollRef.current = setTimeout(poll, 3000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start calibration");
    }
  }

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      const assertions = results.map((r) => ({
        tc_id: r.tc_id,
        assertion_text: edits[r.tc_id]?.trim() || null,
      }));
      const resp = await saveCalibration(runId, assertions);
      setSaved(true);
      setError(null);
      // Update local results to reflect saved values
      setResults((prev) =>
        prev.map((r) => ({
          ...r,
          assertion_text: edits[r.tc_id]?.trim() || null,
        }))
      );
      setTimeout(() => setSaved(false), 3000);
      console.log(`Saved ${resp.updated} assertions`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  const highCount = results.filter((r) => r.confidence === "high" && edits[r.tc_id]).length;
  const medCount = results.filter((r) => r.confidence === "medium" && edits[r.tc_id]).length;
  const nullCount = results.filter((r) => !edits[r.tc_id]).length;

  return (
    <div className="max-w-5xl mx-auto px-6 py-8 space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Link href={`/runs/${runId}`} className="text-[#6a7b8a] hover:text-ink transition-colors">
              <ArrowLeft className="w-4 h-4" />
            </Link>
            <h1 className="text-lg font-semibold text-ink flex items-center gap-2">
              <Sparkles className="w-5 h-5 text-brand-400" />
              Calibrate Assertions
            </h1>
          </div>
          <p className="text-xs text-[#6a7b8a] pl-6">
            Run{" "}
            <span className="font-mono text-[#6a7b8a]">{runId.slice(0, 8)}</span>
            {" "} — one-time AI Vision scan to generate assertVisible steps
          </p>
        </div>

        <div className="flex items-center gap-2 flex-shrink-0">
          {status === "done" && results.length > 0 && (
            <Button variant="secondary" onClick={handleStart}>
              <RefreshCw className="w-4 h-4" />
              Re-run
            </Button>
          )}
          {status === "done" && results.length > 0 && (
            <Button onClick={handleSave} disabled={saving || saved}>
              {saving ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : saved ? (
                <CheckCircle2 className="w-4 h-4" />
              ) : (
                <Save className="w-4 h-4" />
              )}
              {saved ? "Saved!" : "Save Assertions"}
            </Button>
          )}
        </div>
      </div>

      {/* Error */}
      {error && (
        <div className="flex items-center gap-3 p-3 rounded-lg border border-red-500/30 bg-red-500/5 text-sm text-red-600">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          {error}
        </div>
      )}

      {/* Idle — not started yet */}
      {status === "idle" && (
        <Card>
          <div className="flex flex-col items-center text-center py-8 gap-4">
            <Sparkles className="w-10 h-10 text-brand-400" />
            <div className="space-y-1">
              <p className="text-ink font-medium">AI Vision Calibration</p>
              <p className="text-sm text-[#6a7b8a] max-w-md">
                Runs each test case on the emulator, screenshots the result, and uses
                Gemini Vision to infer what text should be visible on a passing screen.
                You review and approve before anything is saved.
              </p>
              <p className="text-xs text-[#6a7b8a] mt-2">
                ~10–15 min for 100 test cases · one-time only · $0.05 API cost
              </p>
            </div>
            <Button onClick={handleStart} className="mt-2">
              <Sparkles className="w-4 h-4" />
              Start Calibration
            </Button>
          </div>
        </Card>
      )}

      {/* Running */}
      {status === "running" && (
        <Card className="border-brand-500/30 bg-brand-500/5">
          <div className="flex flex-col items-center text-center py-8 gap-3">
            <Loader2 className="w-8 h-8 text-brand-400 animate-spin" />
            <p className="text-brand-300 font-medium">Calibration running…</p>
            <p className="text-sm text-[#6a7b8a]">
              Running each test case and taking screenshots. This takes 10–15 minutes
              depending on how many test cases you have.
            </p>
            {results.length > 0 && (
              <p className="text-xs text-brand-400">
                {results.length} test{results.length !== 1 ? "s" : ""} processed so far…
              </p>
            )}
          </div>
        </Card>
      )}

      {/* Failed */}
      {status === "failed" && (
        <Card className="border-red-500/30 bg-red-500/5">
          <div className="flex items-start gap-3">
            <XCircle className="w-5 h-5 text-red-600 flex-shrink-0 mt-0.5" />
            <div className="space-y-2">
              <p className="text-sm font-medium text-red-600">Calibration failed</p>
              <p className="text-xs text-[#6a7b8a]">
                Make sure the emulator is running and the APK is installed, then try again.
              </p>
              <Button onClick={handleStart}>
                <RefreshCw className="w-4 h-4" />
                Retry
              </Button>
            </div>
          </div>
        </Card>
      )}

      {/* Done — results table */}
      {status === "done" && results.length > 0 && (
        <>
          {/* Summary bar */}
          <div className="grid grid-cols-3 gap-3">
            {(
              [
                ["High confidence", highCount, "text-leaf-400"],
                ["Medium confidence", medCount, "text-amber-600"],
                ["No assertion inferred", nullCount, "text-[#6a7b8a]"],
              ] as const
            ).map(([label, count, color]) => (
              <Card key={label} className="text-center py-3">
                <p className={clsx("text-2xl font-bold", color)}>{count}</p>
                <p className="text-xs text-[#6a7b8a] mt-1">{label}</p>
              </Card>
            ))}
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Eye className="w-4 h-4 text-brand-400" />
                Review Inferred Assertions
                <span className="ml-auto text-xs font-normal text-[#6a7b8a]">
                  Edit any field before saving · empty = no assertion
                </span>
              </CardTitle>
            </CardHeader>

            <div className="space-y-3">
              {results.map((r) => (
                <div
                  key={r.tc_id}
                  className="rounded-lg border border-[#e2e9ed] bg-[#f4f8f7] p-4 grid grid-cols-[80px_1fr_200px] gap-4 items-start"
                >
                  {/* Screenshot thumbnail */}
                  <div className="flex-shrink-0">
                    {r.screenshot_url ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={r.screenshot_url}
                        alt="screenshot"
                        className="w-20 rounded-lg border border-[#e2e9ed] object-contain"
                      />
                    ) : (
                      <div className="w-20 aspect-[9/16] rounded-lg border border-[#e2e9ed] bg-[#f2f6f5] flex items-center justify-center">
                        <span className="text-[9px] text-[#e2e9ed] text-center px-1">no screenshot</span>
                      </div>
                    )}
                  </div>

                  {/* Test info */}
                  <div className="space-y-2 min-w-0">
                    <p className="text-sm font-medium text-ink truncate">{r.title}</p>
                    <p className="text-xs text-[#6a7b8a] leading-relaxed">{r.reasoning}</p>
                    {r.status === "error" && (
                      <span className="text-xs text-red-600">Test execution error</span>
                    )}
                  </div>

                  {/* Assertion editor */}
                  <div className="space-y-2">
                    <div className="flex items-center gap-2">
                      <span
                        className={clsx(
                          "text-[10px] font-medium px-1.5 py-0.5 rounded-full",
                          CONFIDENCE_COLOR[r.confidence]
                        )}
                      >
                        {r.confidence}
                      </span>
                    </div>
                    <input
                      type="text"
                      value={edits[r.tc_id] ?? ""}
                      onChange={(e) =>
                        setEdits((prev) => ({ ...prev, [r.tc_id]: e.target.value }))
                      }
                      placeholder="assertVisible text…"
                      className={clsx(
                        "w-full text-xs rounded-md px-2.5 py-1.5 font-mono",
                        "bg-[#f2f6f5] border border-[#e2e9ed] text-ink placeholder-[#94a3b0]",
                        "focus:outline-none focus:border-brand-500/50 focus:bg-[#ffffff]",
                        "transition-colors"
                      )}
                    />
                    {!edits[r.tc_id] && (
                      <p className="text-[10px] text-[#94a3b0]">Leave empty = skip assertion</p>
                    )}
                  </div>
                </div>
              ))}
            </div>

            {/* Save footer */}
            <div className="flex items-center justify-between pt-4 border-t border-[#ffffff] mt-4">
              <p className="text-xs text-[#6a7b8a]">
                {results.filter((r) => edits[r.tc_id]).length} of {results.length} test
                {results.length !== 1 ? "s" : ""} will have assertions
              </p>
              <Button onClick={handleSave} disabled={saving || saved}>
                {saving ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : saved ? (
                  <CheckCircle2 className="w-4 h-4" />
                ) : (
                  <Save className="w-4 h-4" />
                )}
                {saved ? "Saved!" : "Save Assertions"}
              </Button>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
