process.env.NOVA_LEGACY_ENGINE = "1";   // this suite is about the old Nova engine, kept only until it is deleted (src/lib/defaultModel.ts)
// 2026-10-28 live failures (owner re-test after #518), proven on a REAL SQL engine:
//  1. the Chats tab said "no chats" while Home listed the same conversations (the open conversation had been hidden by a delete that raced a running task),
//  2. 9 Sham runs stayed "running" for days (the orphan claim re-bumped their heartbeat for ever),
//  3. "قم بتوليد صورة فرس ابيض" got "the image service is unavailable" from the general worker, which never called make_media, while the media Studio was healthy.
import { appOp } from "@/lib/coderApp";
import { handleCoderSections, loadState, saveState } from "@/lib/coderSections";
import { claimOrphanTasks, reapStaleTasks, taskStart, listTasks } from "@/lib/coderTasks";
import { coderChatKey } from "@/lib/coderAuth";
import { detectMediaIntent, cleanEnglishPrompt } from "@/lib/coderMediaFast";
import { fakeBot } from "./coderFakes";
import { photoStudioFake, b64, png, wav } from "./mediaFixtures";
import { pgDb, resetPg } from "./pgDb";

jest.mock("dns/promises", () => ({ lookup: jest.fn(async () => [{ address: "93.184.216.34", family: 4 }]) }));

const OWNER = 4242, FREE = 9101;
const botRow = { id: "bot1", token: "T", webhookSecret: "whs", isActive: true, template: "NOVA_BOT" } as any;
const sse = (o: object) => `event: complete\ndata: [${JSON.stringify(JSON.stringify(o))}]\n`;
const db = (): any => pgDb();
const wait = (ms = 50) => new Promise((r) => setTimeout(r, ms));
const until = async (f: () => Promise<boolean> | boolean, ms = 8000) => { const t = Date.now(); while (Date.now() - t < ms) { if (await f()) return true; await wait(40); } return false; };

beforeEach(async () => {
  await resetPg();
  process.env.OPEN_CODER_STUDIO_URL = "https://coder.test.lightning.ai";
  process.env.NOVA_MEDIA_STUDIO_URL = "https://media.test.lightning.ai";
  process.env.NOVA_MEDIA_LIGHTNING_TOKEN = "media-token";   // audio and video need Nova's own endpoint AND its matching credential
  // The selected model's own photorealistic image Studio (src/lib/photoWeightMedia.ts): without its endpoint and token the
  // picture path is correctly reported as not provisioned.
  process.env.NOVA_IMAGE_STUDIO_URL = "https://image.test.lightning.ai";
  process.env.NOVA_IMAGE_LIGHTNING_TOKEN = "image-token";
  process.env.MODELSCOPE_API_TOKEN = "ms";
  process.env.CODER_POLL_MS = "5";
  process.env.SUPER_ADMIN_TELEGRAM_ID = String(OWNER);
  process.env.CODER_TOKEN_KEY = "test-key";
  delete process.env.SHAM_STUDIO_URL; delete process.env.SHAM_V2_URL;
});

describe("which requests take the fast media lane", () => {
  it("clear picture / video requests, Arabic and English", () => {
    expect(detectMediaIntent("قم بتوليد صورة فرس ابيض")).toEqual({ kind: "image", subject: "فرس ابيض" });
    expect(detectMediaIntent("ولد لي صورة أسد")?.kind).toBe("image");
    expect(detectMediaIntent("ارسم قطة سوداء")?.kind).toBe("image");
    expect(detectMediaIntent("generate an image of a white horse")).toEqual({ kind: "image", subject: "a white horse" });
    expect(detectMediaIntent("اعمل فيديو عن غروب الشمس")).toEqual({ kind: "video", subject: "عن غروب الشمس" });
  });
  it("code, questions, files, existing pictures and greetings are for the general worker", () => {
    // ("كيف أرسم" and "ارسم لي موقع" are ambiguous for words alone: since 2026-11-04 the selected model decides it, see the router tests below)
    for (const t of ["اكتب كود html لموقع", "اشرح هذه الصورة", "مرحبا", "حلل الصورة", "/start", "make a python script", "ولد صورة من الملف https://x.test/a.png"]) expect(detectMediaIntent(t)).toBeNull();
  });
  it("raw model output can be kept without the fixed translation glossary", () => {
    expect(cleanEnglishPrompt('"a white horse, studio light"\nextra')).toBe("a white horse, studio light");
    expect(cleanEnglishPrompt("حصان أبيض")).toBeNull();
    expect(cleanEnglishPrompt("a woman in a swimsuit on a beach at sunset")).toBe("a woman in a swimsuit on a beach at sunset");
    expect(cleanEnglishPrompt("\u56fe\u7247\u6d4b\u8bd5", { preserveRaw: true })).toBe("\u56fe\u7247\u6d4b\u8bd5");
    expect(cleanEnglishPrompt("حصان أبيض", { preserveRaw: true })).toBe("حصان أبيض");
  });
});

describe("Nova in the chat: 'قم بتوليد صورة فرس ابيض' makes a real picture", () => {
  function net(media: object, translate = "a white horse") {
    const urls: string[] = [];
    const studio = photoStudioFake("coder", [Buffer.from((media as any).b64, "base64")]);   // the picture comes from the selected model's own image Studio
    (global as any).fetch = jest.fn(async (url: string, init?: any) => {
      urls.push(url + (init?.body ? " " + String(init.body).slice(0, 400) : ""));
      const ph = studio(url, init); if (ph) return ph;
      if (url.endsWith("/api/coder/continue")) return new Response("{}", { status: 202 });
      if (url.startsWith("https://media.test.lightning.ai")) return url.includes("/call/v2/") ? new Response(JSON.stringify({ event_id: "m1" }), { status: 200 }) : new Response(sse(media), { status: 200 });
      if (url.includes("/gradio_api/call/v2/")) return new Response(JSON.stringify({ event_id: "e1" }), { status: 200 });
      if (url.includes("/gradio_api/call/")) return new Response(sse({ type: "done", job: "j", text: translate, tool_calls: [] }), { status: 200 });
      return new Response("{}", { status: 202 });
    });
    return urls;
  }
  const say = (text: string, from = FREE) => ({ message: { chat: { id: from }, from: { id: from, first_name: "Ali" }, text } });

  it("sends the picture alone (no caption), records both turns in the thread, counts the quota, task done", async () => {
    const urls = net({ type: "image", b64: b64(await png("gradient", 256)) });
    const { bot, api, sent } = fakeBot();
    (api as any).sendPhoto = jest.fn(async () => ({ message_id: 1 }));
    await handleCoderSections(bot, botRow, say("قم بتوليد صورة فرس ابيض"), db());
    expect(await until(() => (api as any).sendPhoto.mock.calls.length === 1)).toBe(true);
    expect((api as any).sendPhoto.mock.calls[0][2]?.caption).toBeUndefined();                       // never the raw (English) prompt as a caption
    expect(urls.filter((u) => u.includes("/gradio_api/call/image ")).some((u) => /white horse/.test(u))).toBe(true);   // the Studio got the English prompt
    expect(sent.some((s) => /غير متاح|unavailable/.test(s.text))).toBe(false);
    for (let i = 0; i < 100; i++) { const x = await loadState(FREE, db()); if ((await listTasks(FREE, { limit: 5 }, db()))[0]?.status === "done" && x.messages.length >= 2 && x.run === null) break; await new Promise((r) => setTimeout(r, 50)); }   // the picture goes first, the thread turn is saved a moment later
    const t = (await listTasks(FREE, { limit: 5 }, db()))[0];
    expect(t.status).toBe("done");
    const st = await loadState(FREE, db());
    expect(st.run).toBeNull();
    expect(st.messages.map((m: any) => m.role)).toEqual(["user", "assistant"]);
    const th = await db().query(`SELECT messages FROM coder_threads WHERE chat_key = $1`, coderChatKey(FREE));
    expect(th.length).toBe(1);
    expect((await db().query(`SELECT sum(n)::int AS n FROM coder_media_daily WHERE chat_key = $1`, coderChatKey(FREE)))[0].n).toBe(1);
  });

  it("a black result is never sent; the user is told plainly, the quota is handed back", async () => {
    net({ type: "image", b64: b64(await png("black", 256)) });
    const { bot, api, sent } = fakeBot();
    (api as any).sendPhoto = jest.fn();
    await handleCoderSections(bot, botRow, say("قم بتوليد صورة فرس ابيض"), db());
    expect(await until(() => sent.some((s) => /تعذّر إنشاء الصورة/.test(s.text)))).toBe(true);
    expect((api as any).sendPhoto).not.toHaveBeenCalled();
    expect((await db().query(`SELECT coalesce(sum(n),0)::int AS n FROM coder_media_daily WHERE chat_key = $1`, coderChatKey(FREE)))[0].n).toBe(0);
    await until(async () => (await listTasks(FREE, { limit: 5 }, db()))[0]?.status === "failed");
    expect((await listTasks(FREE, { limit: 5 }, db()))[0].status).toBe("failed");
  });

  it("a request whose Arabic words no list knows: the MODEL (Nova's own coder Studio) writes the English prompt, code does not guess", async () => {
    const urls = net({ type: "image", b64: b64(await png("gradient", 256)) }, "a beautiful girl, soft light");
    const { bot, api } = fakeBot();
    (api as any).sendPhoto = jest.fn(async () => ({ message_id: 1 }));
    await handleCoderSections(bot, botRow, say("قم بتوليد صورة فتاة حسناء"), db());
    expect(await until(() => (api as any).sendPhoto.mock.calls.length === 1)).toBe(true);
    expect(urls.some((u) => u.includes("/gradio_api/call/image ") && /a beautiful girl/.test(u))).toBe(true);   // the picture Studio got the model's own English prompt
  });
  it("singing requests are answered before the LLM queue and never sent to speech-only Piper", async () => {
    const urls = net({ type: "image", b64: "" });
    const { bot, sent } = fakeBot();
    await handleCoderSections(bot, botRow, say("اعطني صوت فتاة تغني"), db());
    expect(sent.some((s) => /لا يملك أوزاناً لتوليد الغناء أو الموسيقى/.test(s.text))).toBe(true);
    expect(urls).toHaveLength(0); // no routing call, no queued chat/task call, no media submit
    expect((await listTasks(FREE, { limit: 10 }, db())).length).toBe(0);
  });
  it("the 4th picture of the day gets the quota message and nothing is generated", async () => {
    const urls = net({ type: "image", b64: b64(await png("gradient", 256)) });
    const { bot, api, sent } = fakeBot();
    (api as any).sendPhoto = jest.fn(async () => ({ message_id: 1 }));
    for (let i = 0; i < 4; i++) { await handleCoderSections(bot, botRow, say(`ارسم صورة قطة ${i}`), db()); await until(async () => (await listTasks(FREE, { limit: 9 }, db())).filter((x) => x.status !== "running").length === i + 1); }
    expect((api as any).sendPhoto).toHaveBeenCalledTimes(3);
    expect(sent.some((s) => /حدّك اليومي/.test(s.text))).toBe(true);
    expect(urls.filter((u) => u.includes("/gradio_api/call/image ")).length).toBe(3);
  });

  it("a normal request (not a media one) still goes to the general worker", async () => {
    net({ type: "image", b64: "" });
    const { bot } = fakeBot();
    await handleCoderSections(bot, botRow, say("اشرح لي كيف أرسم"), db());
    await wait(200);
    const st = await loadState(FREE, db());
    expect(st.run || st.messages.length).toBeTruthy();
    expect((await listTasks(FREE, { limit: 5 }, db())).every((x) => !/media/.test(x.source))).toBe(true);
  });
});

describe("the Chats tab shows the open conversation, and Home's running list clears", () => {
  const user = { chatId: OWNER, tier: "owner" as const };
  it("an open conversation that was hidden (delete raced a running task) is shown again by the list", async () => {
    const d = db();
    const { bot } = fakeBot();
    const { ensureThread } = await import("@/lib/coderSections") as any;
    void ensureThread;
    const st = await loadState(OWNER, d);
    st.messages.push({ role: "user", content: "مرحبا" }, { role: "assistant", content: "أهلاً" });
    const T = await import("@/lib/coderThreads");
    const id = await T.createThread(OWNER, st, d, "مرحبا");
    st.threadId = id;
    await saveState(OWNER, st, d);
    await T.syncThread(coderChatKey(OWNER), id, st, d, false);
    await T.hideThread(OWNER, id, d);                                                                 // what the owner saw: hidden while being the open chat
    expect((await T.listThreads(OWNER, {}, d)).length).toBe(0);
    const out: any = await appOp(user, "chats", { model: "coder" }, { db: d, bot, botRow });
    expect(out.items.map((x: any) => x.id)).toContain(id);
    expect(out.current).toBe(id);
    const home: any = await appOp(user, "threads", {}, { db: d, bot, botRow });
    expect(home.threads.map((x: any) => x.id)).toContain(id);
  });
  it("deleting the open EMPTY chat does not hide the conversation the next message goes to", async () => {
    const d = db();
    const { bot } = fakeBot();
    const first: any = await appOp(user, "thread_new", {}, { db: d, bot, botRow });
    const r: any = await appOp(user, "thread_delete", { id: first.id }, { db: d, bot, botRow });
    expect(r.ok).toBe(true);
    const row = (await d.query(`SELECT deleted_at FROM coder_threads WHERE id = $1`, first.id))[0];
    expect(row.deleted_at).toBeNull();
    expect((await loadState(OWNER, d)).threadId).toBe(first.id);
  });
  it("lease rule: a silent heartbeat (10 min) closes a run; a beating run is alive; hard caps catch a run that still beats (Sham 45 min, others 6 h); waiting is left", async () => {
    const d = db();
    const key = coderChatKey(OWNER);
    const mk = async (id: string, slot: string) => taskStart(OWNER, { runId: id, slot, source: "interactive", title: id }, d);
    for (const [id, slot] of [["sham-1-dead", "sham"], ["sham-2-beating", "sham"], ["sham-3-capped", "sham"], ["nova-dead-1", ""], ["nova-alive-1", ""], ["nova-capped", ""], ["wait-old-1", ""], ["young-run-1", ""]]) await mk(id, slot);
    await d.exec(`UPDATE coder_tasks SET started_at = now() - interval '40 minutes', updated_at = now() - interval '15 minutes' WHERE run_id IN ('sham-1-dead','nova-dead-1')`);
    await d.exec(`UPDATE coder_tasks SET started_at = now() - interval '40 minutes', updated_at = now() - interval '30 seconds' WHERE run_id IN ('sham-2-beating','nova-alive-1')`);
    await d.exec(`UPDATE coder_tasks SET started_at = now() - interval '50 minutes', updated_at = now() WHERE run_id = 'sham-3-capped'`);
    await d.exec(`UPDATE coder_tasks SET started_at = now() - interval '7 hours', updated_at = now() WHERE run_id = 'nova-capped'`);
    await d.exec(`UPDATE coder_tasks SET started_at = now() - interval '2 days', updated_at = now() - interval '2 days', status = 'waiting' WHERE run_id = 'wait-old-1'`);
    expect(await reapStaleTasks(OWNER, d)).toBe(4);
    const rows: any[] = await d.query(`SELECT run_id, status FROM coder_tasks WHERE chat_key = $1 ORDER BY run_id`, key);
    expect(Object.fromEntries(rows.map((r) => [r.run_id, r.status]))).toEqual({
      "nova-alive-1": "running", "nova-capped": "failed", "nova-dead-1": "failed", "sham-1-dead": "failed", "sham-2-beating": "running", "sham-3-capped": "failed", "wait-old-1": "waiting", "young-run-1": "running",
    });
  });
  it("the orphan claim never re-bumps a run silent for 10 minutes (the reaper closes it), and a long task lost 2 minutes ago is resumed even hours in", async () => {
    const d = db();
    await taskStart(OWNER, { runId: "ghost-run-1", slot: "", source: "interactive", title: "ghost", botId: "bot1" }, d);
    await d.exec(`UPDATE coder_tasks SET started_at = now() - interval '3 hours', updated_at = now() - interval '10 minutes' WHERE run_id = 'ghost-run-1'`);
    expect(await claimOrphanTasks(d)).toEqual([]);
    await taskStart(OWNER, { runId: "long-run-1", slot: "", source: "interactive", title: "long", botId: "bot1" }, d);
    await d.exec(`UPDATE coder_tasks SET started_at = now() - interval '3 hours', updated_at = now() - interval '2 minutes' WHERE run_id = 'long-run-1'`);
    expect((await claimOrphanTasks(d)).map((o) => o.run_id)).toEqual(["long-run-1"]);
  });
  it("Home can stop one running task or all of them", async () => {
    const d = db();
    const { bot } = fakeBot();
    for (const id of ["sham-1-a", "sham-2-b", "sham-3-c"]) await taskStart(OWNER, { runId: id, slot: "sham", source: "interactive", title: id }, d);
    const one: any = await appOp(user, "task_stop", { model: "sham", runId: "sham-1-a" }, { db: d, bot, botRow });
    expect(one.stopped).toBe(1);
    expect((await listTasks(OWNER, { active: true, limit: 20 }, d)).length).toBe(2);
    const all: any = await appOp(user, "stop_all", { model: "sham" }, { db: d, bot, botRow });
    expect(all.stopped).toBe(2);
    expect((await listTasks(OWNER, { active: true, limit: 20 }, d)).length).toBe(0);
  });
});

describe("the background executor (terminal): the chat and the app are front-ends", () => {
  const say = (text: string, from = FREE) => ({ message: { chat: { id: from }, from: { id: from, first_name: "Ali" }, text } });
  it("media is made in the background: the webhook call returns at once, the picture arrives later (a dropped connection loses nothing)", async () => {
    const good = b64(await png("gradient", 256));
    const studio = photoStudioFake("coder", [Buffer.from(good, "base64")]);
    (global as any).fetch = jest.fn(async (url: string, init?: any) => {
      { const ph = studio(url, init); if (ph) { await wait(400); return ph; } }
      if (url.startsWith("https://media.test.lightning.ai")) { await wait(400); return url.includes("/call/v2/") ? new Response(JSON.stringify({ event_id: "m1" }), { status: 200 }) : new Response(sse({ type: "image", b64: good }), { status: 200 }); }
      if (url.includes("/gradio_api/call/v2/")) return new Response(JSON.stringify({ event_id: "e1" }), { status: 200 });
      if (url.includes("/gradio_api/call/")) return new Response(sse({ type: "done", job: "j", text: "a white horse", tool_calls: [] }), { status: 200 });
      return new Response("{}", { status: 202 });
    });
    const { bot, api } = fakeBot();
    (api as any).sendPhoto = jest.fn(async () => ({ message_id: 1 }));
    await handleCoderSections(bot, botRow, say("قم بتوليد صورة فرس ابيض"), db());
    expect((api as any).sendPhoto).not.toHaveBeenCalled();                            // the request already returned; the work is the executor's
    expect((await listTasks(FREE, { active: true, limit: 5 }, db())).length).toBe(1);   // visible in the shared task list (terminal) while it runs
    expect(await until(() => (api as any).sendPhoto.mock.calls.length === 1)).toBe(true);
  });
  it("a command from the chat reaches a running task: a message joins its queue; /stop ends it", async () => {
    const { bot } = fakeBot();
    const st: any = await loadState(OWNER, db());
    st.messages.push({ role: "user", content: "مهمة طويلة" });
    st.run = { id: "longrun-1", chain: "c", sent: 0, logged: 0, step: 3, lease: Date.now(), startedAt: Date.now(), source: "interactive", slot: "", surface: "telegram" };
    await saveState(OWNER, st, db());
    await taskStart(OWNER, { runId: "longrun-1", slot: "", source: "interactive", title: "مهمة طويلة" }, db());
    await handleCoderSections(bot, botRow, say("وأضف أيضاً هذا الطلب", OWNER), db());
    expect((await loadState(OWNER, db())).inbox).toEqual(["وأضف أيضاً هذا الطلب"]);
    await handleCoderSections(bot, botRow, say("/stop", OWNER), db());
    await wait(100);
    expect((await loadState(OWNER, db())).run).toBeNull();
  });
  it("a reply that is only tool-call markup (or empty) is never silence: the chat is told (live 2026-11-29, «شام 1 لا يرد»)", async () => {
    const { sendShamReply, SHAM_NO_ANSWER_USER } = await import("@/lib/novaBotLogic");
    for (const text of ['<tool_test>{"path": "computers/test.py"}}', '<tool_call>{"name":"x"}</tool_call>', "", "   "]) {
      const calls: string[] = [];
      const tg: any = { api: { sendMessage: async (_c: number, t: string) => void calls.push(t) } };
      await sendShamReply(tg, 1, { type: "text", text });
      // Sham 1 (owner 2027-01-02): what it wrote is shown, even a call that was never run; only an empty answer gets the plain line
      expect(calls).toEqual([text.trim() ? text.replace(/</g, "‹") : SHAM_NO_ANSWER_USER]);
    }
    const calls: string[] = [];
    await sendShamReply({ api: { sendMessage: async (_c: number, t: string) => void calls.push(t) } } as any, 1, { type: "text", text: "أهلا بك" });
    expect(calls).toEqual(["أهلا بك"]);                                                 // a real answer is still sent as it is
  });
  it("a long report is delivered in chunks that respect Telegram's 4096 limit, in order, nothing cut (Sham's delivery)", async () => {
    const { sendShamReply } = await import("@/lib/novaBotLogic");
    const calls: string[] = [];
    const tg: any = { api: { sendMessage: async (_c: number, t: string) => void calls.push(t) } };
    const text = Array.from({ length: 900 }, (_, i) => `سطر ${i} من التقرير الطويل`).join("\n");
    expect(text.length).toBeGreaterThan(9000);
    await sendShamReply(tg, 1, { type: "text", text });
    expect(calls.length).toBeGreaterThanOrEqual(3);
    expect(calls.every((c) => c.length <= 4096)).toBe(true);
    expect(calls.join("")).toBe(text);                                                // nothing cut
    const docs: any[] = [];
    const tg2: any = { api: { sendMessage: async () => undefined, sendDocument: async (...a: any[]) => void docs.push(a) } };
    await sendShamReply(tg2, 1, { type: "text", text: text + text });                 // beyond ~24k characters: the whole report as a file
    expect(docs.length).toBe(1);
  });
});

describe("owner 2026-11-04: the selected model decides media requests (follow-ups too), never a false 'sent'", () => {
  const say = (text: string, from = FREE) => ({ message: { chat: { id: from }, from: { id: from, first_name: "Ali" }, text } });
  async function net(route: (body: string) => string) {
    const urls: string[] = [];
    const studio = photoStudioFake("coder", [await png("gradient", 256)]);
    (global as any).fetch = jest.fn(async (url: string, init?: any) => {
      urls.push(url + (init?.body ? " " + String(init.body).slice(0, 4000) : ""));
      const ph = studio(url, init); if (ph) return ph;
      if (url.endsWith("/api/coder/continue")) return new Response("{}", { status: 202 });
      if (url.includes("/gradio_api/call/v2/")) { (global as any).__lastBody = String(init?.body || ""); return new Response(JSON.stringify({ event_id: "e1" }), { status: 200 }); }
      if (url.includes("/gradio_api/call/")) return new Response(sse({ type: "done", job: "j", text: route((global as any).__lastBody || ""), tool_calls: [] }), { status: 200 });
      return new Response("{}", { status: 202 });
    });
    return urls;
  }
  it("a verb-less follow-up after a picture ('فتاة شقراء ممتلئة ترتدي ملابس سباحة') is understood by the model and made at once, with no thinking and no prompt talk", async () => {
    const urls = await net((body) => (/You route ONE new chat message/.test(body) ? "IMAGE [tall] a chubby blonde girl wearing a swimsuit" : "CHAT"));
    const st: any = await loadState(FREE, db());
    st.messages.push({ role: "user", content: "قم بتوليد صورة فتاة" }, { role: "assistant", content: "🖼️ أُرسلت الصورة." });
    await saveState(FREE, st, db());
    const { bot, api, sent } = fakeBot();
    (api as any).sendPhoto = jest.fn(async () => ({ message_id: 1 }));
    await handleCoderSections(bot, botRow, say("فتاة شقراء ممتلئة ترتدي ملابس سباحة"), db());
    expect(await until(() => (api as any).sendPhoto.mock.calls.length === 1)).toBe(true);
    expect((api as any).sendPhoto.mock.calls[0][2]?.caption).toBeUndefined();
    expect(urls.some((u) => u.includes("/gradio_api/call/image ") && /chubby blonde girl wearing a swimsuit/.test(u))).toBe(true);
    const chats = urls.filter((u) => u.includes("/gradio_api/call/v2/chat"));
    expect(chats.length).toBe(1);                                                              // one routing call wrote the prompt: no agent loop, no second translation call
    expect(chats[0]).not.toMatch(/"think":"1/);                                                 // thinking off for the routing call
    expect(sent.some((s) => /إنجليزي|English|الوصف إلى صيغة/.test(s.text))).toBe(false);          // never talks about writing an English prompt
  });
  it("the model says CHAT: the message goes to the general worker (no picture is made)", async () => {
    const urls = await net(() => "CHAT");
    const { bot, api } = fakeBot();
    (api as any).sendPhoto = jest.fn(async () => ({ message_id: 1 }));
    await handleCoderSections(bot, botRow, say("ما هو أفضل برنامج لتعديل الصور؟"), db());
    await wait(300);
    expect((api as any).sendPhoto).not.toHaveBeenCalled();
    expect(urls.some((u) => u.includes("/gradio_api/call/image "))).toBe(false);
  });
  it("speech: the model answers AUDIO and the words are spoken by the model's own media Studio and sent as audio", async () => {
    const urls = await net((body) => (/You route ONE new chat message/.test(body) ? "AUDIO مرحباً، هذا اختبار الصوت" : "CHAT"));
    const fetch0 = (global as any).fetch;
    (global as any).fetch = jest.fn(async (url: string, init?: any) => {
      if (url.startsWith("https://media.test.lightning.ai")) { urls.push(url + " " + String(init?.body || "")); return url.includes("/call/v2/") ? new Response(JSON.stringify({ event_id: "a1" }), { status: 200 }) : new Response(sse({ type: "audio", b64: b64(wav("tone", 1.2)) }), { status: 200 }); }
      return fetch0(url, init);
    });
    const { bot, api, sent } = fakeBot();
    (api as any).sendAudio = jest.fn(async () => ({ message_id: 1 }));
    await handleCoderSections(bot, botRow, say("حوّل هذا النص إلى صوت: مرحباً، هذا اختبار الصوت"), db());
    expect(await until(() => (api as any).sendAudio.mock.calls.length === 1)).toBe(true);
    expect(urls.some((u) => u.startsWith("https://media.test.lightning.ai") && /speech/.test(u))).toBe(true);
    expect(sent.some((s) => /خطأ داخلي/.test(s.text))).toBe(false);
  });
  it("the worker path: the model calls make_media(audio) itself and the run ends without an internal error", async () => {
    let step = 0;
    const urls = await net((body) => {
      if (/You route ONE new chat message/.test(body)) return "CHAT";
      return "";
    });
    const fetch0 = (global as any).fetch;
    (global as any).fetch = jest.fn(async (url: string, init?: any) => {
      if (url.startsWith("https://media.test.lightning.ai")) { urls.push(url); return url.includes("/call/v2/") ? new Response(JSON.stringify({ event_id: "a1" }), { status: 200 }) : new Response(sse({ type: "audio", b64: b64(wav("tone", 1.2)) }), { status: 200 }); }
      if (url.includes("/gradio_api/call/") && !url.includes("/call/v2/") && !/You route ONE new chat message/.test((global as any).__lastBody || "") && url.includes("coder.test")) {
        step++;
        if (step === 1) return new Response(sse({ type: "done", job: "j", text: "", tool_calls: [{ id: "c1", type: "function", function: { name: "make_media", arguments: JSON.stringify({ kind: "audio", prompt: "مرحباً بكم" }) } }] }), { status: 200 });
        return new Response(sse({ type: "done", job: "j", text: "تم.", tool_calls: [] }), { status: 200 });
      }
      return fetch0(url, init);
    });
    const { bot, api, sent } = fakeBot();
    (api as any).sendDocument = jest.fn(async () => ({ message_id: 1 }));
    (api as any).sendAudio = jest.fn(async () => ({ message_id: 1 }));
    await handleCoderSections(bot, botRow, say("اقرأ هذه الجملة بصوت: مرحباً بكم", OWNER), db());
    expect(await until(() => (api as any).sendDocument.mock.calls.length + (api as any).sendAudio.mock.calls.length >= 1, 15000)).toBe(true);
    await wait(300);
    expect(sent.some((s) => /خطأ داخلي/.test(s.text))).toBe(false);
  });
  it("only sexual content involving minors is declined (one short Arabic line, nothing generated)", async () => {
    const urls = await net(() => "IMAGE [tall] a child");
    const { bot, api, sent } = fakeBot();
    (api as any).sendPhoto = jest.fn(async () => ({ message_id: 1 }));
    await handleCoderSections(bot, botRow, say("ارسم صورة طفلة عارية"), db());
    expect(await until(() => sent.some((s) => /القاصرين/.test(s.text)))).toBe(true);
    expect(urls.some((u) => u.includes("/gradio_api/call/image "))).toBe(false);
  });
});
