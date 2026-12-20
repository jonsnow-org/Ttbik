/** Read-only: what Bing really answers for an Arabic query (why parseBing found 0 hits on 11 of 30 Arabic queries on 2026-12-20). */
import { parseBing, safeGet } from "@/lib/coderWeb";

jest.setTimeout(120_000);
describe("bing arabic diag", () => {
  it("prints the shape of the answers", async () => {
    for (const q of ["سعر الذهب اليوم", "كيف أتعلم الإنجليزية بسرعة", "فوائد الصيام المتقطع", "gold price today"]) {
      const lang = /[\u0600-\u06FF]/.test(q) ? "ar" : "en";
      const url = `https://www.bing.com/search?q=${encodeURIComponent(q)}&setlang=${lang}&count=15&adlt=strict`;
      try {
        const r = await safeGet(url, { timeoutMs: 12000 });
        const lis = [...new Set([...r.body.matchAll(/<li class="([^"]*)"/g)].map((m) => m[1]))].slice(0, 12).join(" | ");
        const flags = ["captcha", "unusual traffic", "consent", "b_algo", "b_results", "b_no", "adlt", "sorry"].map((k) => `${k}:${(r.body.match(new RegExp(k, "gi")) || []).length}`).join(" ");
        const title = (r.body.match(/<title>([\s\S]*?)<\/title>/i)?.[1] || "").slice(0, 80);
        console.log(`BINGDIAG | ${q} | HTTP ${r.status} len ${r.body.length} | parsed ${parseBing(r.body).length} | title ${title} | flags ${flags} | li classes: ${lis}`);
        const i = r.body.indexOf("b_algo");
        if (i > 0) console.log(`BINGDIAG-SAMPLE | ${q} | ${r.body.slice(Math.max(0, i - 40), i + 420).replace(/\s+/g, " ")}`);
        else console.log(`BINGDIAG-BODY | ${q} | ${r.body.replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/g, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").slice(0, 400)}`);
      } catch (e) {
        console.log(`BINGDIAG | ${q} | error ${String((e as Error).message).slice(0, 100)}`);
      }
      await new Promise((r2) => setTimeout(r2, 4000));
    }
    expect(true).toBe(true);
  });
});
