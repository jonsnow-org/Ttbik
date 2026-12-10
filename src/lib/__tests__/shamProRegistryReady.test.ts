import { registryValue } from "@/lib/modelEndpoints";
import { DEFAULT_MODELS, modelReady, chooseModel } from "@/lib/coderModels";
import { shamBases, shamVariant } from "@/lib/shamStudio";

describe("Sham Pro readiness falls back to the fresh registry address", () => {
  const saved = { ...process.env };
  beforeEach(() => {
    for (const k of ["SHAM_V2_URL", "SHAM_V2_LIGHTNING_TOKEN", "AI_SHAM_V2_LIGHTNING_URL", "AI_SHAM_V2_LIGHTNING_TOKEN"]) delete process.env[k];
    process.env.CRON_SECRET = "s";
    (global as any).fetch = async () => ({ ok: true, json: async () => ({ url: "https://89-168-89-15.sslip.io/sham-pro", t: Math.floor(Date.now() / 1000), phase: "ready" }) });
  });
  afterAll(() => { process.env = saved; });
  const v2 = () => DEFAULT_MODELS.find((m) => m.id === "sham_v2")!;
  it("a stale configured address does not hide the registry address", async () => {
    (process.env as any).NODE_ENV = "production";
    const m = await import("@/lib/modelEndpoints"); await m.refreshEndpoint("shampro");
    expect(registryValue("AI_SHAM_V2_LIGHTNING_URL")).toContain("sslip.io");
    process.env.SHAM_V2_URL = "https://old.modelscope.cn/studios/x";
    expect(modelReady(v2())).toBe(true);
    expect(chooseModel({ mode: "coder" }, DEFAULT_MODELS, "sham_v2", true)).toBe(true);
    const bases = shamVariant.run("v2", () => shamBases());
    expect(bases.some((b) => b.includes("sslip.io/sham-pro"))).toBe(true);
    expect(bases.some((b) => b.includes("modelscope"))).toBe(false);
  });
});
