// Typed API client — mirrors qa_shared Pydantic models exactly.

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Public API base URL — for building direct links (e.g. result-file downloads). */
export const API_BASE = BASE;

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`GET ${path} → ${res.status}`);
  return res.json() as Promise<T>;
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

// ---------- types (mirroring qa_shared) ----------

export type RunStatus =
  | "QUEUED"
  | "PARSING"
  | "PARSED"
  | "PARSE_FAILED"
  | "RUNNING"
  | "DONE"
  | "FAILED"
  | "CANCELLED"
  // legacy (v0.1/v0.2 run rows only)
  | "STATIC"
  | "STATIC_DONE"
  | "AIGEN"
  | "PLAN_READY";

export type RunMode = "STATIC_ONLY" | "FULL";
export type Severity = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
export type Suite = "smoke" | "functional" | "edge" | "api" | "a11y" | "chaos";

export interface SeverityCounts {
  critical: number;
  high: number;
  medium: number;
  low: number;
}

export interface RunSummary {
  run_id: string;
  status: RunStatus;
  mode: RunMode;
  risk_score: number | null;
  cost_cents: number;
  created_at: string;
  finished_at: string | null;
  finding_counts: SeverityCounts;
  had_execution: boolean;
  error_detail: string | null;
  runtime_endpoint_count: number;
}

export interface EndpointView {
  id: string;
  source: string;
  method: string | null;
  url_template: string | null;
  host: string | null;
  auth_type: string | null;
  observed_status: number | null;
  latency_ms: number | null;
}

export interface FindingView {
  id: string;
  execution_id: string | null;
  type: string;
  severity: Severity;
  title: string;
  root_cause: string | null;
  repro_steps: string[];
  suggested_fix: string | null;
  screenshot_url: string | null;
}

export interface TestCaseView {
  id: string;
  suite: Suite;
  title: string;
  rationale: string;
  priority: number;
  steps: Record<string, unknown>[];
  result: "PASS" | "FAIL" | null;
  assertion_text: string | null;
  module: string | null;
}

// ---------- uploads ----------

export async function createUpload(
  filename: string
): Promise<{ upload_id: string; put_url: string }> {
  return post("/uploads", {
    filename,
    content_type: "application/vnd.android.package-archive",
  });
}

export async function uploadApk(putUrl: string, file: File): Promise<void> {
  // Route through the Next.js server proxy to avoid MinIO CORS limitations.
  const proxyUrl = `/api/upload-proxy?target=${encodeURIComponent(putUrl)}`;
  const res = await fetch(proxyUrl, {
    method: "PUT",
    headers: { "Content-Type": "application/vnd.android.package-archive" },
    body: file,
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "upload failed");
    throw new Error(detail);
  }
}

export async function getUploadMeta(uploadId: string) {
  return get<{
    upload_id: string;
    package_name: string | null;
    version_name: string | null;
    version_code: number | null;
  }>(`/uploads/${uploadId}/meta`);
}

// ---------- runs ----------

export async function createRun(
  uploadId: string,
  testCaseUploadId: string,
  ownershipAttested: boolean
): Promise<{ run_id: string; status: RunStatus }> {
  return post("/runs", {
    upload_id: uploadId,
    test_case_upload_id: testCaseUploadId,
    ownership_attested: ownershipAttested,
  });
}

export async function listRuns(): Promise<RunSummary[]> {
  return get("/runs");
}

export async function getRun(runId: string): Promise<RunSummary> {
  return get(`/runs/${runId}`);
}

export async function getFindings(
  runId: string,
  severity?: Severity
): Promise<FindingView[]> {
  const qs = severity ? `?severity=${severity}` : "";
  return get(`/runs/${runId}/findings${qs}`);
}

export async function getTestCases(runId: string): Promise<TestCaseView[]> {
  return get(`/runs/${runId}/test-cases`);
}

export async function getEndpoints(
  runId: string,
  source?: "STATIC" | "RUNTIME"
): Promise<EndpointView[]> {
  const qs = source ? `?source=${source}` : "";
  return get(`/runs/${runId}/endpoints${qs}`);
}

export function reportPdfUrl(runId: string): string {
  return `${BASE}/runs/${runId}/report.pdf`;
}

export function reportJsonUrl(runId: string): string {
  return `${BASE}/runs/${runId}/report.json`;
}

export async function cancelRun(runId: string): Promise<void> {
  const res = await fetch(`${BASE}/runs/${runId}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`Cancel failed: ${res.status}`);
}

export async function rerunRun(runId: string): Promise<{ status: string }> {
  const res = await fetch(`${BASE}/runs/${runId}/rerun`, { method: "POST" });
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(detail || `Re-run failed: ${res.status}`);
  }
  return res.json() as Promise<{ status: string }>;
}

export async function runSelectedModules(
  runId: string,
  modules: string[]
): Promise<{ status: string; selected: string }> {
  const res = await fetch(`${BASE}/runs/${runId}/run-selected`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ modules }),
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(detail || `Run selected failed: ${res.status}`);
  }
  return res.json() as Promise<{ status: string; selected: string }>;
}

export async function runSelectedTests(
  runId: string,
  testCaseIds: string[]
): Promise<{ status: string; selected: string }> {
  const res = await fetch(`${BASE}/runs/${runId}/run-selected`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ test_case_ids: testCaseIds }),
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(detail || `Run selected failed: ${res.status}`);
  }
  return res.json() as Promise<{ status: string; selected: string }>;
}

export interface CalibrationSource {
  run_id: string;
  created_at: string | null;
  package_name: string | null;
  calibrated: number;
  total: number;
  same_app: boolean;
}

export async function getCalibrationSources(
  runId: string
): Promise<CalibrationSource[]> {
  return get(`/runs/${runId}/calibration-sources`);
}

export async function applyCalibration(
  runId: string,
  sourceRunId: string
): Promise<{ updated: number; source_run_id: string }> {
  return post(`/runs/${runId}/apply-calibration`, { source_run_id: sourceRunId });
}

export async function getLatestFrame(
  runId: string
): Promise<{ url: string | null; key: string | null }> {
  return get(`/runs/${runId}/latest-frame`);
}

// ---------- test case uploads ----------

export interface TestCaseUploadResponse {
  // No put_url — the upload goes through the gateway (multipart POST), not presigned PUT
  test_case_upload_id: string;
  filename: string;
  format: string;
}

export interface ParsePreview {
  test_case_upload_id: string;
  filename: string;
  format: string;
  file_size_bytes: number | null;
  test_case_count: number;
  suite_names: string[];
  sample_titles: string[];
  warnings: string[];
  estimated_runtime_min: number;
}

export async function createTestCaseUpload(
  file: File
): Promise<TestCaseUploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${BASE}/uploads/test-cases`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(detail);
  }
  return res.json() as Promise<TestCaseUploadResponse>;
}

export async function getTestCasePreview(
  testCaseUploadId: string
): Promise<ParsePreview> {
  return get(`/uploads/test-cases/${testCaseUploadId}/preview`);
}

// ---------- calibration ----------

export interface CalibrationResult {
  tc_id: string;
  title: string;
  assertion_text: string | null;
  confidence: "high" | "medium" | "low";
  reasoning: string;
  screenshot_key: string | null;
  screenshot_url: string | null;
  test_passed: boolean;
  status: "ok" | "error";
}

export interface CalibrationStatus {
  status: "idle" | "running" | "done" | "failed";
  results: CalibrationResult[] | null;
}

export async function triggerCalibration(runId: string): Promise<{ status: string }> {
  return post(`/runs/${runId}/calibrate`, {});
}

export async function getCalibration(runId: string): Promise<CalibrationStatus> {
  return get(`/runs/${runId}/calibration`);
}

export async function saveCalibration(
  runId: string,
  assertions: { tc_id: string; assertion_text: string | null }[]
): Promise<{ updated: number }> {
  return post(`/runs/${runId}/calibration/save`, { assertions });
}
