// 2026-12-25 round on the MARRIAGE bot: blocks/hidden/banned guards on chat-bot card actions, the like button on
// the public card, one photo-request notice per viewer, rewind checked before any charge, broadcast dedupe.
process.env.SUPER_ADMIN_TELEGRAM_ID = "999";

const state: any = { profiles: {} as Record<string, any>, blocks: [] as Array<[string, string]>, likes: new Set<string>(), perms: new Map<string, string>(), passes: [] as Array<{ id: bigint; target_id: string }>, bcastDone: [] as string[] };
const db: any = {
  matchUser: { upsert: jest.fn(async () => ({ id: "123", botId: "b1", pendingAction: null, isBanned: false, balance: 0 })), findUnique: jest.fn(async () => null), findMany: jest.fn(async () => []), update: jest.fn(async () => ({})) },
  matchProfile: { findUnique: jest.fn(async ({ where }: any) => state.profiles[where.userId] ?? null) },
  matchBlock: { findFirst: jest.fn(async ({ where }: any) => {
    const pairs = where.OR.map((o: any) => [o.blockerId, o.blockedId]);
    return state.blocks.some(([a, b]: [string, string]) => pairs.some(([x, y]: string[]) => x === a && y === b)) ? { id: 1 } : null;
  }) },
  matchLike: {
    create: jest.fn(async ({ data }: any) => { const k = `${data.fromUserId}>${data.toUserId}`; if (state.likes.has(k)) throw Object.assign(new Error("dup"), { code: "P2002" }); state.likes.add(k); return data; }),
    findUnique: jest.fn(async ({ where }: any) => (state.likes.has(`${where.fromUserId_toUserId.fromUserId}>${where.fromUserId_toUserId.toUserId}`) ? { id: 1 } : null)),
    count: jest.fn(async () => 4),
  },
  matchPhotoPermission: {
    create: jest.fn(async ({ data }: any) => { const k = `${data.ownerId}>${data.viewerId}`; if (state.perms.has(k)) throw Object.assign(new Error("dup"), { code: "P2002" }); state.perms.set(k, "PENDING"); return data; }),
    findUnique: jest.fn(async ({ where }: any) => { const s = state.perms.get(`${where.ownerId_viewerId.ownerId}>${where.ownerId_viewerId.viewerId}`); return s ? { status: s } : null; }),
  },
  $queryRaw: jest.fn(async (strings: TemplateStringsArray) => {
    const q = strings.join("?");
    if (q.includes("SELECT id, target_id FROM match_app_passes_log")) return [...state.passes].reverse();
    if (q.includes("DELETE FROM match_app_passes_log WHERE id = (SELECT")) return [];
    if (q.includes("FROM match_broadcast_log")) return state.bcastDone.map((user_id: string) => ({ user_id }));
    return [];
  }),
  $executeRaw: jest.fn(async (strings: TemplateStringsArray, ...v: unknown[]) => {
    const q = strings.join("?");
    if (q.includes("DELETE FROM match_app_passes_log WHERE id =")) state.passes = state.passes.filter((p: any) => p.id !== v[0]);
    return 1;
  }),
  $executeRawUnsafe: jest.fn(async () => 0),
};
jest.mock("@/lib/prisma", () => ({ prisma: db }));
jest.mock("next/server", () => ({ after: (fn: () => unknown) => fn(), NextResponse: { json: (b: unknown) => b } }));
jest.mock("@/lib/match/rateLimitPg", () => ({ pgRateLimit: jest.fn(async () => true) }));
jest.mock("@/lib/match/appStore", () => ({ ...jest.requireActual("@/lib/match/appStore"), ensureMatchAppTables: async () => undefined, auditAdmin: jest.fn(async () => undefined) }));
jest.mock("@/lib/match/engage", () => ({ ...jest.requireActual("@/lib/match/engage"), handleDigestCallback: jest.fn(async () => false) }));
jest.mock("@/lib/match/trust", () => ({ ...jest.requireActual("@/lib/match/trust"), handleTrustCallback: jest.fn(async () => false) }));
jest.mock("@/lib/match/hybrid", () => ({ ...jest.requireActual("@/lib/match/hybrid"), handleHybridCallback: jest.fn(async () => false) }));
jest.mock("@/lib/match/entitlements", () => ({ ...jest.requireActual("@/lib/match/entitlements"), purchaseRewind: jest.fn(async () => ({ ok: false, reason: "no_pass" })) }));

import { handleMarriageBotUpdate, runBroadcast } from "@/lib/matchBotLogic";
import { publicCardKeyboard } from "@/lib/match/hybrid";
import { prepareRewind } from "@/lib/match/rewindGuard";
import { purchaseRewind } from "@/lib/match/entitlements";

const row = { id: "b1", token: "t", ownerId: "999" } as any;
const mkBot = () => ({ api: { sendMessage: jest.fn(async () => ({ message_id: 9 })), answerCallbackQuery: jest.fn(async () => true), editMessageReplyMarkup: jest.fn(async () => true), sendVoice: jest.fn(async () => ({})) } }) as any;
const live = (userId: string, extra: any = {}) => ({ id: `p-${userId}`, userId, name: `n${userId}`, age: 30, status: "APPROVED", isHidden: false, contactMethod: "TELEGRAM", contactValue: "@x", voiceFileId: "v1", user: { isBanned: false, botId: "b1" }, ...extra });
const tap = (data: string, keyboard?: any) => ({ callback_query: { id: "cq", data, from: { id: 123 }, message: { chat: { id: 123 }, message_id: 5, reply_markup: keyboard ? { inline_keyboard: keyboard } : undefined } } });

beforeEach(() => {
  jest.clearAllMocks();
  state.profiles = { "123": live("123"), "77": live("77") };
  state.blocks = []; state.likes = new Set(); state.perms = new Map(); state.passes = []; state.bcastDone = [];
});

describe("❤️ mlike", () => {
  it("on the public card updates the like button, not the chat-request button", async () => {
    const bot = mkBot();
    await handleMarriageBotUpdate(bot, row, tap("mlike|77", publicCardKeyboard("77").inline_keyboard));
    expect(db.matchLike.create).toHaveBeenCalledTimes(1);
    const kb = bot.api.editMessageReplyMarkup.mock.calls[0][2].reply_markup.inline_keyboard;
    expect(kb[0][0].callback_data).toBe("mh_req|77");
    expect(kb[0][0].text).toBe("💌 طلب دردشة مجهولة");
    expect(kb[1][0].callback_data).toBe("mlike|77");
    expect(kb[1][0].text).not.toBe("❤️ إعجاب");
  });
  it.each([
    ["blocked by the target", () => { state.blocks = [["77", "123"]]; }],
    ["hidden target", () => { state.profiles["77"].isHidden = true; }],
    ["banned target", () => { state.profiles["77"].user.isBanned = true; }],
    ["pending target", () => { state.profiles["77"].status = "PENDING"; }],
  ])("is refused for a %s (no like, no contacts sent)", async (_n, setup) => {
    setup();
    const bot = mkBot();
    await handleMarriageBotUpdate(bot, row, tap("mlike|77", publicCardKeyboard("77").inline_keyboard));
    expect(db.matchLike.create).not.toHaveBeenCalled();
    expect(bot.api.sendMessage).not.toHaveBeenCalled();
    expect(bot.api.answerCallbackQuery).toHaveBeenCalledWith("cq", { text: "هذا الملف غير متاح الآن." });
  });
  it("refuses a self-like", async () => {
    const bot = mkBot();
    await handleMarriageBotUpdate(bot, row, tap("mlike|123"));
    expect(db.matchLike.create).not.toHaveBeenCalled();
  });
  it("announces a mutual like once: a double tap does not re-send contacts", async () => {
    state.likes.add("77>123");
    const bot = mkBot();
    await handleMarriageBotUpdate(bot, row, tap("mlike|77"));
    await handleMarriageBotUpdate(bot, row, tap("mlike|77"));
    const mutual = bot.api.sendMessage.mock.calls.filter((c: any[]) => String(c[1]).includes("💞 إعجاب متبادل"));
    expect(mutual).toHaveLength(2); // one to each side, once
  });
});

describe("🔒 mphotoreq", () => {
  it("notifies the owner only when the request is new", async () => {
    const bot = mkBot();
    await handleMarriageBotUpdate(bot, row, tap("mphotoreq|77"));
    await handleMarriageBotUpdate(bot, row, tap("mphotoreq|77"));
    state.perms.set("77>123", "DENIED");
    await handleMarriageBotUpdate(bot, row, tap("mphotoreq|77"));
    expect(bot.api.sendMessage.mock.calls.filter((c: any[]) => c[0] === 77)).toHaveLength(1);
  });
  it("is refused when either side blocked the other", async () => {
    state.blocks = [["123", "77"]];
    const bot = mkBot();
    await handleMarriageBotUpdate(bot, row, tap("mphotoreq|77"));
    expect(db.matchPhotoPermission.create).not.toHaveBeenCalled();
    expect(bot.api.sendMessage).not.toHaveBeenCalled();
  });
});

it("🎙 mvoice is refused for a hidden profile", async () => {
  state.profiles["77"].isHidden = true;
  const bot = mkBot();
  await handleMarriageBotUpdate(bot, row, tap("mvoice|77"));
  expect(bot.api.sendVoice).not.toHaveBeenCalled();
});

describe("↩️ rewind is checked before any charge", () => {
  it("prepareRewind drops skips that can no longer be shown and returns the next showable one", async () => {
    state.passes = [{ id: BigInt(1), target_id: "a" }, { id: BigInt(2), target_id: "b" }, { id: BigInt(3), target_id: "c" }];
    const got = await prepareRewind("123", async (id) => id === "a");
    expect(got).toBe("a");
    expect(state.passes.map((p: any) => p.target_id)).toEqual(["a"]);
  });
  it("the bot does not call purchaseRewind when the skipped profile is now blocked", async () => {
    state.passes = [{ id: BigInt(1), target_id: "77" }];
    state.blocks = [["77", "123"]];
    const bot = mkBot();
    await handleMarriageBotUpdate(bot, row, tap("mrewind"));
    expect(purchaseRewind).not.toHaveBeenCalled();
    expect(bot.api.answerCallbackQuery).toHaveBeenCalledWith("cq", { text: "لا يوجد ملف سابق لاسترجاعه." });
  });
});

it("📢 broadcast skips members it already reached with the same text today", async () => {
  db.matchUser.findMany.mockResolvedValueOnce([{ id: "1" }, { id: "2" }, { id: "3" }]);
  state.bcastDone = ["1", "2"];
  const send = jest.fn(async () => ({}));
  await runBroadcast({ api: { sendMessage: send } } as any, 999, "مرحبا", "b1");
  const to = send.mock.calls.map((c: any[]) => c[0]);
  expect(to).toEqual([3, 999]);
  expect(String((send.mock.calls[1] as any[])[1])).toContain("2 وصلهم من قبل");
});
