import { novaMediaRouteOrder, setNovaMediaRouteOrder } from "@/lib/novaSettings";
import type { Db } from "@/lib/coderAuth";
import { allEngineBases, coderStudioUrls, runsOnBigModel, splitJob, tokenFor, withEngineModel } from "@/lib/openCoderStudio";

function dbFake(initial?: string) {
  let value = initial;
  const sqls: string[] = [];
  const db = {
    exec: async (sql: string, ...args: unknown[]) => {
      sqls.push(sql);
      if (sql.includes("external_media_enabled_v1")) value = String(args[0]);
    },
    query: async (sql: string) => {
      sqls.push(sql);
      return value === undefined ? [] : [{ value }];
    },
  };
  return { db: db as unknown as Db, sqls };
}

describe("Nova media settings isolation", () => {
  it("defaults to Nova internal media and stores the external switch in nova_settings only", async () => {
    const f = dbFake();
    expect(await novaMediaRouteOrder(f.db)).toBe("fallback_first");
    await setNovaMediaRouteOrder("hf_first", f.db);
    expect(await novaMediaRouteOrder(f.db)).toBe("hf_first");
    expect(f.sqls.some((sql) => sql.includes("nova_settings"))).toBe(true);
    expect(f.sqls.some((sql) => sql.includes("sham_settings"))).toBe(false);
  });
});


describe("Nova Lightning host isolation", () => {
  it("adds the dedicated Nova CPU pool without shifting existing Nova 2 job indexes", () => {
    const keys = ["NOVA2_STUDIO_URLS", "NOVA_STUDIO_URLS", "OPEN_CODER_STUDIO_URL", "OPEN_CODER_STUDIO_URLS"];
    const saved = keys.map((k) => process.env[k]);
    const nova2 = "https://studio-jonjithup-coder-inference-server-16.api-inference.modelscope.ai";
    const nova = "https://80-dep-nova.cloudspaces.litng.ai";
    try {
      process.env.NOVA2_STUDIO_URLS = nova2;
      process.env.NOVA_STUDIO_URLS = nova;
      process.env.OPEN_CODER_STUDIO_URL = "https://legacy.example";
      delete process.env.OPEN_CODER_STUDIO_URLS;

      expect(coderStudioUrls("coder")).toEqual([nova]);
      expect(coderStudioUrls("nova2")).toEqual([nova2]);
      expect(runsOnBigModel("coder")).toBe(false);
      expect(runsOnBigModel("nova2")).toBe(true);
      expect(allEngineBases()).toEqual([nova2, nova]);
      expect(splitJob("s0~legacy-nova2-job")).toEqual({ idx: 0, id: "legacy-nova2-job" });
      expect(splitJob("s1~new-nova-job")).toEqual({ idx: 1, id: "new-nova-job" });
    } finally {
      keys.forEach((k, i) => saved[i] === undefined ? delete process.env[k] : process.env[k] = saved[i]!);
    }
  });

  it("keeps Nova and Nova 2 Lightning bearer tokens separate from each other and ModelScope", () => {
    const keys = ["NOVA_STUDIO_URLS", "NOVA2_STUDIO_URLS", "NOVA_LIGHTNING_TOKEN", "NOVA2_LIGHTNING_TOKEN", "MODELSCOPE_API_TOKEN", "NOVA2_STUDIO_TOKEN"];
    const saved = keys.map((k) => process.env[k]);
    const novaUrl = "https://80-dep-nova.cloudspaces.litng.ai";
    const nova2Url = "https://81-dep-nova2.cloudspaces.litng.ai";
    try {
      process.env.NOVA_STUDIO_URLS = novaUrl;
      process.env.NOVA2_STUDIO_URLS = nova2Url;
      process.env.NOVA_LIGHTNING_TOKEN = "nova-only";
      process.env.NOVA2_LIGHTNING_TOKEN = "nova2-only";
      process.env.MODELSCOPE_API_TOKEN = "legacy-cn";
      process.env.NOVA2_STUDIO_TOKEN = "legacy-international";

      expect(withEngineModel("coder", () => tokenFor(novaUrl))).toBe("nova-only");
      expect(withEngineModel("nova2", () => tokenFor(nova2Url))).toBe("nova2-only");
      expect(withEngineModel("coder", () => tokenFor("https://studio.example.modelscope.ai"))).toBe("legacy-international");
    } finally {
      keys.forEach((k, i) => saved[i] === undefined ? delete process.env[k] : process.env[k] = saved[i]!);
    }
  });
});
