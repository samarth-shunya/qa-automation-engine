import { Badge } from "@/components/ui/badge";
import type { RunStatus } from "@/lib/api";

const statusVariant: Record<
  RunStatus,
  "default" | "success" | "warning" | "danger" | "muted"
> = {
  QUEUED: "muted",
  PARSING: "default",
  PARSED: "default",
  PARSE_FAILED: "danger",
  RUNNING: "warning",
  DONE: "success",
  FAILED: "danger",
  CANCELLED: "muted",
  // legacy (v0.1/v0.2 run rows only)
  STATIC: "default",
  STATIC_DONE: "default",
  AIGEN: "default",
  PLAN_READY: "warning",
};

const statusLabel: Record<RunStatus, string> = {
  QUEUED: "Queued",
  PARSING: "Parsing…",
  PARSED: "Parsed",
  PARSE_FAILED: "Parse Failed",
  RUNNING: "Running",
  DONE: "Done",
  FAILED: "Failed",
  CANCELLED: "Cancelled",
  // legacy (v0.1/v0.2 run rows only)
  STATIC: "Static Analysis…",
  STATIC_DONE: "Static Done",
  AIGEN: "Generating Tests…",
  PLAN_READY: "Plan Ready",
};

export function RunStatusBadge({ status }: { status: RunStatus }) {
  return (
    <Badge variant={statusVariant[status]}>{statusLabel[status]}</Badge>
  );
}
