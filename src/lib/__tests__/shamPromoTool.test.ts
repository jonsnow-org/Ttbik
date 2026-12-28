import { shamPromo, NEVER_PROMOTE } from "@/lib/shamPromoTool";
import { memoryStore, LIMITS, dedupFor, pickProject, type Project } from "@/lib/promoSupervisor";

const P = (id: number, title: string, link = `https://t.me/b${id}_bot`): Project => ({ id, title, link, pitch: "", enabled: true });

describe("shamPromo", () => {
  it("is the owner's tool", async () => { expect(await shamPromo(false, { action: "status" })).toMatch(/owner/); });
  it("sync adds ordinary projects and never Athar / ads / medical / dating", async () => {
    const store = memoryStore();
    const source = async () => [P(1, "سلاسل يومية"), P(2, "أثر · Athar"), P(3, "بوت سوق الإعلان والربح"), P(4, "بوت طبي"), P(5, "تعارف ودردشة وزواج شرعي"), P(6, "فضاء")];
    const r = JSON.parse(await shamPromo(true, { action: "sync" }, { store, source }));
    expect(r.added).toEqual(["سلاسل يومية", "فضاء"]);
    expect(r.skipped_by_rule.length).toBe(4);
    const again = JSON.parse(await shamPromo(true, { action: "sync" }, { store, source }));
    expect(again.added).toEqual([]);
  });
  it("post needs a chat and refuses a forbidden project", async () => {
    const store = memoryStore();
    await store.addProject({ title: "أثر · Athar", link: "https://t.me/AtharDaysBot", pitch: "", enabled: true });
    expect(await shamPromo(true, { action: "post" }, { store })).toMatch(/chat_id/);
    expect(await shamPromo(true, { action: "post", chat_id: "1", project_id: 1 }, { store })).toMatch(/never promoted/);
  });
  it("post goes through the supervisor with the sham_v2 model", async () => {
    const store = memoryStore();
    await store.addProject({ title: "فضاء", link: "https://t.me/spacearabicbot", pitch: "", enabled: true });
    let seen: any = null;
    const post = (async (d: any) => { seen = d; return { result: "sent" }; }) as any;
    const r = JSON.parse(await shamPromo(true, { action: "post", chat_id: "-100" }, { store, post }));
    expect(r.result).toBe("sent"); expect(seen.model).toBe("sham_v2"); expect(seen.chatId).toBe("-100");
  });
  it("status lists projects and groups", async () => {
    const store = memoryStore();
    await store.addProject({ title: "فضاء", link: "https://t.me/spacearabicbot", pitch: "", enabled: true });
    const r = JSON.parse(await shamPromo(true, { action: "status" }, { store }));
    expect(r.projects[0].last_posted).toBe("never"); expect(r.window_days).toBe(14);
  });
  it("Sham Pro waits 14 days before repeating a project in one group", () => {
    expect(dedupFor("sham_v2")).toBe(14); expect(dedupFor("coder")).toBe(LIMITS.dedupDays);
    const now = new Date("2026-12-23T12:00:00Z");
    const logs = [{ at: "2026-12-12T12:00:00Z", chatId: "g", projectId: 1, status: "sent" as const, text: "x", note: "", composer: "", hash: "h" }];
    expect(pickProject([P(1, "a")], "g", logs, now, 14)).toBeNull();
    expect(pickProject([P(1, "a")], "g", logs, now, 7)?.id).toBe(1);
  });
  it("rule regex", () => { expect(NEVER_PROMOTE.test("Zenobia")).toBe(false); });
});
