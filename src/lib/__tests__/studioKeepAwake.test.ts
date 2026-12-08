import { keepAwakeOnce, keepNova2AwakeOnce, parseAiStudioUrl, parseStudioUrl, studiosToKeepAwake } from "../studioKeepAwake";

describe("studioKeepAwake", () => {
  it("parses only Lightning service URLs", () => {
    expect(parseStudioUrl("https://sham-pro-serve.lightning.ai/")).toEqual({
      owner: "lightning", name: "sham-pro-serve", url: "https://sham-pro-serve.lightning.ai",
    });
    expect(parseAiStudioUrl("https://nova-cpu.lightning.ai")?.name).toBe("nova-cpu");
    expect(parseStudioUrl("https://studio-novaai2026-sham-v2-server.api-inference.modelscope.net/")).toBeNull();
    expect(parseAiStudioUrl("https://studio-jonjithup-coder-inference-server-16.api-inference.modelscope.ai")).toBeNull();
    expect(parseStudioUrl("https://ttbik-gate.jonsnowx1r.workers.dev")).toBeNull();
  });

  it("covers only explicitly configured model endpoints and deduplicates them", () => {
    const services = studiosToKeepAwake({
      NOVA_STUDIO_URLS: "https://nova-cpu.lightning.ai,https://nova-cpu-2.lightning.ai",
      NOVA_MEDIA_STUDIO_URL: "https://nova-media.lightning.ai",
      SHAM_V2_URL: "https://sham-pro.lightning.ai",
      OPEN_CODER_STUDIO_URL: "https://retired-lightning-training.lightning.ai",
      SHAM_MODELSCOPE_URL: "https://studio-novaai2026-sham-v1-server.api-inference.modelscope.net",
    });
    const names = services.map((service) => service.name);
    expect(names).toEqual(["nova-cpu", "nova-cpu-2", "nova-media", "sham-pro"]);
    expect(new Set(names).size).toBe(names.length);
    expect(names).not.toContain("retired-lightning-training");
  });

  it("pings running Lightning endpoints with their own bearer token and never calls ModelScope control-plane APIs", async () => {
    const calls: string[] = [];
    const fetchFn = (async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method || "GET"} ${url} ${(init?.headers as Record<string, string>)?.Authorization || ""}`);
      return new Response("ready", { status: 200 });
    }) as unknown as typeof fetch;
    const result = await keepAwakeOnce(fetchFn, {
      NOVA_STUDIO_URLS: "https://nova-cpu.lightning.ai",
      NOVA_LIGHTNING_TOKEN: "nova-token",
      NOVA_MEDIA_STUDIO_URL: "https://nova-media.lightning.ai",
      NOVA_MEDIA_LIGHTNING_TOKEN: "media-token",
      SHAM_V2_URL: "https://sham-pro.lightning.ai",
      SHAM_V2_LIGHTNING_TOKEN: "sham-token",
    });
    expect(result).toEqual({
      "nova-cpu": "200", "nova-media": "200", "sham-pro": "200",
    });
    expect(calls).toContain("GET https://nova-cpu.lightning.ai/ Bearer nova-token");
    expect(calls).toContain("GET https://nova-media.lightning.ai/ Bearer media-token");
    expect(calls).toContain("GET https://sham-pro.lightning.ai/ Bearer sham-token");
    expect(calls.every((call) => !call.includes("modelscope"))).toBe(true);
    expect(await keepAwakeOnce(fetchFn, {})).toEqual({});
  });

  it("keeps Nova 2's separately provisioned Lightning service awake with its own token", async () => {
    const calls: string[] = [];
    const fetchFn = (async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method || "GET"} ${url} ${(init?.headers as Record<string, string>)?.Authorization || ""}`);
      return new Response("ready", { status: 200 });
    }) as unknown as typeof fetch;
    const urls = ["https://nova2-chat.lightning.ai"];
    expect(await keepNova2AwakeOnce(urls, "nova2-token", fetchFn)).toEqual({ "nova2-chat": "200" });
    expect(calls).toContain("GET https://nova2-chat.lightning.ai/ Bearer nova2-token");
    expect(calls.every((call) => !call.includes("modelscope"))).toBe(true);
    expect(await keepNova2AwakeOnce(urls, "", fetchFn)).toEqual({ "nova2-chat": "no_token" });
  });
});
