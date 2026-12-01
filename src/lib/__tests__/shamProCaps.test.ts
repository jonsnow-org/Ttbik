/**
 * Sham Pro read/write caps as one suite: short replies, long context, multi-step tool
 * transcripts, and the write budget. The body's 16,384-token window is the only hard bound.
 */
import { shamChatHistoryTurns, shamDirectChatMessages, shamRecentChatTurns } from "@/lib/shamReplyGuard";
import { SHAM_LIM } from "@/lib/shamPrompt";
import { shamReplyTokens, shamVariant } from "@/lib/shamStudio";
import { shamToolConversation } from "@/lib/shamTools";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = join(__dirname, "..", "..", "..");
const src = (rel: string) => readFileSync(join(root, rel), "utf8");

describe("Sham Pro caps (t122u: no ceiling that fails a long task or a short reply)", () => {
  const keys = ["SHAM_LIMITS", "SHAM_MAX_NEW_TOKENS", "SHAM_REPLY_TOKENS", "SHAM_PROMPT_CHARS", "SHAM_CHAT_TURNS", "SHAM_HISTORY_TURNS"];
  const saved: Record<string, string | undefined> = {};
  beforeEach(() => { for (const k of keys) { saved[k] = process.env[k]; delete process.env[k]; } });
  afterEach(() => { for (const k of keys) { saved[k] === undefined ? delete process.env[k] : (process.env[k] = saved[k]); } });

  it("sends 80 native turns, not 12; a 40-turn conversation keeps the first and last user turns", () => {
    expect(shamChatHistoryTurns()).toBe(80);
    const history = Array.from({ length: 20 }, (_, i) => ({ q: `سؤال قديم ${i} علامة-أولى`, a: `جواب ${i}` }));
    const turns = shamDirectChatMessages(history, "السؤال الحالي يجب أن يبقى");
    expect(turns.length).toBe(41);
    expect(turns[0].content).toContain("علامة-أولى");
    expect(turns[turns.length - 1].content).toBe("السؤال الحالي يجب أن يبقى");
    expect(shamRecentChatTurns(turns).length).toBe(41);
  });

  it("Sham Pro write budget is 4096 (Studio cap); a short reply is still allowed because the model stops at EOS", () => {
    expect(shamVariant.run("v2", () => shamReplyTokens())).toBe(4096);
    expect(shamVariant.run("v2", () => SHAM_LIM.maxNew)).toBe(4096);
    expect(shamVariant.run("v1", () => shamReplyTokens())).toBe(80);
    process.env.SHAM_LIMITS = "open";
    expect(shamVariant.run("v1", () => shamReplyTokens())).toBe(4096);
  });

  it("prompt packing for Sham Pro fills the 16,384 window, not the old 12,000-character cap", () => {
    expect(shamVariant.run("v2", () => [SHAM_LIM.turns, SHAM_LIM.turnChars, SHAM_LIM.promptChars, SHAM_LIM.sources]))
      .toEqual([48, 4000, 48000, 24000]);
  });

  it("a multi-step tool transcript of 8 × 4000-character results keeps more than the old 10,000-character tail", () => {
    const msgs = [];
    msgs.push({ role: "user" as const, content: "اقرأ الملفات ونفّذ المهمة" });
    for (let i = 0; i < 8; i++) {
      msgs.push({ role: "assistant" as const, content: "", tool_calls: [{ id: `c${i}`, type: "function" as const, function: { name: "github_read_file", arguments: "{}" } }] });
      msgs.push({ role: "tool" as const, name: "github_read_file", tool_call_id: `c${i}`, content: `FILE_${i}_START ` + "د".repeat(3980) + ` FILE_${i}_END` });
    }
    const oldLim = { turns: 10, turnChars: 1400, maxChars: 10000 };
    const newLim = { turns: 40, turnChars: 4000, maxChars: 48000, toolChars: 16000 };
    const before = shamToolConversation(msgs as never, [], oldLim);
    const after = shamToolConversation(msgs as never, [], newLim);
    expect(before.length).toBeLessThanOrEqual(10020);
    expect(after.length).toBeGreaterThan(20000);
    expect(after).toContain("FILE_0_START");
    expect(after).toContain("FILE_7_END");
    expect(before.includes("FILE_0_START") && before.includes("FILE_7_END")).toBe(false);
  });

  it("the production runner and the Studio no longer apply a tighter 12-turn or 512/768 write cap", () => {
    const run = src("src/lib/shamRun.ts");
    const studio = src("src/lib/shamStudio.ts");
    const agent = src("src/lib/shamAgent.ts");
    const app = src("ai-system/modelscope-sham/app.py");
    expect(run).not.toMatch(/Math\.min\(shamReplyTokens\(\),\s*(variant === "v2" \? 768|v2 \? \(detailedReply)/);
    expect(studio).not.toMatch(/valid\.slice\(-12\)/);
    expect(agent).not.toMatch(/\.slice\(-12\)/);
    expect(app).not.toMatch(/at most 24 turns/);
    expect(agent).toMatch(/turns: 40, turnChars: 4000, maxChars: 48000, toolChars: 16000/);
    expect(agent).toMatch(/variant === "v2" \? 4096 : 160/);
  });
});
