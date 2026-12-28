// Owner 2026-12-25: the coin platform, Zenobia and Athar had no users and Google had no page about them. These tests keep their
// indexable Arabic pages honest (no promise of profit), listed in the sitemap, and out of the channel's bot rotation (they already
// have their own fixed posts there).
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
      expect(b.href).toMatch(/^https:\/\/t\.me\/(PalmyraLaunchBot|Zenobia_Palmyrabot|AtharDaysBot)$/);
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
