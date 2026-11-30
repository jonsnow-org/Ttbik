import { buildPlan, capPerDomain, cleanEmail, eligible, footer, importContacts, isOptOutReply, parseDraft, parseEmails, sendPlan, validEmail, type Contact, type Mailer } from "@/lib/outreach";

const NOW = new Date("2026-11-30T10:00:00Z");
const c = (email: string, over: Partial<Contact> = {}): Contact => ({ email, name: "", tags: ["free tools", "telegram bots"], optedOut: false, bounced: false, lastContactedAt: null, ...over });
const brief = { project: "أدوات مجانية", link: "https://example.org/free-tools", pitch: "أدوات مجانية في المتصفح", audience: "مهتمون بالأدوات وبوتات تيليجرام", count: 3, language: "ar" };

describe("outreach: who may be written to", () => {
  it("drops invalid, opted-out, bounced, duplicate and recently contacted people", () => {
    const pool = eligible([c("a@x.com"), c("A@x.com"), c("bad"), c("b@x.com", { optedOut: true }), c("d@x.com", { bounced: true }), c("e@x.com", { lastContactedAt: "2026-11-20T00:00:00Z" }), c("f@x.com", { lastContactedAt: "2026-09-01T00:00:00Z" })], NOW);
    expect(pool.map((x) => cleanEmail(x.email))).toEqual(["a@x.com", "f@x.com"]);
    expect(validEmail("a@b.co")).toBe(true);
    expect(validEmail("a@b")).toBe(false);
  });
  it("caps people per company domain, keeping the model's order", () => {
    expect(capPerDomain([{ email: "1@co.com" }, { email: "2@co.com" }, { email: "3@co.com" }, { email: "4@other.com" }]).map((x) => x.email)).toEqual(["1@co.com", "2@co.com", "4@other.com"]);
  });
  it("a chosen address the model invented is dropped: only the owner's own list can be chosen", () => {
    expect(parseEmails('{"emails": ["a@x.com", "ghost@nowhere.com"]}', [c("a@x.com")])).toEqual(["a@x.com"]);
    expect(parseEmails("nothing", [c("a@x.com")])).toEqual([]);
  });
  it("imports only with a stated source and skips bad addresses", async () => {
    const rows: any[] = [];
    const db: any = { async exec(sql: string, ...a: any[]) { if (/^INSERT/.test(sql.trim())) rows.push(a); } };
    await expect(importContacts(db, [{ email: "a@x.com" }], "")).rejects.toThrow("source");
    expect(await importContacts(db, [{ email: "a@x.com", tags: ["bots"] }, { email: "nope" }], "newsletter sign-ups")).toEqual({ added: 1, skipped: 1 });
    expect(rows).toHaveLength(1);
  });
});

describe("outreach: messages", () => {
  it("accepts only the project's own link, adds it when missing, refuses other links and mentions", () => {
    expect(parseDraft('{"subject":"أدوات","body":"جرّب هذه: https://example.org/free-tools"}', brief)).toEqual({ subject: "أدوات", body: "جرّب هذه: https://example.org/free-tools" });
    expect(parseDraft('{"subject":"s","body":"مرحبا"}', brief)!.body).toContain(brief.link);
    expect(parseDraft('{"subject":"s","body":"https://evil.example"}', brief)).toBeNull();
    expect(parseDraft('{"subject":"s","body":"راسل @someone الآن"}', brief)).toBeNull();
  });
  it("every message ends with who writes and how to stop", () => {
    expect(footer("فريق المشاريع")).toContain("إيقاف");
    expect(footer("The team", "en")).toContain("stop");
    expect(isOptOutReply("إيقاف")).toBe(true);
    expect(isOptOutReply("Unsubscribe me")).toBe(true);
    expect(isOptOutReply("شكرًا، مهتم")).toBe(false);
  });
});

describe("outreach: plan, approval, throttled sending", () => {
  const pool = ["a@x.com", "b@y.com", "c@z.com", "d@w.com"].map((e) => c(e, { name: e[0] }));
  const ask = async (system: string, user: string): Promise<string | null> => {
    if (/outreach strategist/.test(system)) return '{"emails": ["a@x.com", "c@z.com", "ghost@q.com"]}';
    return `{"subject": "أدوات قد تعجبك", "body": "مرحبًا، هذه أدوات مفيدة: ${brief.link}"}`;
  };
  it("builds a plan from the model's picks (own list only), one personal draft each, footer included, nothing sent", async () => {
    const plan = await buildPlan(brief, pool, "فريق المشاريع", ask, NOW);
    expect(plan.items.map((i) => i.email)).toEqual(["a@x.com", "c@z.com"]);
    expect(plan.items[0].body).toContain(brief.link);
    expect(plan.items[0].body).toContain("إيقاف");
    expect(plan.approved).toBe(false);
  });
  it("refuses to send an unapproved plan", async () => {
    const plan = await buildPlan(brief, pool, "فريق", ask, NOW);
    await expect(sendPlan(plan, async () => ({ ok: true }), { sentLastHour: 0, sentLastDay: 0 })).rejects.toThrow("approved");
  });
  it("sends an approved plan within the hourly cap and says what is left", async () => {
    const plan = { ...(await buildPlan(brief, pool, "فريق", ask, NOW)), approved: true };
    const sent: string[] = [];
    const mail: Mailer = async (to) => { sent.push(to); return { ok: true }; };
    const r = await sendPlan(plan, mail, { sentLastHour: 19, sentLastDay: 40 });
    expect(sent).toEqual(["a@x.com"]);
    expect(r).toMatchObject({ sent: 1, remaining: 1 });
    expect(r.stopped).toMatch(/cap/);
  });
  it("stops by itself when too many bounce", async () => {
    const big = Array.from({ length: 30 }, (_, i) => c(`u${i}@d${i}.com`));
    const plan = { ...(await buildPlan({ ...brief, count: 30 }, big, "فريق", async (s) => (/outreach strategist/.test(s) ? JSON.stringify({ emails: big.map((x) => x.email) }) : `{"subject":"s","body":"${brief.link}"}`), NOW)), approved: true };
    const r = await sendPlan(plan, async () => ({ ok: false, bounced: true }), { sentLastHour: 0, sentLastDay: 0 });
    expect(r.stopped).toBe("bounce rate too high");
    expect(r.failed).toBeLessThan(30);
  });
});
