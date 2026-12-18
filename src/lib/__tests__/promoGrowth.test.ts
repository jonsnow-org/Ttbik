import { growthItems, mergePortfolio } from "@/lib/promoKnowledge";
import { performanceSummary, strategistPrompt } from "@/lib/promoStrategy";

describe("promotion: Mini Apps and advertiser offers", () => {
  it("growth items are real links with an audience, never Sham Pro / Qalam / Nova / Sham 1", () => {
    const g = growthItems();
    expect(g.length).toBeGreaterThanOrEqual(6);
    for (const x of g) {
      expect(x.link).toMatch(/^https:\/\//);
      expect(x.pitch).toMatch(/^لمن:/);
      expect(x.title + x.pitch + x.link).not.toMatch(/sham ?pro|شام برو|qalam|nova|نوفا/i);
    }
    expect(g.some((x) => /\/advertise$/.test(x.link))).toBe(true);
  });
  it("the portfolio carries them right after the owner's own projects", () => {
    const all = mergePortfolio([{ id: 1, title: "Mine", link: "https://example.com/mine", pitch: "", enabled: true }]);
    expect(all[0].id).toBe(1);
    expect(all.slice(1, 4).every((p) => p.id <= -300)).toBe(true);
  });
  it("click results reach the strategist, best first, with this group's share", () => {
    const portfolio = [{ id: -300, title: "Ads", link: "https://x/a", pitch: "", enabled: true }, { id: -301, title: "Jobs", link: "https://x/j", pitch: "", enabled: true }];
    const perf = performanceSummary([
      { projectId: -300, chatId: "g1", clicks: 1 }, { projectId: -301, chatId: "g1", clicks: 9 }, { projectId: -301, chatId: "g2", clicks: 3 }, { projectId: 999, chatId: "g1", clicks: 50 },
    ], "g1", portfolio);
    expect(perf.split("\n")[0]).toContain("-301 | Jobs | 2 posts, 12 clicks, 9 in this group");
    expect(perf).not.toContain("999");
    const { user } = strategistPrompt(portfolio, { chatId: "g1", title: "G" } as never, [], "", perf);
    expect(user).toContain("Results of earlier tracked posts");
  });
});
