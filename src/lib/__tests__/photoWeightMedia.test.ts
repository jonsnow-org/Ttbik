import { makePhotoMedia, photoWeightEndpoint, photoWeightProfile, PHOTO_WEIGHT_PROFILES } from "@/lib/photoWeightMedia";

describe("per-model photo weight routing", () => {
  const savedToken = process.env.NOVA_IMAGE_LIGHTNING_TOKEN;
  const savedMsToken = process.env.MODELSCOPE_API_TOKEN;
  const savedNovaUrl = process.env.NOVA_IMAGE_STUDIO_URL;
  beforeEach(() => {
    process.env.NOVA_IMAGE_STUDIO_URL = "https://epicrealism-image-test.lightning.ai";
    process.env.NOVA_IMAGE_LIGHTNING_TOKEN = "test-lightning-token";
    delete process.env.MODELSCOPE_API_TOKEN;
  });
  afterEach(() => {
    if (savedToken === undefined) delete process.env.NOVA_IMAGE_LIGHTNING_TOKEN;
    else process.env.NOVA_IMAGE_LIGHTNING_TOKEN = savedToken;
    if (savedMsToken === undefined) delete process.env.MODELSCOPE_API_TOKEN;
    else process.env.MODELSCOPE_API_TOKEN = savedMsToken;
    if (savedNovaUrl === undefined) delete process.env.NOVA_IMAGE_STUDIO_URL;
    else process.env.NOVA_IMAGE_STUDIO_URL = savedNovaUrl;
    jest.restoreAllMocks();
  });

  it("maps each remaining model to a different private image Studio and model repo", () => {
    const entries = Object.values(PHOTO_WEIGHT_PROFILES);
    expect(entries.map((x) => x.modelId)).toEqual(["coder"]);          // the donor candidates were removed on 2026-11-08; Sham v2 makes its pictures with its own internal generator
    expect(new Set(entries.map((x) => x.modelRepo)).size).toBe(entries.length);
    expect(new Set(entries.map((x) => x.defaultEndpoint)).size).toBe(entries.length);
    expect(photoWeightProfile("sham_v2")).toBeNull();
    expect(photoWeightProfile("coder")?.validationStatus).toBe("previously_passed");
    expect(photoWeightProfile("coder")?.modelRepo).toBe("novaai2026/epicrealism-image-test-models");
    expect(photoWeightProfile("qwen35-9b")).toBeNull();
    expect(photoWeightProfile("gemma4-e4b")).toBeNull();
    expect(photoWeightProfile("minicpmo45")).toBeNull();
  });

  it("rejects an unknown model without making any HTTP request or trying a fallback", async () => {
    const fetchImpl = jest.fn() as unknown as typeof fetch;
    const result = await makePhotoMedia("not-a-model", "A quiet street photograph", { fetchImpl });
    expect(result).toMatchObject({ type: "error", reason: "model_not_mapped" });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("refuses a selected model when its own Studio is not ready and never contacts another Studio", async () => {
    process.env.NOVA_IMAGE_LIGHTNING_TOKEN = "test-token";
    const urls: string[] = [];
    const fetchImpl = (async (url: string, init?: { method?: string; body?: string }) => {
      urls.push(url);
      if (init?.method === "POST") return { ok: true, json: async () => ({ event_id: "status-1" }) };
      return {
        ok: true,
        text: async () => 'event: complete\ndata: [{"phase":"error","model_repo":"novaai2026/epicrealism-image-test-models","error":"weights missing"}]\n\n',
      };
    }) as unknown as typeof fetch;
    const result = await makePhotoMedia("coder", "A realistic portrait of an adult woman", { fetchImpl });
    expect(result).toMatchObject({ type: "error", reason: "studio_not_ready" });
    expect(urls.length).toBe(2);
    expect(urls.every((url) => url.includes("epicrealism-image-test"))).toBe(true);
    expect(urls.some((url) => url.includes("cyberrealistic") || url.includes("realistic-vision") || url.includes("juggernaut"))).toBe(false);
  });

  it("uses only the selected model Studio and verifies the repo and checkpoint before returning an image", async () => {
    process.env.NOVA_IMAGE_LIGHTNING_TOKEN = "test-token";
    const profile = photoWeightProfile("coder")!;
    const checksum = profile.expectedCheckpointSha256 || "a".repeat(64);
    const urls: string[] = [];
    const calls: Array<{ url: string; body?: string }> = [];
    const bytes = Buffer.alloc(4096, 127);
    const fakeFetch = (async (url: string, init?: { method?: string; body?: string }) => {
      urls.push(url);
      calls.push({ url, body: init?.body });
      if (init?.method === "POST" && url.endsWith("/status")) {
        return { ok: true, json: async () => ({ event_id: "status-1" }) };
      }
      if (url.endsWith("/status/status-1")) {
        const sse = 'event: complete\ndata: [{"phase":"ready","model_repo":"' + profile.modelRepo + '","checkpoint_sha256":"' + checksum + '"}]\n\n';
        return { ok: true, text: async () => sse };
      }
      if (init?.method === "POST" && url.endsWith("/image")) {
        return { ok: true, json: async () => ({ event_id: "image-1" }) };
      }
      if (url.endsWith("/image/image-1")) {
        const sse = 'event: complete\ndata: [{"path":"tmp/rv6-test.png"},{"result":"image_generated","model_repo":"' + profile.modelRepo + '","checkpoint_sha256":"' + checksum + '","seconds":3.5}]\n\n';
        return { ok: true, text: async () => sse };
      }
      if (url.includes("/gradio_api/file=")) {
        return { ok: true, headers: { get: () => "image/png" }, arrayBuffer: async () => bytes };
      }
      throw new Error("Unexpected URL " + url);
    }) as unknown as typeof fetch;

    const result = await makePhotoMedia("coder", "A realistic portrait of an adult woman", { seed: 42, fetchImpl: fakeFetch, bypassNegativePrompt: true });
    expect(result.type).toBe("image");
    if (result.type !== "image") throw new Error("Expected image result");
    expect(result.metadata).toMatchObject({ model_repo: profile.modelRepo, checkpoint_sha256: checksum });
    expect(Buffer.from(result.b64, "base64")).toEqual(bytes);
    expect(urls.every((url) => url.includes("epicrealism-image-test"))).toBe(true);
    expect(urls.some((url) => url.includes("/gradio_api/file=/tmp/rv6-test.png"))).toBe(true);
    expect(JSON.parse(calls[2].body!).data).toEqual([
      "A realistic portrait of an adult woman", "", profile.resolution, profile.steps, profile.cfg, 42,
    ]);
  });

  it("waits for a warming Studio (phase=loading) instead of losing the picture to a cold start", async () => {
    process.env.NOVA_IMAGE_LIGHTNING_TOKEN = "test-token";
    const profile = photoWeightProfile("coder")!;
    const checksum = profile.expectedCheckpointSha256 || "a".repeat(64);
    let statusCalls = 0;
    const bytes = Buffer.alloc(4096, 127);
    const fakeFetch = (async (url: string, init?: { method?: string }) => {
      if (init?.method === "POST") return { ok: true, json: async () => ({ event_id: url.includes("status") ? `status-${++statusCalls}` : "image-1" }) };
      if (url.includes("/status/")) {
        const sse = statusCalls < 3
          ? 'event: complete\ndata: [{"phase":"loading"}]\n\n'
          : 'event: complete\ndata: [{"phase":"ready","model_repo":"' + profile.modelRepo + '","checkpoint_sha256":"' + checksum + '"}]\n\n';
        return { ok: true, text: async () => sse };
      }
      if (url.includes("/image/")) {
        const sse = 'event: complete\ndata: [{"path":"tmp/rv6-test.png"},{"result":"image_generated","model_repo":"' + profile.modelRepo + '","checkpoint_sha256":"' + checksum + '"}]\n\n';
        return { ok: true, text: async () => sse };
      }
      if (url.includes("/gradio_api/file=")) return { ok: true, headers: { get: () => "image/png" }, arrayBuffer: async () => bytes };
      throw new Error("Unexpected URL " + url);
    }) as unknown as typeof fetch;
    const result = await makePhotoMedia("coder", "A realistic portrait of an adult woman", { fetchImpl: fakeFetch });
    expect(result.type).toBe("image");
    expect(statusCalls).toBeGreaterThanOrEqual(3);       // it asked again while the Studio was still loading
  });

  it("rejects a wrong private model repo and hash without calling the image endpoint", async () => {
    process.env.NOVA_IMAGE_LIGHTNING_TOKEN = "test-token";
    const urls: string[] = [];
    const fakeFetch = (async (url: string, init?: { method?: string }) => {
      urls.push(url);
      if (init?.method === "POST") return { ok: true, json: async () => ({ event_id: "status-1" }) };
      const sse = 'event: complete\ndata: [{"phase":"ready","model_repo":"novaai2026/cyberrealistic-final-test-models","checkpoint_sha256":"' + "b".repeat(64) + '"}]\n\n';
      return { ok: true, text: async () => sse };
    }) as unknown as typeof fetch;
    const result = await makePhotoMedia("coder", "A realistic portrait of an adult woman", { fetchImpl: fakeFetch });
    expect(result).toMatchObject({ type: "error", reason: "model_identity_mismatch" });
    expect(urls.length).toBe(2);
    expect(urls.every((url) => url.includes("epicrealism-image-test"))).toBe(true);
  });

  it("allows per-model endpoint overrides without changing another model's destination", () => {
    expect(photoWeightEndpoint(photoWeightProfile("coder")!)).toContain("epicrealism-image-test.lightning.ai");
    process.env.NOVA_IMAGE_STUDIO_URL = "https://studio-old.api-inference.modelscope.ai";
    expect(photoWeightEndpoint(photoWeightProfile("coder")!)).toBe("");
    process.env.NOVA_IMAGE_STUDIO_URL = "off";
    expect(photoWeightEndpoint(photoWeightProfile("coder")!)).toBe("");
  });
});
