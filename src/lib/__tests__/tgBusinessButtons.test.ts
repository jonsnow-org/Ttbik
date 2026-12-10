import { handleBusinessCallback, handleBusinessConnection, handleBusinessMessage, ownerNoticeKeyboard, getConnection, _resetBusiness } from "@/lib/tgBusiness";

// in-memory stand-in for the three tables, matching the statements tgBusiness.ts issues
function fakeDb() {
  const conns = new Map<string, any>();
  const muted = new Set<string>();
  const log: any[] = [];
  return {
    conns, muted, log,
    async exec(sql: string, ...a: any[]) {
      if (/^CREATE/.test(sql.trim())) return;
      if (/INSERT INTO tg_business_connections/.test(sql)) { const [id, user_id, user_chat_id, rights, enabled, model] = a; conns.set(id, { id, user_id, user_chat_id, rights: JSON.parse(rights), enabled, model, instructions: "" }); return; }
      if (/UPDATE tg_business_connections SET enabled/.test(sql)) { const c = conns.get(a[1]); if (c && c.user_id === a[2]) c.enabled = a[0]; return; }
      if (/INSERT INTO tg_business_muted/.test(sql)) { muted.add(`${a[0]}|${a[1]}`); return; }
      if (/DELETE FROM tg_business_muted/.test(sql)) { muted.delete(`${a[0]}|${a[1]}`); return; }
      if (/INSERT INTO tg_business_log/.test(sql)) { log.push({ chat_id: a[2], dir: a[4], note: a[6] }); return; }
      throw new Error("unexpected exec: " + sql);
    },
    async query(sql: string, ...a: any[]) {
      if (/FROM tg_business_connections WHERE id = \$1/.test(sql)) return conns.has(a[0]) ? [conns.get(a[0])] : [];
      if (/FROM tg_business_muted/.test(sql)) return muted.has(`${a[0]}|${a[1]}`) ? [{ m: 1 }] : [];
      if (/FROM tg_business_log/.test(sql)) return [];
      throw new Error("unexpected query: " + sql);
    },
  } as any;
}
function fakeApi() {
  const calls: { m: string; p: any }[] = [];
  const mk = (m: string, ret: any = true) => async (p: any) => { calls.push({ m, p }); return ret; };
  return { calls, api: { raw: { sendMessage: mk("sendMessage", { message_id: 1 }), answerCallbackQuery: mk("answerCallbackQuery"), editMessageReplyMarkup: mk("editMessageReplyMarkup"), sendChatAction: mk("sendChatAction"), readBusinessMessage: mk("readBusinessMessage"), getBusinessConnection: mk("getBusinessConnection", null) } } as any };
}
const ID = "-4Gh9BrLOFBtBgAAOxAguSqcGx0";
const BC = { id: ID, user: { id: 5001, first_name: "U" }, user_chat_id: 5001, rights: { can_reply: true }, is_enabled: true };
const cq = (data: string, from = 5001, kb?: any) => ({ id: "q1", data, from: { id: from }, message: { message_id: 77, chat: { id: 5001 }, reply_markup: kb } });

describe("secretary notice buttons (Bot API 9.4 colored buttons)", () => {
  beforeEach(() => _resetBusiness());

  it("a pause button (red) and a mute-this-contact button, all callback_data within 64 bytes", () => {
    const kb = ownerNoticeKeyboard({ id: ID, enabled: true }, "8273000011")!;
    expect(kb.inline_keyboard[0][0]).toMatchObject({ callback_data: `biz:off:${ID}`, style: "danger" });
    expect(kb.inline_keyboard[0][1].callback_data).toBe(`biz:mu:8273000011:${ID}`);
    for (const b of kb.inline_keyboard[0]) expect(Buffer.byteLength(b.callback_data)).toBeLessThanOrEqual(64);
    expect(ownerNoticeKeyboard({ id: ID, enabled: false })!.inline_keyboard[0][0]).toMatchObject({ callback_data: `biz:on:${ID}`, style: "success" });
    expect(ownerNoticeKeyboard({ id: "x".repeat(70), enabled: true })).toBeUndefined();
  });

  it("only the linked user can press; pause stops replies, resume brings them back, and the buttons are redrawn", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    await handleBusinessConnection(api, BC, { db, audience: async () => "all" as const, activeModel: async () => "sham_v2" });
    expect(await handleBusinessCallback(api, cq(`biz:off:${ID}`, 9999), db)).toBe("refused");
    expect((await getConnection(ID, db))!.enabled).toBe(true);
    const kb = ownerNoticeKeyboard({ id: ID, enabled: true }, "9001");
    expect(await handleBusinessCallback(api, cq(`biz:off:${ID}`, 5001, kb), db)).toBe("paused");
    expect((await getConnection(ID, db))!.enabled).toBe(false);
    const edit = calls.filter((c) => c.m === "editMessageReplyMarkup").pop()!;
    expect(edit.p.reply_markup.inline_keyboard[0][0].callback_data).toBe(`biz:on:${ID}`);
    expect(edit.p.reply_markup.inline_keyboard[0][1].callback_data).toBe(`biz:mu:9001:${ID}`);
    expect(await handleBusinessCallback(api, cq(`biz:on:${ID}`), db)).toBe("resumed");
    expect((await getConnection(ID, db))!.enabled).toBe(true);
    expect(await handleBusinessCallback(api, cq("other:1"), db)).toBe("ignored");
  });

  it("a muted contact is never answered (logged as skipped); unmute answers again", async () => {
    const db = fakeDb(); const { api, calls } = fakeApi();
    const deps = { db, audience: async () => "all" as const, deny: async () => [] as string[], scope: async () => "instructions" as const, generate: async () => "أهلًا، سأرد لاحقًا." };
    await handleBusinessConnection(api, BC, { ...deps, activeModel: async () => "sham_v2" });
    expect(await handleBusinessCallback(api, cq(`biz:mu:9001:${ID}`), db)).toBe("muted");
    const msg = { business_connection_id: ID, message_id: 7, chat: { id: 9001, type: "private" }, from: { id: 9001, is_bot: false }, text: "مرحبا" };
    expect(await handleBusinessMessage(api, msg, deps)).toEqual({ result: "skipped", note: "muted" });
    expect(db.log.pop()).toMatchObject({ dir: "skip", note: "muted by the account owner" });
    expect(calls.some((c) => c.m === "sendMessage" && c.p.business_connection_id)).toBe(false);
    expect(await handleBusinessCallback(api, cq(`biz:um:9001:${ID}`), db)).toBe("unmuted");
    expect((await handleBusinessMessage(api, { ...msg, text: "هل أنت هنا؟" }, deps)).result).toBe("replied");
  });
});
