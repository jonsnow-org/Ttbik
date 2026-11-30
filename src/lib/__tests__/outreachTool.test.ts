import { outreachConfirmSummary, outreachDo, showPlan } from "@/lib/outreachTool";
import * as connectors from "@/lib/coderConnectors";
import type { Plan } from "@/lib/outreach";

const plan: Plan = { id: "p1", brief: { project: "Zenobia tools", link: "https://x.io", pitch: "free tools", audience: "makers", count: 2 }, items: [{ email: "hello@site.com", name: "Site", subject: "أدوات مجانية", body: "مرحبا" }], createdAt: "2026-11-30T00:00:00Z", approved: false };

function fakeDb(planRow?: { plan: Plan; sent: boolean }) {
  const log: string[] = [];
  return {
    log,
    exec: async (sql: string, ...p: unknown[]) => { log.push(sql.slice(0, 40) + "|" + p.join(",")); },
    query: async (sql: string) => (/FROM outreach_plans/.test(sql) ? (planRow ? [planRow] : []) : /count\(\*\)/.test(sql) ? [{ n: "0" }] : []),
  } as never;
}

describe("outreach tool", () => {
  afterEach(() => jest.restoreAllMocks());
  it("shows the whole plan and the caps before anything is sent", () => {
    const t = showPlan(plan);
    expect(t).toContain("hello@site.com");
    expect(t).toContain("nothing sent yet");
    expect(t).toContain("plan_id=p1");
  });
  it("the confirm card lists the stored plan; an unknown id says so", async () => {
    expect(await outreachConfirmSummary({ action: "send", plan_id: "p1" }, fakeDb({ plan, sent: false }))).toContain("hello@site.com");
    expect(await outreachConfirmSummary({ action: "send", plan_id: "zz" }, fakeDb())).toContain("no stored plan");
    expect(await outreachConfirmSummary({ action: "prepare" }, fakeDb())).toBe("");
  });
  it("without a linked Gmail it asks the owner to link it and does nothing else", async () => {
    jest.spyOn(connectors, "connectorToken").mockResolvedValue(null);
    const db = fakeDb();
    const out = await outreachDo({ action: "prepare", project: "p", pitch: "q" }, { chatId: 1, db, ask: async () => null, search: async () => [], read: async () => ({ ok: false, text: "", url: "" }) });
    expect(out).toMatch(/Gmail is not linked/);
  });
  it("send refuses an unknown or already sent plan", async () => {
    jest.spyOn(connectors, "connectorToken").mockResolvedValue({ access: "tok" } as never);
    const f = jest.fn().mockResolvedValue({ ok: true, json: async () => ({ email: "me@x.com" }) }) as unknown as typeof fetch;
    expect(await outreachDo({ action: "send", plan_id: "nope" }, { chatId: 1, db: fakeDb(), ask: async () => null, search: async () => [], read: async () => ({ ok: false, text: "", url: "" }), fetchImpl: f })).toMatch(/no such plan/);
    expect(await outreachDo({ action: "send", plan_id: "p1" }, { chatId: 1, db: fakeDb({ plan, sent: true }), ask: async () => null, search: async () => [], read: async () => ({ ok: false, text: "", url: "" }), fetchImpl: f })).toMatch(/already sent/);
  });
});
