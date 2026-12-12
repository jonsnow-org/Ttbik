jest.mock("@/lib/groq", () => ({ callGroq: jest.fn() }));
jest.mock("@/lib/shamStudio", () => {
  const { AsyncLocalStorage } = require("node:async_hooks");
  return { shamVariant: new AsyncLocalStorage(), shamStudioEnabled: jest.fn(), shamStudioEnabledAsync: jest.fn(), shamGenerateChat: jest.fn() };
});
jest.mock("@/lib/aiSupply", () => {
  let cur: any = { projects: { match: true, ads: true, media: true, store: true, tools: true, hub: true, faq: true }, engine: "groq_first" };
  return { aiSupply: jest.fn(async () => cur), aiSupplySync: jest.fn(() => cur), _set: (v: any) => { cur = v; } };
});

jest.mock("@/lib/aiProviders", () => ({ configuredProviders: jest.fn(() => []), callOpenAiCompat: jest.fn() }));

import { callGroq } from "@/lib/groq";
import { callOpenAiCompat, configuredProviders } from "@/lib/aiProviders";
import { shamGenerateChat, shamStudioEnabled, shamStudioEnabledAsync } from "@/lib/shamStudio";
import * as supply from "@/lib/aiSupply";
import { aiAssist, aiAvailableSync, enginesFor, _resetAssistForTests } from "@/lib/aiAssist";
import { askNovaAssist, improveListingText, isAskLabel, novaAssistConfigured } from "@/lib/novaAssist";

const set = (engine: string, projects: Record<string, boolean> = {}) => (supply as any)._set({ projects: { match: true, ads: true, media: true, store: true, tools: true, hub: true, faq: true, ...projects }, engine });
const task = { project: "ads" as const, system: "sys", input: "نص", userKey: "u1" };

beforeEach(() => {
  jest.clearAllMocks();
  (configuredProviders as jest.Mock).mockReturnValue([]);
  _resetAssistForTests();
  set("groq_first");
  process.env.GROQ_API_KEY = "test";
  (shamStudioEnabled as jest.Mock).mockReturnValue(true);
  (shamStudioEnabledAsync as jest.Mock).mockResolvedValue(true);
});
afterEach(() => { delete process.env.GROQ_API_KEY; delete process.env.AI_ASSIST_DAILY; });

describe("enginesFor (pure)", () => {
  it("orders the engines by the owner's mode", () => {
    expect(enginesFor("groq_first", true, true)).toEqual(["groq", "sham_pro"]);
    expect(enginesFor("groq_only", true, true)).toEqual(["groq"]);
    expect(enginesFor("sham_only", true, true)).toEqual(["sham_pro"]);
    expect(enginesFor("groq_first", false, true)).toEqual(["sham_pro"]);
    expect(enginesFor("groq_only", false, true)).toEqual([]);
    expect(enginesFor("sham_only", true, false)).toEqual([]);
  });
  it("extra cloud engines sit between Groq and Sham Pro, only in groq_first", () => {
    expect(enginesFor("groq_first", true, true, ["gemini", "cerebras"])).toEqual(["groq", "gemini", "cerebras", "sham_pro"]);
    expect(enginesFor("groq_first", false, true, ["gemini"])).toEqual(["gemini", "sham_pro"]);
    expect(enginesFor("groq_only", true, true, ["gemini"])).toEqual(["groq"]);
    expect(enginesFor("sham_only", true, true, ["gemini"])).toEqual(["sham_pro"]);
  });
});

describe("aiAssist", () => {
  it("Groq answers first and Sham Pro is not asked", async () => {
    (callGroq as jest.Mock).mockResolvedValue("جواب غروك");
    const r = await aiAssist(task);
    expect(r).toMatchObject({ ok: true, text: "جواب غروك", engine: "groq" });
    expect(shamGenerateChat).not.toHaveBeenCalled();
  });
  it("Sham Pro is the backup when Groq fails", async () => {
    (callGroq as jest.Mock).mockRejectedValue(new Error("GROQ_ERROR 429"));
    (shamGenerateChat as jest.Mock).mockResolvedValue({ type: "text", text: "جواب شام" });
    const r = await aiAssist(task);
    expect(r).toMatchObject({ ok: true, text: "جواب شام", engine: "sham_pro" });
    // Sham Pro is called directly (no T-LDM head), with the instruction in the user turn
    const args = (shamGenerateChat as jest.Mock).mock.calls[0];
    expect(args[0][0].content).toContain("sys");
    expect(args[3]).toEqual({ direct: true });
  });
  it("sham_only never asks Groq; groq_only never asks Sham Pro", async () => {
    set("sham_only");
    (shamGenerateChat as jest.Mock).mockResolvedValue({ type: "text", text: "شام" });
    expect((await aiAssist(task)).ok).toBe(true);
    expect(callGroq).not.toHaveBeenCalled();
    set("groq_only");
    (callGroq as jest.Mock).mockRejectedValue(new Error("boom"));
    (shamGenerateChat as jest.Mock).mockClear();
    const r = await aiAssist(task);
    expect(r).toMatchObject({ ok: false, reason: "failed" });
    expect(shamGenerateChat).not.toHaveBeenCalled();
  });
  it("a project the owner switched off gets nothing and no engine is called", async () => {
    set("groq_first", { ads: false });
    const r = await aiAssist(task);
    expect(r).toMatchObject({ ok: false, reason: "off" });
    expect(callGroq).not.toHaveBeenCalled();
    expect(aiAvailableSync("ads")).toBe(false);
    expect(aiAvailableSync("match")).toBe(true);
  });
  it("no engine configured -> no_engine, and the keyboards hide the button", async () => {
    delete process.env.GROQ_API_KEY;
    (shamStudioEnabled as jest.Mock).mockReturnValue(false);
    expect(aiAvailableSync("ads")).toBe(false);
    expect(await aiAssist(task)).toMatchObject({ ok: false, reason: "no_engine" });
  });
  it("an empty answer counts as a failure and falls to the backup", async () => {
    (callGroq as jest.Mock).mockResolvedValue("  ");
    (shamGenerateChat as jest.Mock).mockResolvedValue({ type: "text", text: "شام" });
    expect(await aiAssist(task)).toMatchObject({ ok: true, engine: "sham_pro" });
  });
  it("the daily allowance per person and project is enforced (and does not mix people or projects)", async () => {
    process.env.AI_ASSIST_DAILY = "2";
    let iso: any, isoGroq: any;
    jest.isolateModules(() => { iso = require("@/lib/aiAssist"); isoGroq = require("@/lib/groq"); });
    isoGroq.callGroq.mockResolvedValue("ok");
    expect((await iso.aiAssist(task)).ok).toBe(true);
    expect((await iso.aiAssist(task)).ok).toBe(true);
    expect(await iso.aiAssist(task)).toMatchObject({ ok: false, reason: "limit" });
    expect((await iso.aiAssist({ ...task, userKey: "u2" })).ok).toBe(true);          // another person
    expect((await iso.aiAssist({ ...task, project: "store" })).ok).toBe(true);       // another project
  });
});

describe("novaAssist (the bots' entry)", () => {
  it("accepts the new and the old button label", () => {
    expect(isAskLabel("✨ مساعد الذكاء")).toBe(true);
    expect(isAskLabel("✨ اسأل نوفا (ذكاء اصطناعي)")).toBe(true);
    expect(isAskLabel("شيء آخر")).toBe(false);
  });
  it("is configured per project and follows the owner's switch", () => {
    set("groq_first", { match: false });
    expect(novaAssistConfigured("match")).toBe(false);
    expect(novaAssistConfigured("store")).toBe(true);
  });
  it("returns the text, or the Arabic error, in the shape the bots expect", async () => {
    (callGroq as jest.Mock).mockResolvedValue("نص محسّن");
    expect(await improveListingText("1", "إعلان", "مسودة", "store")).toEqual({ ok: true, text: "نص محسّن" });
    set("groq_first", { store: false });
    const off = await askNovaAssist("1", "سؤال", "store");
    expect(off.ok).toBe(false);
    expect(typeof off.error).toBe("string");
  });
});

describe("aiAssist per-call allowance", () => {
  it("dailyLimit overrides the default for that call (free members 1, then the limit)", async () => {
    (callGroq as jest.Mock).mockResolvedValue("ok");
    const t = { project: "media" as const, system: "s", input: "نص", userKey: "tg:77", dailyLimit: 1 };
    expect((await aiAssist(t)).ok).toBe(true);
    expect(await aiAssist(t)).toMatchObject({ ok: false, reason: "limit" });
    expect((await aiAssist({ ...t, dailyLimit: 30 })).ok).toBe(true);   // the same person as a subscriber is under a bigger limit
  });
});

describe("aiAssist with an extra engine", () => {
  it("Groq fails -> the extra engine answers before Sham Pro is asked", async () => {
    (configuredProviders as jest.Mock).mockReturnValue([{ id: "gemini", label: "Gemini", baseUrl: "https://x", apiKey: "k", model: "m" }]);
    (callGroq as jest.Mock).mockRejectedValue(new Error("429"));
    (callOpenAiCompat as jest.Mock).mockResolvedValue("جواب جيميناي");
    const r = await aiAssist({ project: "ads", system: "s", input: "i" });
    expect(r).toMatchObject({ ok: true, text: "جواب جيميناي", engine: "gemini" });
    expect(shamGenerateChat).not.toHaveBeenCalled();
  });
  it("the extra engine alone keeps the AI available when Groq has no key", async () => {
    delete process.env.GROQ_API_KEY;
    (shamStudioEnabled as jest.Mock).mockReturnValue(false);
    (configuredProviders as jest.Mock).mockReturnValue([{ id: "openrouter", label: "OpenRouter", baseUrl: "https://x", apiKey: "k", model: "m" }]);
    expect(aiAvailableSync("ads")).toBe(true);
  });
  it("all engines fail -> failed (the callers keep their plain behaviour)", async () => {
    (configuredProviders as jest.Mock).mockReturnValue([{ id: "gemini", label: "Gemini", baseUrl: "https://x", apiKey: "k", model: "m" }]);
    (callGroq as jest.Mock).mockRejectedValue(new Error("a"));
    (callOpenAiCompat as jest.Mock).mockRejectedValue(new Error("b"));
    (shamGenerateChat as jest.Mock).mockResolvedValue(null);
    expect(await aiAssist({ project: "ads", system: "s", input: "i" })).toMatchObject({ ok: false, reason: "failed" });
  });
});
