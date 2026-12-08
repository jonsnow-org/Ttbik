process.env.NOVA_LEGACY_ENGINE = "1";   // this suite is about the old Nova engine, kept only until it is deleted (src/lib/defaultModel.ts)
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

const OLD = ["https://nova-cpu.lightning.ai", "https://nova-cpu-replica.lightning.ai"];
const N2 = "https://nova2-chat.lightning.ai";

describe("Nova 2: its own model (35B on the international Studio) beside Nova", () => {
  const keep = { ...process.env };
  beforeEach(() => {
    process.env.NOVA_STUDIO_URLS = OLD.join(",");
    process.env.OPEN_CODER_STUDIO_URL = "";
    process.env.OPEN_CODER_STUDIO_URLS = "";
    process.env.NOVA_LIGHTNING_TOKEN = "nova-token";
    process.env.NOVA2_STUDIO_URLS = N2;
    process.env.NOVA2_LIGHTNING_TOKEN = "nova2-token";
    delete process.env.NOVA2_STUDIO_TOKEN;
  });
  afterAll(() => { process.env = keep; });

  test("Nova 2 reads ~8 tokens/s: it gets the small tool list (load_tools), Nova keeps the full fixed list", () => {
    const msgs = [{ role: "user", content: "من انت" }] as never;
    const tools = (m: "coder" | "nova2") => withEngineModel(m, () => coderToolsFor(true, true, msgs));
    const size = (m: "coder" | "nova2") => JSON.stringify(tools(m)).length;
    expect(size("nova2")).toBeLessThan(6000);                       // bounded: ~2,000 tokens at most
    // One fixed tool list now serves both models (the 2026-12-02 tuning replaced the per-model lists): Nova 2's schemas are never
    // BIGGER than Nova's, so a slow 35B Studio is not handed a heavier prompt than the CPU one.
    expect(size("nova2")).toBeLessThanOrEqual(size("coder"));
    const names = (tools("nova2") as { function: { name: string } }[]).map((t) => t.function.name);
    expect(names).toContain("ask_user");
    expect(names).toContain("delegate");
  });

  test("Nova 2 agents use its own pool and only one serial child on its single Studio", () => {
    expect(withEngineModel("nova2", () => agentsAllowedFor())).toBe(true);
    expect(withEngineModel("coder", () => agentsAllowedFor())).toBe(true);
    expect(withEngineModel("nova2", () => maxParallelAgentsForStudios(1))).toBe(1);
    expect(withEngineModel("nova2", () => maxParallelAgentsForStudios(1, true))).toBe(0);
    // Nova needs two Studios before it may start a child (only Nova 2 has the serial single-Studio exception).
    expect(withEngineModel("coder", () => maxParallelAgentsForStudios(1))).toBe(0);
    expect(withEngineModel("coder", () => maxParallelAgentsForStudios(2))).toBeGreaterThan(0);
    delete process.env.NOVA2_STUDIO_TOKEN;
    expect(tokenFor(N2)).not.toContain("cn-token");
  });

  test("Nova and Nova 2 never share an inference Studio", () => {
    expect(withEngineModel("coder", () => coderStudioUrls())).toEqual(OLD);
    expect(withEngineModel("nova2", () => coderStudioUrls())).toEqual([N2]);
    expect(withEngineModel("nova2", () => currentEngineModel())).toBe("nova2");
    expect(isEngineModel("nova2")).toBe(true);
  });

  test("the job-index space only grows at the end: no job of Nova changes its number", () => {
    const all = allEngineBases();
    expect(all[0]).toBe(N2);
    expect(all.filter((x) => x === N2).length).toBe(1);
    process.env.NOVA2_STUDIO_URLS = "off";
    expect(allEngineBases()).toEqual(OLD);
  });

  test("only https addresses of non-Sham, non-hub Studios are accepted", () => {
    process.env.NOVA2_STUDIO_URLS = `${N2},http://x.example,https://studio-novaai2026-nova-inference-server.api-inference.modelscope.net,https://studio-x-sham-v2-server.api-inference.modelscope.ai`;
    expect(nova2Urls()).toEqual([N2]);
  });

  test("each Studio gets its own account's token", () => {
    process.env.NOVA2_LIGHTNING_TOKEN = "ai-token";
    expect(tokenFor(N2)).toBe("ai-token");
    expect(tokenFor(OLD[0])).toBe("nova-token");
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
    expect(tokenFor(N2)).toBe("explicit-lightning-token");
    expect(nova2TokenSet()).toBe(true);
  });

  test("there is no separate Nova 2 entry in the picker (one Nova only)", () => {
    expect(DEFAULT_MODELS.find((x) => x.id === "nova2")).toBeUndefined();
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
    const priorMediaToken = process.env.NOVA2_MEDIA_LIGHTNING_TOKEN;
    const priorNovaImage = process.env.NOVA_IMAGE_STUDIO_URL;
    const priorShamMedia = process.env.SHAM_MEDIA_STUDIO_URL;
    const priorSham2Media = process.env.SHAM_V2_MEDIA_STUDIO_URL;
    try {
      delete process.env.NOVA2_COMPUTER_STUDIO_URL;
      delete process.env.NOVA2_MEDIA_STUDIO_URL;
      // No built-in computer Studio any more: unset = no desktop (never a shared hub).
      expect(DEFAULT_NOVA2_COMPUTER_STUDIO_URL).toBe("");
      expect(browserStudioFor("nova2")).toBeNull();
      process.env.COMPUTER_STUDIO_URL = "https://nova-computer.lightning.ai";
      expect(browserStudioFor("coder")).toBe("https://nova-computer.lightning.ai");
      process.env.NOVA2_COMPUTER_STUDIO_URL = "https://nova2-computer.lightning.ai";
      process.env.NOVA_COMPUTER_STUDIO_URL = "https://nova-computer.lightning.ai";
      process.env.NOVA2_MEDIA_STUDIO_URL = "https://nova2-media.lightning.ai";
      process.env.NOVA2_MEDIA_LIGHTNING_TOKEN = "test-nova2-media-token";
      process.env.NOVA_MEDIA_STUDIO_URL = "https://nova-media.lightning.ai";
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
      // The SAME Studio as Nova's photo generator is refused (two different hosts are two different Studios, and allowed).
      process.env.NOVA2_MEDIA_STUDIO_URL = "https://nova-image.lightning.ai";
      process.env.NOVA_IMAGE_STUDIO_URL = "https://nova-image.lightning.ai";
      expect(ownMediaBase("nova2")).toBe("");
      process.env.NOVA2_MEDIA_STUDIO_URL = "https://neutral-sham-media.lightning.ai";
      process.env.SHAM_MEDIA_STUDIO_URL = "https://neutral-sham-media.example.test.lightning.ai";
      expect(ownMediaBase("nova2")).toBe("");
    } finally {
      if (priorComputer === undefined) delete process.env.NOVA2_COMPUTER_STUDIO_URL; else process.env.NOVA2_COMPUTER_STUDIO_URL = priorComputer;
      if (priorHub === undefined) delete process.env.COMPUTER_STUDIO_URL; else process.env.COMPUTER_STUDIO_URL = priorHub;
      if (priorMedia === undefined) delete process.env.NOVA2_MEDIA_STUDIO_URL; else process.env.NOVA2_MEDIA_STUDIO_URL = priorMedia;
      if (priorNovaMedia === undefined) delete process.env.NOVA_MEDIA_STUDIO_URL; else process.env.NOVA_MEDIA_STUDIO_URL = priorNovaMedia;
      if (priorMediaToken === undefined) delete process.env.NOVA2_MEDIA_LIGHTNING_TOKEN; else process.env.NOVA2_MEDIA_LIGHTNING_TOKEN = priorMediaToken;
      if (priorNovaImage === undefined) delete process.env.NOVA_IMAGE_STUDIO_URL; else process.env.NOVA_IMAGE_STUDIO_URL = priorNovaImage;
      if (priorShamMedia === undefined) delete process.env.SHAM_MEDIA_STUDIO_URL; else process.env.SHAM_MEDIA_STUDIO_URL = priorShamMedia;
      if (priorSham2Media === undefined) delete process.env.SHAM_V2_MEDIA_STUDIO_URL; else process.env.SHAM_V2_MEDIA_STUDIO_URL = priorSham2Media;
    }
  });
});
