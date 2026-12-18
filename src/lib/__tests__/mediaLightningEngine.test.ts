// The Lightning Studio's media engine is the last one tried, and only while its registry record is ready, fresh and a tunnel address.
jest.mock("@/lib/mediaSocial", () => ({ mediaBotToken: () => "t", mediaDb: async () => null }));
import { _resetLightningEngine, getLightningEngineUrl } from "../mediaFrontDoor";

const NOW = 1_800_000_000_000;
const res = (body: unknown, ok = true) => (async () => ({ ok, json: async () => body })) as unknown as typeof fetch;
beforeEach(() => _resetLightningEngine());

describe("Lightning media engine", () => {
  it("uses a ready, fresh tunnel address", async () => {
    expect(await getLightningEngineUrl(res({ url: "https://a-b-c.trycloudflare.com", phase: "ready", t: NOW / 1000 - 60 }), NOW)).toBe("https://a-b-c.trycloudflare.com");
  });
  it("ignores a record that is not ready, is old, or is not a tunnel address", async () => {
    for (const body of [
      { url: "https://a-b-c.trycloudflare.com", phase: "starting", t: NOW / 1000 },
      { url: "https://a-b-c.trycloudflare.com", phase: "ready", t: NOW / 1000 - 700 },
      { url: "https://evil.example.com", phase: "ready", t: NOW / 1000 },
      { url: "http://a-b-c.trycloudflare.com", phase: "ready", t: NOW / 1000 },
    ]) {
      _resetLightningEngine();
      expect(await getLightningEngineUrl(res(body), NOW)).toBe("");
    }
  });
  it("reads the registry at most once a minute and survives errors", async () => {
    const f = jest.fn(async () => { throw new Error("offline"); }) as unknown as typeof fetch;
    expect(await getLightningEngineUrl(f, NOW)).toBe("");
    expect(await getLightningEngineUrl(f, NOW + 30_000)).toBe("");
    expect(f).toHaveBeenCalledTimes(1);
    await getLightningEngineUrl(f, NOW + 61_000);
    expect(f).toHaveBeenCalledTimes(2);
  });
});
