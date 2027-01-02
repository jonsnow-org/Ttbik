const rows: Record<string, string> = {};
jest.mock("@/lib/prisma", () => ({ prisma: {
  $queryRawUnsafe: async (_q: string, k: string) => (rows[k] ? [{ value: JSON.stringify(rows[k]) }] : []),
  $executeRawUnsafe: async (q: string, k: string, v?: string) => { if (q.startsWith("DELETE")) delete rows[k]; else rows[k] = v!; return 1; },
  bot: { update: async () => { throw new Error("the platform bot has no Bot row"); } },
} }));
const calls: { method: string; body: any }[] = [];
let member = "left";
jest.mock("grammy", () => ({ Bot: class { api = {
  sendMessage: async (_c: unknown, text: string, extra: unknown) => { calls.push({ method: "send", body: { text, extra } }); return {}; },
  getChatMember: async () => ({ status: member }),
  answerCallbackQuery: async () => true,
}; } }));

import { siteBotForcedSub } from "@/lib/siteBotForcedSub";

const msg = (from: number, text: string, extra: Record<string, unknown> = {}) => ({ message: { from: { id: from }, chat: { id: from, type: "private" }, text, ...extra } });

beforeEach(() => { calls.length = 0; member = "left"; });

it("off until the owner names a channel; then visitors join first, payments and the owner pass", async () => {
  expect(await siteBotForcedSub("t", "9", msg(7, "مرحبا"))).toBe(false);
  expect(await siteBotForcedSub("t", "9", msg(9, "@MyChannel", { reply_to_message: { text: "📡 أرسل معرّف القناة أو رابطها" } }))).toBe(true);
  expect(rows.site_forced_channel).toBe("MyChannel");
  expect(await siteBotForcedSub("t", "9", msg(7, "مرحبا"))).toBe(true);
  expect(await siteBotForcedSub("t", "9", msg(7, "", { successful_payment: { currency: "XTR" } }))).toBe(false);
  expect(await siteBotForcedSub("t", "9", msg(9, "مرحبا"))).toBe(false);
  member = "member";
  expect(await siteBotForcedSub("t", "9", msg(7, "مرحبا"))).toBe(false);
});
