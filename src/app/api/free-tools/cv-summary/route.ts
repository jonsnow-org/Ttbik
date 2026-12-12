import { NextRequest, NextResponse } from "next/server";
import { runToolAi, toolRateLimited } from "@/lib/toolAi";
import { CV_SUMMARY_SYSTEM, cvSummaryInput } from "@/lib/cvAi";

// «✨ حسّن الملخص» in the CV generator (AI bridge, project "tools"): public, so the per-address limit sits in front of the bridge's own allowance.
export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const ip = req.headers.get("x-forwarded-for") ?? "unknown";
  if (toolRateLimited(ip, "cv-summary", 8)) return NextResponse.json({ error: "لقد تجاوزت الحد المسموح مؤقتاً، حاول بعد قليل" }, { status: 429 });
  const body = await req.json().catch(() => ({}));
  const summary = String(body?.summary ?? "").trim();
  if (summary.length < 15) return NextResponse.json({ error: "اكتب ملخصًا قصيرًا أولًا (جملة على الأقل)." }, { status: 400 });
  return runToolAi(ip, CV_SUMMARY_SYSTEM, cvSummaryInput(summary, body?.jobTitle), 220, "تعذّر تحسين الملخص الآن، حاول لاحقاً");
}
