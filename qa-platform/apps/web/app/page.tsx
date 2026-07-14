"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Upload, AlertCircle, CheckCircle2, Loader2, FileText, Download, Sparkles, Copy, Check } from "lucide-react";
import { clsx } from "clsx";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { RunStatusBadge } from "@/components/RunStatusBadge";
import {
  createUpload,
  uploadApk,
  getUploadMeta,
  createRun,
  listRuns,
  createTestCaseUpload,
  getTestCasePreview,
  type RunSummary,
  type ParsePreview,
} from "@/lib/api";

type Phase =
  | "idle"
  | "uploading"
  | "uploaded"
  | "tc_uploading"
  | "tc_preview"
  | "starting"
  | "error";

const TEMPLATES: { label: string; ext: string; note?: string }[] = [
  { label: "Excel", ext: "xlsx", note: "easiest" },
  { label: "CSV", ext: "csv" },
  { label: "YAML", ext: "yaml" },
  { label: "JSON", ext: "json" },
  { label: "Gherkin", ext: "feature" },
  { label: "Text", ext: "txt" },
];

/** The copy-paste prompt for generating test cases from app screenshots with any
 *  vision-capable AI (Claude / ChatGPT / Gemini). Kept in sync with docs/WRITING_TEST_CASES.md. */
const AI_PROMPT = `You are a QA test-case author for a mobile-app test-automation platform. I will give you screenshots of an app and describe what I want to test. Produce test cases in the EXACT YAML format shown below.

NON-NEGOTIABLE RULES:
1. Every target (for tap/input) and every assert_visible MUST be text ACTUALLY VISIBLE in the screenshots I attach — a button label, tab name, or heading. Copy it exactly. NEVER invent a label or use a description like "the cart screen".
2. Each test's Expected result = an assert_visible step whose target is on-screen text that appears ONLY when the test passes.
3. Use only these actions: tap, input, assert_visible, wait (value in ms), back, scroll, swipe.
4. If content loads a moment after a tap, add a wait step (e.g. value: "3000") before asserting.
5. If a test must run on the login/signup screen, add login_state: { mode: fresh } and write the steps to reach that screen from a fresh start.
6. Group each test under a short module: name. Output ONLY valid YAML.

FORMAT:
app:
  test_credentials: { mobile: "<MY_TEST_PHONE>", otp: "<MY_TEST_OTP>" }
  login:
    success_markers: ["<on-screen text that means logged in>"]
    steps:
      - { action: tap,   target: "<label>", optional: true }
      - { action: input, target: "mobile" }
      - { action: tap,   target: "<Send OTP-style button>" }
      - { action: input, target: "otp" }
test_cases:
  - title: "<what the test checks>"
    module: "<feature group>"
    steps:
      - { action: tap,            target: "<real button label>" }
      - { action: assert_visible, target: "<real on-screen text that proves it worked>" }

MY TEST ACCOUNT: phone = ____ , otp = ____
WHAT I WANT TO TEST: ____
(screenshots attached)`;

/** Downloadable per-format templates + plain-English "how to write tests" help.
 *  Always visible so non-developers can grab a template and learn the format. */
function TemplatesHelp() {
  const [copied, setCopied] = useState(false);
  const copyPrompt = async () => {
    try {
      await navigator.clipboard.writeText(AI_PROMPT);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* clipboard blocked — user can still select the text manually */
    }
  };
  return (
    <Card className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <p className="text-sm font-medium text-ink">Need test cases? Download a template</p>
        <span className="text-xs text-[#6a7b8a]">Fill it in, then upload it</span>
      </div>
      <div className="flex flex-wrap gap-2">
        {TEMPLATES.map((t) => (
          <a
            key={t.ext}
            href={`/samples/sample-test-cases.${t.ext}`}
            download
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#e2e9ed] bg-[#ffffff] text-xs text-ink hover:border-brand-500/60 hover:bg-brand-500/5 transition-all"
          >
            <Download className="w-3.5 h-3.5 text-brand-400" />
            {t.label}
            {t.note && <span className="text-[10px] text-leaf-600 ml-0.5">{t.note}</span>}
          </a>
        ))}
      </div>

      {/* The #1 rule — use real on-screen text (the difference between 0% and 100% pass). */}
      <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-[#40566a]">
        <p className="text-ink font-medium mb-1">The one rule that matters</p>
        Every button you <b className="text-ink">tap</b> and every{" "}
        <b className="text-ink">Expected</b> result must be the{" "}
        <b className="text-ink">exact text shown on your app&apos;s screen</b> — a button
        label or heading, not a description. e.g. <span className="text-leaf-400">tap
        &quot;Order Now&quot;</span>, not <span className="text-red-600">&quot;buy a
        product&quot;</span>. That&apos;s what lets any app run with no setup.
      </div>

      <a
        href="/writing-test-cases.html"
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1.5 text-xs text-brand-600 hover:text-brand-700 w-fit"
      >
        <FileText className="w-3.5 h-3.5" />
        Read the full guide (format, examples, tips) →
      </a>

      {/* Generate with AI from screenshots — for non-technical users. */}
      <details className="group">
        <summary className="cursor-pointer text-xs text-brand-600 hover:text-brand-700 select-none flex items-center gap-1.5">
          <Sparkles className="w-3.5 h-3.5" />
          No test cases yet? Generate them from screenshots with AI →
        </summary>
        <div className="mt-3 space-y-2.5 text-xs text-[#6a7b8a]">
          <p>
            Screenshot the app screens you want to test, then paste this prompt into any
            vision AI (<span className="text-ink">Claude, ChatGPT, Gemini</span>), attach the
            screenshots, and fill in the two blanks. Save the result as a{" "}
            <span className="text-ink">.yaml</span> file and upload it below.
          </p>
          <div className="relative">
            <button
              onClick={copyPrompt}
              className="absolute top-2 right-2 inline-flex items-center gap-1 px-2 py-1 rounded-md border border-[#e2e9ed] bg-[#ffffff] text-[11px] text-ink hover:border-brand-500/60 transition-all"
            >
              {copied ? (
                <>
                  <Check className="w-3 h-3 text-leaf-600" /> Copied
                </>
              ) : (
                <>
                  <Copy className="w-3 h-3 text-brand-400" /> Copy prompt
                </>
              )}
            </button>
            <pre className="rounded-lg border border-[#e2e9ed] bg-[#f2f6f5] p-3 pr-20 font-mono text-[11px] leading-relaxed text-[#40566a] max-h-64 overflow-auto whitespace-pre-wrap">
              {AI_PROMPT}
            </pre>
          </div>
        </div>
      </details>
      <details className="group">
        <summary className="cursor-pointer text-xs text-brand-600 hover:text-brand-700 select-none">
          How to write your test cases →
        </summary>
        <div className="mt-3 space-y-3 text-xs text-[#6a7b8a]">
          <p>
            Each test case is a <b className="text-ink">Title</b> plus a few{" "}
            <b className="text-ink">Steps</b> in plain English (and an optional{" "}
            <b className="text-ink">Expected</b> result). Write steps the way you&apos;d tell a
            person:
          </p>
          <div className="rounded-lg border border-[#e2e9ed] bg-[#f2f6f5] p-3 font-mono text-[11px] leading-relaxed text-[#40566a]">
            Title: Log in with mobile number
            <br />
            Steps:
            <br />
            &nbsp;&nbsp;Open the app
            <br />
            &nbsp;&nbsp;Tap Login
            <br />
            &nbsp;&nbsp;Enter mobile number
            <br />
            &nbsp;&nbsp;Tap Send OTP
            <br />
            &nbsp;&nbsp;See Home screen
          </div>
          <ul className="space-y-1.5 list-disc list-inside">
            <li>
              Use the <b className="text-ink">exact words your app shows</b> on buttons and
              screens — that&apos;s how it works for any app.
            </li>
            <li>
              The engine understands:{" "}
              <span className="text-ink">
                open app · tap · enter / type · see / verify · scroll · go back · wait
              </span>
              .
            </li>
            <li>
              <b className="text-ink">Priority</b> can be a word (Critical / High / Medium / Low)
              or a number 1–4. <b className="text-ink">Module</b> groups related tests together.
            </li>
            <li>
              The <b className="text-ink">Expected result decides pass/fail</b> — write text that
              actually appears on your app&apos;s screen (e.g. &quot;OTP screen&quot;, &quot;Order
              Placed&quot;), not a vague sentence. That&apos;s what the test checks.
            </li>
            <li>
              <b className="text-ink">Login (once per app):</b> if your app needs sign-in, add an{" "}
              <span className="text-ink">app.login</span> recipe (the steps to sign in, using real
              on-screen labels) plus a <span className="text-ink">test_credentials</span> block with
              a test account. Tests then run signed-in automatically — see the YAML template.
            </li>
            <li>
              <b className="text-ink">Login-screen tests</b> (wrong OTP, blank number…): add{" "}
              <span className="text-ink">login_state: fresh</span> so the test starts logged out and
              drives the login screen itself.
            </li>
            <li>
              Excel &amp; CSV: one row per test — a <span className="text-ink">Steps</span> cell
              with one step per line, plus an <span className="text-ink">Expected</span> column.
              YAML / JSON / Gherkin: see the template comments.
            </li>
          </ul>
        </div>
      </details>
    </Card>
  );
}

/** Ready-made, grounded test suites for the Shunya Customer App — download &
 *  upload as-is (no calibration). The clean suite is the automatable subset. */
const SHUNYA_FILES: { href: string; label: string; note?: string }[] = [
  { href: "/shunya/Shunya_Customer_App_CLEAN.xlsx", label: "Clean suite (124) .xlsx", note: "runs" },
  { href: "/shunya/Shunya_Customer_App_CLEAN.yaml", label: ".yaml" },
  { href: "/shunya/Shunya_Customer_App_FULL.xlsx", label: "Full suite (166) .xlsx" },
];
function ShunyaSuite() {
  return (
    <Card className="space-y-3">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <p className="text-sm font-medium text-ink">Shunya Customer App — ready-made test cases</p>
        <span className="text-xs text-[#6a7b8a]">Grounded on real screens · no calibration</span>
      </div>
      <p className="text-xs text-[#6a7b8a]">
        All 166 functional cases, rewritten to run as-is. The{" "}
        <b className="text-ink">Clean suite (124)</b> drops the cases that can&apos;t run from a
        file (payment gateway, push, camera, device restart); the{" "}
        <b className="text-ink">Full suite (166)</b> keeps everything, each tagged{" "}
        <span className="text-leaf-400">AUTO</span> /{" "}
        <span className="text-amber-600">NEEDS-DATA</span> /{" "}
        <span className="text-red-600">MANUAL</span>. Upload with the Shunya APK and run.
      </p>
      <div className="flex flex-wrap gap-2">
        {SHUNYA_FILES.map((f) => (
          <a
            key={f.href}
            href={f.href}
            download
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#e2e9ed] bg-[#ffffff] text-xs text-ink hover:border-brand-500/60 hover:bg-brand-500/5 transition-all"
          >
            <Download className="w-3.5 h-3.5 text-brand-400" />
            {f.label}
            {f.note && <span className="text-[10px] text-leaf-600 ml-0.5">{f.note}</span>}
          </a>
        ))}
      </div>
      <p className="text-xs text-[#6a7b8a]">
        After a run, download the <b className="text-ink">filled-in results workbook</b>{" "}
        (pass/fail per case) with the <b className="text-ink">Results (.xlsx)</b> button on the
        run page.
      </p>
    </Card>
  );
}

/** Ready-made, grounded test suite for the Shunya Core workspace app
 *  (live.shunya.core.sit) — the internal employee/partner operations app.
 *  Username/password login recipe is baked in; download & upload as-is. */
const SHUNYA_CORE_FILES: { href: string; label: string; note?: string }[] = [
  { href: "/shunya-core/Shunya_Core_App_CLEAN.xlsx", label: "Clean suite (171) .xlsx", note: "runs" },
  { href: "/shunya-core/Shunya_Core_App_CLEAN.yaml", label: ".yaml" },
  { href: "/shunya-core/Shunya_Core_App.xlsx", label: "Full suite (183) .xlsx" },
];
function ShunyaCoreSuite() {
  return (
    <Card className="space-y-3">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <p className="text-sm font-medium text-ink">Shunya Core (workspace app) — ready-made test cases</p>
        <span className="text-xs text-[#6a7b8a]">Grounded on real screens · no calibration</span>
      </div>
      <p className="text-xs text-[#6a7b8a]">
        All 183 functional cases across the 31 modules of the internal{" "}
        <b className="text-ink">Shunya Core</b> app (Attendance, Leave, Order Management,
        Claim/Purchase/Payment, Sales Tracker, Production OS, Dispatch QC, CRM and more).
        Login is <b className="text-ink">username + password</b> (recipe baked in). The{" "}
        <b className="text-ink">Clean suite (171)</b> is upload-and-go — it drops the cases that
        can&apos;t run from a file (camera, GPS punch, voice, Google SSO); the{" "}
        <b className="text-ink">Full suite (183)</b> keeps everything, each tagged{" "}
        <span className="text-leaf-400">AUTO</span> /{" "}
        <span className="text-amber-600">NEEDS-DATA</span> /{" "}
        <span className="text-red-600">MANUAL</span>. Record-creating submits are left NEEDS-DATA so
        nothing hits the live backend. Upload with the Core APK and run.
      </p>
      <div className="flex flex-wrap gap-2">
        {SHUNYA_CORE_FILES.map((f) => (
          <a
            key={f.href}
            href={f.href}
            download
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#e2e9ed] bg-[#ffffff] text-xs text-ink hover:border-brand-500/60 hover:bg-brand-500/5 transition-all"
          >
            <Download className="w-3.5 h-3.5 text-brand-400" />
            {f.label}
            {f.note && <span className="text-[10px] text-leaf-600 ml-0.5">{f.note}</span>}
          </a>
        ))}
      </div>
    </Card>
  );
}

export default function UploadPage() {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [uploadId, setUploadId] = useState<string | null>(null);
  const [meta, setMeta] = useState<{
    package_name: string | null;
    version_name: string | null;
    version_code: number | null;
  } | null>(null);
  const [testCaseUploadId, setTestCaseUploadId] = useState<string | null>(null);
  const [preview, setPreview] = useState<ParsePreview | null>(null);
  const [attested, setAttested] = useState(false);
  const [recentRuns, setRecentRuns] = useState<RunSummary[]>([]);

  useEffect(() => {
    listRuns()
      .then((runs) => setRecentRuns(runs.slice(0, 5)))
      .catch(() => {});
  }, []);

  const handleFile = useCallback(async (file: File) => {
    if (!file.name.toLowerCase().endsWith(".apk")) {
      setError("Only .apk files are accepted");
      return;
    }

    setError(null);
    setPhase("uploading");
    setProgress(10);

    try {
      const { upload_id, put_url } = await createUpload(file.name);
      setProgress(30);

      await uploadApk(put_url, file);
      setProgress(80);

      const apkMeta = await getUploadMeta(upload_id);
      setProgress(100);

      setUploadId(upload_id);
      setMeta({
        package_name: apkMeta.package_name,
        version_name: apkMeta.version_name,
        version_code: apkMeta.version_code,
      });
      setPhase("uploaded");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
      setPhase("error");
    }
  }, []);

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragging(false);
      const file = e.dataTransfer.files[0];
      if (file) handleFile(file);
    },
    [handleFile]
  );

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) handleFile(file);
  };

  const handleTestCaseFile = useCallback(async (file: File) => {
    const accepted = [".feature", ".yaml", ".yml", ".json", ".csv", ".xlsx", ".xls", ".txt", ".md"];
    const ext = "." + file.name.split(".").pop()!.toLowerCase();
    if (!accepted.includes(ext)) {
      setError(`Unsupported format '${ext}'. Accepted: ${accepted.join(", ")}`);
      return;
    }
    setError(null);
    setPhase("tc_uploading");
    try {
      const resp = await createTestCaseUpload(file);
      const prev = await getTestCasePreview(resp.test_case_upload_id);
      setTestCaseUploadId(resp.test_case_upload_id);
      setPreview(prev);
      setPhase("tc_preview");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Test case upload failed");
      setPhase("uploaded");
    }
  }, []);

  const handleStartRun = async () => {
    if (!uploadId || !testCaseUploadId) return;
    setPhase("starting");
    try {
      const { run_id } = await createRun(uploadId, testCaseUploadId, attested);
      router.push(`/runs/${run_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start run");
      setPhase("tc_preview");
    }
  };

  return (
    <div className="max-w-2xl mx-auto px-6 py-14 space-y-8">
      {/* Hero — the engine's thesis, stated plainly */}
      <header className="space-y-5">
        <span className="inline-flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1 text-xs font-medium text-muted shadow-card">
          <span className="h-1.5 w-1.5 rounded-full bg-leaf-500" />
          Runs on a real Android device · no calibration
        </span>
        <h1 className="font-display text-[clamp(30px,6vw,40px)] font-bold leading-[1.08] tracking-tight text-ink">
          Upload your app and test cases.
          <br />
          <span className="brand-text">See exactly what breaks.</span>
        </h1>
        <p className="max-w-xl text-[15px] leading-relaxed text-text-2">
          Shunya&apos;s QA engine drives your test cases on a live device and judges
          pass or fail from the screens you expect — then hands back a report of every
          failure. Start by dropping in the app you want to test.
        </p>
      </header>

      {/* Step 1 — the APK, as the focal interactive moment */}
      <div className="space-y-2">
        <div className="flex items-center gap-2">
          <span className="font-data text-[11px] font-semibold text-leaf-700">STEP 1</span>
          <span className="h-px flex-1 bg-line" />
          <span className="text-[11px] text-muted">the app under test</span>
        </div>
        <div
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}
          onClick={() => phase === "idle" && inputRef.current?.click()}
          className={clsx(
            "relative flex flex-col items-center gap-4 rounded-2xl border-2 border-dashed bg-surface p-12 text-center shadow-card transition-all",
            phase === "idle" && "cursor-pointer hover:border-brand-400 hover:bg-brand-50/60",
            dragging
              ? "border-brand-500 bg-brand-50"
              : phase === "idle" || phase === "error"
              ? "border-line-strong"
              : "border-line-strong cursor-default",
            phase === "uploaded" && "border-leaf-300 bg-leaf-50/60"
          )}
        >
          <input
            ref={inputRef}
            type="file"
            accept=".apk"
            className="hidden"
            onChange={handleInputChange}
          />

          {phase === "idle" && (
            <>
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-50 ring-1 ring-inset ring-brand-100">
                <Upload className="h-6 w-6 text-brand-500" strokeWidth={2} />
              </div>
              <div>
                <p className="text-sm font-semibold text-ink">
                  Drop your APK here, or click to browse
                </p>
                <p className="mt-1 text-xs text-muted">Android package · .apk</p>
              </div>
            </>
          )}

        {phase === "uploading" && (
          <>
            <Loader2 className="w-8 h-8 text-brand-400 animate-spin" />
            <p className="text-sm text-ink">Uploading…</p>
            <div className="w-full max-w-xs h-1.5 bg-black/[0.04] rounded-full overflow-hidden">
              <div
                className="h-full bg-brand-500 rounded-full transition-all duration-300"
                style={{ width: `${progress}%` }}
              />
            </div>
          </>
        )}

        {(phase === "uploaded" || phase === "tc_uploading" || phase === "tc_preview" || phase === "starting") && meta && (
          <>
            <CheckCircle2 className="w-8 h-8 text-leaf-400" />
            <div className="text-center space-y-1">
              <p className="text-sm font-medium text-ink">APK ready</p>
              {meta.package_name && (
                <p className="text-xs text-[#6a7b8a]">
                  {meta.package_name}
                  {meta.version_name ? ` · v${meta.version_name}` : ""}
                  {meta.version_code ? ` (${meta.version_code})` : ""}
                </p>
              )}
            </div>
          </>
        )}

        {phase === "error" && (
          <>
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[var(--danger-tint)]">
              <AlertCircle className="h-6 w-6 text-[var(--danger)]" />
            </div>
            <div>
              <p className="text-sm font-semibold text-[var(--danger)]">{error}</p>
              <button
                onClick={() => { setPhase("idle"); setError(null); }}
                className="mt-1 text-xs font-medium text-brand-600 underline hover:text-brand-700"
              >
                Try again
              </button>
            </div>
          </>
        )}
        </div>
      </div>

      {/* Templates + how-to (always available) */}
      <TemplatesHelp />

      {/* Ready-made Shunya suites (download & upload as-is) */}
      <ShunyaSuite />
      <ShunyaCoreSuite />

      {/* Step 2: test case upload */}
      {phase === "uploaded" && (
        <Card className="space-y-4">
          <p className="text-sm font-medium text-ink">Step 2 — Upload your test cases</p>
          <p className="text-xs text-[#6a7b8a]">
            Accepted formats: .feature · .yaml · .json · .csv · .xlsx · .txt
          </p>
          <label className="block border-2 border-dashed border-[#e2e9ed] rounded-lg p-6 text-center cursor-pointer hover:border-brand-500/60 transition-colors">
            <input
              type="file"
              accept=".feature,.yaml,.yml,.json,.csv,.xlsx,.xls,.txt,.md"
              className="hidden"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) handleTestCaseFile(f); }}
            />
            <p className="text-sm text-[#6a7b8a]">Click to select test case file</p>
          </label>
          {error && <p className="text-xs text-red-600">{error}</p>}
        </Card>
      )}

      {phase === "tc_uploading" && (
        <Card className="flex items-center gap-3 p-4">
          <Loader2 className="w-5 h-5 text-brand-400 animate-spin" />
          <span className="text-sm text-ink">Uploading and parsing test cases…</span>
        </Card>
      )}

      {(phase === "tc_preview" || phase === "starting") && preview && (
        <Card className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-sm font-medium text-ink">{preview.filename}</p>
            <span className="text-xs text-leaf-400">{preview.test_case_count} test cases</span>
          </div>
          {preview.suite_names.length > 0 && (
            <p className="text-xs text-[#6a7b8a]">Suites: {preview.suite_names.join(", ")}</p>
          )}
          {preview.sample_titles.length > 0 && (
            <ul className="text-xs text-[#6a7b8a] list-disc list-inside space-y-0.5">
              {preview.sample_titles.map((t) => <li key={t}>{t}</li>)}
              {preview.test_case_count > preview.sample_titles.length && (
                <li className="italic">…and {preview.test_case_count - preview.sample_titles.length} more</li>
              )}
            </ul>
          )}
          {preview.warnings.map((w) => (
            <p key={w} className="text-xs text-amber-600">⚠ {w}</p>
          ))}
          <p className="text-xs text-[#6a7b8a]">Estimated runtime: ~{preview.estimated_runtime_min} min</p>
          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={attested}
              onChange={(e) => setAttested(e.target.checked)}
              className="mt-0.5 rounded accent-brand-500"
            />
            <span className="text-xs text-[#6a7b8a]">
              I confirm I own or am authorized to test this application.
            </span>
          </label>
          {error && <p className="text-xs text-red-600">{error}</p>}
          <Button
            onClick={handleStartRun}
            disabled={phase === "starting" || !attested || preview.test_case_count === 0}
            className="w-full justify-center"
          >
            {phase === "starting" ? (
              <><Loader2 className="w-4 h-4 animate-spin mr-2" />Parsing…</>
            ) : (
              `Parse & Select Tests (${preview.test_case_count} cases)`
            )}
          </Button>
        </Card>
      )}

      {/* Recent runs */}
      {recentRuns.length > 0 && (
        <div>
          <p className="mb-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">
            Recent runs
          </p>
          <div className="space-y-2">
            {recentRuns.map((run) => (
              <a
                key={run.run_id}
                href={`/runs/${run.run_id}`}
                className="group flex items-center justify-between rounded-xl border border-line bg-surface p-3 shadow-card transition-all hover:border-leaf-300 hover:shadow-card-hover"
              >
                <div className="flex items-center gap-3">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-surface-2 text-muted group-hover:text-leaf-600">
                    <FileText className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="font-data text-xs font-medium text-ink">
                      {run.run_id.slice(0, 8)}
                    </p>
                    <p className="mt-0.5 text-xs text-muted">
                      {new Date(run.created_at).toLocaleString()}
                    </p>
                  </div>
                </div>
                <RunStatusBadge status={run.status} />
              </a>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
