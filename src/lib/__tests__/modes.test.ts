process.env.NOVA_LEGACY_ENGINE = "1";   // this suite is about the old Nova engine, kept only until it is deleted (src/lib/defaultModel.ts)
// ONE mode system for every model (src/lib/modes.ts, docs/MODES.md): classification, the mode table, thinking rules, Nova's real loop, Sham's agent, the owner's force.
import { classifyRequest, effectiveMode, resolveProfile, normalizePref, NOVA_LITE_SYSTEM, requiresProgressCard } from "@/lib/modes";
import { _setForcedForTests, forcedMode, refreshForced } from "@/lib/modeForce";
import { drive, saveState, loadState, withModelIdentity, LITE_ARABIC_NOTE, type Db } from "@/lib/coderSections";
import { shamAgentRun } from "@/lib/shamAgent";
import { shamModeCtx, shamVariant } from "@/lib/shamStudio";
import { shamToolDefs } from "@/lib/shamAgent";
import { appOp } from "@/lib/coderApp";
import { fakeBot as appBot } from "./coderFakes";
import { pgDb, resetPg } from "./pgDb";

const CHAT = 4242;
const sse = (o: object) => `event: complete\ndata: [${JSON.stringify(JSON.stringify(o))}]\n`;
function memDb(): Db {
  const rows = new Map<string, any>();
  return {
    exec: async (sql: string, ...args: unknown[]) => { if (!sql.includes("coder_stall_log") && !sql.includes("coder_connections")) rows.set(String(args[0]), JSON.parse(String(args[1]))); },
    query: async <T,>(sql: string, key: unknown) => (sql.includes("coder_connections") || sql.includes("coder_stall_log") ? [] : rows.has(String(key)) ? [{ state: JSON.parse(JSON.stringify(rows.get(String(key)))) }] : []) as T[],
  };
}
function fakeBot() {
  const sent: { text: string }[] = [];
  const api = { sendMessage: jest.fn(async (_c: number, text: string) => { sent.push({ text }); return {}; }), sendChatAction: jest.fn(async () => ({})), answerCallbackQuery: jest.fn(async () => ({})), editMessageReplyMarkup: jest.fn(async () => ({})) };
  return { bot: { api } as any, sent };
}
const botRow = { id: "bot1", token: "T", webhookSecret: "whs", isActive: true, template: "NOVA_BOT" } as any;
function studio(replies: object[]) {
  const calls: { url: string; body?: any }[] = [];
  let i = 0;
  (global as any).fetch = jest.fn(async (url: string, init?: any) => {
    const body = init?.body ? JSON.parse(init.body) : undefined;
    calls.push({ url, body });
    if (/\/gradio_api\/call\/(v2\/)?[a-z_]+$/.test(url)) return new Response(JSON.stringify({ event_id: `e${calls.length}` }), { status: 200 });
    if (url.includes("/gradio_api/call/")) return new Response(sse(replies[Math.min(i++, replies.length - 1)] as object), { status: 200 });
    if (url.startsWith("https://api.github.com")) return new Response(JSON.stringify({ content: Buffer.from("# hi").toString("base64"), sha: "abc1234" }), { status: 200 });
    return new Response("{}", { status: 202 });
  });
  return calls;
}
const chats = (calls: { url: string; body?: any }[]) => calls.filter((c) => c.url.includes("/call/v2/chat") && !/long-term memory about ONE user/.test(JSON.stringify(c.body)));

beforeEach(() => {
  _setForcedForTests({});
  process.env.CODER_OUTAGE_STEP_MS = "5";
  process.env.OPEN_CODER_STUDIO_URL = "https://coder.test.lightning.ai";
  process.env.MODELSCOPE_API_TOKEN = "ms";
  process.env.SHAM_V1_LIGHTNING_URLS = "https://sham1.test.lightning.ai";
  process.env.SHAM_V1_LIGHTNING_TOKEN = "sham1-token";
  process.env.SHAM_V2_URL = "https://sham2.test.lightning.ai";
  process.env.SHAM_V2_LIGHTNING_TOKEN = "sham2-token";
  process.env.CODER_POLL_MS = "5";
  process.env.CODER_GITHUB_TOKEN = "gh";
  process.env.SUPER_ADMIN_TELEGRAM_ID = String(CHAT);
  process.env.CODER_TOKEN_KEY = "test-key";
});

describe("classifyRequest", () => {
  it.each([
    ["مرحبا", "trivial"], ["السلام عليكم", "trivial"], ["شكرا لك", "trivial"], ["hi", "trivial"], ["من انت", "trivial"], ["كيف حالك؟", "trivial"], ["مرحبا كيف حالك", "trivial"], ["أهلاً، كيف حالك؟", "trivial"], ["hello, how are you?", "trivial"],
    ["قم بتوليد صورة أسد", "media"], ["make a short video of a rabbit", "media"],
    ["ما هي عاصمة فرنسا؟", "chat"], ["ما سعر الذهب اليوم؟", "chat"], ["اشرح لي الفرق بين الذكاء الاصطناعي والتعلم الآلي", "chat"], ["نعم", "chat"], ["عدّل", "code"], ["اكمل", "code"], ["تابع", "code"],
    ["اكتب دالة بايثون تعكس النص", "code"], ["fix this bug: TypeError in my function", "code"], ["```js\nconst a = 1\n```\nما الخطأ؟", "code"],
    ["اقرأ ملف README في مستودع octocat/Hello-World ولخصه", "agentic"], ["merge the open PRs of acme/app and deploy", "agentic"], ["حلل المشروع كله ثم اكتب تقريراً", "agentic"], ["x".repeat(800), "agentic"],
  ])("%s -> %s", (text, klass) => { expect(classifyRequest(text as string)).toBe(klass); });

  it.each(["مرحبا كيف حالك", "أهلاً، كيف حالك؟", "hello, how are you?"])("keeps compound greeting %s on Nova's lite path", (text) => {
    const profile = resolveProfile({ model: "nova", text });
    expect(profile.klass).toBe("trivial");
    expect(profile.lite).toBe(true);
    expect(profile.think).toBe(false);
  });
  it("opens progress only for actual work or live-fact/tool requests", () => {
    for (const text of ["مرحبا", "مرحبا كيف حالك", "ما هي عاصمة فرنسا؟", "اكتب لي قصيدة قصيرة"]) {
      expect(requiresProgressCard(text)).toBe(false);
    }
    for (const text of ["اكتب دالة بايثون", "عدّل", "اكمل", "اقرأ README في octocat/Hello-World", "ما سعر الذهب اليوم؟", "قم بتوليد صورة أسد"]) {
      expect(requiresProgressCard(text)).toBe(true);
    }
  });
});

describe("the mode table", () => {
  it("trivial and media are always fast, whatever the preference or Auto", () => {
    for (const pref of ["fast", "balanced", "precise"] as const) for (const auto of [true, false]) for (const k of ["trivial", "media"] as const) expect(effectiveMode(pref, k, auto)).toBe("fast");
  });
  it("Auto: chat is fast (balanced for a precise user), code follows the preference, agent work is never below balanced", () => {
    expect([effectiveMode("fast", "chat", true), effectiveMode("balanced", "chat", true), effectiveMode("precise", "chat", true)]).toEqual(["fast", "fast", "balanced"]);
    expect([effectiveMode("fast", "code", true), effectiveMode("balanced", "code", true), effectiveMode("precise", "code", true)]).toEqual(["fast", "balanced", "precise"]);
    expect([effectiveMode("fast", "agentic", true), effectiveMode("balanced", "agentic", true), effectiveMode("precise", "agentic", true)]).toEqual(["balanced", "balanced", "precise"]);
  });
  it("Auto off: exactly the user's mode (but trivial / media stay fast)", () => {
    expect(effectiveMode("precise", "chat", false)).toBe("precise");
    expect(effectiveMode("fast", "agentic", false)).toBe("fast");
  });
  it("'accurate' is accepted as 'precise'", () => { expect(normalizePref("accurate")).toBe("precise"); expect(normalizePref("x")).toBeUndefined(); });
});

describe("resolveProfile: thinking, budgets, lite", () => {
  const p = (o: Parameters<typeof resolveProfile>[0]) => resolveProfile(o);
  it("never thinks for greetings or ordinary chat, whatever the policy, mode, or user switch", () => {
    for (const text of ["مرحبا", "مرحبا كيف حالك", "ما هي عاصمة فرنسا؟", "أنا بخير", "قم بتوليد صورة أسد"])
      for (const model of ["nova", "sham_v2"] as const)
        for (const policy of ["adaptive", "always"])
          for (const thinkSwitch of [false, true]) {
            const r = p({ model, pref: "precise", auto: false, policy, thinkSwitch, text });
            expect(r.think).toBe(false); expect(r.thinkAct).toBe(false); expect(r.thinkTokens).toBe(0);
          }
  });
  it("Nova, adaptive (the default): thinks at the PLAN stage of code and agent work in every mode, never on the tool steps, never for plain chat", () => {
    for (const pref of ["fast", "balanced", "precise"]) {
      for (const text of ["اكتب دالة بايثون", "اقرأ README في octocat/Hello-World"]) expect(p({ model: "nova", pref, text })).toMatchObject({ policy: "adaptive", think: true, thinkAct: false });
      expect(p({ model: "nova", pref, text: "ما هي عاصمة فرنسا؟" })).toMatchObject({ think: false, thinkAct: false });
    }
  });
  it("Nova, always (the old 'deeper thinking' switch): thinks on tasks, never on ordinary chat", () => {
    expect(p({ model: "nova", thinkSwitch: true, text: "اكتب دالة بايثون" })).toMatchObject({ policy: "always", think: true, thinkAct: true });
    expect(p({ model: "nova", thinkSwitch: true, text: "ما هي عاصمة فرنسا؟" })).toMatchObject({ think: false, thinkAct: false });
    expect(p({ model: "nova", thinkSwitch: true, text: "مرحبا" })).toMatchObject({ think: false, thinkAct: false });
    expect(p({ model: "nova", policy: "never", thinkSwitch: true, text: "اكتب دالة بايثون" })).toMatchObject({ policy: "never", think: false, thinkAct: false });
  });
  it("the thought budget keeps its old sizes: 500 / 1200 / 3000 characters", () => {
    expect(["fast", "balanced", "precise"].map((m) => p({ model: "nova", pref: m, auto: false, text: "اكتب دالة" }).thinkCapChars)).toEqual([500, 1200, 3000]);
  });
  it("the env default policy applies when the user chose nothing", () => {
    process.env.CODER_THINK_POLICY = "never";
    try { expect(p({ model: "nova", text: "اكتب دالة بايثون" }).think).toBe(false); expect(p({ model: "nova", policy: "adaptive", text: "اكتب دالة بايثون" }).think).toBe(true); }
    finally { delete process.env.CODER_THINK_POLICY; }
  });
  it("Sham v2 was never trained to think: no automatic thought, only when asked, only on code / agent work", () => {
    expect(p({ model: "sham_v2", pref: "precise", text: "اكتب دالة بايثون" })).toMatchObject({ think: false, thinkAct: false });
    expect(p({ model: "sham_v2", thinkSwitch: true, text: "اكتب دالة بايثون" })).toMatchObject({ think: true });
    // multi-step work gets a short thought for its plan by itself (the app has no thinking switch); the later steps do not
    expect(p({ model: "sham_v2", text: "اقرأ المستودع على github.com/a/b وأصلح الخطأ" })).toMatchObject({ think: true, thinkAct: false, thinkTokens: 166 });
    expect(p({ model: "sham_v2", policy: "never", text: "اقرأ المستودع على github.com/a/b وأصلح الخطأ" }).think).toBe(false);
    expect(p({ model: "sham_v2", thinkSwitch: true, text: "ما هي عاصمة فرنسا؟" }).think).toBe(false);
  });
  it("Nova: plain replies are capped, code and tool steps are not; greetings and plain fast chat use the lite path, code never", () => {
    expect(p({ model: "nova", text: "مرحبا" })).toMatchObject({ lite: true, maxTokens: 200 });
    expect(p({ model: "nova", text: "ما هي عاصمة فرنسا؟" })).toMatchObject({ lite: true, maxTokens: 450 });
    expect(p({ model: "nova", text: "اكتب دالة بايثون" })).toMatchObject({ lite: false, maxTokens: 0 });
    expect(p({ model: "nova", text: "عدّل" })).toMatchObject({ klass: "code", lite: false, think: true }); // a terse command continues a task: every tool stays
    expect(p({ model: "nova", text: "كمل من حيث توقفت" }).lite).toBe(false);
    expect(p({ model: "nova", text: "ما سعر الذهب اليوم؟" }).lite).toBe(false);                    // needs today's facts: the web tools stay
    expect(p({ model: "nova", pref: "precise", text: "ما هي عاصمة فرنسا؟" }).lite).toBe(true);      // accuracy stays selected, but this is still ordinary chat with no tool block
    expect(p({ model: "nova", text: "اقرأ README في octocat/Hello-World" }).lite).toBe(false);
    expect(p({ model: "sham_v2", text: "مرحبا" }).lite).toBe(true);                                   // Sham v2: no tool block for a greeting only
    expect(p({ model: "sham_v2", text: "ما هي عاصمة فرنسا؟" }).lite).toBe(true);
    expect(p({ model: "sham_v2", text: "اكتب دالة بايثون" }).lite).toBe(false);
  });
  it("the old Sham body cannot think", () => { expect(p({ model: "sham", pref: "precise", thinkSwitch: true, text: "اكتب دالة بايثون" }).think).toBe(false); });
  it("explicit settings of each mode", () => {
    const t = (pref: any) => p({ model: "nova", pref, auto: false, text: "اكتب دالة" });
    expect([t("fast").temperature, t("balanced").temperature, t("precise").temperature]).toEqual([0.7, 0.6, 0.2]);
    expect([t("fast").corrections, t("balanced").corrections, t("precise").corrections]).toEqual([1, 2, 3]);
    expect([t("fast").maxNewFactor, t("balanced").maxNewFactor, t("precise").maxNewFactor]).toEqual([0.6, 1, 1.5]);
    expect(t("fast").note).toMatch(/SPEED/); expect(t("precise").note).toMatch(/ACCURACY/); expect(t("balanced").note).toBe("");
  });
  it("the owner's force wins over the preference and Auto", () => {
    const r = p({ model: "nova", pref: "fast", auto: true, force: "precise", text: "اكتب دالة بايثون" });
    expect(r).toMatchObject({ mode: "precise", auto: false, think: true });
    expect(p({ model: "nova", force: "precise", thinkSwitch: true, text: "مرحبا" }).think).toBe(false);          // …but a greeting still never thinks
  });
  it("pictures: always ONE step (SDXS is a one-step model: more steps are noise), the side grows with the mode", () => {
    expect(p({ model: "sham_v2", pref: "precise", auto: false, text: "x" }).image).toEqual({ size: 640, steps: 1 });
    expect(p({ model: "sham_v2", pref: "fast", auto: false, text: "x" }).image).toEqual({ size: 512, steps: 1 });
  });
});

describe("Nova's real loop uses the profile", () => {
  it("a greeting: the short system text, no tool list, an answer cap, no thinking — in one call", async () => {
    const calls = studio([{ type: "done", job: "j1", text: "أهلاً بك!", tool_calls: [] }]);
    const db = memDb(); const { bot, sent } = fakeBot();
    await saveState(CHAT, { mode: "coder", think: true, accuracy: "precise", messages: [{ role: "user", content: "مرحبا" }], notes: "", inbox: [], run: { id: "r1", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    const first = chats(calls)[0].body;
    expect(first.tools).toBe(""); expect(first.think).toBe(""); expect(first.max_tokens).toBe(200);
    expect(JSON.parse(first.messages)[0].content).toBe(withModelIdentity(NOVA_LITE_SYSTEM, "coder") + "\nThe user writes Arabic: reply in Arabic only (Arabic letters), never in English.");
    const wire = JSON.parse(first.messages);
    expect(wire[wire.length - 1].role).toBe("user");
    expect(wire[wire.length - 1].content.startsWith("مرحبا")).toBe(true);
    expect(wire[wire.length - 1].content.endsWith("\n\n" + LITE_ARABIC_NOTE)).toBe(true);           // the last thing the model reads (after the English context block); this call only
    expect((await loadState(CHAT, db)).messages[0].content).toBe("مرحبا");                              // the saved conversation is unchanged
    expect(sent.map((s) => s.text)).toContain("أهلاً بك!");
  });
  it("the short path keeps the WHOLE conversation and the same note on every Arabic turn, so the Studio's cached start stays valid between messages", async () => {
    const calls = studio([{ type: "done", job: "j1", text: "تمام.", tool_calls: [] }]);
    const db = memDb(); const { bot } = fakeBot();
    const turns: any[] = [];
    for (let i = 0; i < 5; i++) turns.push({ role: "user", content: "مرحبا " + i }, { role: "assistant", content: "أهلاً " + i });
    turns.push({ role: "user", content: "كيف حالك" });
    await saveState(CHAT, { mode: "coder", think: false, messages: turns, notes: "", inbox: [], run: { id: "r1", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    const wire = JSON.parse(chats(calls)[0].body.messages);
    expect(wire.length).toBe(1 + turns.length);                                                             // system + every turn (no sliding last-6 window)
    for (const m of wire.filter((x: any) => x.role === "user")) expect(m.content.endsWith("\n\n" + LITE_ARABIC_NOTE)).toBe(true);
    expect(wire.filter((x: any) => x.role === "assistant").every((x: any) => !x.content.includes(LITE_ARABIC_NOTE))).toBe(true);
  });
  it("a greeting right after a question or a tool call keeps the full path (it may be the answer to it)", async () => {
    const calls = studio([{ type: "done", job: "j1", text: "تمام.", tool_calls: [] }]);
    const db = memDb(); const { bot } = fakeBot();
    await saveState(CHAT, { mode: "coder", think: false, messages: [{ role: "user", content: "اقرأ ملف README" }, { role: "assistant", content: "هل تريد المتابعة؟" }, { role: "user", content: "شكرا" }], notes: "", inbox: [], run: { id: "r1b", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    expect(chats(calls)[0].body.tools).not.toBe("");
  });
  it("plain code writing keeps every tool AND its thought at the plan stage; no answer cap", async () => {
    const calls = studio([{ type: "done", job: "j1", text: "```python\ndef f(): pass\n```", tool_calls: [] }]);
    const db = memDb(); const { bot } = fakeBot();
    await saveState(CHAT, { mode: "coder", think: false, accuracy: "balanced", messages: [{ role: "user", content: "اكتب دالة بايثون تعكس النص" }], notes: "", inbox: [], run: { id: "r1c", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    const first = chats(calls)[0].body;
    expect(first.tools).not.toBe(""); expect(first.think).toBe("1"); expect(first.max_tokens).toBe(0);
    expect(JSON.parse(first.messages)[0].content).not.toBe(withModelIdentity(NOVA_LITE_SYSTEM, "coder"));
  });
  it("agent work, adaptive (default): a thought at the PLAN stage only; the tool steps do not think", async () => {
    const readA = { id: "r", type: "function", function: { name: "github_read_file", arguments: JSON.stringify({ repo: "a/b", path: "README.md" }) } };
    const calls = studio([{ type: "done", job: "j1", text: "", tool_calls: [readA] }, { type: "done", job: "j2", text: "انتهيت.", tool_calls: [] }]);
    const db = memDb(); const { bot } = fakeBot();
    await saveState(CHAT, { mode: "coder", think: false, accuracy: "balanced", messages: [{ role: "user", content: "اقرأ ملف README في مستودع a/b ولخصه" }], notes: "", inbox: [], run: { id: "r2", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    const c = chats(calls);
    expect(c.length).toBeGreaterThanOrEqual(2);
    expect(c[0].body.think).toBe("1"); expect(c[0].body.max_tokens).toBe(0);
    expect(c[1].body.think).toBe("");
  });
  it("a stored 'always' policy (the old deeper-thinking switch) is ignored: the request class decides, as for everyone", async () => {
    const readA = { id: "r", type: "function", function: { name: "github_read_file", arguments: JSON.stringify({ repo: "a/b", path: "README.md" }) } };
    const calls = studio([{ type: "done", job: "j1", text: "", tool_calls: [readA] }, { type: "done", job: "j2", text: "انتهيت.", tool_calls: [] }]);
    const db = memDb(); const { bot } = fakeBot();
    await saveState(CHAT, { mode: "coder", perModel: { coder: { policy: "always" } }, accuracy: "balanced", messages: [{ role: "user", content: "اقرأ ملف README في مستودع a/b ولخصه" }], notes: "", inbox: [], run: { id: "r2a", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    const c = chats(calls);
    expect(c[0].body.think).toBe("1"); expect(c[1].body.think).toBe("");      // exactly the automatic behaviour above
  });
  it("a stored 'never' policy is ignored too: agent work still thinks on its planning step", async () => {
    const calls = studio([{ type: "done", job: "j1", text: "تم.", tool_calls: [] }]);
    const db = memDb(); const { bot } = fakeBot();
    await saveState(CHAT, { mode: "coder", think: false, perModel: { coder: { policy: "never" } }, messages: [{ role: "user", content: "اقرأ ملف README في مستودع a/b ولخصه" }], notes: "", inbox: [], run: { id: "r2b", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    expect(chats(calls)[0].body.think).toBe("1");
  });
  it("fast / balanced chat never thinks and is capped; the owner's force changes it for everyone", async () => {
    let calls = studio([{ type: "done", job: "j1", text: "باريس.", tool_calls: [] }]);
    let db = memDb(); let { bot } = fakeBot();
    await saveState(CHAT, { mode: "coder", think: false, accuracy: "balanced", messages: [{ role: "user", content: "ما هي عاصمة فرنسا؟" }], notes: "", inbox: [], run: { id: "r3", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    expect(chats(calls)[0].body).toMatchObject({ think: "", max_tokens: 450, temperature: 0.7, tools: "" });
    _setForcedForTests({ coder: "precise" });
    calls = studio([{ type: "done", job: "j2", text: "باريس.", tool_calls: [] }]); db = memDb(); ({ bot } = fakeBot());
    await saveState(CHAT, { mode: "coder", think: false, messages: [{ role: "user", content: "ما هي عاصمة فرنسا؟" }], notes: "", inbox: [], run: { id: "r4", chain: "c", sent: 0, step: 0, lease: Date.now() } } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    expect(chats(calls)[0].body).toMatchObject({ think: "", max_tokens: 1600, temperature: 0.2 });
  });
});

describe("defaults and Auto: measured request parameters (no separate Auto switch; stale legacy values ignored)", () => {
  async function params(text: string, state: any, id: string) {
    const calls = studio([{ type: "done", job: "j" + id, text: "تم.", tool_calls: [] }]);
    const db = memDb(); const { bot } = fakeBot();
    await saveState(CHAT, { mode: "coder", messages: [{ role: "user", content: text }], notes: "", inbox: [], run: { id, chain: "c", sent: 0, step: 0, lease: Date.now() }, ...state } as any, db);
    await drive(bot, botRow, CHAT, "c", db, 40000);
    const b = chats(calls)[0].body;
    return { think: b.think, max_tokens: b.max_tokens, temperature: b.temperature, tools: b.tools !== "" };
  }
  const STALE = { think: true, accuracy: "fast", perModel: { coder: { think: true, auto: false } } };       // what an old client may have stored
  it("with stale legacy values the user is still on adaptive + balanced: a greeting does not think, code does", async () => {
    const g = await params("مرحبا", STALE, "d1"); const c = await params("اكتب دالة بايثون تعكس النص", STALE, "d2");
    console.log("MEASURED stale/greeting", JSON.stringify(g), "stale/code", JSON.stringify(c));
    expect(g).toMatchObject({ think: "", tools: false }); expect(c).toMatchObject({ think: "1", tools: true });
  });
  it("greeting vs plan / code / question (defaults): thinking only where it helps", async () => {
    const r: any = {};
    for (const [k, t] of Object.entries({ greeting: "اهلا", question: "ما هي عاصمة فرنسا؟", code: "اكتب دالة بايثون تعكس النص", plan: "خطط لي بنية مشروع متجر إلكتروني وقسّمه لمهام" })) r[k] = await params(t as string, {}, "d_" + k);
    console.log("MEASURED defaults", JSON.stringify(r));
    expect(r.greeting.think).toBe(""); expect(r.question.think).toBe("");
    expect(r.code.think).toBe("1"); expect(r.plan.think).toBe("1");
  });
  it("a stored accuracy (fast / precise) is ignored on a CODE request: everyone is on balanced (0.6) with the same thought cap", async () => {
    const out: any = {};
    for (const a of ["fast", "balanced", "precise"]) out[a] = await params("اكتب دالة بايثون تعكس النص", { perModel: { coder: { accuracy: a } } }, "c_" + a);
    expect([out.fast.temperature, out.balanced.temperature, out.precise.temperature]).toEqual([0.6, 0.6, 0.6]);
    expect([out.fast.think, out.balanced.think, out.precise.think]).toEqual(["1", "1", "1"]);
  });
  it("a stored accuracy is ignored on a plain question too: nothing a user once stored changes what is sent", async () => {
    const out: any = {};
    for (const a of ["fast", "balanced", "precise"]) out[a] = await params("ما هي عاصمة فرنسا؟", { perModel: { coder: { accuracy: a } }, accuracy: undefined, think: undefined }, "a_" + a);
    expect(new Set(Object.values(out).map((v: any) => JSON.stringify(v))).size).toBe(1);
  });
});

describe("Sham's agent uses the same profile", () => {
  const ctx = { userId: "u", chatId: 1, githubToken: "", connectors: [] } as any;
  async function run(text: string, mode: any, variant: "v1" | "v2" = "v2") {
    const prompts: string[] = [];
    const maxNews: number[] = [];
    await shamVariant.run(variant, () => shamAgentRun({ text, ctx, tools: shamToolDefs(false, false), budgetMs: 20000, mode, ask: async (p, n) => { prompts.push(p); maxNews.push(n); return { type: "text", text: "تمام" } as any; }, maxSteps: 1 }));
    return { prompts, maxNews };
  }
  it("a greeting with thinking on: Sham v2 answers it on the direct chat path (the plain text, no tool block, no thought)", async () => {
    const r = await run("مرحبا", { accuracy: "precise", think: true });
    expect(r.prompts[0]).toBe("مرحبا");
    expect(r.prompts[0]).not.toContain("الأدوات المتاحة");
  });
  it("only a greeting drops the tool block; agent work and code keep it", async () => {
    expect((await run("اقرأ README في مستودع octocat/Hello-World", {})).prompts[0]).toContain("الأدوات المتاحة");
    expect((await run("اكتب دالة بايثون تعكس النص وشغّلها على حاسوبك", { accuracy: "precise" })).prompts[0]).toContain("الأدوات المتاحة");
    expect((await run("اكتب دالة بايثون تعكس النص وشغّلها على حاسوبك", { accuracy: "balanced" })).prompts[0]).toContain("الأدوات المتاحة");
  });
  it("the header of the real Studio call: no thought for a greeting, a short one for code with the switch", async () => {
    const seen: string[] = [];
    (global as any).fetch = jest.fn(async (url: string, init?: any) => {
      const body = init?.body ? JSON.parse(init.body) : {};
      if (/\/gradio_api\/call\/(v2\/)?[a-z_]+$/.test(url)) { seen.push(String(body.prompt ?? body.data?.[0] ?? "")); return new Response(JSON.stringify({ event_id: "e" }), { status: 200 }); }
      if (url.includes("/gradio_api/call/")) return new Response(sse({ type: "text", text: "تمام" } as any).replace(/data: \[.*\]/, `data: [${JSON.stringify(JSON.stringify({ type: "text", text: "تمام" }))}]`), { status: 200 });
      return new Response("{}", { status: 202 });
    });
    process.env.SHAM_V2_URL = "https://v2.test.lightning.ai";
    for (const [text, think] of [["مرحبا", true], ["اكتب دالة بايثون تعكس النص وشغّلها على حاسوبك", true]] as const) {
      await shamVariant.run("v2", () => shamModeCtx.run({ accuracy: "balanced", think }, () => shamAgentRun({ text, ctx, tools: shamToolDefs(false, false), budgetMs: 20000, maxSteps: 1, mode: shamModeCtx.getStore() })));
    }
    const heads = seen.filter((s) => s.startsWith("[[sham"));
    expect(heads).toHaveLength(1);                                             // the greeting is a direct chat call: no tool-call header at all, so no thought
    expect(heads[0]).toMatch(/^\[\[sham temp=0\.30 think=400\]\]/);             // code with the switch on: a short thought
  });
});

describe("owner override op", () => {
  const owner = { chatId: 1, tier: "owner" as const }, user = { chatId: 50, tier: "user" as const };
  it("only the owner sets or clears a forced mode (shared through the database); `me` shows it", async () => {
    process.env.SUPER_ADMIN_TELEGRAM_ID = "1";
    await resetPg();
    const d: any = pgDb(); const { bot } = appBot();
    await expect(appOp(user, "mode_force", { for: "coder", mode: "fast" }, { db: d, bot, botRow })).rejects.toMatchObject({ status: 403 });
    expect(await appOp(owner, "mode_force", { for: "coder", mode: "accurate" }, { db: d, bot, botRow })).toEqual({ forced: { coder: "precise" } });
    _setForcedForTests({});                                              // another instance with a stale cache
    expect(await refreshForced(d, true)).toEqual({ coder: "precise" });
    expect(forcedMode("coder")).toBe("precise");
    const me: any = await appOp(user, "me", {}, { db: d, bot, botRow });
    expect(me.settings.forced).toEqual({ coder: "precise" });
    expect(await appOp(owner, "mode_force", { for: "sham_v2", mode: "fast" }, { db: d, bot, botRow })).toEqual({ forced: { coder: "precise", sham_v2: "fast" } });
    expect(await appOp(owner, "mode_force", { for: "sham", mode: "balanced" }, { db: d, bot, botRow })).toEqual({ forced: { coder: "precise", sham_v2: "fast", sham: "balanced" } });
    expect(forcedMode("sham")).toBe("balanced");
    expect(forcedMode("coder")).toBe("precise");
    expect(await appOp(owner, "mode_force", { for: "coder", mode: "" }, { db: d, bot, botRow })).toEqual({ forced: { sham_v2: "fast", sham: "balanced" } });
  });
});

import { detectMediaIntent, stripOwnersExcuse } from "@/lib/coderMediaFast";
describe("media intent: every spelling the owner types, and no invented 'owners only'", () => {
  const yes: [string, "image" | "video"][] = [
    ["قم بتوليد فديو ارنب يلعب في الحديقة", "video"],
    ["قم بتوليد فيديو ارنب يلعب في الحديقة", "video"],
    ["قم بتوليد فيديو أرنب يلعب في الحديقة", "video"],
    ["قم بتوليد صورة ارنب", "image"],
    ["اصنع فديو لاسد يركض", "video"], ["سوي فيديو لقطة", "video"], ["أنشئ فيديو غروب", "video"], ["انشئ مقطع فديو لحصان", "video"],
    ["سويلي فديو ارنب", "video"], ["ولد لي فيديو بحر", "video"], ["اعمل فيديوهات ارنب", "video"], ["ابي فدو ارنب", "video"], ["اصنع ڤيديو قطة", "video"], ["اريد الفيديو ارنب يلعب", "video"],
    ["اصنع صورة اسد", "image"], ["سوي صورة قطة", "image"], ["أنشئ صورة غروب", "image"],
  ];
  it.each(yes)("%s", (text, kind) => { const i = detectMediaIntent(text); expect(i?.kind).toBe(kind); expect(i?.subject).not.toMatch(/فديو|فيديو|توليد/); });
  it("code / explanation requests are not media", () => {
    for (const t of ["اشرح لي كيف يعمل الفيديو في المتصفح", "اكتب كود لتشغيل فيديو html", "ماذا يوجد في هذا الفيديو"]) expect(detectMediaIntent(t)).toBeNull();
  });
  it("a model-written 'owners only' excuse about media never reaches the user", () => {
    const bad = "لا يمكنني توليد الفيديو لأن هذه الميزة متاحة فقط للمالكين. هل تود أن أبحث عن هذا الفيديو لك؟";
    expect(stripOwnersExcuse(bad)).toBe(bad);
    expect(stripOwnersExcuse("Video generation is for owners only")).toBe("Video generation is for owners only");
    expect(stripOwnersExcuse("هذه الميزة للمالك فقط، مقطع الفيديو")).toBe("هذه الميزة للمالك فقط، مقطع الفيديو");
    expect(stripOwnersExcuse("هذا المستودع للمالك فقط")).toBe("هذا المستودع للمالك فقط");        // not about media: untouched
    expect(stripOwnersExcuse("تم إنشاء الفيديو.")).toBe("تم إنشاء الفيديو.");
  });
});

describe("run-on-the-computer requests are agentic (live Nova suite 2026-11-22)", () => {
  it("«اكتب برنامج بايثون … ونفّذه على حاسوبك» is not plain chat", () => {
    expect(classifyRequest("اكتب برنامج بايثون يطبع مربعات الأعداد من 1 إلى 5 ونفّذه على حاسوبك وأخبرني بالناتج.")).toBe("agentic");
    expect(classifyRequest("شغّل الأمر echo ZX7Q-4821 على حاسوبك واذكر ناتجه حرفياً.")).toBe("agentic");
    expect(classifyRequest("اكتب برنامج بايثون يطبع مربعات الأعداد")).toBe("code");
  });
  it("ordinary chat stays chat", () => {
    expect(classifyRequest("ما هي عاصمة مصر؟")).toBe("chat");
    expect(classifyRequest("حدثني عن حاسوب الجيب القديم")).toBe("chat");
  });
});

describe("task continuation vs plain chat (the lite path)", () => {
  const { isTaskContinuation } = require("@/lib/modes");
  it("a plain chat whose last reply ended with a question is NOT a continuation (stays on the fast lite path)", () => {
    expect(isTaskContinuation([{ role: "user", content: "مرحبا" }, { role: "assistant", content: "أهلا! كيف يمكنني مساعدتك اليوم؟" }, { role: "user", content: "كيف حالك" }])).toBe(false);
  });
  it("a question after tool work, or a reply with tool calls, IS a continuation (keeps every tool)", () => {
    expect(isTaskContinuation([{ role: "user", content: "أصلح الخطأ" }, { role: "assistant", content: "", tool_calls: [{}] }, { role: "tool", content: "ok" }, { role: "assistant", content: "أي فرع؟" }, { role: "user", content: "main" }])).toBe(true);
    expect(isTaskContinuation([{ role: "user", content: "x" }, { role: "assistant", content: "جارٍ", tool_calls: [{}] }])).toBe(true);
  });
  it("no assistant turn yet, or a statement ending: not a continuation", () => {
    expect(isTaskContinuation([{ role: "user", content: "hi" }])).toBe(false);
    expect(isTaskContinuation([{ role: "user", content: "a" }, { role: "assistant", content: "تم." }])).toBe(false);
  });
});

describe("small talk is not a fresh-facts request (live 2026-12-07: «ماذا تفعل الآن وكيف حالك» showed the task card)", () => {
  it("does not treat a bare time word as a cue, but still catches real changing facts", async () => {
    const { needsFreshFacts, requiresProgressCard } = await import("@/lib/modes");
    for (const t of ["ماذا تفعل الآن وكيف حالك", "كيف حالك اليوم", "ماذا ستفعل اليوم؟", "ما حالك حالياً"]) {
      expect(needsFreshFacts(t)).toBe(false);
      expect(requiresProgressCard(t)).toBe(false);
    }
    for (const t of ["ما سعر الذهب اليوم؟", "ما أخبار اليوم", "ما آخر إصدار من بايثون", "الطقس في دمشق", "what is the latest news", "طقس دمشق اليوم", "ما حالة الطقس غدا في حلب", "weather in Istanbul"]) expect(needsFreshFacts(t)).toBe(true);
    for (const t of ["ما الفرق بين الطقس والمناخ؟", "اشرح كيف يتكون الطقس", "ما هو سعر الصرف؟", "explain the difference between weather and climate"]) {
      expect(needsFreshFacts(t)).toBe(false);
      expect(requiresProgressCard(t)).toBe(false);
    }
  });
});
