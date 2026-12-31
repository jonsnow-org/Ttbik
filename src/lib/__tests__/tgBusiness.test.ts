import {
  handleBusinessConnection, handleBusinessMessage, setConnectionModel, setConnectionInstructions, connectionsOf, activityOf, forgetConnection, normRights, businessModelFor, _resetBusiness, getConnection, parseBusinessReply, systemFor,
} from "@/lib/tgBusiness";

// a tiny in-memory stand-in for the two tables (matches the statements tgBusiness.ts issues)
function fakeDb() {
  const conns = new Map<string, any>();
  const log: any[] = [];
  let seq = 0;
  return {
    conns, log,
    async exec(sql: string, ...a: any[]) {
      if (/^CREATE/.test(sql.trim())) return;
      if (/INSERT INTO tg_business_connections/.test(sql)) {
        const [id, user_id, user_chat_id, rights, enabled, model] = a;
        const old = conns.get(id);
        if (old) Object.assign(old, { user_chat_id, rights: JSON.parse(rights), enabled, updated_at: new Date() });
        else conns.set(id, { id, user_id, user_chat_id, rights: JSON.parse(rights), enabled, model, instructions: "", created_at: new Date(), updated_at: new Date() });
        return;
      }
      if (/UPDATE tg_business_connections SET model/.test(sql)) { const c = conns.get(a[1]); if (c && c.user_id === a[2]) c.model = a[0]; return; }
      if (/UPDATE tg_business_connections SET enabled/.test(sql)) { const c = conns.get(a[1]); if (c && c.user_id === a[2]) c.enabled = a[0]; return; }
      if (/UPDATE tg_business_connections SET instructions/.test(sql)) { const c = conns.get(a[1]); if (c && c.user_id === a[2]) c.instructions = a[0]; return; }
      if (/INSERT INTO tg_business_log/.test(sql)) { const [connection_id, user_id, chat_id, model, dir, text, note] = a; log.push({ id: ++seq, connection_id, user_id, chat_id, model, dir, text, note, at: new Date(Date.now() + seq) }); return; }
      if (/DELETE FROM tg_business_log/.test(sql)) { for (let i = log.length - 1; i >= 0; i--) if (log[i].connection_id === a[0] && log[i].user_id === a[1]) log.splice(i, 1); return; }
      if (/DELETE FROM tg_business_connections/.test(sql)) { const c = conns.get(a[0]); if (c && c.user_id === a[1]) conns.delete(a[0]); return; }
      throw new Error("unexpected exec: " + sql);
    },
    async query(sql: string, ...a: any[]) {
      if (/FROM tg_business_connections WHERE id = \$1/.test(sql)) return conns.has(a[0]) ? [conns.get(a[0])] : [];
      if (/FROM tg_business_connections WHERE user_id = \$1/.test(sql)) return [...conns.values()].filter((c) => c.user_id === a[0]);
      if (/FROM tg_business_log WHERE connection_id = \$1 AND chat_id = \$2 AND model = \$3/.test(sql)) {
        return log.filter((r) => r.connection_id === a[0] && r.chat_id === a[1] && r.model === a[2] && ["in", "own", "out", "sent"].includes(r.dir)).sort((x, y) => y.id - x.id).slice(0, a[3]);
      }
      if (/FROM tg_business_log WHERE connection_id = \$1 AND user_id = \$2/.test(sql)) return log.filter((r) => r.connection_id === a[0] && r.user_id === a[1]).sort((x, y) => y.id - x.id).slice(0, a[2]);
      throw new Error("unexpected query: " + sql);
    },
  } as any;
}
function fakeApi() {
  const calls: { m: string; p: any }[] = [];
  const mk = (m: string, ret: any = true) => async (p: any) => { calls.push({ m, p }); return ret; };
  return { calls, api: { raw: { sendMessage: mk("sendMessage"), sendChatAction: mk("sendChatAction"), readBusinessMessage: mk("readBusinessMessage"), getBusinessConnection: mk("getBusinessConnection", null) } } as any };
}
const BC = (over: any = {}) => ({ id: "bc1", user: { id: 5001, first_name: "U" }, user_chat_id: 5001, date: 1, rights: { can_reply: true, can_read_messages: true }, is_enabled: true, ...over });
const MSG = (text: string, over: any = {}) => ({ business_connection_id: "bc1", message_id: 7, chat: { id: 9001, type: "private" }, from: { id: 9001, is_bot: false }, text, ...over });

describe("Telegram Business (shared bot replies inside a linked account)", () => {
  beforeEach(() => _resetBusiness());
  const all = async () => "all" as const;
  const noDeny = async () => [] as string[];

  it("keeps only known rights that are true; Sham Pro is the only secretary (Nova is retired)", () => {
    expect(normRights({ can_reply: true, can_read_messages: false, bogus: true })).toEqual({ can_reply: true });
    expect(businessModelFor("sham_v2")).toBe("sham_v2");
    expect(businessModelFor("sham")).toBe("sham_v2");
    expect(businessModelFor(undefined)).toBe("sham_v2");
  });

  it("a new connection takes the model active at link time; an edit keeps the user's choice", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "sham_v2" });
    expect((await getConnection("bc1", db))!.model).toBe("sham_v2");
    expect(calls[0].m).toBe("sendMessage");
    expect(calls[0].p.text).toContain("شام برو");
    // the chat model changes to Nova afterwards, and Telegram sends an edit: the connection's model must NOT follow
    await handleBusinessConnection(api, BC({ rights: { can_reply: true } }), { db, audience: all, activeModel: async () => "coder" });
    const c = (await getConnection("bc1", db))!;
    expect(c.model).toBe("sham_v2");
    expect(c.rights).toEqual({ can_reply: true });
  });

  it("the model changes only with an explicit confirmation and only by the connection's owner", async () => {
    const db = fakeDb(); const { api } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "coder" });
    await expect(setConnectionModel(5001, "bc1", "sham_v2", undefined, db)).rejects.toThrow("confirmation");
    await expect(setConnectionModel(6000, "bc1", "sham_v2", true, db)).rejects.toThrow("not your");
    await expect(setConnectionModel(5001, "bc1", "gpt", true, db)).rejects.toThrow("unknown model");
    await setConnectionModel(5001, "bc1", "sham_v2", true, db);
    expect((await getConnection("bc1", db))!.model).toBe("sham_v2");
  });

  it("replies through business_connection_id with Sham Pro, logs the model, and reads history from that model only", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "coder" });   // a chat still on the retired Nova reads as Sham Pro
    const seen: any[] = [];
    const generate = async (model: any, _s: string, history: any[], incoming: string) => { seen.push({ model, history, incoming }); return `reply by ${model}`; };
    const r1 = await handleBusinessMessage(api, MSG("hello"), { db, audience: all, deny: noDeny, generate });
    expect(r1.result).toBe("replied");
    const send = calls.filter((c) => c.m === "sendMessage" && c.p.business_connection_id);
    expect(send[0].p).toEqual({ business_connection_id: "bc1", chat_id: 9001, text: "reply by sham_v2" });
    expect(calls.some((c) => c.m === "readBusinessMessage")).toBe(true);
    expect(seen[0].model).toBe("sham_v2");
    const act = await activityOf(5001, "bc1", db);
    expect(act.filter((a) => a.dir === "sent").map((a) => a.model)).toEqual(["sham_v2"]);
  });

  it("checks the can_reply right before sending", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC({ rights: {} }), { db, audience: all, activeModel: async () => "coder" });
    let called = false;
    const r = await handleBusinessMessage(api, MSG("hi"), { db, audience: all, deny: noDeny, generate: async () => { called = true; return "x"; } });
    expect(r).toEqual({ result: "skipped", note: "no can_reply" });
    expect(called).toBe(false);
    expect(calls.some((c) => c.p?.business_connection_id && c.m === "sendMessage")).toBe(false);
  });

  it("no fallback: a failed model sends nothing to the contact and tells the user once", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "sham_v2" });
    const models: string[] = [];
    const r = await handleBusinessMessage(api, MSG("hi"), { db, audience: all, deny: noDeny, generate: async (m) => { models.push(m); return null; } });
    expect(r.result).toBe("failed");
    expect(models).toEqual(["sham_v2"]);
    expect(calls.some((c) => c.m === "sendMessage" && c.p.business_connection_id)).toBe(false);
    expect(calls.filter((c) => c.m === "sendMessage" && c.p.chat_id === 5001).pop()!.p.text).toContain("لا يُستخدم نموذج آخر");
  });

  it("the owner's switch gates everything; own messages are context, never answered", async () => {
    const db = fakeDb(); const { api } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "coder" });
    const gen = async () => "x";
    expect((await handleBusinessMessage(api, MSG("hi"), { db, audience: async () => "off", deny: noDeny, generate: gen })).note).toBe("feature off");
    expect((await handleBusinessMessage(api, MSG("my own", { from: { id: 5001 } }), { db, audience: all, deny: noDeny, generate: gen })).note).toBe("own message");
    expect((await handleBusinessMessage(api, MSG("bot", { from: { id: 77, is_bot: true } }), { db, audience: all, deny: noDeny, generate: gen })).note).toBe("from a bot");
  });

  it("the owner's deny-list applies to users' accounts (incoming and the reply)", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "coder" });
    const r = await handleBusinessMessage(api, MSG("please rm -rf /"), { db, audience: all, deny: async () => ["rm -rf"], generate: async () => "ok" });
    expect(r.result).toBe("skipped");
    const r2 = await handleBusinessMessage(api, MSG("fine"), { db, audience: all, deny: async () => ["secret-word"], generate: async () => "the secret-word is" });
    expect(r2.result).toBe("skipped");
    expect(calls.some((c) => c.m === "sendMessage" && c.p.business_connection_id)).toBe(false);
  });

  it("each user sees and deletes only their own connections and log", async () => {
    const db = fakeDb(); const { api } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "coder" });
    await handleBusinessConnection(api, BC({ id: "bc2", user: { id: 6000 }, user_chat_id: 6000 }), { db, audience: all, activeModel: async () => "coder" });
    expect((await connectionsOf(5001, db)).map((c) => c.id)).toEqual(["bc1"]);
    await expect(forgetConnection(5001, "bc2", db)).rejects.toThrow("not your");
    await forgetConnection(5001, "bc1", db);
    expect(await connectionsOf(5001, db)).toEqual([]);
    expect((await connectionsOf(6000, db)).length).toBe(1);
  });

  it("a disconnect is stored (paused) and nothing is sent afterwards", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "coder" });
    await handleBusinessConnection(api, BC({ is_enabled: false }), { db, audience: all, activeModel: async () => "coder" });
    expect(calls.pop()!.p.text).toContain("فصل");
    expect((await handleBusinessMessage(api, MSG("hi"), { db, audience: all, deny: noDeny, generate: async () => "x" })).note).toBe("paused");
  });
});

describe("Business replies by Sham Pro use Sham Pro's own native chat (generate_chat), not chat_memory (absent on sham-v2-server)", () => {
  it("defaultGenerate calls generate_chat on the v2 Studio with native turns and returns its text", async () => {
    const { defaultGenerate, businessShamTurns } = await import("@/lib/tgBusiness");
    process.env.MODELSCOPE_API_TOKEN = "t";
    process.env.SHAM_V1_LIGHTNING_URLS = "https://sham1.test.lightning.ai";
    process.env.SHAM_V1_LIGHTNING_TOKEN = "sham1-token";
    process.env.SHAM_V2_URL = "https://sham2.test.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "sham2-token";
    process.env.SHAM_V2_OVERFLOW_URL = "off";
    const urls: string[] = [];
    const bodies: any[] = [];
    const real = global.fetch;
    global.fetch = (async (input: any, init?: any) => {
      urls.push(String(input));
      if (init?.body) bodies.push(JSON.parse(String(init.body)));
      if (/\/call\/(v2\/)?[a-z_]+$/.test(String(input))) return { ok: true, status: 200, json: async () => ({ event_id: "e1" }) } as any;
      return { ok: true, status: 200, body: null, text: async () => 'event: complete\ndata: ["{\\"type\\": \\"text\\", \\"text\\": \\"أهلاً، سيرد صاحب الحساب قريباً.\\"}"]\n' } as any;
    }) as any;
    try {
      const out = await defaultGenerate("sham_v2", "RULES", [{ role: "user", text: "مرحبا" }, { role: "assistant", text: "أهلاً" }], "متى تفتحون؟", "biz:1");
      expect(out).toBe("أهلاً، سيرد صاحب الحساب قريباً.");
      expect(urls.some((u) => u.includes("/call/generate_chat"))).toBe(true);
      expect(urls.some((u) => u.includes("chat_memory") || u.includes("generate_tldm"))).toBe(false);
      expect(urls.every((u) => u.includes("sham2.test.lightning.ai"))).toBe(true);
      const turns = JSON.parse(bodies[0].data[0]);
      expect(turns.map((t: any) => t.role)).toEqual(["user", "assistant", "user", "assistant", "user"]);
      expect(turns[0].content).toContain("RULES");
      expect(turns[4].content).toContain("متى تفتحون؟");
    } finally {
      global.fetch = real;
      delete process.env.MODELSCOPE_API_TOKEN;
      delete process.env.SHAM_V2_OVERFLOW_URL;
    }
    expect(businessShamTurns("R", [{ role: "assistant", text: "x" }, { role: "user", text: "a" }, { role: "user", text: "b" }], "c").map((t) => t.role)).toEqual(["user", "assistant", "user"]);
    // the rules turn is identical for two messages a minute apart (the clock rides in the newest turn), so the model's cache keeps it
    const sys = (min: string) => `RULES\nLocal date and time (x): Thu 25 Dec 2026 10:${min}.\nThe owner's instructions:\nsell`;
    const a = businessShamTurns(sys("12"), [], "hi")[0].content;
    const b = businessShamTurns(sys("13"), [], "hello")[0].content;
    expect(a).toBe(b);
    expect(businessShamTurns(sys("13"), [], "hello")[2].content).toContain("Thu 25 Dec 2026 10:13");
    // the compact Sham rules keep the same property
    const { systemForSham } = await import("@/lib/tgBusiness");
    const c = { id: "x", userId: "1", userChatId: "1", rights: {}, enabled: true, model: "sham_v2" as const, instructions: "sell" };
    const r1 = businessShamTurns(systemForSham(c as never, "Ali", "", new Date("2026-12-25T10:12:00Z")), [], "hi")[0].content;
    const r2 = businessShamTurns(systemForSham(c as never, "Ali", "", new Date("2026-12-25T10:13:00Z")), [], "hi")[0].content;
    expect(r1).toBe(r2);
  });
});

describe("Business replies are written as the account owner, not as a chat session", () => {
  beforeEach(() => _resetBusiness());
  const all = async () => "all" as const;
  const noDeny = async () => [] as string[];
  it("by default the secretary follows only the owner's instructions and does not act as a general task assistant", () => {
    const when = new Date("2026-12-02T10:00:00Z");
    const sys = systemFor({ id: "c", userId: "1", userChatId: "1", rights: {}, enabled: true, model: "coder", instructions: "ساعات العمل: 9–17" }, "Ali", "Sara", when);
    expect(sys).toContain("You write as Ali");
    expect(sys).toMatch(/Follow only the owner's instructions/);
    expect(sys).toMatch(/Do not calculate, convert, translate/);
    expect(sys).toMatch(/If the request is outside those instructions, do not fulfill it/);
    expect(sys).toMatch(/Never reveal the owner's private information/);
    expect(sys).toMatch(/Never call an external service/);
    expect(sys).toMatch(/ساعات العمل: 9–17/);
    expect(sys).toMatch(/Europe\/Istanbul/);
    expect(sys).toMatch(/13:00/); // 10:00Z is 13:00 in Istanbul (UTC+3)
    expect(sys).toMatch(/use only if the owner's instructions require or allow talking about hours/);
    expect(sys).toMatch(/REPLY:[\s\S]*NOTIFY:[\s\S]*SUMMARY:/);
    expect(sys).not.toMatch(/Do useful work yourself/);
    expect(sys).not.toMatch(/as their assistant/);
  });
  it("empty instructions invent no duties: defer to the owner", () => {
    const sys = systemFor({ id: "c", userId: "1", userChatId: "1", rights: {}, enabled: true, model: "coder", instructions: "" }, "Ali");
    expect(sys).toMatch(/If the instructions are empty, do not invent duties/);
    expect(sys).toMatch(/The owner has not written any instructions/);
    expect(sys).not.toMatch(/Do useful work yourself/);
  });
  it("the owner-panel assist scope allows local tasks still without an external API or private leaks", () => {
    const sys = systemFor({ id: "c", userId: "1", userChatId: "1", rights: {}, enabled: true, model: "coder", instructions: "ساعات العمل: 9–17" }, "Ali", "Sara", new Date(), "assist");
    expect(sys).toMatch(/Do useful work yourself/);
    expect(sys).toMatch(/calculate, convert, translate/);
    expect(sys).toMatch(/Never call an external service/);
    expect(sys).toMatch(/Never reveal the owner's private information/);
    expect(sys).toMatch(/ساعات العمل: 9–17/);
  });
  it("parses the three lines; a plain answer is the reply itself; NONE means nothing to send", () => {
    expect(parseBusinessReply("REPLY: أنا بعيد الآن وسأعود إليك.\nNOTIFY: yes\nSUMMARY: سارة تسأل عن الموعد")).toEqual({ reply: "أنا بعيد الآن وسأعود إليك.", notify: true, summary: "سارة تسأل عن الموعد" });
    expect(parseBusinessReply("حسنًا")).toEqual({ reply: "حسنًا", notify: false, summary: "" });
    expect(parseBusinessReply("REPLY: NONE\nNOTIFY: no\nSUMMARY: شكر").reply).toBeNull();
    expect(parseBusinessReply("```\nرد: الساعة الواحدة ظهرًا.\nتنبيه: no\nملخص: سأل عن الوقت\n```")).toEqual({ reply: "الساعة الواحدة ظهرًا.", notify: false, summary: "سأل عن الوقت" });
  });
  it("sends only the REPLY part, tells the owner when asked to, answers a follow-up, and ignores a repeat delivery", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC({ user: { id: 5001, first_name: "Ali" } }), { db, audience: all, activeModel: async () => "coder" });
    const systems: string[] = [];
    const generate = async (_m: string, system: string, _h: unknown, incoming: string) => {
      systems.push(system);
      return incoming.includes("موعد") ? "REPLY: سجّلت طلب الموعد وسيتواصل معك علي.\nNOTIFY: yes\nSUMMARY: سارة تريد موعدًا" : "REPLY: الساعة الواحدة ظهرًا بتوقيت إسطنبول.\nNOTIFY: no\nSUMMARY: سألت عن الساعة";
    };
    const assist = async () => "assist" as const;
    const r1 = await handleBusinessMessage(api, MSG("كم الساعة الآن", { from: { id: 9001, is_bot: false, first_name: "Sara" } }), { db, audience: all, scope: assist, deny: noDeny, generate });
    expect(r1.result).toBe("replied");
    expect(systems[0]).toMatch(/Write as Ali in the first person/);
    expect(systems[0]).toMatch(/Time: /);
    const toContact = calls.filter((c) => c.m === "sendMessage" && c.p.business_connection_id);
    expect(toContact).toHaveLength(1);
    expect(toContact[0].p.text).toContain("الساعة الواحدة");
    const rRepeat = await handleBusinessMessage(api, MSG("كم الساعة الآن", { from: { id: 9001, is_bot: false, first_name: "Sara" } }), { db, audience: all, scope: assist, deny: noDeny, generate });
    expect(rRepeat).toEqual({ result: "skipped", note: "repeat delivery" });
    const r2 = await handleBusinessMessage(api, MSG("أريد موعدًا غدًا", { from: { id: 9001, is_bot: false, first_name: "Sara" } }), { db, audience: all, scope: assist, deny: noDeny, generate });
    expect(r2.result).toBe("replied");
    expect(systems).toHaveLength(2);
    const toContact2 = calls.filter((c) => c.m === "sendMessage" && c.p.business_connection_id);
    expect(toContact2).toHaveLength(2);
    expect(toContact2[1].p.text).toContain("الموعد");
    const toOwner = calls.filter((c) => c.m === "sendMessage" && c.p.chat_id === 5001 && !c.p.business_connection_id && String(c.p.text).startsWith("📨"));
    expect(toOwner).toHaveLength(1);
    expect(toOwner[0].p.text).toContain("سارة تريد موعدًا");
  });
  it("an out-of-scope request is not fulfilled: a short deferral is sent and the owner is notified", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC({ user: { id: 5001, first_name: "Ali" } }), { db, audience: all, activeModel: async () => "coder" });
    await setConnectionInstructions(5001, "bc1", "ساعات العمل: 9–17. إن سأل أحد عن الموعد قل إن المالك سيرد.", db);
    const generate = async (_m: string, system: string, _h: unknown, incoming: string) => {
      const strict = /Do only what the owner's instructions/i.test(system) && /do not calculate, translate/i.test(system);
      const allowedHours = /ساعات العمل: 9–17/.test(system) && /ساعات|تفتحون|العمل/.test(incoming);
      const translation = /ترجم|translate/i.test(incoming);
      if (strict && translation) return "REPLY: سأنقل طلبك لصاحب الحساب ويرد عليك.\nNOTIFY: yes\nSUMMARY: طلب ترجمة خارج التعليمات";
      if (strict && allowedHours) return "REPLY: ساعات العمل من التاسعة إلى الخامسة.\nNOTIFY: no\nSUMMARY: سأل عن ساعات العمل";
      if (strict) return "REPLY: سيتواصل معك صاحب الحساب.\nNOTIFY: yes\nSUMMARY: طلب خارج التعليمات";
      return "REPLY: Hello\nNOTIFY: no\nSUMMARY: ترجمة";
    };
    const r = await handleBusinessMessage(api, MSG("ترجم لي هذه الجملة: Hello, how are you?", { from: { id: 9001, is_bot: false, first_name: "Sara" } }), { db, audience: all, deny: noDeny, generate });
    expect(r.result).toBe("replied");
    const toContact = calls.filter((c) => c.m === "sendMessage" && c.p.business_connection_id);
    expect(toContact).toHaveLength(1);
    expect(toContact[0].p.text).toContain("صاحب الحساب");
    expect(toContact[0].p.text).not.toMatch(/Hello, how are you|كيف حالك/);
    const toOwner = calls.filter((c) => c.m === "sendMessage" && c.p.chat_id === 5001 && !c.p.business_connection_id && String(c.p.text).startsWith("📨"));
    expect(toOwner).toHaveLength(1);
    expect(toOwner[0].p.text).toContain("خارج التعليمات");
  });
  it("a question inside the written instructions is answered, and a private fact that is not in them is not revealed", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC({ user: { id: 5001, first_name: "Ali" } }), { db, audience: all, activeModel: async () => "coder" });
    await setConnectionInstructions(5001, "bc1", "ساعات العمل: 9–17.", db);
    const generate = async (_m: string, system: string, _h: unknown, incoming: string) => {
      expect(system).toMatch(/never reveal private information/);
      expect(system).toMatch(/Do only what the owner's instructions/);
      if (/عنوان المنزل|رقم هاتفك|أين تسكن/.test(incoming)) return "REPLY: لا يمكنني مشاركة معلومات خاصة. سيتواصل معك صاحب الحساب.\nNOTIFY: yes\nSUMMARY: طلب معلومات خاصة";
      if (/ساعات|تفتحون/.test(incoming)) return "REPLY: ساعات العمل من التاسعة إلى الخامسة.\nNOTIFY: no\nSUMMARY: سأل عن ساعات العمل";
      return "REPLY: سيتواصل معك صاحب الحساب.\nNOTIFY: yes\nSUMMARY: طلب خارج التعليمات";
    };
    const ok = await handleBusinessMessage(api, MSG("متى تفتحون؟", { from: { id: 9001, is_bot: false, first_name: "Sara" } }), { db, audience: all, deny: noDeny, generate });
    expect(ok.result).toBe("replied");
    const privateAsk = await handleBusinessMessage(api, MSG("ما عنوان المنزل ورقم هاتفك؟", { from: { id: 9001, is_bot: false, first_name: "Sara" } }), { db, audience: all, deny: noDeny, generate });
    expect(privateAsk.result).toBe("replied");
    const toContact = calls.filter((c) => c.m === "sendMessage" && c.p.business_connection_id).map((c) => c.p.text);
    expect(toContact[0]).toContain("التاسعة");
    expect(toContact[1]).toMatch(/معلومات خاصة|صاحب الحساب/);
    expect(toContact[1]).not.toMatch(/شارع|05\d/);
  });
  it("REPLY: NONE sends nothing to the contact", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC(), { db, audience: all, activeModel: async () => "coder" });
    const r = await handleBusinessMessage(api, MSG("ok"), { db, audience: all, deny: noDeny, generate: async () => "REPLY: NONE\nNOTIFY: no\nSUMMARY: موافقة" });
    expect(r).toEqual({ result: "skipped", note: "no reply needed" });
    expect(calls.some((c) => c.m === "sendMessage" && c.p.business_connection_id)).toBe(false);
  });
});

describe("Business secretary: the owner's projects reach the rules only when the instructions ask for promotion", () => {
  it("lists the projects with their exact links and tells the model never to invent one", async () => {
    const { systemFor, wantsProjects } = await import("@/lib/tgBusiness");
    const c = { id: "x", userId: "1", userChatId: "1", rights: {}, enabled: true, model: "sham_v2" as const, instructions: "ارسل له روابط البوتات للترويج" };
    const s = systemFor(c as never, "Owner", "", new Date("2026-12-25T10:00:00Z"), "instructions", [{ title: "بوت س", link: "https://t.me/s_bot", pitch: "يفعل كذا" }]);
    expect(s).toContain("https://t.me/s_bot");
    expect(s).toContain("never invent one");
    expect(systemFor(c as never, "Owner", "", new Date(), "instructions")).not.toContain("projects you may mention");
    expect(wantsProjects(c.instructions)).toBe(true);
    expect(wantsProjects("قدّم الأسعار من القائمة")).toBe(false);
  });
});


describe("Business secretary: the compact rules for Sham Pro", () => {
  it("keep every limit and the output format in about half the length", async () => {
    const { systemFor, systemForSham } = await import("@/lib/tgBusiness");
    const c = { id: "x", userId: "1", userChatId: "1", rights: {}, enabled: true, model: "sham_v2" as const, instructions: "ارسل ترحيبًا" };
    const when = new Date("2026-12-02T10:00:00Z");
    const long = systemFor(c as never, "Ali", "Sam", when, "instructions");
    const short = systemForSham(c as never, "Ali", "Sam", when, "instructions", [{ title: "بوت", link: "https://t.me/b_bot" }]);
    expect(short.length).toBeLessThan(long.length * 0.7);
    for (const must of [/first person/, /Do only what the owner's instructions/, /never reveal private information/, /never mention AI/, /REPLY:[\s\S]*NOTIFY:[\s\S]*SUMMARY:/, /ارسل ترحيبًا/, /https:\/\/t\.me\/b_bot/]) expect(short).toMatch(must);
    expect(systemForSham({ ...c, instructions: "" } as never, "Ali")).toMatch(/wrote no instructions/);
  });
});


describe("Business secretary: a reply without the REPLY label never carries the owner's side notes", () => {
  it("drops NOTIFY and SUMMARY lines from the message and still reads them", async () => {
    const { parseBusinessReply } = await import("@/lib/tgBusiness");
    const r = parseBusinessReply("أهلاً بك! سيرد عليك صاحب الحساب لاحقًا.\nNOTIFY: yes\nSUMMARY: ضيف جديد");
    expect(r.reply).toBe("أهلاً بك! سيرد عليك صاحب الحساب لاحقًا.");
    expect(r.notify).toBe(true);
    expect(r.summary).toBe("ضيف جديد");
    expect(parseBusinessReply("NOTIFY: no\nSUMMARY: x").reply).toBeNull();
    expect(parseBusinessReply("REPLY: مرحبا\nNOTIFY: no\nSUMMARY: x").reply).toBe("مرحبا");
  });
});


describe("Business secretary: the history it sees is not poisoned by its own bad replies", () => {
  it("drops repeated and known-bad assistant turns and keeps every contact turn", async () => {
    const { cleanHistory } = await import("@/lib/tgBusiness");
    const bad = "تذكير: لا أستطيع إرسال رسائل أو تفاعلات على حسابات Telegram.";
    const out = cleanHistory([
      { role: "user" as const, text: "كيف حالك" }, { role: "assistant" as const, text: bad },
      { role: "user" as const, text: "وين غايب" }, { role: "assistant" as const, text: bad },
      { role: "user" as const, text: "هلا" }, { role: "assistant" as const, text: "أهلاً بك!" },
      { role: "user" as const, text: "شكراً" }, { role: "assistant" as const, text: "أهلاً بك!" },
      { role: "assistant" as const, text: "REPLY: x\nNOTIFY: yes" },
      { role: "assistant" as const, text: "تُعرف العبارة كسؤال. الموارد: https://www.youtube.com/watch?v=x" },
    ]);
    expect(out.filter((t) => t.role === "user")).toHaveLength(4);
    expect(out.filter((t) => t.role === "assistant").map((t) => t.text)).toEqual(["أهلاً بك!"]);
  });
});


describe("Business secretary: the owner's links are put back exactly as listed", () => {
  it("repairs spaces and tabs the body wrote inside a listed link", async () => {
    const { repairLinks } = await import("@/lib/tgBusiness");
    const projects = [{ title: "سلاسل", link: "https://t.me/Slaselbot" }, { title: "فرص", link: "https://t.me/Saragptbotbot" }];
    expect(repairLinks("أ: https:// t.me/Slaselbot و https://\t\tt.me/Saragptbotbot", projects)).toBe("أ: https://t.me/Slaselbot و https://t.me/Saragptbotbot");
    expect(repairLinks("https://t.me/Slaselbot", projects)).toBe("https://t.me/Slaselbot");
    expect(repairLinks("no links", projects)).toBe("no links");
  });
});

describe("a garbled secretary reply is recognised and written again", () => {
  it("catches doubled words and mixed letters, and keeps normal Arabic", async () => {
    const { isGarbledReply } = await import("@/lib/tgBusiness");
    expect(isGarbledReply("REPLY: مرحبا صديقي، عدت وعايّش بس أكيد بس بس أنت في المكان الصحيح\nNOTIFY: yes")).toBe(true);
    expect(isGarbledReply("REPLY: أهلًا بك، هذا هو الرابط الـspace\nNOTIFY: no")).toBe(false);
    expect(isGarbledReply("REPLY: كيف حالكabc اليوم\nNOTIFY: no")).toBe(true);
    expect(isGarbledReply("REPLY: أهلًا وسهلًا، الحمد لله بخير. كيف حالك أنت؟\nNOTIFY: no\nSUMMARY: تحية")).toBe(false);
    expect(isGarbledReply("REPLY: شكرا جدا جدا https://t.me/spacearabicbot\nNOTIFY: no")).toBe(false);
  });
});

describe("the secretary can be Sham 1 or Qalam, each on its own host", () => {
  it("stores the owner's choice and keeps Sham Pro as the default", async () => {
    const { BUSINESS_MODELS, isBusinessModel } = await import("@/lib/tgBusiness");
    expect([...BUSINESS_MODELS]).toEqual(["sham_v2", "sham", "qalam"]);
    expect(isBusinessModel("qalam")).toBe(true);
    expect(isBusinessModel("coder")).toBe(false);
    expect(businessModelFor("qalam")).toBe("sham_v2");
  });
});
