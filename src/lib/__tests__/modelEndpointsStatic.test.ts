// The fixed address of a model (the computer hub on a Sprite) is only the FALLBACK: a fresh runner record wins (Fly.io answered 402 billing_blocked on 2026-12-16 while a runner hub was live).
const REC = (url: string, ageSec: number) => ({ url, t: Math.floor(Date.now() / 1000) - ageSec, phase: "ready" });

async function resolveComputer(record: unknown | null) {
  jest.resetModules();
  (process.env as Record<string, string>).NODE_ENV = "production";
  process.env.CRON_SECRET = "cron-test";
  delete process.env.MODEL_STATIC_COMPUTER;
  global.fetch = jest.fn(async () => ({ ok: record !== null, json: async () => record })) as unknown as typeof fetch;
  const m = await import("@/lib/modelEndpoints");
  const live = await m.liveEndpoint("computer");
  (process.env as Record<string, string>).NODE_ENV = "test";
  return live?.url ?? null;
}

describe("a fixed address is the fallback, not the winner", () => {
  test("a fresh runner record is used over the Sprite", async () => {
    expect(await resolveComputer(REC("https://live-hub.trycloudflare.com", 30))).toBe("https://live-hub.trycloudflare.com");
  });
  test("no record: the fixed Sprite address", async () => {
    expect(await resolveComputer(null)).toBe("https://nova-computer-test-b7knh.sprites.app");
  });
  test("a stale record: the fixed Sprite address", async () => {
    expect(await resolveComputer(REC("https://old-hub.trycloudflare.com", 3 * 3600))).toBe("https://nova-computer-test-b7knh.sprites.app");
  });
});
