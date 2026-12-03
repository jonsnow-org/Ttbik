import { modelMediaConfigured } from "@/lib/modelMedia";

const ENV_KEYS = [
  "NOVA_IMAGE_STUDIO_URL", "NOVA_MEDIA_STUDIO_URL", "NOVA2_MEDIA_STUDIO_URL",
  "NOVA_IMAGE_LIGHTNING_TOKEN", "NOVA_MEDIA_LIGHTNING_TOKEN", "NOVA2_MEDIA_LIGHTNING_TOKEN",
  "MODELSCOPE_API_TOKEN", "MODELSCOPE_TOKEN", "OPEN_CODER_STUDIO_TOKEN",
] as const;
let saved: Record<string, string | undefined> = {};
beforeEach(() => {
  saved = {};
  for (const key of ENV_KEYS) { saved[key] = process.env[key]; delete process.env[key]; }
});
afterEach(() => {
  for (const key of ENV_KEYS) {
    const value = saved[key];
    if (value === undefined) delete process.env[key]; else process.env[key] = value;
  }
});

describe("model-owned media route preflight", () => {
  it("requires Nova's own Lightning image endpoint and credential", () => {
    expect(modelMediaConfigured("coder", "image")).toBe(false);
    process.env.MODELSCOPE_API_TOKEN = "old-ms-token";
    expect(modelMediaConfigured("coder", "image")).toBe(false);
    process.env.NOVA_IMAGE_STUDIO_URL = "https://nova-image.lightning.ai";
    expect(modelMediaConfigured("coder", "image")).toBe(false);
    process.env.NOVA_IMAGE_LIGHTNING_TOKEN = "nova-image-token";
    expect(modelMediaConfigured("coder", "image")).toBe(true);
    process.env.NOVA_IMAGE_STUDIO_URL = "https://studio-old.api-inference.modelscope.ai";
    expect(modelMediaConfigured("coder", "image")).toBe(false);
    process.env.NOVA_IMAGE_STUDIO_URL = "off";
    expect(modelMediaConfigured("coder", "image")).toBe(false);
  });

  it("requires Nova's own media endpoint and its matching Lightning credential for audio and video", () => {
    process.env.NOVA_MEDIA_STUDIO_URL = "https://nova-media.lightning.ai";
    expect(modelMediaConfigured("coder", "audio")).toBe(false);
    expect(modelMediaConfigured("coder", "video")).toBe(false);
    process.env.NOVA_MEDIA_LIGHTNING_TOKEN = "nova-media-token";
    expect(modelMediaConfigured("coder", "audio")).toBe(true);
    expect(modelMediaConfigured("coder", "video")).toBe(true);
    process.env.NOVA_MEDIA_STUDIO_URL = "https://studio-old.api-inference.modelscope.net";
    expect(modelMediaConfigured("coder", "audio")).toBe(false);
  });

  it("does not treat another model's private Studio or token as Nova's own route", () => {
    process.env.NOVA_MEDIA_STUDIO_URL = "https://shared-media.lightning.ai";
    process.env.NOVA2_MEDIA_STUDIO_URL = "https://shared-media.lightning.ai";
    process.env.NOVA2_MEDIA_LIGHTNING_TOKEN = "nova2-only-token";
    expect(modelMediaConfigured("coder", "audio")).toBe(false);
    expect(modelMediaConfigured("nova2", "audio")).toBe(false);
    process.env.NOVA_MEDIA_LIGHTNING_TOKEN = "nova-only-token";
    expect(modelMediaConfigured("coder", "audio")).toBe(false);
  });

  it("does not borrow Nova's endpoint or token for Nova 2, Sham Pro or unknown models", () => {
    process.env.NOVA_MEDIA_STUDIO_URL = "https://nova-media.lightning.ai";
    process.env.NOVA_MEDIA_LIGHTNING_TOKEN = "nova-token";
    expect(modelMediaConfigured("nova2", "audio")).toBe(false);
    expect(modelMediaConfigured("sham_v2", "video")).toBe(false);
    expect(modelMediaConfigured("unknown-model", "image")).toBe(false);
  });

  it("requires a distinct Lightning endpoint and token for Nova 2", () => {
    process.env.NOVA2_MEDIA_STUDIO_URL = "https://nova2-media.lightning.ai";
    expect(modelMediaConfigured("nova2", "audio")).toBe(false);
    process.env.NOVA2_MEDIA_LIGHTNING_TOKEN = "nova2-media-token";
    expect(modelMediaConfigured("nova2", "audio")).toBe(true);
    expect(modelMediaConfigured("nova2", "video")).toBe(true);
  });
});
