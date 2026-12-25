/**
 * «نبض» public board (2026-12-25): the open blood requests of the medical bot's blood bank, by city and blood type, so a request
 * can be shared in any group as a web link and a donor answers in the bot. No phone number, name or exact note is shown on the
 * web: the blood type, units, the hospital as typed (numbers and handles removed) and the city. The donor taps «أستطيع التبرع»
 * in the bot (/start bld_<id>), exactly as with a shared request today.
 */
import { prisma } from "@/lib/prisma";
import { publicText } from "@/lib/local/cityMarket";
import { cityOfText, nearestCity, type SyriaCity } from "@/lib/local/syriaCities";
import { templateBotUsername } from "@/lib/local/botUsername";

export type BloodBoardItem = { id: string; bloodType: string; units: number; place: string; city: SyriaCity | null; at: string; expiresAt: string; link: string | null };

export async function openBloodRequests(): Promise<{ items: BloodBoardItem[]; donors: number; bot: string }> {
  const [rows, donors, bot] = await Promise.all([
    prisma.medBloodRequest.findMany({ where: { status: "OPEN", expiresAt: { gt: new Date() } }, orderBy: { created_at: "desc" }, take: 120 }).catch(() => []),
    prisma.medBloodDonor.count().catch(() => 0),
    templateBotUsername("MEDICAL_BOT"),
  ]);
  const items = rows.map((r) => ({
    id: r.id, bloodType: r.bloodType, units: r.units, place: publicText(r.place, 70),
    city: nearestCity(r.latitude, r.longitude) || cityOfText(r.place),
    at: r.created_at.toISOString(), expiresAt: r.expiresAt.toISOString(),
    link: bot ? `https://t.me/${bot}?start=bld_${r.id}` : null,
  }));
  return { items, donors, bot };
}
