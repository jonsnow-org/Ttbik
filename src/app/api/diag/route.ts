import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { rateLimit } from "@/lib/match/inline";

/**
 * Client diagnostics for "it does not open on my phone" reports: the probe page (public/probe-athar.html) runs inside the person's Telegram
 * WebView, measures what that phone can load and run, and posts one small JSON report here. The owner opens it with /probe in the platform bot.
 *   GET  ?targets=athar → the current Athar asset addresses (read server-side, because the page cannot read another host's HTML)
 *   POST {…}            → stores the report (table client_diag, kept for reading with SQL)
 * No account, no secret: a report holds only browser facts and timings.
 */
export const dynamic = "force-dynamic";
const ATHAR = (process.env.NEXT_PUBLIC_ATHAR_URL || "https://athar-meta.jonsnowx1r.workers.dev").replace(/\/$/, "");
let ready = false;
async function ensure() {
  if (ready) return;
  await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS client_diag (id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), ua text, report jsonb NOT NULL)`);
  await prisma.$executeRawUnsafe(`ALTER TABLE client_diag ENABLE ROW LEVEL SECURITY`).catch(() => null);
  ready = true;
}

export async function GET(req: NextRequest) {
  if (req.nextUrl.searchParams.get("targets") !== "athar") return NextResponse.json({ error: "unknown" }, { status: 400 });
  try {
    const html = await (await fetch(`${ATHAR}/?lang=ar`, { signal: AbortSignal.timeout(10_000), cache: "no-store" })).text();
    const assets = [...new Set([...html.matchAll(/(?:src|href)="(\/(?:_next\/static|api\/img)\/[^"]+)"/g)].map((m) => m[1].replace(/&amp;/g, "&")))].slice(0, 24);
    return NextResponse.json({ base: ATHAR, page: `${ATHAR}/?lang=ar`, api: `${ATHAR}/api/season`, assets });
  } catch {
    return NextResponse.json({ base: ATHAR, page: `${ATHAR}/?lang=ar`, api: `${ATHAR}/api/season`, assets: [] });
  }
}

export async function POST(req: NextRequest) {
  const ip = (req.headers.get("x-forwarded-for") || "").split(",")[0].trim() || "x";
  if (!rateLimit(`diag:${ip}`, 12, 600_000)) return NextResponse.json({ ok: false }, { status: 429 });
  const text = await req.text();
  if (text.length > 24_000) return NextResponse.json({ ok: false, error: "too large" }, { status: 413 });
  let report: unknown;
  try { report = JSON.parse(text); } catch { return NextResponse.json({ ok: false, error: "bad json" }, { status: 400 }); }
  if (!report || typeof report !== "object") return NextResponse.json({ ok: false }, { status: 400 });
  await ensure();
  const ua = String((report as { ua?: unknown }).ua || "").slice(0, 300);
  await prisma.$executeRaw`INSERT INTO client_diag (ua, report) VALUES (${ua}, ${JSON.stringify(report)}::jsonb)`;
  return NextResponse.json({ ok: true });
}
