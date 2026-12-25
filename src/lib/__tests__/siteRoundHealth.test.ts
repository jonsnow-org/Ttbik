// Bots round 2026-12-25: bots-health also checks the site bot (gate webhook) and the media bot (its front door), same row shape;
// findSiteBot no longer caches a "no bot" that came from a failed database read.
jest.mock("next/server", () => ({
  NextRequest: class {},
  NextResponse: { json: (body: any, init?: any) => ({ body, status: init?.status || 200 }) },
}));
const db: any = { bot: { findMany: jest.fn(async () => [{ id: "b1", token: "111:aaa", template: "FAQ_BOT", isActive: true }]) }, $executeRawUnsafe: jest.fn(), $queryRaw: jest.fn() };
jest.mock("@/lib/prisma", () => ({ prisma: db }));
const hooks: Record<string, string> = {};
(global as any).fetch = jest.fn(async (url: string) => {
  const m = /bot([^/]+)\/(\w+)$/.exec(String(url));
  const token = m?.[1] || "", method = m?.[2] || "";
  const result = method === "getMe" ? { username: `u_${token.slice(0, 3)}` } : { url: hooks[token] || "", pending_update_count: 0 };
  return { status: 200, json: async () => ({ ok: true, result }) };
});

import { gateUrl } from "@/lib/hostingOps";
import { frontDoorUrl } from "@/lib/mediaFrontDoor";

describe("bots-health covers the bots without a Bot row", () => {
  beforeAll(() => { process.env.CRON_SECRET = "c"; process.env.SITE_BOT_TOKEN = "222:site"; process.env.BOT_TOKEN = "333:media"; });
  it("adds SITE_BOT and MEDIA_BOT rows, judged by their own webhooks, with no token in the output", async () => {
    hooks["222:site"] = `${gateUrl().replace(/\/$/, "")}/api/ads/telegram`;
    hooks["333:media"] = "https://elsewhere.example/hook";
    const { GET } = require("@/app/api/ops/bots-health/route");
    const r: any = await GET({ headers: { get: (h: string) => (h === "authorization" ? "Bearer c" : null) } });
    const by = Object.fromEntries(r.body.bots.map((b: any) => [b.template, b]));
    expect(r.body.checked).toBe(3);
    expect(by.SITE_BOT).toMatchObject({ active: true, tokenValid: true, webhookOk: true, pending: 0, lastError: null });
    expect(by.MEDIA_BOT).toMatchObject({ active: true, tokenValid: true, webhookOk: false });
    expect(Object.keys(by.SITE_BOT).sort()).toEqual(Object.keys(by.FAQ_BOT).sort());
    expect(r.body.bad).toBe(2);   // FAQ_BOT's hook is unset here, and the media bot is off its front door
    expect(JSON.stringify(r.body)).not.toMatch(/222:site|333:media|111:aaa/);
    expect(frontDoorUrl()).toMatch(/\/api\/media-bot\/webhook$/);
  });
});

describe("bots-health with the live layout (2026-12-25)", () => {
  it("checks the site bot even though an inactive old row holds its token, and accepts the media front door on any of our hosts", async () => {
    jest.resetModules();
    process.env.CRON_SECRET = "c"; process.env.SITE_BOT_TOKEN = "222:site"; process.env.BOT_TOKEN = "333:media";
    db.bot.findMany.mockResolvedValueOnce([
      { id: "b1", token: "111:aaa", template: "FAQ_BOT", isActive: true },
      { id: "old", token: "222:site", template: "SITE_BANNER_ADMIN", isActive: false },
    ]);
    const { gateUrl: gate } = require("@/lib/hostingOps");
    hooks["222:site"] = `${gate().replace(/\/$/, "")}/api/ads/telegram`;
    hooks["333:media"] = "https://some-gate.example.workers.dev/api/media-bot/webhook";
    const { GET } = require("@/app/api/ops/bots-health/route");
    const r: any = await GET({ headers: { get: (h: string) => (h === "authorization" ? "Bearer c" : null) } });
    const templates = r.body.bots.map((b: any) => b.template);
    expect(templates).toContain("SITE_BOT");
    expect(templates).not.toContain("SITE_BANNER_ADMIN");
    const by = Object.fromEntries(r.body.bots.map((b: any) => [b.template, b]));
    expect(by.SITE_BOT.webhookOk).toBe(true);
    expect(by.MEDIA_BOT.webhookOk).toBe(true);
    hooks["333:media"] = "http://some-gate.example/api/media-bot/webhook";   // plain http is never accepted
    const r2: any = await GET({ headers: { get: (h: string) => (h === "authorization" ? "Bearer c" : null) } });
    expect(Object.fromEntries(r2.body.bots.map((b: any) => [b.template, b])).MEDIA_BOT.webhookOk).toBe(false);
  });
});

describe("findSiteBot", () => {
  it("retries after a failed read instead of caching null for a minute", async () => {
    delete process.env.SITE_BOT_TOKEN;
    jest.resetModules();
    const { findSiteBot } = require("@/lib/siteAds");
    db.$executeRawUnsafe.mockRejectedValueOnce(new Error("db down"));
    expect(await findSiteBot()).toBeNull();
    db.$executeRawUnsafe.mockResolvedValue(0);
    db.$queryRaw.mockResolvedValue([{ token: "444:db" }]);
    expect(await findSiteBot()).toEqual({ id: "site", token: "444:db" });
  });
});
