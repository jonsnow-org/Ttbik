const update = jest.fn();
jest.mock("@/lib/prisma", () => ({ prisma: { bot: { update: (...a: any[]) => update(...a) } } }));
import { FSUB_BUTTON, handleForcedSub, needsSharedForcedSub } from "@/lib/forcedSub";

const sent: any[] = [];
const bot = (status: string) => ({ api: {
  sendMessage: jest.fn(async (_c: any, text: string, extra: any) => { sent.push({ text, extra }); }),
  answerCallbackQuery: jest.fn(async () => true),
  getChatMember: jest.fn(async () => ({ status })),
} }) as any;
const row = { id: "b", template: "MARRIAGE_BOT", ownerId: "1", requiredChannel: "chan_1" };
const msg = (from: number, text: string, more: object = {}) => ({ message: { chat: { id: from, type: "private" }, from: { id: from }, text, ...more } });

beforeEach(() => { sent.length = 0; update.mockReset(); });

describe("forced subscription for the bots that had none", () => {
  it("covers them and leaves the ones with their own menu alone", () => {
    for (const t of ["MARRIAGE_BOT", "NOVA_BOT", "MEDICAL_BOT", "FADAA_BOT", "FAQ_BOT", "HUB_APP_BOT", "ZNBT_PLATFORM_BOT"]) expect(needsSharedForcedSub(t)).toBe(true);
    for (const t of ["AD_BOT", "JOBS_BOT", "QUIZ_BOT", "ATHAR_BOT"]) expect(needsSharedForcedSub(t)).toBe(false);
  });
  it("holds a visitor who has not joined, lets a member through, never holds a payment", async () => {
    expect(await handleForcedSub(bot("left"), row, msg(2, "/start"))).toBe(true);
    expect(sent[0].extra.reply_markup.inline_keyboard[0][0].url).toBe("https://t.me/chan_1");
    expect(await handleForcedSub(bot("member"), row, msg(2, "hi"))).toBe(false);
    expect(await handleForcedSub(bot("left"), row, msg(2, "", { successful_payment: {} }))).toBe(false);
  });
  it("a crisis message to the support bot is never held", async () => {
    expect(await handleForcedSub(bot("left"), { ...row, template: "HUB_MIND_BOT" }, msg(2, "أريد أن أنتحر"))).toBe(false);
  });
  it("the owner gets the button on /start and sets the channel by replying", async () => {
    expect(await handleForcedSub(bot("left"), row, msg(1, "/start"))).toBe(false);
    expect(sent[0].extra.reply_markup.inline_keyboard[0][0].text).toBe(FSUB_BUTTON);
    const reply = msg(1, "https://t.me/My_Channel", { reply_to_message: { text: "📡 أرسل معرّف القناة أو رابطها" } });
    expect(await handleForcedSub(bot("left"), row, reply)).toBe(true);
    expect(update).toHaveBeenCalledWith({ where: { id: "b" }, data: { requiredChannel: "My_Channel" } });
  });
});
