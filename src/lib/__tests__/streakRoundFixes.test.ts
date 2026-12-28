// STREAK_BOT round 2026-12-25: ended chains show 0, reminders only for chains still savable today, menu presses never
// become a memorial's name, group khatma boards only for group members (and without the group's chat id), broadcasts
// only to this bot's own people.
import { NextRequest } from "next/server";

const users = new Map<string, any>();
const entries: any[] = [];
const visits: { botId: string; tgUserId: string }[] = [];
jest.mock("@/lib/prisma", () => ({
  prisma: {
    streakUser: {
      upsert: jest.fn(async ({ where, create }: any) => {
        if (!users.has(where.id)) users.set(where.id, { isBanned: false, mutedUntil: null, pendingAction: null, ...create });
        return { ...users.get(where.id) };
      }),
      update: jest.fn(async ({ where, data }: any) => { const u = users.get(where.id); if (u) Object.assign(u, data); return { ...u }; }),
      findUnique: jest.fn(async ({ where }: any) => (users.has(where.id) ? { ...users.get(where.id), streaks: entries.filter((e) => e.userId === where.id) } : null)),
      findMany: jest.fn(async ({ where, include }: any) => [...users.values()].filter((u) => (!where?.botId || u.botId === where.botId) && (!where?.id?.in || where.id.in.includes(u.id))).map((u) => (include?.streaks ? { ...u, streaks: entries.filter((e) => e.userId === u.id) } : { id: u.id }))),
    },
    streakEntry: {
      findMany: jest.fn(async ({ where }: any) => entries.filter((e) => e.userId === where.userId)),
    },
    botVisit: {
      findMany: jest.fn(async ({ where }: any) => visits.filter((v) => v.botId === where.botId).map((v) => ({ tgUserId: v.tgUserId }))),
      upsert: jest.fn(async () => ({})),
    },
    bot: { findMany: jest.fn(async () => [{ id: "bot-s", token: "1:tok" }]) },
    $queryRaw: jest.fn(async () => []),
    $executeRaw: jest.fn(async () => 0),
  },
}));
jest.mock("@/lib/builderOwnerBot", () => ({ botAppUrl: () => "https://example.test/app", setBotAppMenu: jest.fn(async () => true) }));
jest.mock("@/lib/platformPoints", () => ({ earnPoints: jest.fn(async () => null) }));
const consumeKhatmaText = jest.fn(async () => true);
const khatmaForApp = jest.fn();
jest.mock("@/lib/khatma/khatma", () => {
  const actual = jest.requireActual("@/lib/khatma/khatma");
  return {
    ...actual,
    consumeKhatmaText: (...a: any[]) => (consumeKhatmaText as any)(...a),
    khatmaForApp: (...a: any[]) => (khatmaForApp as any)(...a),
    khatmaView: jest.fn(async (k: any) => ({ id: String(k.id), kind: k.kind, title: k.title, dedication: null, round: 1, completedRounds: 0, slug: k.slug, chatId: k.chat_id, board: [{ juz: 1, done: false, userId: "9", userName: "أحمد" }], sponsor: null })),
  };
});
const api = {
  getMe: jest.fn(async () => ({ username: "Slaselbot" })),
  getChatMember: jest.fn(async (): Promise<any> => ({ status: "left" })),
  sendMessage: jest.fn(async () => ({})),
};
jest.mock("grammy", () => {
  const actual = jest.requireActual("grammy");
  return { ...actual, Bot: jest.fn().mockImplementation(() => ({ api })) };
});

import { aliveStreak, streaksAtRisk, isMainMenuLabel, handleStreakBotUpdate, todayKey, yesterdayKey } from "@/lib/streakBotLogic";
import { handleStreakAppAction } from "@/lib/botApp/streakApp";

const daysAgo = (n: number) => { const d = new Date(); d.setUTCDate(d.getUTCDate() - n); return d.toISOString().slice(0, 10); };
const botRow: any = { id: "bot-s", token: "1:tok", template: "STREAK_BOT", requiredChannel: null };
const sentTo = (calls: any[]) => calls.map((c) => ({ chatId: c[0], text: c[1] }));

beforeEach(() => {
  users.clear(); entries.length = 0; visits.length = 0;
  jest.clearAllMocks();
});

describe("alive rule", () => {
  it("shows the stored streak only while the last check-in is today or yesterday", () => {
    expect(aliveStreak({ currentStreak: 7, lastCheckInDate: todayKey() })).toBe(7);
    expect(aliveStreak({ currentStreak: 7, lastCheckInDate: yesterdayKey() })).toBe(7);
    expect(aliveStreak({ currentStreak: 7, lastCheckInDate: daysAgo(2) })).toBe(0);
    expect(aliveStreak({ currentStreak: 7, lastCheckInDate: null })).toBe(0);
  });
  it("reminds only chains that are still savable today", () => {
    const rows = [
      { category: "fasting", currentStreak: 5, lastCheckInDate: yesterdayKey() }, // at risk → remind
      { category: "prayer", currentStreak: 9, lastCheckInDate: daysAgo(3) }, // already ended → no reminder
      { category: "reading", currentStreak: 2, lastCheckInDate: todayKey() }, // done today
      { category: "exercise", currentStreak: 0, lastCheckInDate: yesterdayKey() },
    ];
    expect(streaksAtRisk(rows).map((r) => r.category)).toEqual(["fasting"]);
  });
});

describe("streak-reminders cron", () => {
  it("messages only users with a chain alive since yesterday, with the quiz title", async () => {
    process.env.CRON_SECRET = "s3";
    users.set("1", { id: "1", botId: "bot-s", isBanned: false, mutedUntil: null });
    users.set("2", { id: "2", botId: "bot-s", isBanned: false, mutedUntil: null });
    visits.push({ botId: "bot-s", tgUserId: "1" }, { botId: "bot-s", tgUserId: "2" });
    entries.push({ userId: "1", category: "quiz", currentStreak: 4, lastCheckInDate: yesterdayKey() });
    entries.push({ userId: "2", category: "fasting", currentStreak: 30, lastCheckInDate: daysAgo(5) });
    const bodies: any[] = [];
    const realFetch = global.fetch;
    (global as any).fetch = jest.fn(async (_u: string, init: any) => { bodies.push(JSON.parse(init.body)); return { json: async () => ({ ok: true }) }; });
    try {
      const { GET } = await import("@/app/api/cron/streak-reminders/route");
      const res = await GET(new NextRequest("http://x/api/cron/streak-reminders", { headers: { authorization: "Bearer s3" } }));
      expect(await res.json()).toMatchObject({ ok: true, candidates: 1, sent: 1 });
      expect(bodies).toHaveLength(1);
      expect(bodies[0].chat_id).toBe(1);
      expect(bodies[0].text).toContain("🧠 سؤال اليوم: 🔥 4 يوم");
    } finally {
      (global as any).fetch = realFetch;
    }
  });
});

describe("memorial name step", () => {
  it("every main-menu label is recognised", () => {
    for (const t of ["🌙 الصيام", "🌙 بطاقة اليوم", "🧩 لوحة سلاسلي", "📊 كل سلاسلي", "ℹ️ معلومات"]) expect(isMainMenuLabel(t)).toBe(true);
    expect(isMainMenuLabel("والدي رحمه الله")).toBe(false);
  });
  it("a menu press while the bot waits for the memorial name is a menu press, not the name", async () => {
    users.set("50", { id: "50", botId: "bot-s", isBanned: false, mutedUntil: null, pendingAction: { mode: "khatma_name" } });
    await handleStreakBotUpdate({ api } as any, botRow, { message: { from: { id: 50 }, chat: { id: 50, type: "private" }, text: "📊 كل سلاسلي" } });
    expect(consumeKhatmaText).not.toHaveBeenCalled();
    expect(users.get("50").pendingAction).toBeNull();
    expect(sentTo(api.sendMessage.mock.calls).at(-1)?.text).toContain("لم تبدأ أي سلسلة");
  });
  it("a real name still goes to the memorial order", async () => {
    users.set("51", { id: "51", botId: "bot-s", isBanned: false, mutedUntil: null, pendingAction: { mode: "khatma_name" } });
    await handleStreakBotUpdate({ api } as any, botRow, { message: { from: { id: 51 }, chat: { id: 51, type: "private" }, text: "والدي رحمه الله" } });
    expect(consumeKhatmaText).toHaveBeenCalledTimes(1);
  });
  it("«كل سلاسلي» shows 0 for an ended chain", async () => {
    users.set("52", { id: "52", botId: "bot-s", isBanned: false, mutedUntil: null, pendingAction: null });
    entries.push({ userId: "52", category: "prayer", currentStreak: 12, longestStreak: 12, lastCheckInDate: daysAgo(4) });
    await handleStreakBotUpdate({ api } as any, botRow, { message: { from: { id: 52 }, chat: { id: 52, type: "private" }, text: "📊 كل سلاسلي" } });
    const out = sentTo(api.sendMessage.mock.calls).at(-1)!.text;
    expect(out).toContain("🔥 0 يوم");
    expect(out).toContain("أطول: 12");
  });
});

describe("kh_board for group khatmas", () => {
  const tg = (id: string): any => ({ id, firstName: "x" });
  const groupK = { id: 3n, kind: "GROUP", chat_id: "-100777", title: "ختمة الجروب", slug: null, round: 1 };
  it("refuses a non-member who guesses the id", async () => {
    khatmaForApp.mockResolvedValue(groupK);
    api.getChatMember.mockResolvedValue({ status: "left" });
    const r: any = await handleStreakAppAction(botRow, tg("60"), "kh_board", { id: "3" });
    expect(r).toMatchObject({ ok: false, code: "not_member" });
    expect(JSON.stringify(r)).not.toContain("-100777");
  });
  it("shows the board to a member, without the group's chat id", async () => {
    khatmaForApp.mockResolvedValue(groupK);
    api.getChatMember.mockResolvedValue({ status: "member" });
    const r: any = await handleStreakAppAction(botRow, tg("61"), "kh_board", { id: "3" });
    expect(r.ok).toBe(true);
    expect(r.khatma.title).toBe("ختمة الجروب");
    expect(r.khatma).not.toHaveProperty("chatId");
    expect(JSON.stringify(r)).not.toContain("-100777");
  });
  it("memorial boards stay public", async () => {
    khatmaForApp.mockResolvedValue({ id: 4n, kind: "MEMORIAL", chat_id: null, title: "صدقة", slug: "abc12345", round: 1 });
    const r: any = await handleStreakAppAction(botRow, tg("62"), "kh_board", { slug: "abc12345" });
    expect(r.ok).toBe(true);
    expect(api.getChatMember).not.toHaveBeenCalled();
  });
});
