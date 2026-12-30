import { discoverOwnBots } from "@/lib/promoDiscover";
import type { Project, Store } from "@/lib/promoSupervisor";

function store(projects: Project[] = []) {
  const state: Record<string, string> = {};
  return {
    state,
    s: {
      getState: async (k: string) => state[k] || "",
      setState: async (k: string, v: string) => { state[k] = v; },
      projects: async () => projects,
      addProject: async (p: Omit<Project, "id">) => { const x = { ...p, id: projects.length + 1 }; projects.push(x); return x; },
    } as unknown as Store,
  };
}
const faces: Record<string, { username: string; name: string; description: string }> = {
  t1: { username: "Slaselbot", name: "سلاسل", description: "تابع عاداتك كل يوم." },
  t2: { username: "medbot", name: "عيادة", description: "استشارات" },
  t3: { username: "quietbot", name: "صامت", description: "" },
  t4: { username: "otherbot", name: "غيرنا", description: "بوت شخص آخر" },
  t5: { username: "Fadaabot", name: "فضاء", description: "أخبار الفضاء" },
};
const bots = async () => [
  { template: "STREAK_BOT", ownerId: "me", token: "t1" },
  { template: "MEDICAL_BOT", ownerId: "me", token: "t2" },
  { template: "CONFESSION_BOT", ownerId: "me", token: "t3" },
  { template: "STREAK_BOT", ownerId: "someone", token: "t4" },
  { template: "FADAA_BOT", ownerId: "me", token: "t5" },
];
const deps = { bots, face: async (t: string) => faces[t], isOwner: (id: string) => id === "me" };

describe("the supervisor finds the owner's bots", () => {
  const t0 = new Date("2026-12-29T12:00:00Z");
  it("adds only the owner's promotable bots that describe themselves, once", async () => {
    const list: Project[] = [{ id: 9, title: "فضاء", link: "https://t.me/Fadaabot", pitch: "", enabled: true }];
    const { s } = store(list);
    expect((await discoverOwnBots(s, t0, deps)).map((p) => p.link)).toEqual(["https://t.me/Slaselbot"]);
    expect(await discoverOwnBots(s, new Date(t0.getTime() + 3600_000), deps)).toEqual([]);      // not again the same day
    list.splice(0, list.length);                                                                  // the owner removes them all
    expect((await discoverOwnBots(s, new Date(t0.getTime() + 25 * 3600_000), deps)).map((p) => p.link)).toEqual(["https://t.me/Fadaabot"]);
  });
});

describe("the retired name leaves the bot's public profile", () => {
  it("changes only the name and writes only what changed", async () => {
    const { renameRetired, withoutNova } = await import("@/lib/promoDiscover");
    expect(withoutNova("NOVA AI: مساعدك الذكي")).toBe("SHAM AI: مساعدك الذكي");
    const written: string[] = [];
    const api = {
      getMyShortDescription: async () => ({ short_description: "NOVA AI: (قيد التطوير)مساعدك الذكي" }),
      getMyDescription: async () => ({ description: "مساعد شام" }),
      setMyShortDescription: async (t: string) => written.push(`short:${t}`),
      setMyDescription: async (t: string) => written.push(`long:${t}`),
    };
    expect(await renameRetired(api)).toBe(true);
    expect(written).toEqual(["short:SHAM AI: (قيد التطوير)مساعدك الذكي"]);
  });
});
