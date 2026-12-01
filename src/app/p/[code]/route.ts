import { publicSiteUrl } from "@/lib/siteUrl";
import { sqlClicks } from "@/lib/promoTrack";
import { NextRequest, NextResponse } from "next/server";

/** Promo click counter: /p/<code> increments the count and redirects to the real project link. No external analytics. */
export async function GET(_req: NextRequest, props: { params: Promise<{ code: string }> }) {
  const code = String((await props.params).code || "").trim();
  if (!/^[A-Za-z0-9]{4,16}$/.test(code)) {
    return NextResponse.redirect(new URL("/", publicSiteUrl()));
  }
  try {
    const row = await sqlClicks().resolve(code);
    if (!row) return new NextResponse("الرابط غير موجود", { status: 404 });
    return NextResponse.redirect(row.targetUrl, 302);
  } catch {
    return new NextResponse("خطأ مؤقت", { status: 503 });
  }
}
