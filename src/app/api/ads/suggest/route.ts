import { NextRequest, NextResponse } from "next/server";
import { aiAssist } from "@/lib/aiAssist";
import { AD_COPY_SYSTEM, cleanAbout, parseAdOptions } from "@/lib/adCopy";

// «✨ اكتب لي نص الإعلان» on /advertise: open to anonymous advertisers, so a small per-IP limit sits in front of the bridge's own daily allowance.
export const dynamic = "force-dynamic";
const hits = new Map<string, { count: number; resetAt: number }>();
const LIMIT = 8;
const WINDOW_MS = 10 * 60 * 1000;
function limited(ip: string): boolean {
  const now = Date.now();
  if (hits.size > 2000) for (const [k, v] of hits) if (now > v.resetAt) hits.delete(k);
  const e = hits.get(ip);
  if (!e || now > e.resetAt) { hits.set(ip, { count: 1, resetAt: now + WINDOW_MS }); return false; }
  e.count += 1;
  return e.count > LIMIT;
}

export async function POST(req: NextRequest) {
  const ip = (req.headers.get("x-forwarded-for") || "unknown").split(",")[0].trim();
  if (limited(ip)) return NextResponse.json({ error: "طلبات كثيرة، حاول بعد قليل." }, { status: 429 });
  const body = await req.json().catch(() => ({}));
  const about = cleanAbout(body?.about);
  if (about.length < 6) return NextResponse.json({ error: "اكتب جملة تصف ما تريد الإعلان عنه." }, { status: 400 });
  const r = await aiAssist({ project: "ads", system: AD_COPY_SYSTEM, input: about, maxTokens: 300, userKey: `ip:${ip}` });
  if (!r.ok) return NextResponse.json({ error: r.error }, { status: r.reason === "limit" ? 429 : 503 });
  const options = parseAdOptions(r.text);
  if (!options.length) return NextResponse.json({ error: "لم أستطع صياغة اقتراح، أعد المحاولة بوصف أوضح." }, { status: 502 });
  return NextResponse.json({ options });
}
