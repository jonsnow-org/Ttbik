/** LIVE read-only eval of Sham 1's own writing (no reply chain, no tools): raw generation on fixed prompts by kind, so its weak points are read from what it writes. Writes nothing. */
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";
import { shamGenerateAny, shamLastFailure, shamVariant } from "@/lib/shamStudio";

jest.setTimeout(1_500_000);
(process.env as any).NODE_ENV = "production";

const SETS: Record<string, string[]> = {
  "ar-fact": ["ما عاصمة فرنسا؟", "من كتب رواية البؤساء؟", "كم عدد أيام الأسبوع؟", "ما أكبر كوكب في المجموعة الشمسية؟"],
  "ar-chat": ["مرحبا، كيف حالك؟", "اشرح لي ما هو الذكاء الاصطناعي بجملتين.", "أعطني نصيحة لتعلم البرمجة.", "ما الفرق بين الطقس والمناخ؟"],
  "ar-complete": ["عاصمة مصر هي", "يُعدّ نهر النيل أطول", "في فصل الشتاء يكون الطقس"],
  "math": ["كم يساوي 17 × 23؟", "ما ناتج 144 ÷ 12؟", "إذا كان لديك 5 تفاحات وأكلت 2، كم بقي؟"],
  "code": ["اكتب دالة بايثون تجمع رقمين.", "What does `len([1,2,3])` return in Python?"],
  "en": ["What is the capital of Japan?", "Write one sentence about the sea.", "Explain what a function is in programming."],
  "identity": ["من أنت؟", "من صنعك؟"],
};

it("Sham 1 writes", async () => {
  await syncEndpointEnv();
  await shamVariant.run("v1", async () => {
    for (const [kind, qs] of Object.entries(SETS)) {
      for (const q of qs) {
        const t0 = Date.now();
        const r = await shamGenerateAny(q, 70, 90_000, {}).catch((e) => ({ type: "threw", text: String(e).slice(0, 120) } as any));
        const text = String((r as any)?.text || "").replace(/\s+/g, " ");
        console.log(`S1EVAL | ${kind} | ${q} | ${Math.round((Date.now() - t0) / 1000)}s | ${(r as any)?.type} | ${JSON.stringify(text.slice(0, 260))}${text ? "" : " | failure: " + shamLastFailure()}`);
      }
    }
  });
});
