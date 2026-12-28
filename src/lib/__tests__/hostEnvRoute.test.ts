// The one-time settings delivery to the Lightning Studio (src/app/api/ops/host-env): only the Studio's host token, only once, never the wallet phrase.
const claim = jest.fn();
jest.mock("@/lib/hostingOps", () => {
  const real = jest.requireActual("@/lib/hostingOps");
  return { ...real, claimHostEnv: (...a: unknown[]) => claim(...a) };
});
jest.mock("@/lib/prisma", () => ({ prisma: {} }));
import { NextRequest } from "next/server";
import { derivedToken } from "@/lib/modelEndpoints";
import { POST } from "@/app/api/ops/host-env/route";
import { HOST_ENV_NEVER } from "@/lib/hostingOps";

const OLD = { ...process.env };
let now: jest.SpyInstance;
beforeEach(() => {
  // the route closes for good at HOST_ENV_CLOSES (2026-12-25): the delivery tests run with the clock pinned before it (CI broke on the closing day)
  now = jest.spyOn(Date, "now").mockReturnValue(Date.parse("2026-12-20T00:00:00Z"));
  claim.mockReset(); claim.mockResolvedValue(true);
  process.env = { ...OLD, CRON_SECRET: "c".repeat(40), DATABASE_URL: "postgres://x", MASTER_TON_MNEMONIC: "word ".repeat(24).trim(), NEXT_PUBLIC_OWNER_ID: "1" };
});
afterEach(() => now.mockRestore());
afterAll(() => { process.env = OLD; });
const req = (h: Record<string, string>) => new NextRequest("https://ttbik.example/api/ops/host-env", { method: "POST", headers: h });

describe("host-env", () => {
  it("is closed for everyone once the delivery window has ended", async () => {
    now.mockReturnValue(Date.parse("2026-12-25T00:00:01Z"));
    const r = await POST(req({ "x-host-model": "shampro", authorization: `Bearer ${derivedToken("shampro")}` }));
    expect(r.status).toBe(403);
    expect(claim).not.toHaveBeenCalled();
  });

  it("gives the settings once to the Sham Pro host token, without the wallet phrase", async () => {
    const r = await POST(req({ "x-host-model": "shampro", authorization: `Bearer ${derivedToken("shampro")}` }));
    expect(r.status).toBe(200);
    const b = await r.json();
    expect(b.env.DATABASE_URL).toBe("postgres://x");
    for (const k of HOST_ENV_NEVER) expect(b.env).not.toHaveProperty(k);
    expect(claim).toHaveBeenCalledWith("lightning");
  });
  it("refuses a second delivery", async () => {
    claim.mockResolvedValue(false);
    const r = await POST(req({ "x-host-model": "shampro", authorization: `Bearer ${derivedToken("shampro")}` }));
    expect(r.status).toBe(403);
  });
  it("refuses a wrong or missing token and other models, without claiming", async () => {
    for (const h of [{}, { "x-host-model": "shampro", authorization: "Bearer nope" }, { "x-host-model": "qalam", authorization: `Bearer ${derivedToken("qalam")}` }]) {
      expect((await POST(req(h as Record<string, string>))).status).toBe(403);
    }
    expect(claim).not.toHaveBeenCalled();
  });
  it("refuses when the site has no CRON_SECRET (no token can match)", async () => {
    delete process.env.CRON_SECRET;
    expect((await POST(req({ "x-host-model": "shampro", authorization: "Bearer " }))).status).toBe(403);
  });
});
