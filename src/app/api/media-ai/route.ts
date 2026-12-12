import { NextRequest, NextResponse } from "next/server";
import { aiAssist } from "@/lib/aiAssist";
import { MEDIA_AI_DAILY_FREE, MEDIA_AI_DAILY_PREMIUM, MEDIA_SUMMARY_SYSTEM, cleanTranscript, isMediaAiTask } from "@/lib/mediaAi";
import { safeEqual } from "@/lib/mediaFrontDoor";

// The media bot's AI tasks (video summary from its subtitles). Same shared secret as /api/media-feed (header x-feed-secret): only the bot calls this.
// The engines, the Mini App switch for the "media" project and the daily allowance are the bridge's (src/lib/aiAssist.ts).
export const dynamic = "force-dynamic";
export const maxDuration = 90;

export async function POST(req: NextRequest) {
  const expected = (process.env.FEED_SECRET || process.env.ADMIN_PASSWORD || "").trim();
  const got = (req.headers.get("x-feed-secret") || "").trim();
  if (!expected || !safeEqual(got, expected)) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  const body = await req.json().catch(() => ({}));
  if (!isMediaAiTask(body?.task)) return NextResponse.json({ error: "unknown task" }, { status: 400 });
  const text = cleanTranscript(body?.text);
  if (text.length < 40) return NextResponse.json({ error: "text too short" }, { status: 400 });
  const title = cleanTranscript(body?.title, 200);
  const premium = body?.premium === true;
  const user = String(body?.user || "").replace(/[^0-9a-zA-Z_-]/g, "").slice(0, 40) || undefined;
  const r = await aiAssist({ project: "media", system: MEDIA_SUMMARY_SYSTEM, input: title ? `عنوان الفيديو: ${title}\n\nنص الترجمة:\n${text}` : text, maxTokens: 450, userKey: user ? `tg:${user}` : undefined, dailyLimit: premium ? MEDIA_AI_DAILY_PREMIUM : MEDIA_AI_DAILY_FREE });
  if (!r.ok) return NextResponse.json({ error: r.error, reason: r.reason }, { status: r.reason === "limit" ? 429 : r.reason === "off" ? 403 : 503 });
  return NextResponse.json({ text: r.text, engine: r.engine });
}
