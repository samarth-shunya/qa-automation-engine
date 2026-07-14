/**
 * Server-side streaming proxy for presigned MinIO PUT uploads.
 *
 * The browser can't PUT directly to MinIO because MinIO's CORS API is not
 * supported on the current ARM build. This route accepts the file from the
 * browser (same-origin, no CORS) and streams it server-to-server to the
 * presigned URL that MinIO issued.
 *
 * Usage: PUT /api/upload-proxy?target=<encoded presigned URL>
 */

import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function PUT(request: NextRequest): Promise<NextResponse> {
  const target = request.nextUrl.searchParams.get("target");
  if (!target) {
    return NextResponse.json({ error: "missing target" }, { status: 400 });
  }

  const contentType =
    request.headers.get("content-type") ??
    "application/vnd.android.package-archive";

  // MinIO requires Content-Length on PUT (S3 spec). Forward it from the browser.
  const headers: Record<string, string> = { "Content-Type": contentType };
  const contentLength = request.headers.get("content-length");
  if (contentLength) headers["Content-Length"] = contentLength;

  const res = await fetch(target, {
    method: "PUT",
    headers,
    body: request.body,
    // @ts-expect-error — Node.js fetch requires this for streaming bodies
    duplex: "half",
  });

  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText);
    return NextResponse.json(
      { error: `MinIO upload failed: ${res.status} ${text}` },
      { status: res.status }
    );
  }

  return new NextResponse(null, { status: 200 });
}
