/**
 * Automatic review of dating profiles (owner, 2026-12-15). Profiles already went live at once (owner decision 2026-10-11) and the owner got a ✅/❌ card for every
 * new or changed one. Now a rule decides on save: a clean profile stays live and nobody is asked; a profile that breaks a rule is rejected on the spot and the member
 * is told why (and can fix it and save again). The owner's old commands and buttons keep working for anything the rules cannot see (photos, voice).
 */
import { ADULT, SCAM, ILLEGAL, MONEY_ASK, CONTACT_LEAK } from "@/lib/contentRules";

export type ProfileText = { name?: string | null; job?: string | null; education?: string | null; attributes?: string | null; city?: string | null; age?: number | null };
export type ProfileVerdict = { ok: boolean; reasons: string[] };

export function classifyProfile(p: ProfileText): ProfileVerdict {
  const reasons: string[] = [];
  if (typeof p.age === "number" && (p.age < 18 || p.age > 100)) reasons.push("العمر غير مقبول (18 فأكثر)");
  const fields: [string, string | null | undefined][] = [["الاسم", p.name], ["العمل", p.job], ["التعليم", p.education], ["المواصفات", p.attributes], ["المدينة", p.city]];
  const all = fields.map(([, v]) => v || "").join("\n");
  if (ADULT.test(all)) reasons.push("محتوى غير لائق في النص");
  if (SCAM.test(all) || MONEY_ASK.test(all)) reasons.push("طلب مال أو ما يشبه الاحتيال");
  if (ILLEGAL.test(all)) reasons.push("محتوى غير قانوني");
  for (const [label, v] of fields) if (v && CONTACT_LEAK.test(v)) { reasons.push(`وسيلة تواصل داخل حقل «${label}» (ضعها في حقل التواصل فقط)`); break; }
  return { ok: reasons.length === 0, reasons };
}
