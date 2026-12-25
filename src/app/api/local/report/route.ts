import { NextRequest, NextResponse } from "next/server";
import { reportService, reportSyp } from "@/lib/local/crowd";
import { officialSyp } from "@/lib/local/official";
import { isRateLimited, requestIp } from "@/lib/rateLimit";

// Visitor reports for the local boards. POST {type:"syp", city, buy, sell} | {type:"service", city, area, kind, state}.
// Shown on the site only as user reports (medians and majority states), never as official figures.
export const dynamic = "force-dynamic";
export async function POST(req: NextRequest) {
  if (isRateLimited(`local-report:${requestIp(req)}`, 15, 600_000)) return NextResponse.json({ ok: false, error: "بلاغات كثيرة. حاول بعد دقائق." }, { status: 429 });
  const b = await req.json().catch(() => ({}));
  try {
    const r = b?.type === "syp"
      ? await reportSyp(req.headers, { city: b.city, buy: b.buy, sell: b.sell }, await officialSyp())
      : b?.type === "service"
        ? await reportService(req.headers, { city: b.city, area: b.area, kind: b.kind, state: b.state })
        : { ok: false as const, error: "طلب غير معروف." };
    return NextResponse.json(r, { status: r.ok ? 200 : 400 });
  } catch {
    return NextResponse.json({ ok: false, error: "تعذّر حفظ البلاغ الآن." }, { status: 500 });
  }
}
