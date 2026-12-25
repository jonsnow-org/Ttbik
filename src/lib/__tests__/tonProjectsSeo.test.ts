// Owner 2026-12-25: the coin platform, Zenobia and Athar had no users and Google had no page about them. These tests keep their
// indexable Arabic pages honest (no promise of profit), listed in the sitemap, and out of the channel's bot rotation (they already
// have their own fixed posts there), and keep the Arabic page's bot link opening the platform bot in Arabic.
jest.mock("@/lib/hostingPanel", () => ({ handlePlatformCallback: jest.fn(), platformKeyboard: jest.fn(), platformText: jest.fn() }));
jest.mock("@/lib/hostingOps", () => ({ HOSTING: { gateUrl: "https://gate.example" } }));

import fs from "fs";
import path from "path";
import { BOT_LANDINGS, TON_PROJECT_SLUGS } from "@/lib/botLanding";
import { hasEarningsClaim } from "@/lib/publicChannelPolicy";
import { LIVE_BOTS } from "@/lib/liveBots";

const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

describe("TON project landing pages", () => {
  const pages = BOT_LANDINGS.filter((b) => TON_PROJECT_SLUGS.has(b.slug));

  it("there is one page for each project", () => {
    expect(pages.map((b) => b.slug).sort()).toEqual(["athar", "palmyra-launch", "zenobia"]);
  });

  it("every page carries its risk line and makes no earnings claim", () => {
    for (const b of pages) {
      expect(b.note).toBeTruthy();
      const text = [b.h1, b.summary, b.note, ...b.features, ...b.steps, ...b.faq.flatMap((f) => [f.q, f.a])].join("\n");
      expect(hasEarningsClaim(text)).toBe(false);
    }
  });

  it("links only to the projects' own bots and to our own pages", () => {
    for (const b of pages) {
      expect(b.href).toMatch(/^https:\/\/t\.me\/(PalmyraLaunchBot|Zenobia_Palmyrabot|AtharDaysBot)(\?start=ar)?$/);
      for (const x of b.extra || []) expect(x.href).toMatch(/^(\/zenobia\/|https:\/\/t\.me\/Zenobiaton$)/);
    }
  });

  it("the sitemap lists the platform's public pages beside the bot pages", () => {
    const s = rd("../../app/sitemap.ts");
    for (const p of ["coins", "create", "hall", "silk"]) expect(s).toContain(`/zenobia/${p}.html`);
    expect(s).toContain("...BOT_LANDINGS.map");
  });

  it("the channel's bot rotation leaves them out (their own project posts already run)", () => {
    expect(rd("../channelPool.ts")).toContain("!TON_PROJECT_SLUGS.has(b.slug)");
  });

  it("the site's bot list and the Mini Apps' house slots include the three bots, without a /start payload", () => {
    const hrefs = LIVE_BOTS.map((b) => b.href as string);
    for (const u of ["https://t.me/AtharDaysBot", "https://t.me/PalmyraLaunchBot", "https://t.me/Zenobia_Palmyrabot"]) expect(hrefs).toContain(u);
    for (const h of hrefs) expect(h).not.toContain("?start=");
  });
});

describe("the platform bot's /start ar", () => {
  const run = async (text: string, language_code = "en") => {
    const { handlePlatformBotUpdate } = await import("@/lib/platformBotLogic");
    const sent: string[] = [];
    const bot = { api: { sendMessage: jest.fn(async (_c: number, t: string) => { sent.push(t); }), setChatMenuButton: jest.fn(async () => true) } };
    await handlePlatformBotUpdate(bot as never, { ownerId: "1" } as never, { message: { chat: { id: 5 }, from: { id: 5, language_code }, text } });
    return sent[0] || "";
  };
  it("opens in Arabic", async () => {
    expect(await run("/start ar")).toContain("تدمر لانش");
  });
  it("keeps English for a plain /start", async () => {
    expect(await run("/start")).toMatch(/^🪙 Palmyra Launch\nLaunch/);
  });
});
