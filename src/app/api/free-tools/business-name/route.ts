import { NextRequest, NextResponse } from "next/server";
import { runToolAi } from "@/lib/toolAi";

// This tool is genuinely free and unlimited-use (no order code), so the
// rate limit here protects the shared Groq quota from abuse — generous
// enough for real visitors, tight enough to block naive scripted spam.
const hits = new Map<string, { count: number; resetAt: number }>();
const LIMIT = 10;
const WINDOW_MS = 10 * 60 * 1000;

function rateLimited(ip: string): boolean {
  const now = Date.now();
  const entry = hits.get(ip);
  if (!entry || now > entry.resetAt) {
    hits.set(ip, { count: 1, resetAt: now + WINDOW_MS });
    return false;
  }
  entry.count += 1;
  return entry.count > LIMIT;
}

// English page (/en/free-tools/business-name-generator, speed round 2026-12-16)
const EN_SYSTEM_PROMPT =
  "You are a branding expert. Given a short description of a business or store, suggest 10 short, catchy, easy-to-spell English business names that could work as a brand and a domain. Return ONLY a numbered list, one name per line, each followed by ' - ' and a 5-8 word reason.";

const SYSTEM_PROMPT =
  "You are a branding expert. Given a short description of a business/store, suggest 8 short, catchy Arabic business names (a mix of Arabic-root words and simple Arabic-English blends). Return ONLY a numbered list, one name per line, no explanations.";

export async function POST(req: NextRequest) {
  const ip = req.headers.get("x-forwarded-for") ?? "unknown";
  if (rateLimited(ip)) {
    return NextResponse.json({ error: "لقد تجاوزت الحد المسموح مؤقتاً، حاول بعد قليل" }, { status: 429 });
  }

  const { description, lang } = await req.json().catch(() => ({}));
  if (typeof description !== "string" || !description.trim()) {
    return NextResponse.json({ error: "طلب غير صالح" }, { status: 400 });
  }

  if (lang === "en") return runToolAi(ip, EN_SYSTEM_PROMPT, description.slice(0, 200), 600, "Could not generate names now, please try again later.");
  return runToolAi(ip, SYSTEM_PROMPT, description.slice(0, 200), 600, "تعذّر توليد الأسماء الآن، حاول لاحقاً");
}
