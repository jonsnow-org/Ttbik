/**
 * Live before/after of the search engine's relevance filter (read-only, real network, no keys).
 * For each query every provider of src/lib/coderWeb.ts is asked once; the same raw answer is judged by the OLD filter (plain lower-case substring match, as before
 * 2026-12-20) and by the NEW one (Arabic spelling and article aware). A provider list counts when the filter keeps it. Prints per query and a summary.
 */
import { matching, providers, safeGet, terms, type SearchHit } from "@/lib/coderWeb";

const QUERIES = [
  "سعر الذهب اليوم", "أسعار الدولار مقابل الجنيه المصري اليوم", "طقس الرياض اليوم", "نتيجة مباراة الأهلي والزمالك", "أخبار الذكاء الاصطناعي اليوم",
  "ما هي عاصمة أستراليا", "كيف أصنع القهوة التركية", "أعراض نقص فيتامين د", "شرح مفهوم التضخم الاقتصادي", "أفضل لغات البرمجة للمبتدئين",
  "الفرق بين الطقس والمناخ", "مواعيد الصلاة في دمشق", "تاريخ الدولة الأموية", "أسعار الآيفون في السعودية", "طريقة عمل الكبسة السعودية",
  "gold price today", "weather in London today", "latest stable python version", "how to center a div css", "what is the capital of Canada",
  "difference between TCP and UDP", "best way to learn arabic", "nextjs app router tutorial", "bitcoin price now", "symptoms of vitamin d deficiency",
  "كيف أتعلم الإنجليزية بسرعة", "عدد سكان مصر", "فوائد الصيام المتقطع", "افضل جوالات 2026", "ما هو الذكاء الاصطناعي التوليدي",
];

// the filter exactly as it was before the Arabic-aware change
function oldMatching(q: string, hits: SearchHit[]): SearchHit[] {
  const qt = terms(q).map((t) => t.replace(/[.()]/g, ""));
  if (!qt.length) return hits;
  return hits.filter((h) => {
    const t = `${h.title} ${h.snippet} ${h.url}`.toLowerCase();
    return qt.filter((x) => x && t.includes(x)).length >= Math.min(2, qt.length);
  });
}
const rel = (m: (q: string, h: SearchHit[]) => SearchHit[], q: string, hits: SearchHit[]) => (hits.length && terms(q).length ? m(q, hits).length / hits.length : hits.length ? 1 : 0);

jest.setTimeout(900_000);
describe("web filter compare", () => {
  it("counts the provider lists each filter keeps on real answers", async () => {
    let oldAns = 0;
    let newAns = 0;
    let withHits = 0;
    const gained: string[] = [];
    const lost: string[] = [];
    for (const q of QUERIES) {
      const lang = /[\u0600-\u06FF]/.test(q) ? "ar" : "en";
      let oldKept = 0;
      let newKept = 0;
      let oldHits = 0;
      let newHits = 0;
      const per: string[] = [];
      let sample = "";
      for (const p of providers()) {
        try {
          const r = await safeGet(p.url(q, lang), { timeoutMs: 9000, ...(p.accept ? { accept: p.accept } : {}) });
          const got = r.status === 200 ? p.parse(r.body) : [];
          const ro = rel(oldMatching, q, got);
          const rn = rel(matching, q, got);
          if (got.length) withHits++;
          if (ro >= 0.3) { oldKept++; oldHits += oldMatching(q, got).length; }
          if (rn >= 0.3) { newKept++; newHits += matching(q, got).length; }
          if (rn >= 0.3 && ro < 0.3 && !sample) sample = matching(q, got).slice(0, 2).map((h) => h.title.slice(0, 70)).join(" | ");
          per.push(`${p.name}:${r.status}/${got.length}@${ro.toFixed(1)}>${rn.toFixed(1)}`);
        } catch (e) {
          per.push(`${p.name}:err`);
        }
        await new Promise((r2) => setTimeout(r2, 1500));
      }
      const oa = oldHits >= 3;
      const na = newHits >= 3;
      if (oa) oldAns++;
      if (na) newAns++;
      if (na && !oa) gained.push(q);
      if (oa && !na) lost.push(q);
      console.log(`WEBCMP | ${q} | old kept ${oldKept} lists/${oldHits} hits | new kept ${newKept} lists/${newHits} hits | ${per.join(" ")}${sample ? ` | NEW-ONLY SAMPLE: ${sample}` : ""}`);
    }
    console.log(`WEBCMP-SUMMARY | queries ${QUERIES.length} | answered (>=3 relevant hits) old ${oldAns} new ${newAns} | provider lists with any hit ${withHits}`);
    console.log(`WEBCMP-GAINED | ${gained.join(" ; ")}`);
    console.log(`WEBCMP-LOST | ${lost.join(" ; ")}`);
    expect(true).toBe(true);
  });
});
