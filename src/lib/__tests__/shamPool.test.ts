import { shamBases, shamVariant } from "@/lib/shamStudio";
import { _resetPoolForTests, _verifyForTests, congested, orderV2, overflowConfigured, overflowVerdict, refreshOverflow, tracked } from "@/lib/shamPool";

const PRIMARY = "https://sham-pro-primary.lightning.ai";
const OVER = "https://sham-pro-overflow.lightning.ai";
const v2 = <T,>(fn: () => T) => shamVariant.run("v2", fn);
const v1 = <T,>(fn: () => T) => shamVariant.run("v1", fn);
const sse = (o: object) => `event: complete\ndata: [${JSON.stringify(JSON.stringify(o))}]\n`;

beforeEach(() => {
  _resetPoolForTests();
  process.env.SHAM_V2_URL = PRIMARY;
  process.env.SHAM_V2_LIGHTNING_TOKEN = "sham-pro-test";
  process.env.SHAM_V2_OVERFLOW_URL = OVER;
  process.env.SHAM_V1_LIGHTNING_URLS = "https://sham1.lightning.ai";
  process.env.SHAM_V1_LIGHTNING_TOKEN = "sham1-test";
  delete process.env.SHAM_V2_CN_FALLBACK;
  // The overflow joins the pool only after its status proved it serves Sham v2 (shamPool.overflowBase); these tests are about
  // routing, so the verdict is granted here instead of asking a Studio.
  _verifyForTests(OVER);
});
afterEach(() => {
  delete process.env.SHAM_V2_URL;
  delete process.env.SHAM_V2_LIGHTNING_TOKEN;
  delete process.env.SHAM_V2_OVERFLOW_URL;
  delete process.env.SHAM_V1_LIGHTNING_URLS;
  delete process.env.SHAM_V1_LIGHTNING_TOKEN;
  delete process.env.SHAM_V2_CN_FALLBACK;
});

describe("Lightning-only Sham Pro pool", () => {
  it("does not invent a default or use ModelScope when no endpoint is configured", () => {
    delete process.env.SHAM_V2_URL;
    delete process.env.SHAM_V2_OVERFLOW_URL;
    expect(overflowConfigured()).toBeNull();
    expect(v2(() => shamBases())).toEqual([]);
  });

  it("uses only explicit Lightning primary and overflow endpoints", () => {
    expect(overflowConfigured()).toBe(OVER);
    expect(v2(() => shamBases())).toEqual([PRIMARY, OVER]);
    expect(v1(() => shamBases())).toEqual(["https://sham1.lightning.ai"]);
    process.env.SHAM_V2_OVERFLOW_URL = "https://studio.example.api-inference.modelscope.net";
    expect(overflowConfigured()).toBeNull();
  });

  it("routes around congestion without crossing model pools", async () => {
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    const inflight = tracked(PRIMARY, () => gate);
    expect(congested(PRIMARY)).toBe(true);
    expect(v2(() => shamBases())).toEqual([OVER, PRIMARY]);
    release();
    await inflight;
    expect(v2(() => shamBases())).toEqual([PRIMARY, OVER]);
    expect(orderV2([PRIMARY], Date.now())).toEqual([PRIMARY, OVER]);
  });

  it("rejects a non-Lightning or cross-model endpoint during the live overflow check", async () => {
    const result = await refreshOverflow("https://studio-novaai2026-sham-v2-overflow-server.api-inference.modelscope.net", async () => {
      throw new Error("must not call a ModelScope endpoint");
    });
    expect(result).toBe(false);
    expect(overflowVerdict().why).toMatch(/Lightning|refused/i);
  });

  it("only accepts an overflow whose status proves the Sham v2 checkpoint is loaded", async () => {
    const status = (o: object) => (async (url: string) => {
      if (/\/call\/(v2\/)?[a-z_]+$/.test(url)) return new Response(JSON.stringify({ event_id: "e" }), { status: 200 });
      return new Response(sse(o), { status: 200 });
    }) as unknown as typeof fetch;
    expect(await refreshOverflow(OVER, status({ phase: "ready" }))).toBe(false);
    expect(await refreshOverflow(OVER, status({ phase: "ready", model: "novaai2026/sham-merged" }))).toBe(false);
    expect(await refreshOverflow(OVER, status({ phase: "loading", model: "novaai2026/sham-v2" }))).toBe(false);
    expect(await refreshOverflow(OVER, status({ phase: "ready", model: "novaai2026/sham-v2" }))).toBe(true);
    expect(v2(() => shamBases())).toEqual([PRIMARY, OVER]);
  });
});
