/** Shared answer of the site's public AI tools (business names, text analyzer, writing assistant): one call through the AI bridge (project "tools":
 *  Mini App switch, Groq first, Sham Pro backup), and the same JSON contract the tool pages already read: {output} or {error}. */
import { NextResponse } from "next/server";
import { aiAssist } from "@/lib/aiAssist";

/** The tool pages show text as it is (whitespace-pre-wrap), so Markdown marks from the model («**bold**», «## heading») showed literally (live 2026-12-16). */
export function plainToolText(t: string): string {
  return String(t || "").replace(/\*\*(.+?)\*\*/g, "$1").replace(/__(.+?)__/g, "$1").replace(/^#{1,6}\s+/gm, "").replace(/[ \t]+$/gm, "").trim();
}

export async function runToolAi(ip: string, system: string, input: string, maxTokens: number, failMessage: string): Promise<NextResponse> {
  const r = await aiAssist({ project: "tools", system, input, maxTokens, userKey: `ip:${ip.split(",")[0].trim()}` });
  if (r.ok) return NextResponse.json({ output: plainToolText(r.text) });
  if (r.reason === "off" || r.reason === "no_engine") return NextResponse.json({ error: "الأداة غير مفعّلة حاليًا" }, { status: 503 });
  if (r.reason === "limit") return NextResponse.json({ error: r.error }, { status: 429 });
  return NextResponse.json({ error: failMessage }, { status: 502 });
}

// A small per-address limit for the public tool routes that do not carry their own (in memory, per server instance).
const hits = new Map<string, { n: number; reset: number }>();
export function toolRateLimited(ip: string, bucket: string, limit = 10, windowMs = 10 * 60 * 1000): boolean {
  const now = Date.now();
  if (hits.size > 3000) for (const [k, v] of hits) if (now > v.reset) hits.delete(k);
  const key = `${bucket}|${ip.split(",")[0].trim()}`;
  const e = hits.get(key);
  if (!e || now > e.reset) { hits.set(key, { n: 1, reset: now + windowMs }); return false; }
  e.n += 1;
  return e.n > limit;
}
