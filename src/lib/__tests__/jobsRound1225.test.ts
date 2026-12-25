// Jobs & store bot (@Saragptbotbot) round of 2026-12-25: callback_data that always fits Telegram's 64 bytes, Telegram handles
// validated before they become URL buttons, Mini App job posts moderated like the chat's, jobs that can be closed, the jobs tab
// listing the newest jobs for an empty word with a server-side next offset, and the Mini App labels that showed raw/undefined values.
import fs from "fs";
import path from "path";

type Row = Record<string, any>;
const jobs = new Map<string, Row>();
let promoted: string[] = [];
function matches(row: Row, where: any): boolean {
  if (!where) return true;
  return Object.entries(where).every(([k, cond]: [string, any]) => {
    if (k === "OR") return (cond as any[]).some((c) => matches(row, c));
    const v = row[k];
    if (cond && typeof cond === "object" && !(cond instanceof Date)) {
      if ("in" in cond && !cond.in.includes(v)) return false;
      if ("notIn" in cond && cond.notIn.includes(v)) return false;
      if ("gte" in cond && !(v >= cond.gte)) return false;
      if ("contains" in cond && !String(v || "").toLowerCase().includes(String(cond.contains).toLowerCase())) return false;
      return true;
    }
    return v === cond;
  });
}
const sorted = (where: any) => [...jobs.values()].filter((r) => matches(r, where)).sort((a, b) => b.created_at - a.created_at);
const db: any = {
  jobsBlock: { findMany: jest.fn(async () => []) },
  jobsProfile: { findUnique: jest.fn(async ({ where }: any) => ({ userId: where.userId, roleType: "EMPLOYER" })) },
  jobPosting: {
    findMany: jest.fn(async ({ where, skip = 0, take }: any = {}) => sorted(where).slice(skip, take ? skip + take : undefined).map((r) => ({ ...r }))),
    count: jest.fn(async ({ where }: any = {}) => sorted(where).length),
    create: jest.fn(async ({ data }: any) => { const r = { id: `job-${jobs.size + 1}`, status: "OPEN", created_at: new Date(), ...data }; jobs.set(r.id, r); return { ...r }; }),
    updateMany: jest.fn(async ({ where, data }: any) => { const rs = [...jobs.values()].filter((r) => matches(r, where)); rs.forEach((r) => Object.assign(r, data)); return { count: rs.length }; }),
  },
  $queryRaw: jest.fn(async () => []), $executeRaw: jest.fn(async () => 0),
};
jest.mock("@/lib/prisma", () => ({ prisma: db }));
jest.mock("@/lib/promote", () => ({ promotedIds: jest.fn(async () => promoted) }));
jest.mock("@/lib/autoApprove/audit", () => ({ logDecision: jest.fn(async () => undefined) }));

import { CALLBACK_DATA_MAX_BYTES, fitsCallbackData, legacyMoreCallback, moreCallbackFor } from "@/lib/jobs/callbackData";
import { closeJobPostingCore, contactUrlOf, createJobPostingCore, isValidTelegramHandle, normalizeTelegramHandle, searchJobPostings, validateProfile } from "@/lib/jobs/core";

const job = (id: string, title: string, minutesAgo: number, extra: Row = {}) =>
  jobs.set(id, { id, posterId: "p1", title, keywords: title, status: "OPEN", workersCount: 1, governorate: "دمشق", city: "دمشق", description: null, contactMethod: "TELEGRAM", contactValue: "boss_shop", created_at: new Date(Date.now() - minutesAgo * 60_000), ...extra });

beforeEach(() => { jobs.clear(); promoted = []; });

describe("«➡️ 5 نتائج أخرى» callback_data", () => {
  it("keeps a short query in the button (old format, still parsed for buttons already sent)", () => {
    const cb = moreCallbackFor({ kind: "posting", q: "driver" }, 5);
    expect(cb).toEqual({ data: "jmore|posting|driver|5", needsStore: false });
  });
  it("never exceeds 64 bytes, even for long Arabic category + region", () => {
    const queries = [
      { kind: "professional" as const, q: "فني تكييف وتبريد", region: "ريف دمشق" },
      { kind: "posting" as const, q: "محاسب خبرة خمس سنوات" },
      { kind: "listing" as const, q: "هاتف سامسونج جديد" },
      { kind: "wanted" as const, q: "غسالة أوتوماتيك مستعملة" },
    ];
    for (const q of queries) {
      expect(fitsCallbackData(legacyMoreCallback(q, 5))).toBe(false); // the old button would have failed the whole message
      for (const off of [5, 10, 995, 123456]) {
        const cb = moreCallbackFor(q, off);
        expect(Buffer.byteLength(cb.data, "utf8")).toBeLessThanOrEqual(CALLBACK_DATA_MAX_BYTES);
        expect(cb).toEqual({ data: `jmore|p|${off}`, needsStore: true });
      }
    }
  });
});

describe("Telegram contact handles", () => {
  it("accepts real usernames and strips @ or a t.me link", () => {
    expect(normalizeTelegramHandle(" @ali_shop ")).toBe("ali_shop");
    expect(normalizeTelegramHandle("https://t.me/ali_shop")).toBe("ali_shop");
    expect(isValidTelegramHandle("ali_shop")).toBe(true);
    for (const bad of ["علي", "ali shop", "ab12", "1abcde", "a".repeat(33), ""]) expect(isValidTelegramHandle(bad)).toBe(false);
  });
  it("makes no URL for a handle Telegram would refuse (it would fail the whole message)", () => {
    expect(contactUrlOf({ contactMethod: "TELEGRAM", contactValue: "useller" })).toBe("https://t.me/useller");
    expect(contactUrlOf({ contactMethod: "TELEGRAM", contactValue: "محمد علي" })).toBeNull();
    expect(contactUrlOf({ contactMethod: "WHATSAPP", contactValue: "+963 900 000" })).toBe("https://wa.me/963900000");
    expect(contactUrlOf({ contactMethod: "WHATSAPP", contactValue: "لا يوجد" })).toBeNull();
  });
  it("refuses a bad handle on the profile form with a clear Arabic error", () => {
    const base = { name: "سامي", age: 25, country: "سوريا", governorate: "حلب", city: "حلب", contactMethod: "TELEGRAM", roleType: "TRADER" };
    const bad = validateProfile({ ...base, contactValue: "سامي حلب" });
    expect(bad.ok).toBe(false);
    if (!bad.ok) expect(bad.error).toContain("معرّف تلجرام غير صالح");
    expect(validateProfile({ ...base, contactValue: "@sami_sy" })).toMatchObject({ ok: true, data: { contactValue: "sami_sy" } });
  });
});

describe("Mini App job posts and closing", () => {
  const post = { title: "سائق توصيل", keywords: "سائق، توصيل", governorate: "دمشق", city: "دمشق", contactMethod: "TELEGRAM", contactValue: "@boss_shop" };
  it("runs the chat's moderation: duplicates of an open post are refused, workers are capped at 1000", async () => {
    const first = await createJobPostingCore("p1", { ...post, workersCount: "50000" });
    expect(first.ok).toBe(true);
    expect(jobs.get((first as any).id)?.workersCount).toBe(1000);
    const dup = await createJobPostingCore("p1", { ...post, workersCount: "2" });
    expect(dup.ok).toBe(false);
    if (!dup.ok) expect(dup.error).toContain("نشرت هذه الوظيفة نفسها");
  });
  it("refuses a bad Telegram handle before anything is saved", async () => {
    const r = await createJobPostingCore("p1", { ...post, contactValue: "مكتب التوظيف" });
    expect(r.ok).toBe(false);
    expect(jobs.size).toBe(0);
  });
  it("lets only the poster close an open job, and search then leaves it out", async () => {
    job("j1", "سائق", 1);
    expect(await closeJobPostingCore("someone-else", "j1")).toMatchObject({ ok: false });
    expect(await closeJobPostingCore("p1", "j1")).toEqual({ ok: true });
    expect(jobs.get("j1")?.status).toBe("FILLED");
    expect(await closeJobPostingCore("p1", "j1")).toMatchObject({ ok: false });
    expect((await searchJobPostings("viewer", "سائق", 0)).rows).toHaveLength(0);
  });
});

describe("jobs tab search", () => {
  it("lists the newest open jobs when the word is empty", async () => {
    job("a", "محاسب", 3); job("b", "طباخ", 1); job("c", "نجار", 2, { status: "FILLED" });
    const r = await searchJobPostings("viewer", "", 0);
    expect(r.rows.map((x) => x.id)).toEqual(["b", "a"]);
  });
  it("returns a next offset that counts regular rows only, and later pages never repeat a promoted job", async () => {
    for (let i = 0; i < 6; i++) job(`r${i}`, `عامل ${i}`, i + 1);
    promoted = ["r5"]; // the oldest job is promoted: it leads page one
    const p1 = await searchJobPostings("viewer", "", 0, 3);
    expect(p1.rows.map((x) => x.id)).toEqual(["r5", "r0", "r1", "r2"]); // page one is not cut short
    expect(p1.nextOffset).toBe(3);
    const p2 = await searchJobPostings("viewer", "", p1.nextOffset, 3);
    expect(p2.rows.map((x) => x.id)).toEqual(["r3", "r4"]); // r5 is not shown twice, nothing skipped
  });
});

describe("Mini App labels", () => {
  const dir = path.join(__dirname, "..", "..", "app", "bot-app", "[botId]");
  const work = fs.readFileSync(path.join(dir, "JobsWork.tsx"), "utf8");
  const store = fs.readFileSync(path.join(dir, "JobsStore.tsx"), "utf8");
  it("shows «نشطة»/«مغلقة» for a job's status, never the raw OPEN", () => {
    expect(work).toContain('status === "OPEN" ? "نشطة" : status === "FILLED" ? "مغلقة"');
    expect(work).toContain("{jobStatusLabel(j.status)}");
    expect(work).not.toContain('j.status === "ACTIVE"');
  });
  it("reads the shop's item count from `items` (the server's field), not the missing `count`", () => {
    expect(store).toContain("shopItemCount(s)} منتج");
    expect(store).not.toContain("sub={`${s.count} منتج"); // «متجري» (my_shop) does send `count`, the shops list does not
  });
  it("no longer promises a notification that is never sent", () => {
    expect(work).not.toContain("ويُشعَر الباحثون المطابقون");
  });
});
