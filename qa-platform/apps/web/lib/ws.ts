// WebSocket client for live run events (MASTERPLAN §6, §5 step 7).
// Reconnects with exponential backoff; run continues server-side if client disconnects.
//
// Message shape mirrors qa_shared RunEvent Pydantic model — the gateway forwards
// the raw JSON from Redis pub-sub without transformation.

export interface WsFramePayload {
  image_key: string | null;
  image_b64: string | null;
  ts_ms: number;
}

export interface WsStepPayload {
  index: number;
  action: string;
  target: string | null;
  status: string;
  detail: string | null;
  healed: boolean;
}

export interface WsFindingPayload {
  finding_type: string;
  severity: string;
  title: string;
}

export interface WsStatusPayload {
  status: string;
  queue_position: number | null;
}

export interface WsParseProgressPayload {
  status: "parsing" | "parsed" | "parse_failed";
  test_case_count: number;
  suite_names: string[];
  warnings: string[];
  parse_errors: string[];
}

export interface WsEvent {
  kind: "frame" | "step" | "finding" | "status" | "parse_progress";
  run_id: string;
  execution_id: string | null;
  frame: WsFramePayload | null;
  step: WsStepPayload | null;
  finding: WsFindingPayload | null;
  status: WsStatusPayload | null;
  parse_progress: WsParseProgressPayload | null;
}

type Handler = (event: WsEvent) => void;

const WS_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000")
  .replace(/^http/, "ws");

export function connectRunStream(
  runId: string,
  onEvent: Handler,
  onClose?: () => void
): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let retryMs = 500;

  function connect() {
    if (closed) return;
    ws = new WebSocket(`${WS_BASE}/runs/${runId}/stream`);

    ws.onmessage = (e) => {
      try {
        const event = JSON.parse(e.data as string) as WsEvent;
        onEvent(event);
      } catch {
        // ignore malformed frames
      }
    };

    ws.onclose = () => {
      if (!closed) {
        setTimeout(connect, Math.min(retryMs, 8000));
        retryMs *= 2;
      } else {
        onClose?.();
      }
    };

    ws.onerror = () => ws?.close();
  }

  connect();
  return () => {
    closed = true;
    ws?.close();
  };
}
