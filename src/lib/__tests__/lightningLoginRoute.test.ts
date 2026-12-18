import { NextRequest } from "next/server";

const store: Record<string, string> = {};
jest.mock("@/lib/hostedSecrets", () => ({
  getSecret: async (n: string) => store[n] || "",
  setSecret: async (n: string, v: string) => { store[n] = v; },
}));
import { GET, PUT } from "@/app/api/ops/lightning-login/route";

const req = (method: string, auth?: string, body?: string) =>
  new NextRequest("http://x/api/ops/lightning-login", { method, headers: auth ? { authorization: auth } : {}, body });
const login = JSON.stringify({ access_token: "a", refresh_token: "r", refresh_expires_at: 1 });

describe("lightning-login route (keeper store)", () => {
  beforeEach(() => { process.env.CRON_SECRET = "cron-test"; delete store.AI_LIGHTNING_LOGIN; });
  test("no bearer = 403 for both verbs", async () => {
    expect((await GET(req("GET"))).status).toBe(403);
    expect((await PUT(req("PUT", "Bearer wrong", login))).status).toBe(403);
  });
  test("empty store = 404; a stored login is returned", async () => {
    expect((await GET(req("GET", "Bearer cron-test"))).status).toBe(404);
    expect((await PUT(req("PUT", "Bearer cron-test", login))).status).toBe(200);
    const r = await GET(req("GET", "Bearer cron-test"));
    expect(r.status).toBe(200);
    expect(await r.text()).toBe(login);
  });
  test("a body that is not a Lightning login is refused and stores nothing", async () => {
    expect((await PUT(req("PUT", "Bearer cron-test", "not json"))).status).toBe(400);
    expect((await PUT(req("PUT", "Bearer cron-test", JSON.stringify({ access_token: "a" })))).status).toBe(400);
    expect(store.AI_LIGHTNING_LOGIN).toBeUndefined();
  });
});
