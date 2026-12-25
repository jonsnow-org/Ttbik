// CONFESSION_BOT, same bots round (2026-12-25): a sender is never promised anonymity when the box owner turned on
// reveal-sender, and the owner's broadcast reaches only this bot's own people.
const cUsers = new Map<string, any>();
const visits: { botId: string; tgUserId: string }[] = [];
jest.mock("@/lib/prisma", () => ({
  prisma: {
    confessionUser: {
      upsert: jest.fn(async ({ where, create }: any) => {
        if (!cUsers.has(where.id)) cUsers.set(where.id, { isBanned: false, mutedUntil: null, pendingAction: null, revealSenderUnlocked: false, unlimitedRepliesUnlocked: false, balance: 0, ...create });
        return { ...cUsers.get(where.id) };
      }),
      update: jest.fn(async ({ where, data }: any) => { const u = cUsers.get(where.id); if (u) Object.assign(u, data); return { ...u }; }),
      findUnique: jest.fn(async ({ where }: any) => (cUsers.has(where.id) ? { ...cUsers.get(where.id) } : null)),
      findMany: jest.fn(async ({ where }: any) => [...cUsers.values()].filter((u) => !where?.botId || u.botId === where.botId).map((u) => ({ id: u.id }))),
    },
    confessionBlock: { findUnique: jest.fn(async () => null) },
    confessionMessage: {
      count: jest.fn(async () => 0),
      create: jest.fn(async ({ data }: any) => ({ id: "m-1234567890", ...data })),
      findUnique: jest.fn(async () => null),
    },
    botVisit: {
      upsert: jest.fn(async () => ({})),
      findMany: jest.fn(async ({ where }: any) => visits.filter((v) => v.botId === where.botId).map((v) => ({ tgUserId: v.tgUserId }))),
    },
  },
}));
jest.mock("@/lib/platformPoints", () => ({ earnPoints: jest.fn(async () => null) }));
jest.mock("@/lib/ownerPanel", () => ({ ownerGate: jest.fn(async () => "admin") }));

process.env.SUPER_ADMIN_TELEGRAM_ID = "999";
// eslint-disable-next-line @typescript-eslint/no-var-requires
const { handleConfessionBotUpdate, REVEAL_ON_WARNING } = require("@/lib/confessionBotLogic");

const sent: { chatId: number; text: string }[] = [];
const bot: any = {
  api: {
    sendMessage: jest.fn(async (chatId: number, text: string) => { sent.push({ chatId, text }); return {}; }),
    answerCallbackQuery: jest.fn(async () => true),
    getMe: jest.fn(async () => ({ username: "ConfBot" })),
  },
};
const botRow: any = { id: "bot-c", token: "1:c", template: "CONFESSION_BOT", requiredChannel: null };
const msg = (from: string, text: string) => ({ message: { from: { id: Number(from), first_name: "سارة", username: "sara" }, chat: { id: Number(from), type: "private" }, text } });

beforeEach(() => { cUsers.clear(); visits.length = 0; sent.length = 0; });

describe("anonymity promise", () => {
  it("warns the sender instead of promising anonymity when the box owner has reveal on", async () => {
    cUsers.set("200", { id: "200", botId: "bot-c", isBanned: false, mutedUntil: null, pendingAction: null, revealSenderUnlocked: true });
    await handleConfessionBotUpdate(bot, botRow, msg("300", "/start 200"));
    const prompt = sent.find((m) => m.chatId === 300 && m.text.startsWith("✉️"))!;
    expect(prompt.text).toContain(REVEAL_ON_WARNING);
    expect(prompt.text).not.toContain("دون أن يعرف هويتك");

    sent.length = 0;
    await handleConfessionBotUpdate(bot, botRow, msg("300", "رسالة تجريبية طويلة بما يكفي"));
    const done = sent.find((m) => m.chatId === 300 && m.text.startsWith("✅ وصلت رسالتك"))!;
    expect(done.text).toContain(REVEAL_ON_WARNING);
    expect(done.text).not.toContain("لن يعرف صاحب الصندوق هويتك");
  });

  it("keeps the anonymity text when reveal is off", async () => {
    cUsers.set("201", { id: "201", botId: "bot-c", isBanned: false, mutedUntil: null, pendingAction: null, revealSenderUnlocked: false });
    await handleConfessionBotUpdate(bot, botRow, msg("301", "/start 201"));
    const prompt = sent.find((m) => m.chatId === 301 && m.text.startsWith("✉️"))!;
    expect(prompt.text).toContain("دون أن يعرف هويتك");
    expect(prompt.text).not.toContain(REVEAL_ON_WARNING);
  });
});

describe("owner broadcast", () => {
  it("reaches this bot's visitors and own users only", async () => {
    cUsers.set("999", { id: "999", botId: "bot-c", pendingAction: { mode: "admin_broadcast" } });
    cUsers.set("1", { id: "1", botId: "bot-c" });
    cUsers.set("2", { id: "2", botId: "other-bot" }); // another confession bot's user, never visited this one
    cUsers.set("3", { id: "3", botId: "other-bot" });
    visits.push({ botId: "bot-c", tgUserId: "3" }, { botId: "other-bot", tgUserId: "2" });
    await handleConfessionBotUpdate(bot, botRow, msg("999", "إعلان"));
    const recipients = sent.filter((m) => m.chatId !== 999).map((m) => m.chatId).sort();
    expect(recipients).toEqual([1, 3]);
  });
});
