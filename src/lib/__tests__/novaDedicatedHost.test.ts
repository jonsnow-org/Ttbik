import { allEngineBases, coderStudioUrls, runsOnBigModel, splitJob } from "@/lib/openCoderStudio";

const NOVA_CPU = "https://nova-cpu.example.lightning.ai";
const NOVA2_35B = "https://studio-jonjithup-coder-inference-server-16.api-inference.modelscope.ai";
const saved = { ...process.env };

beforeEach(() => {
  process.env.NOVA2_STUDIO_URLS = NOVA2_35B;
  process.env.NOVA_STUDIO_URLS = NOVA_CPU;
  process.env.OPEN_CODER_STUDIO_URL = "https://studio-novaai2026-coder-inference-server.api-inference.modelscope.net";
  delete process.env.OPEN_CODER_STUDIO_URLS;
});

afterAll(() => {
  process.env = { ...saved };
});

describe("Nova's dedicated CPU endpoint", () => {
  test("routes the coder engine to Nova CPU and leaves Nova 2 on its independent 35B pool", () => {
    expect(coderStudioUrls("coder")).toEqual([NOVA_CPU]);
    expect(coderStudioUrls("nova2")).toEqual([NOVA2_35B]);
    expect(runsOnBigModel("coder")).toBe(false);
    expect(runsOnBigModel("nova2")).toBe(true);
  });

  test("preserves previous Nova 2 job indexes when the new Nova pool is added", () => {
    expect(allEngineBases()).toEqual([NOVA2_35B, NOVA_CPU]);
    const bases = allEngineBases();
    expect(bases[0]).toBe(NOVA2_35B);
    expect(bases[1]).toBe(NOVA_CPU);
    expect(splitJob("s0~legacy-job")).toEqual({ idx: 0, id: "legacy-job" });
    expect(splitJob("s1~new-nova-job")).toEqual({ idx: 1, id: "new-nova-job" });
  });

  test("accepts only HTTPS non-Sham endpoints for Nova's dedicated pool", () => {
    process.env.NOVA_STUDIO_URLS = [
      NOVA_CPU,
      "http://not-secure.example",
      "https://studio-nova-inference-server.example",
      "https://studio-sham-v2-server.example",
    ].join(",");
    expect(coderStudioUrls("coder")).toEqual([NOVA_CPU]);
    expect(coderStudioUrls("nova2")).toEqual([NOVA2_35B]);
  });

  test("off disables only the new Nova pool and leaves the historical route behavior intact", () => {
    process.env.NOVA_STUDIO_URLS = "off";
    expect(coderStudioUrls("coder")).toEqual([NOVA2_35B]);
    expect(coderStudioUrls("nova2")).toEqual([NOVA2_35B]);
  });
});
