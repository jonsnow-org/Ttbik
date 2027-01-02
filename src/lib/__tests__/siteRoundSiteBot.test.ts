// Site bot round 2026-12-25 (@Admen10bot, /api/ads/telegram): a throw no longer escapes as a 500 (Telegram redelivered it), except on a
// payment update; the help names only what the reader's keyboard has; the owner's «الرصيد» wins over an open remittance draft; groups get no chatter.
jest.mock("next/server", () => ({
  NextRequest: class {},
  NextResponse: { json: (body: any, init?: any) => ({ body, status: init?.status || 200 }) },
}));
jest.mock("@/lib/prisma", () => ({ prisma: {} }));
jest.mock("@/lib/builderOwnerBot", () => ({ ownerBotGetbotLink: async () => "https://t.me/x_bot?start=getbot" }));
const reportError = jest.fn(async () => undefined);
jest.mock("@/lib/errorLog", () => ({ reportError: (...a: unknown[]) => (reportError as any)(...a) }));
const bannerBalance = jest.fn();
jest.mock("@/lib/siteAds", () => ({ ...jest.requireActual("@/lib/siteAds"), bannerBalance: () => bannerBalance(), siteBotUsername: async () => "admen10bot" }));
const officeText = jest.fn(async () => false);
jest.mock("@/lib/remit/office", () => ({ ...jest.requireActual("@/lib/remit/office"), officeText: (...a: unknown[]) => (officeText as any)(...a) }));
const markSponsorPaid = jest.fn();
jest.mock("@/lib/khatma/khatma", () => ({ SPONSOR_STARS_PREFIX: "KSP:", sponsorByCode: async () => ({ price: 1 }), markSponsorPaid: (...a: unknown[]) => markSponsorPaid(...a) }));
const tg: { method: string; body: any }[] = [];
(global as any).fetch = jest.fn(async (url: string, init?: any) => {
  tg.push({ method: String(url).split("/").pop()!, body: init?.body ? JSON.parse(init.body) : {} });
  return { ok: true, json: async () => ({ ok: true, result: {} }) };
});

import { POST } from "@/app/api/ads/telegram/route";

const OWNER = 99;
const call = (update: any, secret: string | null = null) => POST({ json: async () => update, headers: { get: () => secret } } as any);
const msg = (from: number, text: string, chat: any = { id: from, type: "private" }) => ({ message: { chat, from: { id: from }, text } });
const sent = () => tg.filter((c) => c.method === "sendMessage").map((c) => c.body);

beforeEach(() => {
  tg.length = 0;
  jest.clearAllMocks();
  officeText.mockResolvedValue(false);
  delete process.env.TELEGRAM_WEBHOOK_SECRET;
  process.env.SITE_BOT_TOKEN = "t";
  process.env.SUPER_ADMIN_TELEGRAM_ID = String(OWNER);
});

describe("site bot: errors", () => {
  it("a throw outside payments is logged and answered 200 (no redelivery storm)", async () => {
    bannerBalance.mockRejectedValue(new Error("db down"));
    const r: any = await call(msg(OWNER, "الرصيد"));
    expect(r.status).toBe(200);
    expect(reportError).toHaveBeenCalledWith("site-bot", expect.any(Error), expect.objectContaining({ kind: "message" }));
  });
  it("a throw while crediting a successful_payment still escapes (500 → Telegram redelivers it)", async () => {
    process.env.TELEGRAM_WEBHOOK_SECRET = "s";
    markSponsorPaid.mockRejectedValue(new Error("db down"));
    const update = { message: { chat: { id: 5, type: "private" }, from: { id: 5 }, successful_payment: { invoice_payload: "KSP:ABC", currency: "XTR", total_amount: 500, telegram_payment_charge_id: "c1" } } };
    await expect(call(update, "s")).rejects.toThrow("db down");
    expect(reportError).toHaveBeenCalledWith("site-bot:payment", expect.any(Error), expect.anything());
  });
});

describe("site bot: help, balance, groups", () => {
  it("a visitor's help names only what the public keyboard has", async () => {
    await call(msg(7, "مرحبا"));
    const [m] = sent();
    expect(m.text.startsWith("بوت المنصة")).toBe(true);
    expect(m.text).not.toMatch(/الرصيد|المحفظة|الشراء/);
  });
  it("the owner's help names the owner's buttons", async () => {
    await call(msg(OWNER, "مرحبا"));
    expect(sent()[0].text).toContain("«🏦 الخزينة»");
  });
  it("the owner's «الرصيد» during an open remittance draft shows the balance, not an amount step", async () => {
    officeText.mockResolvedValue(true);
    bannerBalance.mockResolvedValue({ total: 12, count: 2, active: 1, botBalance: 3 });
    await call(msg(OWNER, "الرصيد"));
    expect(officeText).not.toHaveBeenCalled();
    expect(sent()[0].text).toContain("رصيد البنر: 12$");
  });
  it("a visitor's «الرصيد» still goes to the office first (it may be waiting for text)", async () => {
    await call(msg(7, "الرصيد"));
    expect(officeText).toHaveBeenCalled();
    expect(bannerBalance).not.toHaveBeenCalled();
  });
  it("group chatter gets no reply and never reaches the remittance office", async () => {
    for (const t of ["مرحبا", "/start", "100"]) await call(msg(7, t, { id: -100, type: "supergroup" }));
    expect(sent()).toHaveLength(0);
    expect(officeText).not.toHaveBeenCalled();
  });
  it("the owner's explicit command still works in a group", async () => {
    bannerBalance.mockResolvedValue({ total: 1, count: 1, active: 1, botBalance: 0 });
    await call(msg(OWNER, "/balance", { id: -100, type: "group" }));
    expect(sent()[0].text).toContain("رصيد البنر");
  });
});
