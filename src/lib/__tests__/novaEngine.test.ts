import { coderStudioUrls, nova2Urls, novaRunsOnNova2, allEngineBases, withEngineModel, runsOnBigModel } from "@/lib/openCoderStudio";

const N2 = "https://nova2-chat.lightning.ai";
const N1 = "https://nova-cpu.lightning.ai";
const save = { ...process.env };
afterEach(() => { process.env = { ...save }; });

describe("Nova and Nova 2 are separate Lightning engines", () => {
  beforeEach(() => {
    process.env.NOVA_STUDIO_URLS = N1;
    process.env.NOVA2_STUDIO_URLS = N2;
    process.env.NOVA_LIGHTNING_TOKEN = "nova-token";
    process.env.NOVA2_LIGHTNING_TOKEN = "nova2-token";
    delete process.env.OPEN_CODER_STUDIO_URL;
    delete process.env.OPEN_CODER_STUDIO_URLS;
  });

  it("Nova uses only its dedicated CPU Studio; Nova 2 uses only its own Studio", () => {
    expect(novaRunsOnNova2()).toBe(false);
    expect(withEngineModel("coder", () => coderStudioUrls())).toEqual([N1]);
    expect(coderStudioUrls("nova2")).toEqual([N2]);
    expect(nova2Urls()).toEqual([N2]);
    expect(allEngineBases()).toEqual([N2, N1]);
    expect(runsOnBigModel("coder")).toBe(false);
    expect(runsOnBigModel("nova2")).toBe(true);
    expect(runsOnBigModel("lfm25")).toBe(false);
  });

  it("Nova does not borrow Nova 2 when its own pool is empty", () => {
    process.env.NOVA_STUDIO_URLS = "off";
    expect(coderStudioUrls("coder")).toEqual([]);
    expect(coderStudioUrls("nova2")).toEqual([N2]);
    expect(novaRunsOnNova2()).toBe(false);
    expect(runsOnBigModel("coder")).toBe(false);
    expect(runsOnBigModel("nova2")).toBe(true);
  });
});
