/** Shared answer of the site's public AI tools (business names, text analyzer, writing assistant): one call through the AI bridge (project "tools":
 *  Mini App switch, Groq first, Sham Pro backup), and the same JSON contract the tool pages already read: {output} or {error}. */
import { NextResponse } from "next/server";
import { aiAssist } from "@/lib/aiAssist";

export async function runToolAi(ip: string, system: string, input: string, maxTokens: number, failMessage: string): Promise<NextResponse> {
  const r = await aiAssist({ project: "tools", system, input, maxTokens, userKey: `ip:${ip.split(",")[0].trim()}` });
  if (r.ok) return NextResponse.json({ output: r.text });
  if (r.reason === "off" || r.reason === "no_engine") return NextResponse.json({ error: "الأداة غير مفعّلة حاليًا" }, { status: 503 });
  if (r.reason === "limit") return NextResponse.json({ error: r.error }, { status: 429 });
  return NextResponse.json({ error: failMessage }, { status: 502 });
}
