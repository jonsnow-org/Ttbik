import { memoryStore, runPromoTick, newTarget, type Target } from "@/lib/promoSupervisor";
import { parsePlan, strategistPrompt, toolProjects, type Strategist } from "@/lib/promoStrategy";

const NOON = new Date("2026-11-25T09:00:00Z");
const ready = (over: Partial<Target> = {}): Target => ({ ...newTarget("-1001", "bot1"), title: "مطورو الويب", type: "supergroup", status: "member", allowLinks: true, enabled: true, ...over });
function fakeApi() {
  const calls: { m: string; p: any }[] = [];
  const handler = (m: string) => async (p: any) => { calls.push({ m, p }); return m === "getChat" ? { id: p.chat_id, type: "supergroup", title: "مطورو الويب", description: "نقاش حول تطوير المواقع" } : m === "getChatMember" ? { status: "member" } : { message_id: 1 }; };
  const api: any = { raw: new Proxy({}, { get: (_t, m: string) => handler(m) }) };
  return { api, calls };
}
async function setup() {
  const store = memoryStore();
  await store.addProject({ title: "بوت الوظائف", link: "https://t.me/JobsBot", pitch: "وظائف يومية", enabled: true });
  await store.addProject({ title: "أداة المطورين", link: "https://t.me/DevToolsBot", pitch: "أدوات للمبرمجين", enabled: true });
  await store.putTarget(ready());
  const { api, calls } = fakeApi();
  return { store, calls, apiFor: async () => ({ api, botUserId: 42 }) };
}
const on = async () => true;

describe("promotion strategist: the model chooses", () => {
  it("parses the model's JSON, with or without text around it; unreadable answers are null", () => {
    expect(parsePlan('{"project_id": 2, "reason": "مبرمجون", "text": "جرّب"}')).toEqual({ projectId: 2, text: "جرّب", reason: "مبرمجون" });
    expect(parsePlan('ها هو الجواب:\n{"project_id": null, "reason": "لا يناسب", "text": ""}')).toEqual({ projectId: null, text: "", reason: "لا يناسب" });
    expect(parsePlan("no json here")).toBeNull();
    expect(parsePlan('{"project_id": "abc"}')).toBeNull();
  });
  it("the prompt carries the group's own description, what was posted there and the whole portfolio, tools included", () => {
    const tools = toolProjects();
    expect(tools.length).toBeGreaterThan(5);
    expect(tools.every((t) => t.id < 0 && t.link.startsWith("http"))).toBe(true);
    const t = ready({ about: "نقاش حول تطوير المواقع" } as Partial<Target>);
    const { system, user } = strategistPrompt([{ id: 1, title: "بوت الوظائف", link: "https://t.me/JobsBot", pitch: "وظائف", enabled: true }, ...tools.slice(0, 2)], t, []);
    expect(user).toContain("نقاش حول تطوير المواقع");
    expect(user).toContain("بوت الوظائف");
    expect(user).toContain(String(tools[0].id));
    expect(system).toMatch(/project_id null/);
    expect(system).toMatch(/no promises of profit/);
    expect(user).toMatch(/شام برو/);
    expect(user).toMatch(/نوفا/);
    const withInstr = strategistPrompt([{ id: 1, title: "بوت الوظائف", link: "https://t.me/JobsBot", pitch: "وظائف", enabled: true }], t, [], "نبرة هادئة بلا وعود ربح");
    expect(withInstr.system).toMatch(/Follow the owner's instructions/);
    expect(withInstr.user).toMatch(/نبرة هادئة بلا وعود ربح/);
  });
  it("posts the project the model chose, not the next one in a rotation", async () => {
    const s = await setup();
    const strategist: Strategist = async ({ portfolio }) => { const p = portfolio.find((x) => x.link.includes("DevToolsBot"))!; return { projectId: p.id, reason: "مبرمجون", text: `أداة تهمّ المطورين: ${p.link}` }; };
    const r = await runPromoTick({ store: s.store, now: NOON, on, apiFor: s.apiFor, strategist, random: () => 0 });
    expect(r.result).toBe("sent");
    const sent = s.calls.find((c) => c.m === "sendMessage")!;
    expect(sent.p.text).toContain("DevToolsBot");
    expect(s.store._logs.find((l) => l.status === "sent")!.composer).toBe("strategist");
  });
  it("a project that does not fit is a skip: nothing is sent and the group is looked at again later", async () => {
    const s = await setup();
    const r = await runPromoTick({ store: s.store, now: NOON, on, apiFor: s.apiFor, strategist: async () => ({ projectId: null, reason: "لا شيء يناسب", text: "" }), random: () => 0 });
    expect(r.result).toBe("idle");
    expect(s.calls.some((c) => c.m === "sendMessage")).toBe(false);
    expect(s.store._logs.some((l) => l.status === "skip" && /no fit/.test(l.note))).toBe(true);
    expect(Date.parse((await s.store.target("-1001"))!.nextAt!)).toBeGreaterThan(NOON.getTime());
  });
  it("the safety checks still apply to the model's text: another link is refused, and the rotation (not the model's post) takes over", async () => {
    const s = await setup();
    const bad: Strategist = async ({ portfolio }) => ({ projectId: portfolio[0].id, reason: "x", text: `${portfolio[0].link} و https://evil.example` });
    const r = await runPromoTick({ store: s.store, now: NOON, on, apiFor: s.apiFor, strategist: bad, compose: null, random: () => 0 });
    expect(r.result).toBe("sent");
    expect(s.calls.find((c) => c.m === "sendMessage")!.p.text).not.toContain("evil.example");
    expect(s.store._logs.find((l) => l.status === "sent")!.composer).not.toBe("strategist");
  });
  it("when the model does not answer, the plain rotation posts as before", async () => {
    const s = await setup();
    const r = await runPromoTick({ store: s.store, now: NOON, on, apiFor: s.apiFor, strategist: async () => null, compose: null, random: () => 0 });
    expect(r.result).toBe("sent");
  });
});
