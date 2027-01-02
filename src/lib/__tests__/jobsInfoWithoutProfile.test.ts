// The buttons under «ℹ️ معلومات» answer a user who has no profile yet (they used to restart the profile wizard).
const startWizardAsk = "ما اسمك؟";
const user: any = { id: "7", pendingAction: null, isBanned: false, balance: 0, phoneVerified: true };
const db: any = new Proxy({}, { get: (_t, k: string) => {
  if (k === "then") return undefined;
  if (k === "$transaction") return async (f: any) => f(db);
  if (k.startsWith("$")) return async () => [];
  return new Proxy({}, { get: (_m, m: string) => async (a: any) => {
    if (k === "jobsProfile") return null;
    if (k === "jobsUser") { if (a?.data) Object.assign(user, a.data); return user; }
    return m === "findMany" ? [] : m === "count" ? 0 : { id: "x" };
  } });
} });
jest.mock("@/lib/prisma", () => ({ prisma: db }));
(global as any).fetch = jest.fn(async () => ({ ok: true, json: async () => ({ ok: true, result: {} }) }));

import { handleJobsBotUpdate } from "@/lib/jobsBotLogic";

const sent: string[] = [];
const bot: any = { api: new Proxy({}, { get: (_t, m: string) => async (...a: any[]) => { if (m === "sendMessage") sent.push(String(a[1])); return m === "getMe" ? { username: "x_bot" } : { message_id: 1 }; } }) };
const press = (text: string) => handleJobsBotUpdate(bot, { id: "b1", token: "1:t", ownerId: "555", template: "JOBS_BOT" } as any, { message: { from: { id: 7 }, chat: { id: 7, type: "private" }, text } });

beforeEach(() => { sent.length = 0; user.pendingAction = null; });

it.each([["📩 مراسلة الأدمن", "اكتب رسالتك للإدارة"], ["💡 اقتراح", "اقتراح"], ["🔗 مشاركة الرابط", "t.me/x_bot"]])("%s works without a profile", async (label, expected) => {
  await press(label);
  expect(sent.join("\n")).toContain(expected);
  expect(sent.join("\n")).not.toContain(startWizardAsk);
});
it("the other sections still ask for a profile first", async () => {
  await press("🛒 قسم المتجر");
  expect(sent.join("\n")).toContain(startWizardAsk);
});
