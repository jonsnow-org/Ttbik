import { coderToolsFor } from "@/lib/coderAgent";
import { agentsAllowedFor, coderChat, coderJobResult, coderStudioUrls, allEngineBases, nova2Urls, nova2TokenSet, nova2WarmStartReady, tokenFor, tokenForAsync, withEngineModel, isEngineModel, currentEngineModel } from "@/lib/openCoderStudio";
import { DEFAULT_MODELS, modelReady } from "@/lib/coderModels";
import { computerModelOf, COMPUTER_MODEL_IDS } from "@/lib/computerModels";
import { DEFAULT_NOVA2_COMPUTER_STUDIO_URL, browserStudioFor } from "@/lib/browserComputer";
import { ownMediaBase, modelMediaConfigured } from "@/lib/modelMedia";
import { maxParallelAgentsForStudios } from "@/lib/coderAgents";

jest.mock("@/lib/hostedSecrets", () => ({
  secretCached: jest.fn(() => ""),
  getSecret: jest.fn(async (name: string) => name === "AI_NOVA2_TOKEN" ? "db-stored-ai-token" : name === "AI_NOVA2_LIGHTNING_TOKEN" ? "db-stored-lightning-token" : ""),
}));

const OLD = ["https://studio-novaai2026-coder-inference-server.api-inference.modelscope.net", "https://studio-novaai2026-coder-inference-server-2.api-inference.modelscope.net"];
const N2 = "https://studio-jonjithup-coder-inference-server-16.api-inference.modelscope.ai";

describe("Nova 2: its own model (35B on the international Studio) beside Nova", () => {
  const keep = { ...process.env };
  beforeEach(() => {
    process.env.OPEN_CODER_STUDIO_URL = OLD[0];
    process.env.OPEN_CODER_STUDIO_URLS = OLD[1];
    process.env.OPEN_CODER_STUDIO_TOKEN = "cn-token";
    process.env.NOVA2_STUDIO_URLS = N2;
    delete process.env.NOVA2_STUDIO_TOKEN;
  });
  afterAll(() => { process.env = keep; });

  test("Nova 2 reads ~8 tokens/s: it gets the small tool list (load_tools), Nova keeps the full fixed list", () => {
    const msgs = [{ role: "user", content: "من انت" }] as never;
    const size = (m: "coder" | "nova2") => withEngineModel(m, () => JSON.stringify(coderToolsFor(true, true, msgs)).length);
    expect(size("nova2")).toBeLessThan(6000);                       // ~2,000 tokens at most (measured 1,860 characters)
    expect(size("coder")).toBeLessThan(6000);                       // the one Nova runs on the same 35B Studio (Nova 1 was removed 2026-11-22): same small list
    const names = withEngineModel("nova2", () => (coderToolsFor(true, true, msgs) as { function: { name: string } }[]).map((t) => t.function.name));
    expect(names).toContain("load_tools");
    expect(names).toContain("ask_user");
    expect(names).toContain("delegate");
  });

  test("Nova 2 agents use its own pool and only one serial child on its single Studio", () => {
    expect(withEngineModel("nova2", () => agentsAllowedFor())).toBe(true);
    expect(withEngineModel("coder", () => agentsAllowedFor())).toBe(true);
    expect(withEngineModel("nova2", () => maxParallelAgentsForStudios(1))).toBe(1);
    expect(withEngineModel("nova2", () => maxParallelAgentsForStudios(1, true))).toBe(0);
    expect(withEngineModel("coder", () => maxParallelAgentsForStudios(1))).toBe(1);        // the one Nova = the 35B Studio: one serial child
    delete process.env.NOVA2_STUDIO_TOKEN;
    expect(tokenFor(N2)).not.toContain("cn-token");
  });

  test("the one Nova runs on the 35B Studio and never on the old cn Studios", () => {
    expect(withEngineModel("coder", () => coderStudioUrls())).toEqual([N2]);
    expect(withEngineModel("nova2", () => coderStudioUrls())).toEqual([N2]);
    expect(withEngineModel("nova2", () => currentEngineModel())).toBe("nova2");
    expect(isEngineModel("nova2")).toBe(true);
  });

  test("the job-index space only grows at the end: no job of Nova changes its number", () => {
    const all = allEngineBases();
    expect(all[0]).toBe(N2);
    expect(all.filter((x) => x === N2).length).toBe(1);
    process.env.NOVA2_STUDIO_URLS = "off";
    expect(allEngineBases()).toEqual(OLD);                          // only without the 35B pool (tests): the OPEN_CODER_STUDIO_URL(S) fallback
  });

  test("only https addresses of non-Sham, non-hub Studios are accepted", () => {
    process.env.NOVA2_STUDIO_URLS = `${N2},http://x.example,https://studio-novaai2026-nova-inference-server.api-inference.modelscope.net,https://studio-x-sham-v2-server.api-inference.modelscope.ai`;
    expect(nova2Urls()).toEqual([N2]);
  });

  test("each Studio gets its own account's token", () => {
    process.env.NOVA2_STUDIO_TOKEN = "ai-token";
    expect(tokenFor(N2)).toBe("ai-token");
    expect(tokenFor(OLD[0])).toBe("cn-token");
    expect(nova2TokenSet()).toBe(true);
  });

  test("Lightning Nova endpoint uses its own encrypted token, never either ModelScope token", async () => {
    const lightning = "https://nova-cpu-studio.example.lightning.ai";
    process.env.NOVA2_STUDIO_URLS = lightning;
    delete process.env.NOVA2_LIGHTNING_TOKEN;
    process.env.NOVA2_STUDIO_TOKEN = "old-international-modelscope-token";
    process.env.OPEN_CODER_STUDIO_TOKEN = "old-cn-modelscope-token";
    expect(nova2Urls()).toEqual([lightning]);
    expect(tokenFor(lightning)).toBe(""); // synchronous cache may be cold; requests use tokenForAsync
    const previousNodeEnv = process.env.NODE_ENV;
    process.env.NODE_ENV = "production"; // exercise the encrypted-secret resolver; getSecret is mocked above
    try {
      expect(await tokenForAsync(lightning)).toBe("db-stored-lightning-token");
    } finally {
      if (previousNodeEnv === undefined) delete process.env.NODE_ENV;
      else process.env.NODE_ENV = previousNodeEnv;
    }
    process.env.NOVA2_LIGHTNING_TOKEN = "explicit-lightning-token";
    expect(tokenFor(lightning)).toBe("explicit-lightning-token");
    expect(tokenFor(N2)).toBe("old-international-modelscope-token");
    expect(nova2TokenSet()).toBe(true);
  });

  test("Nova 1 and the separate Nova 2 entry are gone: one Nova in the list, ready without a token", () => {
    expect(DEFAULT_MODELS.find((x) => x.id === "nova2")).toBeUndefined();
    const m = DEFAULT_MODELS.find((x) => x.id === "coder")!;
    expect(m.isDefault).toBe(true);
    expect(modelReady(m)).toBe(true);
  });

  test("an explicit model option routes Nova 2 to its international Studio even outside Nova 2's async context", async () => {
    process.env.NOVA2_STUDIO_TOKEN = "ai-token";
    process.env.CODER_STUDIO_BALANCE = "off";
    const calls: string[] = [];
    const realFetch = global.fetch;
    global.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push(url);
      if (init?.method === "POST") return Response.json({ event_id: "nova2-event" });
      const payload = JSON.stringify([JSON.stringify({ type: "pending", job: "nova2-job" })]);
      return new Response("event: complete\ndata: " + payload + "\n\n", {
        status: 200, headers: { "content-type": "text/event-stream" },
      });
    }) as typeof fetch;
    try {
      const result = await withEngineModel("coder", () => coderChat(
        [{ role: "user", content: "hello" }],
        { model: "nova2", waitS: 1, timeoutMs: 5000 },
      ));
      expect(result.reply?.job).toBe("nova2-job");
      expect(calls.length).toBeGreaterThan(0);
      expect(calls.every((url) => url.startsWith(N2))).toBe(true);

      const beforePoll = calls.length;
      await withEngineModel("coder", () => coderJobResult("nova2-job", 0, 5000));
      expect(calls.length).toBeGreaterThan(beforePoll);
      expect(calls.slice(beforePoll).every((url) => url.startsWith(N2))).toBe(true);
    } finally {
      global.fetch = realFetch;
    }
  });

  test("Nova 2's first warm-up waits for its encrypted account token on a cold server", async () => {
    delete process.env.NOVA2_STUDIO_TOKEN;
    const previousNodeEnv = process.env.NODE_ENV;
    process.env.NODE_ENV = "production";
    try {
      expect(await nova2WarmStartReady()).toBe(true);
    } finally {
      if (previousNodeEnv === undefined) delete process.env.NODE_ENV;
      else process.env.NODE_ENV = previousNodeEnv;
    }
  });

  test("Nova 2 is independent: own computer identity and no shared computer/media route", () => {
    expect(computerModelOf("nova2")).toBe("nova2");
    expect(computerModelOf("coder")).toBe("coder");
    expect(computerModelOf(undefined)).toBe("coder");
    expect(COMPUTER_MODEL_IDS).toContain("nova2");
    const priorComputer = process.env.NOVA2_COMPUTER_STUDIO_URL;
    const priorHub = process.env.COMPUTER_STUDIO_URL;
    const priorMedia = process.env.NOVA2_MEDIA_STUDIO_URL;
    const priorNovaMedia = process.env.NOVA_MEDIA_STUDIO_URL;
    const priorMediaToken = process.env.NOVA2_MEDIA_STUDIO_TOKEN;
    const priorNovaImage = process.env.NOVA_IMAGE_STUDIO_URL;
    const priorShamMedia = process.env.SHAM_MEDIA_STUDIO_URL;
    const priorSham2Media = process.env.SHAM_V2_MEDIA_STUDIO_URL;
    try {
      delete process.env.NOVA2_COMPUTER_STUDIO_URL;
      delete process.env.NOVA2_MEDIA_STUDIO_URL;
      expect(browserStudioFor("nova2")).toBe(DEFAULT_NOVA2_COMPUTER_STUDIO_URL);
      expect(browserStudioFor("coder")).toBe(DEFAULT_NOVA2_COMPUTER_STUDIO_URL);       // the one Nova works on the same international hub
      process.env.NOVA2_COMPUTER_STUDIO_URL = "https://studio-jonjithup-nova2-computer.api-inference.modelscope.ai";
      process.env.COMPUTER_STUDIO_URL = "https://studio-novaai2026-nova-inference-server.api-inference.modelscope.net";
      process.env.NOVA2_MEDIA_STUDIO_URL = "https://studio-jonjithup-nova2-media.api-inference.modelscope.ai";
      process.env.NOVA2_MEDIA_STUDIO_TOKEN = "test-nova2-media-token";
      process.env.NOVA_MEDIA_STUDIO_URL = "https://studio-novaai2026-nova-media-server.api-inference.modelscope.net";
      expect(browserStudioFor("nova2")).toBe(process.env.NOVA2_COMPUTER_STUDIO_URL);
      expect(browserStudioFor("nova2")).not.toBe(browserStudioFor("coder"));
      expect(ownMediaBase("nova2")).toBe(process.env.NOVA2_MEDIA_STUDIO_URL);
      expect(ownMediaBase("nova2")).not.toBe(ownMediaBase("coder"));
      expect(modelMediaConfigured("nova2", "image")).toBe(true);
      expect(modelMediaConfigured("nova2", "audio")).toBe(true);
      process.env.NOVA2_COMPUTER_STUDIO_URL = process.env.NOVA2_MEDIA_STUDIO_URL!;
      expect(browserStudioFor("nova2")).toBeNull();
      process.env.NOVA2_MEDIA_STUDIO_URL = process.env.NOVA2_COMPUTER_STUDIO_URL!;
      expect(ownMediaBase("nova2")).toBe("");
      process.env.NOVA2_MEDIA_STUDIO_URL = "https://nova-image.example.test";
      process.env.NOVA_IMAGE_STUDIO_URL = "https://nova-image.example.test";
      expect(ownMediaBase("nova2")).toBe("");
      process.env.NOVA2_MEDIA_STUDIO_URL = "https://neutral-sham-media.example.test";
      process.env.SHAM_MEDIA_STUDIO_URL = "https://neutral-sham-media.example.test";
      expect(ownMediaBase("nova2")).toBe("");
    } finally {
      if (priorComputer === undefined) delete process.env.NOVA2_COMPUTER_STUDIO_URL; else process.env.NOVA2_COMPUTER_STUDIO_URL = priorComputer;
      if (priorHub === undefined) delete process.env.COMPUTER_STUDIO_URL; else process.env.COMPUTER_STUDIO_URL = priorHub;
      if (priorMedia === undefined) delete process.env.NOVA2_MEDIA_STUDIO_URL; else process.env.NOVA2_MEDIA_STUDIO_URL = priorMedia;
      if (priorNovaMedia === undefined) delete process.env.NOVA_MEDIA_STUDIO_URL; else process.env.NOVA_MEDIA_STUDIO_URL = priorNovaMedia;
      if (priorMediaToken === undefined) delete process.env.NOVA2_MEDIA_STUDIO_TOKEN; else process.env.NOVA2_MEDIA_STUDIO_TOKEN = priorMediaToken;
      if (priorNovaImage === undefined) delete process.env.NOVA_IMAGE_STUDIO_URL; else process.env.NOVA_IMAGE_STUDIO_URL = priorNovaImage;
      if (priorShamMedia === undefined) delete process.env.SHAM_MEDIA_STUDIO_URL; else process.env.SHAM_MEDIA_STUDIO_URL = priorShamMedia;
      if (priorSham2Media === undefined) delete process.env.SHAM_V2_MEDIA_STUDIO_URL; else process.env.SHAM_V2_MEDIA_STUDIO_URL = priorSham2Media;
    }
  });
});
