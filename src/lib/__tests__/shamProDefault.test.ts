// Sham Pro is the default model and Nova is retired (owner 2026-12-08): no Nova entry, old Nova ids resolve to Sham Pro.
import { canonModelId, listModels, effectiveModel } from "@/lib/coderModels";
import { defaultModelId, novaLegacy } from "@/lib/defaultModel";

const brokenDb = { exec: async () => { throw new Error("no db"); }, query: async () => { throw new Error("no db"); } } as never;

describe("Sham Pro is the default", () => {
  beforeEach(() => { delete process.env.NOVA_LEGACY_ENGINE; });
  it("the default id is Sham Pro and old Nova ids map to it", () => {
    expect(novaLegacy()).toBe(false);
    expect(defaultModelId()).toBe("sham_v2");
    for (const old of ["coder", "nova", "nova2"]) expect(canonModelId(old)).toBe("sham_v2");
    expect(canonModelId("sham")).toBe("sham");
    expect(canonModelId("sham_loop")).toBe("sham");
  });
  it("the picker has no Nova and the default model is Sham Pro", async () => {
    const models = await listModels(brokenDb);
    expect(models.some((m) => m.id === "coder")).toBe(false);
    expect(models.find((m) => m.isDefault)?.id).toBe("sham_v2");
    expect(effectiveModel(models, "coder", true).id).toBe("sham_v2");
    expect(effectiveModel(models, undefined, false).id).toBe("sham_v2");
  });
  it("the legacy switch (used only by the old Nova engine's own tests) brings Nova back", async () => {
    process.env.NOVA_LEGACY_ENGINE = "1";
    expect(defaultModelId()).toBe("coder");
    expect(canonModelId("nova2")).toBe("coder");
    expect((await listModels(brokenDb)).some((m) => m.id === "coder")).toBe(true);
  });
});
