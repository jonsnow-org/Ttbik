// The view-only backup copy (owner 2026-12-18): it serves Athar's pages and reads, and refuses every write to its API, because a record kept
// there (a purchase note, a picture in the queue, a ticket) would never reach the main server. NEXT_PUBLIC_ATHAR_READ_ONLY is fixed at build
// time, so the main server's build, where it is unset, is not changed by this file at all.
import { NextResponse, type NextRequest } from "next/server";

export function middleware(req: NextRequest) {
  if (process.env.NEXT_PUBLIC_ATHAR_READ_ONLY !== "1") return NextResponse.next();
  if (req.method === "GET" || req.method === "HEAD" || req.method === "OPTIONS") return NextResponse.next();
  return NextResponse.json({ error: "read_only", readOnly: true }, { status: 503, headers: { "retry-after": "300", "cache-control": "no-store" } });
}

export const config = { matcher: ["/api/:path*"] };
