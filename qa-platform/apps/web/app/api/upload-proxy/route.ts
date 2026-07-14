/**
 * Server-side streaming proxy for presigned object-storage PUT uploads.
 *
 * The browser can't always PUT directly to storage (MinIO's CORS API isn't
 * supported on the current ARM build), so this route accepts the file from the
 * browser (same-origin, no CORS) and streams it server-to-server to the
 * presigned URL the storage backend issued.
 *
 * SSRF guard: `target` is client-supplied, so this route MUST NOT be turned into
 * a request gadget for internal services or the cloud metadata endpoint
 * (169.254.169.254). We therefore forward ONLY to an allow-listed storage host,
 * over http(s), to an `/apks/` object path, with redirects disabled.
 *
 * Usage: PUT /api/upload-proxy?target=<encoded presigned URL>
 */

import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

// Allowed object-storage hosts (host[:port]). Defaults cover local MinIO; AWS S3
// endpoints are always allowed (see hostAllowed). Override per-deployment with
// UPLOAD_PROXY_ALLOWED_HOSTS (comma-separated, e.g. "minio:9000,my-store:9000").
const ALLOWED_HOSTS = (
  process.env.UPLOAD_PROXY_ALLOWED_HOSTS ??
  "localhost:9000,127.0.0.1:9000,minio:9000"
)
  .split(",")
  .map((h) => h.trim().toLowerCase())
  .filter(Boolean);

function hostAllowed(host: string): boolean {
  const h = host.toLowerCase();
  if (ALLOWED_HOSTS.includes(h)) return true;
  // AWS S3 (path- or virtual-hosted style, any region). The metadata IP
  // (169.254.169.254) and internal Docker hosts are NOT *.amazonaws.com, so
  // they stay blocked.
  const bare = h.split(":")[0];
  if (bare === "s3.amazonaws.com" || bare.endsWith(".amazonaws.com")) return true;
  return false;
}

/** Validate the client-supplied target before the server fetches it. */
function safeTarget(raw: string): URL | null {
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    return null;
  }
  if (u.protocol !== "http:" && u.protocol !== "https:") return null;
  if (!hostAllowed(u.host)) return null;
  // This proxy only ever forwards APK object PUTs.
  if (!u.pathname.includes("/apks/")) return null;
  return u;
}

export async function PUT(request: NextRequest): Promise<NextResponse> {
  const target = request.nextUrl.searchParams.get("target");
  if (!target) {
    return NextResponse.json({ error: "missing target" }, { status: 400 });
  }

  const url = safeTarget(target);
  if (!url) {
    return NextResponse.json({ error: "target not allowed" }, { status: 400 });
  }

  const contentType =
    request.headers.get("content-type") ??
    "application/vnd.android.package-archive";

  // MinIO/S3 require Content-Length on PUT (S3 spec). Forward it from the browser.
  const headers: Record<string, string> = { "Content-Type": contentType };
  const contentLength = request.headers.get("content-length");
  if (contentLength) headers["Content-Length"] = contentLength;

  const res = await fetch(url, {
    method: "PUT",
    headers,
    body: request.body,
    redirect: "manual", // a 3xx must not bounce the request (and body) to another host
    // @ts-expect-error — Node.js fetch requires this for streaming bodies
    duplex: "half",
  });

  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText);
    return NextResponse.json(
      { error: `Upload failed: ${res.status} ${text}` },
      { status: res.status }
    );
  }

  return new NextResponse(null, { status: 200 });
}
