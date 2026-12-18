process.env.NOVA_LEGACY_ENGINE = "1";
const begin = jest.fn(async () => ({ runId: "r1", threadId: "t1" }));
const answer = jest.fn(async () => ({ text: "جواب قلم" }));
jest.mock("@/lib/qalamRun", () => ({ qalamBeginRun: (...a: unknown[]) => (begin as any)(...a), qalamAnswerTurn: (...a: unknown[]) => (answer as any)(...a) }));
jest.mock("@/lib/coderRuntime", () => ({ ...jest.requireActual("@/lib/coderRuntime"), later: (fn: () => Promise<void>) => { void fn(); } }));
jest.mock("@/lib/coderModels", () => ({
  ...jest.requireActual("@/lib/coderModels"),
  listModels: async () => [{ id: "qalam", visible: false, ownerOnly: true }],
  modelUsableBy: (_m: unknown, owner: boolean) => owner,
}));
import { handleCoderSections, saveState, type Db } from "@/lib/coderSections";

const CHAT = 4343;
function memDb(): Db {
  const rows = new Map<string, any>();
  return {
    exec: async (sql: string, ...args: unknown[]) => { if (!sql.includes("coder_stall_log") && !sql.includes("coder_connections")) rows.set(String(args[0]), JSON.parse(String(args[1]))); },
    query: async <T,>(sql: string, key: unknown) => (sql.includes("coder_") && !sql.includes("coder_state") && !sql.includes("state") ? [] : (rows.has(String(key)) ? [{ state: JSON.parse(JSON.stringify(rows.get(String(key)))) }] : [])) as T[],
  } as Db;
}

describe("Qalam answers in the bot while Nova is paused (owner 2026-12-18)", () => {
  beforeEach(() => { process.env.SUPER_ADMIN_TELEGRAM_ID = String(CHAT); delete process.env.OPEN_CODER_STUDIO_URL; delete process.env.OPEN_CODER_STUDIO_URLS; begin.mockClear(); answer.mockClear(); });
  it("a chat that picked Qalam gets Qalam's answer, not Nova's pause notice", async () => {
    const db = memDb();
    await saveState(CHAT, { model: "qalam" } as any, db);
    const sent: string[] = [];
    const bot = { api: { sendMessage: jest.fn(async (_c: number, t: string) => { sent.push(t); return {}; }), sendChatAction: jest.fn(async () => ({})), answerCallbackQuery: jest.fn(async () => ({})) } } as any;
    const handled = await handleCoderSections(bot, { id: "bot1", token: "T", isActive: true, template: "NOVA_BOT" } as any, { update_id: 77, message: { chat: { id: CHAT }, from: { id: CHAT }, text: "مرحبا صديق" } }, db);
    await new Promise((r) => setTimeout(r, 20));
    expect(handled).toBe(true);
    expect(begin).toHaveBeenCalledTimes(1);
    expect(sent).toContain("جواب قلم");
    expect(sent.some((t) => /نوفا متوقفة|Nova AI/.test(t))).toBe(false);
  });
});
