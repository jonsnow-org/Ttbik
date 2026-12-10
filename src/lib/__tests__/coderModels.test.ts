process.env.NOVA_LEGACY_ENGINE = "1";   // this suite is about the old Nova engine, kept only until it is deleted (src/lib/defaultModel.ts)
process.env.FREE_I_ON = "1";   // free i is off by default (owner 2026-12-08); these tests cover it switched on
import type { Db } from "@/lib/coderAuth";
import { DEFAULT_MODELS, chooseModel, effectiveModel, listModels, modelReady, ownerModels, publicModels, publicShamSelection, updateModel } from "@/lib/coderModels";

function modelsDb(): Db {
  const rows = new Map<string, any>();
  return {
    exec: async (sql: string, ...a: any[]) => {
      if (sql.includes("INSERT INTO coder_models")) rows.set(a[0], { id: a[0], data: JSON.parse(a[1]) });
      return undefined;
    },
    query: async <T,>(sql: string) => (sql.includes("FROM coder_models") ? [...rows.values()] : []) as T[],
  } as any;
}

describe("coder models", () => {
  it("preserves an owner's explicit visibility choice made before the Studio token exists", async () => {
    const previous = process.env.SHAM_V2_LIGHTNING_TOKEN;
    const previousUrl = process.env.SHAM_V2_URL;
    process.env.SHAM_V2_URL = "https://sham-pro.lightning.ai";
    delete process.env.SHAM_V2_LIGHTNING_TOKEN;
    try {
      const db = modelsDb();
      await db.exec(
        "INSERT INTO coder_models (id, data) VALUES ($1, $2::jsonb)",
        "sham_v2",
        JSON.stringify({ name: { ar: "شام v2 (الجديد)", en: "Sham v2 (new)" }, price_stars: null, visible: false }),
      );
      await listModels(db); // Leave the legacy migration pending while the Studio is unavailable.
      await updateModel("sham_v2", { visible: false }, db); // Explicit owner decision: keep it hidden.
      expect((await listModels(db)).find((m) => m.id === "sham_v2")).toMatchObject({ visible: false, publicRolloutVersion: 1 });

      process.env.SHAM_V2_URL = "https://sham-pro.lightning.ai";
      process.env.SHAM_V2_LIGHTNING_TOKEN = "test-token";
      const after = await listModels(db);
      expect(after.find((m) => m.id === "sham_v2")).toMatchObject({ visible: false, publicRolloutVersion: 1 });
      expect(publicModels(after, "sham_v2").map((m) => m.id)).not.toContain("sham_v2");
    } finally {
      if (previous === undefined) delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      else process.env.SHAM_V2_LIGHTNING_TOKEN = previous;
      if (previousUrl === undefined) delete process.env.SHAM_V2_URL;
      else process.env.SHAM_V2_URL = previousUrl;
    }
  });
  it("keeps a legacy hidden Sham v2 row hidden until the Studio token exists", async () => {
    const previous = process.env.SHAM_V2_LIGHTNING_TOKEN;
    const previousUrl = process.env.SHAM_V2_URL;
    process.env.SHAM_V2_URL = "https://sham-pro.lightning.ai";
    delete process.env.SHAM_V2_LIGHTNING_TOKEN;
    try {
      const db = modelsDb();
      await db.exec(
        "INSERT INTO coder_models (id, data) VALUES ($1, $2::jsonb)",
        "sham_v2",
        JSON.stringify({ name: { ar: "شام v2 (الجديد)", en: "Sham v2 (new)" }, price_stars: null, visible: false }),
      );
      const before = await listModels(db);
      expect(before.find((m) => m.id === "sham_v2")).toMatchObject({ visible: false, publicRolloutVersion: 0 });
      expect(publicModels(before, "sham_v2").map((m) => m.id)).not.toContain("sham_v2");

      process.env.SHAM_V2_LIGHTNING_TOKEN = "test-token";
      const after = await listModels(db);
      expect(after.find((m) => m.id === "sham_v2")).toMatchObject({ visible: true, publicRolloutVersion: 1 });
      expect(publicModels(after, "sham_v2").map((m) => m.id)).toContain("sham_v2");
    } finally {
      if (previous === undefined) delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      else process.env.SHAM_V2_LIGHTNING_TOKEN = previous;
      if (previousUrl === undefined) delete process.env.SHAM_V2_URL;
      else process.env.SHAM_V2_URL = previousUrl;
    }
  });
  it("migrates legacy hidden Sham v2 to public once when the Studio token is configured", async () => {
    const previous = process.env.SHAM_V2_LIGHTNING_TOKEN;
    const previousUrl = process.env.SHAM_V2_URL;
    process.env.SHAM_V2_URL = "https://sham-pro.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "test-token";
    try {
      const db = modelsDb();
      await db.exec(
        "INSERT INTO coder_models (id, data) VALUES ($1, $2::jsonb)",
        "sham_v2",
        JSON.stringify({ name: { ar: "شام v2 (الجديد)", en: "Sham v2 (new)" }, price_stars: null, visible: false }),
      );
      const first = await listModels(db);
      expect(first.find((m) => m.id === "sham_v2")).toMatchObject({ visible: true, publicRolloutVersion: 1 });
      expect(publicModels(first, "sham_v2").map((m) => m.id)).toContain("sham_v2");
      expect(effectiveModel(first, "sham_v2", false).id).toBe("sham_v2");
      await updateModel("sham_v2", { visible: false }, db);
      const second = await listModels(db);
      expect(second.find((m) => m.id === "sham_v2")).toMatchObject({ visible: false, publicRolloutVersion: 1 });
    } finally {
      if (previous === undefined) delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      else process.env.SHAM_V2_LIGHTNING_TOKEN = previous;
      if (previousUrl === undefined) delete process.env.SHAM_V2_URL;
      else process.env.SHAM_V2_URL = previousUrl;
    }
  });
  it("allows a ready public Sham route independently of Nova, but never when hidden or not ready", async () => {
    const previous = process.env.SHAM_V2_LIGHTNING_TOKEN;
    const previousUrl = process.env.SHAM_V2_URL;
    try {
      process.env.SHAM_V2_URL = "https://sham-pro.lightning.ai";
      process.env.SHAM_V2_LIGHTNING_TOKEN = "test-token";
      const db = modelsDb();
      await updateModel("sham_v2", { visible: true }, db); // explicit public rollout, not the hidden default
      let models = await listModels(db);
      expect(publicShamSelection("sham_v2", models)).toBe(true);
      expect(publicShamSelection("coder", models)).toBe(false);
      expect(publicShamSelection("sham_loop", models)).toBe(false); // the old Sham is still owner-only by default

      await updateModel("sham_v2", { visible: false }, db);
      expect(publicShamSelection("sham_v2", await listModels(db))).toBe(false);

      await updateModel("sham_v2", { visible: true }, db);
      delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      expect(publicShamSelection("sham_v2", await listModels(db))).toBe(false);
    } finally {
      if (previous === undefined) delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      else process.env.SHAM_V2_LIGHTNING_TOKEN = previous;
      if (previousUrl === undefined) delete process.env.SHAM_V2_URL;
      else process.env.SHAM_V2_URL = previousUrl;
    }
  });

  it("the three donor candidates were removed (2026-11-08): they are not listed and cannot be chosen", async () => {
    const all = await listModels(modelsDb());
    for (const id of ["qwen35-9b", "gemma4-e4b", "minicpmo45"]) {
      expect(all.find((item) => item.id === id)).toBeUndefined();
      expect(chooseModel({ mode: "coder" }, all, id, true)).toBe(false);
    }
  });

  it("Nova AI is the default and visible; Sham is hidden until the owner turns it on (one tap), and only when it is ready", async () => {
    const db = modelsDb();
    const prevV1Url = process.env.SHAM_V1_LIGHTNING_URLS, prevV1Token = process.env.SHAM_V1_LIGHTNING_TOKEN;
    const prevV2Url = process.env.SHAM_V2_URL, prevV2Token = process.env.SHAM_V2_LIGHTNING_TOKEN;
    const prevN2Url = process.env.NOVA2_STUDIO_URLS, prevN2Token = process.env.NOVA2_LIGHTNING_TOKEN;
    process.env.NOVA2_STUDIO_URLS = "https://nova2.lightning.ai";
    process.env.NOVA2_LIGHTNING_TOKEN = "nova2-test";
    process.env.SHAM_V1_LIGHTNING_URLS = "https://sham1.lightning.ai";
    process.env.SHAM_V1_LIGHTNING_TOKEN = "v1-test";
    process.env.SHAM_V2_URL = "https://sham-pro.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "v2-test";
    const all = await listModels(db);
    expect(all.map((m) => m.id)).toEqual(["coder", "sham", "sham_v2", "qalam", "freei"]);
    expect(publicModels(all, undefined).map((m) => m.id)).toEqual(["coder", "sham_v2"]);   // Sham Pro is in its one public rollout (publicRolloutVersion 1)
    expect(effectiveModel(all, "nova2", false).id).toBe("coder");
    expect(effectiveModel(all, "nova2", true).id).toBe("coder");                      // no second Nova: the retired id maps to the one Nova
    expect(effectiveModel(all, "sham", false).id).toBe("coder");                    // a user cannot use a hidden one
    expect(effectiveModel(all, "sham", true).id).toBe("sham");                 // the owner can try it
    expect(effectiveModel(all, "sham_loop", true).id).toBe("sham");                      // the former "Sham (advanced)" id is the old Sham now
    expect(effectiveModel(all, "sham_v2", true).id).toBe("sham_v2");                     // the new Sham is its own entry, tried beside the old one
    await updateModel("coder", { visible: false }, db);                                  // Nova has its own switch now (owner panel); the owner can hide it and bring it back
    expect((await listModels(db)).find((m) => m.id === "coder")?.visible).toBe(false);
    await updateModel("coder", { visible: true }, db);
    expect((await listModels(db)).find((m) => m.id === "coder")?.visible).toBe(true);
    await expect(updateModel("nope", { visible: true }, db)).rejects.toThrow();
    delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    await updateModel("sham", { visible: true, price_stars: 150 }, db);
    const on = await listModels(db);
    expect(publicModels(on, "sham").map((m) => m.id)).toEqual(["coder", "sham_v2"]);           // switched on but not ready (no Studio token): still hidden from users
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t";
    const pub = publicModels(on, "sham");
    expect(pub.map((m) => [m.id, m.price_stars, m.selected])).toEqual([["coder", null, false], ["sham", 150, true], ["sham_v2", null, false]]);
    expect(JSON.stringify(pub)).not.toMatch(/serveEnv|URL|visible/);
    expect(ownerModels(on, undefined).find((m) => m.id === "sham")).toMatchObject({ visible: true, ready: true });
    if (prevV1Url === undefined) delete process.env.SHAM_V1_LIGHTNING_URLS; else process.env.SHAM_V1_LIGHTNING_URLS = prevV1Url;
    if (prevV1Token === undefined) delete process.env.SHAM_V1_LIGHTNING_TOKEN; else process.env.SHAM_V1_LIGHTNING_TOKEN = prevV1Token;
    if (prevV2Url === undefined) delete process.env.SHAM_V2_URL; else process.env.SHAM_V2_URL = prevV2Url;
    if (prevV2Token === undefined) delete process.env.SHAM_V2_LIGHTNING_TOKEN; else process.env.SHAM_V2_LIGHTNING_TOKEN = prevV2Token;
    if (prevN2Url === undefined) delete process.env.NOVA2_STUDIO_URLS; else process.env.NOVA2_STUDIO_URLS = prevN2Url;
    if (prevN2Token === undefined) delete process.env.NOVA2_LIGHTNING_TOKEN; else process.env.NOVA2_LIGHTNING_TOKEN = prevN2Token;
  });
});

describe("free i is a switch only", () => {
  const models = DEFAULT_MODELS.map((m) => ({ ...m }));
  it("the owner can pick it without changing the chat's model; anyone else cannot; picking another model clears it", () => {
    const st: any = { model: "coder", mode: "coder" };
    expect(chooseModel(st, models, "freei", false)).toBe(false);
    expect(st.freei).toBeUndefined();
    expect(chooseModel(st, models, "freei", true)).toBe(true);
    expect(st.freei).toBe(true);
    expect(st.model).toBe("coder");                       // nothing else sees it as a model
    expect(chooseModel(st, models, "coder", true)).toBe(true);
    expect(st.freei).toBe(false);
  });
});
