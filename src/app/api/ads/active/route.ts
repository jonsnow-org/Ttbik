import { NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";

export const revalidate = 60;

export async function GET() {
  const now = new Date();
  await prisma.siteBannerAd.updateMany({
    where: { adStatus: "ACTIVE", endsAt: { lte: now } },
    data: { adStatus: "EXPIRED" },
  }).catch(() => null);
  // Every paid, live sitewide banner shares the slot (2026-12-15): before, only the newest one was ever returned, so a second advertiser's paid days ran out invisibly behind the first.
  // The page picks one at random per visit, so each advertiser gets an equal share of the views; the top-level fields stay the newest ad for older clients.
  const rows = await prisma.siteBannerAd.findMany({
    where: { adStatus: "ACTIVE", endsAt: { gt: now }, placement: "sitewide", kind: { in: ["image", "video", "code"] } },
    orderBy: { startsAt: "desc" },
    take: 6,
  }).catch(() => []);
  const ad = rows[0];
  if (!ad) return NextResponse.json({ active: false });
  const pub = (a: (typeof rows)[number]) => ({ code: a.reservationCode, bannerUrl: a.bannerUrl, targetUrl: a.targetUrl, altText: a.altText, kind: a.kind, endsAt: a.endsAt });
  return NextResponse.json({ active: true, ...pub(ad), ads: rows.map(pub) });
}
