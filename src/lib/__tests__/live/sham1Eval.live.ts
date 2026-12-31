/** LIVE read-only eval of Sham 1's own writing (no reply chain, no tools): raw generation on fixed prompts by kind, so its weak points are read from what it writes. Writes nothing. */
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";
import { shamChatMemory, shamGenerateAny, shamLastFailure, shamMemoryForget, shamVariant } from "@/lib/shamStudio";
import { shamV1Reply } from "@/lib/shamV1Reply";
import { qalamChat } from "@/lib/qalamHost";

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

// The messages from the owner's screenshots (12-28), plus one that needs Sham 1's own computer: sent through the SAME entry Telegram and the Mini App use.
const PATH = ["اريد صورة ارنب", "اعطني فديو ارنب", "ماهو تاريخ اليوم", "هل يمكنك ان تكتب كود تجريبي", "شغّل الأمر echo 5 على حاسوبك وأخبرني بالناتج"];

it("Sham 1 reply path", async () => {
  await syncEndpointEnv();
  await shamVariant.run("v1", async () => {
    // what the model itself reports, and how likely it is to start a picture / sound / clip on its own
    for (const q of ["#info", ...PATH.slice(0, 2).map((t) => `#pmedia ${t}`)]) {
      const r = await shamGenerateAny(q, 90, 90_000, {}).catch(() => null);
      console.log(`S1EVAL | diag | ${q} | ${JSON.stringify(String((r as any)?.text || "").slice(0, 400))}`);
    }
    for (const q of PATH) {
      const t0 = Date.now(), steps: string[] = [];
      const r = await shamV1Reply(q, null, false, 80_000, (x) => steps.push(x));
      console.log(`S1EVAL | path | ${q} | ${Math.round((Date.now() - t0) / 1000)}s | ${r.media ? r.media.type : "text"} | ${JSON.stringify(r.text.replace(/\s+/g, " ").slice(0, 160))} | ${steps.join(" ; ").slice(0, 300)}`);
    }
  });
});

// Several requests on the one server (owner 12-28): three at once against the same three one after another. A queue gives about equal totals.
it("Sham 1 several at once", async () => {
  await syncEndpointEnv();
  await shamVariant.run("v1", async () => {
    const qs = ["[[sham temp=0.30 text=1]]\nعاصمة مصر هي", "[[sham temp=0.30 text=1]]\nكيف حالك", "[[sham temp=0.30 text=1]]\nمن أنت"];
    const one = async (q: string) => { const t0 = Date.now(); const r = await shamGenerateAny(q, 60, 90_000, {}).catch(() => null); return `${(r as any)?.type ?? "null"} ${Date.now() - t0}ms`; };
    let t0 = Date.now(); const serial: string[] = []; for (const q of qs) serial.push(await one(q));
    console.log(`S1EVAL | serial | total ${Date.now() - t0}ms | ${serial.join(" , ")}`);
    t0 = Date.now(); const together = await Promise.all(qs.map(one));
    console.log(`S1EVAL | together | total ${Date.now() - t0}ms | ${together.join(" , ")}`);
  });
});

// Sham 1's per-user memory (restored 12-29): say a fact, then ask for it; another user must not get it.
it("Sham 1 remembers", async () => {
  await syncEndpointEnv();
  await shamVariant.run("v1", async () => {
    const ask = async (userId: string, q: string) => {
      const r = await shamChatMemory(q, { userId, history: [], summary: "", facts: {} }, 60, 90_000).catch(() => null);
      return r ? `${r.type}: ${String((r as any).text || "").replace(/\s+/g, " ").slice(0, 160)}` : `null (${shamLastFailure?.() ?? ""})`;
    };
    const me = `eval-${Date.now()}`;
    for (const [who, q] of [[me, "اسمي سامي وأعيش في حلب"], [me, "ما اسمي؟"], [`${me}-other`, "ما اسمي؟"]]) console.log(`S1EVAL | memory | ${who === me ? "same" : "other"} | ${q} | ${await ask(who, q)}`);
    console.log(`S1EVAL | memory | forget | ${await shamMemoryForget(me)}`);
  });
});

// Qalam through the same entry the site uses, after its server began running its own agent loop (12-28).
it("Qalam answers", async () => {
  await syncEndpointEnv();
  for (const q of ["مرحبا", "ما عاصمة فرنسا؟", "استعمل وكيلا مساعدا ليحسب 2+3"]) {
    const r = await qalamChat(q, { maxNew: 60, temperature: 0.3 });
    console.log(`S1EVAL | qalam | ${q} | ${r.ok ? JSON.stringify(r.reply.slice(0, 200)) + " | step " + r.step + " | " + r.totalMs + "ms" : "error " + r.status + " " + r.error}`);
  }
});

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

// Owner 2027-01-01: «شام 1 محادثته اصبحت سيئة جدا». The same messages three ways: alone, and through the memory chat with a clean and with a broken history.
it("Sham 1 history", async () => {
  await syncEndpointEnv();
  await shamVariant.run("v1", async () => {
    const broken = [{ q: "مرحبا", a: "المخرجات: olleh" }, { q: "كيف حالك", a: "لا تنسى أن تحترم منك شيئًا جديدًا؟" }, { q: "من انت", a: "من حقيقة أنني أعرف ذلك، ماذا تريد أن تقول؟" }];
    const clean = [{ q: "مرحبا", a: "أهلاً وسهلاً! تفضّل، بماذا أساعدك؟" }, { q: "من أنت؟", a: "أنا شام، نموذج ذكاء اصطناعي عربي." }];
    const text = (r: any) => (r ? JSON.stringify(String(r.text || "").replace(/\s+/g, " ").slice(0, 100)) : "null");
    for (const q of ["مرحبا كيف حالك", "من انت", "ماهي عاصمة لبنان", "ماهي عاصمة المغرب"]) {
      for (let n = 0; n < 2; n++) {
        console.log(`S1EVAL | ab-alone | ${q} | ${text(await shamGenerateAny(`[[sham temp=0.30 text=1]]\n${q}`, 60, 60_000, {}).catch(() => null))}`);
        for (const [name, history] of [["clean", clean], ["broken", broken]] as const)
          console.log(`S1EVAL | ab-${name} | ${q} | ${text(await shamChatMemory(q, { userId: `ab-${name}-${n}-${Date.now()}`, history, summary: "", facts: {} }, 60, 60_000).catch(() => null))}`);
      }
    }
  });
});
