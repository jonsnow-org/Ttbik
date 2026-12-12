jest.mock("@/lib/aiAssist", () => ({ aiAssist: jest.fn() }));
import { aiAssist } from "@/lib/aiAssist";
import { runToolAi } from "@/lib/toolAi";
import { hubGenerate } from "@/lib/hub/ai";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const ask = aiAssist as jest.Mock;
beforeEach(() => ask.mockReset());

describe("runToolAi (the three public tools)", () => {
  it("returns {output} on success and asks the bridge for the tools project with the caller's address as the key", async () => {
    ask.mockResolvedValue({ ok: true, text: "اقتراحات", engine: "groq", ms: 5 });
    const res = await runToolAi("1.2.3.4, 5.6.7.8", "sys", "in", 300, "فشل");
    expect(await res.json()).toEqual({ output: "اقتراحات" });
    expect(ask).toHaveBeenCalledWith({ project: "tools", system: "sys", input: "in", maxTokens: 300, userKey: "ip:1.2.3.4" });
  });
  it("maps the bridge's refusals to the codes the tool pages already handle", async () => {
    ask.mockResolvedValue({ ok: false, reason: "off", error: "x" });
    expect((await runToolAi("ip", "s", "i", 1, "فشل")).status).toBe(503);
    ask.mockResolvedValue({ ok: false, reason: "no_engine", error: "x" });
    expect((await runToolAi("ip", "s", "i", 1, "فشل")).status).toBe(503);
    ask.mockResolvedValue({ ok: false, reason: "limit", error: "حدك" });
    const lim = await runToolAi("ip", "s", "i", 1, "فشل");
    expect(lim.status).toBe(429);
    expect(await lim.json()).toEqual({ error: "حدك" });
    ask.mockResolvedValue({ ok: false, reason: "failed", error: "x" });
    const bad = await runToolAi("ip", "s", "i", 1, "تعذّر التوليد");
    expect(bad.status).toBe(502);
    expect(await bad.json()).toEqual({ error: "تعذّر التوليد" });
  });
  it("the three routes use it and no longer call Groq themselves", () => {
    for (const r of ["business-name", "text-analyzer", "writing-assistant"]) {
      const src = readFileSync(join(process.cwd(), `src/app/api/free-tools/${r}/route.ts`), "utf8");
      expect(src).toMatch(/runToolAi\(/);
      expect(src).not.toMatch(/callGroq/);
    }
  });
});

describe("hubGenerate (creator-hub bots)", () => {
  it("goes through the bridge as project hub and keeps the old engine names", async () => {
    ask.mockResolvedValue({ ok: true, text: "  نص  ", engine: "sham_pro", ms: 9 });
    expect(await hubGenerate("sys", "in", 200)).toEqual({ text: "نص", engine: "sham" });
    expect(ask.mock.calls[0][0]).toMatchObject({ project: "hub", system: "sys", input: "in", maxTokens: 200 });
    ask.mockResolvedValue({ ok: true, text: "x", engine: "groq", ms: 1 });
    expect((await hubGenerate("s", "i"))?.engine).toBe("groq");
  });
  it("null when no engine answers, so the tools use their rule-based fallback", async () => {
    ask.mockResolvedValue({ ok: false, reason: "failed", error: "x" });
    expect(await hubGenerate("s", "i")).toBeNull();
  });
});
