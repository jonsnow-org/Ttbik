jest.mock("@/lib/prisma", () => ({ prisma: { botVisit: { findMany: jest.fn(async () => [{ tgUserId: "1" }, { tgUserId: "2" }, { tgUserId: "99" }]) } } }));
import { botRecipients, sendPersonalMessages } from "@/lib/botBroadcast";
import { isValidName } from "@/lib/nameCompatBotLogic";

describe("small bots broadcast", () => {
  it("merges this bot's visitors with its own rows, once each, without the owner", async () => {
    expect(await botRecipients("b", ["2", "3"], "99")).toEqual(["1", "2", "3"]);
  });
  it("reports a person who blocked the bot and keeps sending to the rest", async () => {
    const realFetch = global.fetch;
    (global as any).fetch = jest.fn(async (_u: string, init: any) => {
      const { chat_id } = JSON.parse(init.body);
      return { json: async () => (chat_id === 1 ? { ok: false, error_code: 403 } : { ok: true }) };
    });
    const blocked: string[] = [];
    try {
      const r = await sendPersonalMessages("t", new Map([["1", "a"], ["2", "b"]]), async (id) => blocked.push(id));
      expect(r).toMatchObject({ sent: 1, failed: 1 });
      expect(blocked).toEqual(["1"]);
    } finally {
      (global as any).fetch = realFetch;
    }
  });
  it("rejects a command or an over-long text as a name", () => {
    expect(isValidName("سارة")).toBe(true);
    expect(isValidName("/help")).toBe(false);
    expect(isValidName("x".repeat(41))).toBe(false);
  });
});
