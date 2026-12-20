/** Read-only: what Bing really answers for an Arabic query (why parseBing found 0 hits on 11 of 30 Arabic queries on 2026-12-20). */
import { parseBing, safeGet } from "@/lib/coderWeb";

jest.setTimeout(120_000);
describe("bing arabic diag", () => {
  it("tries the request variants on queries Bing answered with no results", async () => {
    const qs = ["كيف أتعلم الإنجليزية بسرعة", "فوائد الصيام المتقطع", "عدد سكان مصر", "nextjs app router tutorial"];
    const variants: Record<string, (q: string) => string> = {
      "current": (q) => `q=${encodeURIComponent(q)}&setlang=${/[\u0600-\u06FF]/.test(q) ? "ar" : "en"}&count=15&adlt=strict`,
      "no-adlt": (q) => `q=${encodeURIComponent(q)}&setlang=${/[\u0600-\u06FF]/.test(q) ? "ar" : "en"}&count=15`,
      "no-count": (q) => `q=${encodeURIComponent(q)}&setlang=${/[\u0600-\u06FF]/.test(q) ? "ar" : "en"}&adlt=strict`,
      "plain": (q) => `q=${encodeURIComponent(q)}`,
      "mkt": (q) => `q=${encodeURIComponent(q)}&mkt=${/[\u0600-\u06FF]/.test(q) ? "ar-SA" : "en-US"}`,
      "form": (q) => `q=${encodeURIComponent(q)}&form=QBLH&setlang=${/[\u0600-\u06FF]/.test(q) ? "ar" : "en"}`,
    };
    for (const q of qs) {
      const row: string[] = [];
      for (const [name, f] of Object.entries(variants)) {
        try {
          const r = await safeGet(`https://www.bing.com/search?${f(q)}`, { timeoutMs: 12000 });
          row.push(`${name}=${r.status}/${parseBing(r.body).length}`);
        } catch (e) {
          row.push(`${name}=err`);
        }
        await new Promise((r2) => setTimeout(r2, 2500));
      }
      console.log(`BINGDIAG | ${q} | ${row.join(" ")}`);
    }
    expect(true).toBe(true);
  });
});
