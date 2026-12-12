/**
 * Ad copy suggestions for advertisers (site banners, /advertise): the advertiser describes what they promote in a sentence, the AI (src/lib/aiAssist.ts,
 * project "ads") writes three short options «title | text». Pure helpers here; the route is src/app/api/ads/suggest/route.ts.
 */
export type AdOption = { title: string; text: string };

export const AD_COPY_SYSTEM =
  "أنت كاتب إعلانات محترف لإعلانات بنر قصيرة. يعطيك المستخدم وصفًا لما يريد الإعلان عنه. اكتب ثلاثة خيارات مختلفة، كل خيار في سطر واحد بالصيغة: العنوان | النص. " +
  "العنوان حتى 50 حرفًا والنص حتى 140 حرفًا، بنفس لغة الوصف، واضح وجذاب وفيه دعوة للإجراء. استعمل كلمات الوصف نفسها قدر الإمكان، ولا تضف مدنًا أو دولًا أو أصنافًا أو علامات أو صفات (مثل «فاخر» أو «الأفضل») ولا أسعارًا أو أرقامًا أو ميزات غير مذكورة في الوصف، ولا تعد بأرباح أو نتائج مضمونة. " +
  "لا مقدمة ولا ترقيم ولا شرح: ثلاثة أسطر فقط.";

const clean = (s: string, max: number): string => s.replace(/^[\s\-–•*\d.)(]+/, "").replace(/[*_`#]/g, "").replace(/\s+/g, " ").trim().slice(0, max);

/** Parses the model's lines «title | text» into at most three options; tolerant of numbering, bullets and a missing separator. Pure. */
export function parseAdOptions(raw: string): AdOption[] {
  const out: AdOption[] = [];
  for (const line of String(raw || "").split(/\r?\n/)) {
    if (!line.trim()) continue;
    const cut = line.split("|");
    const title = clean(cut[0] || "", 60);
    const text = clean(cut.slice(1).join(" "), 160);
    if (title.length < 3) continue;
    out.push({ title, text: text || title });
    if (out.length === 3) break;
  }
  return out;
}

/** The description is clipped and stripped of control characters before it reaches the model. Pure. */
export function cleanAbout(raw: unknown): string {
  return String(raw ?? "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, 300);
}
