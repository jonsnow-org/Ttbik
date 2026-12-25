// Payments round 2026-12-25 (owner's yes): a Stars top-up is announced only when it was really credited (a rolled-back credit asks Telegram to
// redeliver instead of saying «✅ تم شحن»), and the treasury's money buttons answer the owner's own account only, even inside the admin chat.
jest.mock("next/server", () => ({
  NextRequest: class {},
  NextResponse: { json: (body: any, init?: any) => ({ body, status: init?.status || 200 }) },
}));
jest.mock("@/lib/prisma", () => ({ prisma: {} }));
jest.mock("@/lib/builderOwnerBot", () => ({ ownerBotGetbotLink: async () => "https://t.me/x_bot?start=getbot" }));
jest.mock("@/lib/errorLog", () => ({ reportError: jest.fn(async () => undefined) }));
jest.mock("@/lib/siteAds", () => ({ ...jest.requireActual("@/lib/siteAds"), siteAdStarsEnabled: () => true, siteBotUsername: async () => "admen10bot" }));
const creditStarsDeposit = jest.fn();
const notifyDepositInOwnBot = jest.fn(async () => undefined);
jest.mock("@/lib/starsDeposits", () => ({
  ...jest.requireActual("@/lib/starsDeposits"),
  creditStarsDeposit: (...a: unknown[]) => creditStarsDeposit(...a),
  notifyDepositInOwnBot: (...a: unknown[]) => (notifyDepositInOwnBot as any)(...a),
}));
const handleWithdrawalButton = jest.fn(async () => "تم");
jest.mock("@/lib/treasury", () => ({
  ...jest.requireActual("@/lib/treasury"),
  handleWithdrawalButton: (...a: unknown[]) => (handleWithdrawalButton as any)(...a),
  treasuryView: async () => ({ text: "t", keyboard: { inline_keyboard: [] } }),
}));
const tg: { method: string; body: any }[] = [];
(global as any).fetch = jest.fn(async (url: string, init?: any) => {
  tg.push({ method: String(url).split("/").pop()!, body: init?.body ? JSON.parse(init.body) : {} });
  return { ok: true, json: async () => ({ ok: true, result: {} }) };
});

import { POST } from "@/app/api/ads/telegram/route";
import { WITHDRAWAL_CALLBACK } from "@/lib/treasury";

const OWNER = 99, ADMIN_GROUP = -500;
const call = (update: any) => POST({ json: async () => update, headers: { get: () => "s" } } as any);
const sent = () => tg.filter((c) => c.method === "sendMessage").map((c) => c.body.text as string);
const topUp = (payload: string) => ({ message: { chat: { id: 5, type: "private" }, from: { id: 5 }, successful_payment: { invoice_payload: payload, currency: "XTR", total_amount: 100, telegram_payment_charge_id: "c1" } } });

beforeEach(() => {
  tg.length = 0;
  jest.clearAllMocks();
  process.env.TELEGRAM_WEBHOOK_SECRET = "s";
  process.env.SITE_BOT_TOKEN = "t";
  process.env.SUPER_ADMIN_TELEGRAM_ID = String(OWNER);
  process.env.TELEGRAM_ADMIN_CHAT_ID = String(ADMIN_GROUP);
});

describe("Stars top-up", () => {
  const { starsPayload } = jest.requireActual("@/lib/starsPayment");
  const payload: string = starsPayload("ADBOT_DEPOSIT", "5");
  const run = it;
  run("announces only a real credit", async () => {
    creditStarsDeposit.mockResolvedValue({ outcome: "ok", usd: 1.5, balance: 3 });
    const r: any = await call(topUp(payload));
    expect(r.status).toBe(200);
    expect(sent().some((t) => t.includes("✅ تم شحن $1.50"))).toBe(true);
    expect(notifyDepositInOwnBot).toHaveBeenCalled();
  });
  run("a rolled-back credit never says it succeeded and asks Telegram to redeliver", async () => {
    creditStarsDeposit.mockResolvedValue({ outcome: "retry", usd: 1.5, balance: 1.5 });
    await expect(call(topUp(payload))).rejects.toThrow(/redeliver/);
    expect(sent().some((t) => t.includes("تم شحن"))).toBe(false);
    expect(notifyDepositInOwnBot).not.toHaveBeenCalled();
  });
  run("a credit that throws is redelivered too, and a redelivered duplicate stays silent", async () => {
    creditStarsDeposit.mockRejectedValueOnce(new Error("db down"));
    await expect(call(topUp(payload))).rejects.toThrow("db down");
    creditStarsDeposit.mockResolvedValue({ outcome: "duplicate", usd: 1.5, balance: 3 });
    const r: any = await call(topUp(payload));
    expect(r.status).toBe(200);
    expect(sent()).toHaveLength(0);
  });
});

describe("treasury buttons in the admin chat", () => {
  const data = "tw:ok:ab12cd";
  const run = it;
  it("uses a real withdrawal button", () => expect(WITHDRAWAL_CALLBACK.test(data)).toBe(true));
  const press = (from: number) => call({ callback_query: { id: "q", from: { id: from }, data, message: { chat: { id: ADMIN_GROUP }, message_id: 1 } } });
  run("a group member who is not the owner cannot mark a withdrawal", async () => {
    await press(7);
    expect(handleWithdrawalButton).not.toHaveBeenCalled();
    expect(tg.find((c) => c.method === "answerCallbackQuery")?.body.text).toBe("🔒 للمالك فقط");
  });
  run("the owner still can", async () => {
    await press(OWNER);
    expect(handleWithdrawalButton).toHaveBeenCalled();
  });
});
