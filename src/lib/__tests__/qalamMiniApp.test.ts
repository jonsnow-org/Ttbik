// Qalam in the Mini App (owner 2026-12-10): it is in the picker, the owner can select it, and a message reaches Qalam's own server and comes back word for word.
import { appOp } from "@/lib/coderApp";
import { bindingFor } from "@/lib/miniAppBinding";
import { qalamBases, qalamChat, qalamHealth, qalamKey } from "@/lib/qalamHost";
import { createHmac } from "crypto";
import { fakeBot, fakeDb } from "./coderFakes";
import { navTabs } from "@/app/coder-app/_nova/NovaApp";
import { hostLine } from "@/app/coder-app/_nova/QalamScreen";

const OWNER = 4242;
const USER = 9001;
const botRow = { id: "bot1", token: "T", webhookSecret: "whs", isActive: true, template: "NOVA_BOT" } as any;
const KEY = createHmac("sha256", "cron-secret").update("model-token:qalam").digest("hex");

beforeEach(() => {
  process.env.SUPER_ADMIN_TELEGRAM_ID = String(OWNER);
  process.env.CODER_TOKEN_KEY = "test-key";
  process.env.CRON_SECRET = "cron-secret";
  process.env.SHAM_V2_URL = "https://sham2.test.lightning.ai";
  process.env.SHAM_V2_LIGHTNING_TOKEN = "sham2-token";
  delete process.env.QALAM_URL;
});

/** A fake of Qalam's server: records the call, answers /health and /chat the way qalam/serve/server.py does. */
function fakeQalam(opts: { chat?: (b: any) => { status: number; body: any }; health?: any } = {}) {
  const calls: { url: string; auth?: string; body?: any }[] = [];
  const fetchImpl = (async (url: string, init?: any) => {
    const u = String(url);
    const body = init?.body ? JSON.parse(init.body) : undefined;
    calls.push({ url: u, auth: init?.headers?.authorization, body });
    if (u.startsWith("http://qalam:8800/health")) return new Response(JSON.stringify(opts.health ?? { ok: true, model: "qalam", phase: "idle", loaded: false, step: null, sha: null, error: null }), { status: 200 });
    if (u.startsWith("http://qalam:8800/chat")) { const r = (opts.chat || (() => ({ status: 200, body: { ok: true, reply: " في في في", step: 3483, sha: "1543c3b7e418", why: "merged", prompt_tokens: 4, new_tokens: 3, load_ms: 2900, gen_ms: 500, total_ms: 4600 } })))(body); return new Response(JSON.stringify(r.body), { status: r.status }); }
    if (u.includes("qalam-state/")) return new Response(u.endsWith("last_slice.json") ? JSON.stringify({ end_step: 3483, held_after: 7.9058, decision: "no-change", t: 1796902604 }) : "", { status: u.endsWith("last_slice.json") ? 200 : 404 });
    return new Response("{}", { status: 404 });
  }) as unknown as typeof fetch;
  return { calls, fetchImpl };
}

describe("Qalam is a model the owner can pick", () => {
  it("the owner's model list contains Qalam, hidden from users and ready; picking it is saved", async () => {
    const db = fakeDb();
    const { bot } = fakeBot();
    const ctx = { db, bot, botRow };
    const list = await appOp({ chatId: OWNER, tier: "owner" }, "models", {}, ctx);
    const q = list.owner.find((m: any) => m.id === "qalam");
    expect(q).toMatchObject({ visible: false, ready: true, access: "owner_only" });
    expect(list.models.some((m: any) => m.id === "qalam")).toBe(false);       // the public list never has it; the picker shows the owner list (d.owner || d.models)
    const saved = await appOp({ chatId: OWNER, tier: "owner" }, "settings", { model: "qalam" }, ctx);
    expect(saved.model).toBe("qalam");
    const me = await appOp({ chatId: OWNER, tier: "owner" }, "me", {}, ctx);
    expect(me.settings.model).toBe("qalam");
    const asUser = await appOp({ chatId: USER, tier: "user" }, "models", {}, ctx);
    expect(asUser.models.some((m: any) => m.id === "qalam")).toBe(false);     // nobody else sees it until the owner switches it on
    await expect(appOp({ chatId: USER, tier: "user" }, "settings", { model: "qalam" }, ctx)).rejects.toMatchObject({ status: 400 });
  });

  it("the Mini App binding gives Qalam its own screen: no chat list, schedules or Nova thread page", () => {
    const b = bindingFor("qalam");
    expect(b).toMatchObject({ model: "qalam", family: "qalam", schedules: false, threadPage: false, tldm: false });
    expect(navTabs({ computer: true } as never, "qalam")).toEqual(["home", "settings"]);
    expect(navTabs({ computer: true } as never, "sham_v2")).toContain("computer");
  });
});

describe("a message to Qalam", () => {
  it("goes to Qalam's own server with the derived key and comes back unchanged, with the checkpoint step and the timing", async () => {
    const db = fakeDb();
    const { bot } = fakeBot();
    const q = fakeQalam();
    const r = await appOp({ chatId: OWNER, tier: "owner" }, "qalam_chat", { text: "القاهرة هي" }, { db, bot, botRow, fetchImpl: q.fetchImpl });
    expect(r).toMatchObject({ ok: true, reply: " في في في", step: 3483, totalMs: 4600, loadMs: 2900, newTokens: 3 });
    const call = q.calls.find((c) => c.url === "http://qalam:8800/chat")!;
    expect(call.auth).toBe(`Bearer ${KEY}`);
    expect(call.body).toMatchObject({ text: "القاهرة هي" });            // nothing is added to the prompt
  });

  it("a host that is down says so (no other model answers); a busy host says busy", async () => {
    const db = fakeDb();
    const { bot } = fakeBot();
    const down = (async () => { throw new TypeError("fetch failed"); }) as unknown as typeof fetch;
    const r = await appOp({ chatId: OWNER, tier: "owner" }, "qalam_chat", { text: "hi" }, { db, bot, botRow, fetchImpl: down });
    expect(r).toMatchObject({ ok: false, status: 503 });
    expect(String(r.error)).toMatch(/Qalam/);
    const busy = fakeQalam({ chat: () => ({ status: 429, body: { ok: false, error: "busy: Qalam is answering someone else" } }) });
    const b = await appOp({ chatId: OWNER, tier: "owner" }, "qalam_chat", { text: "hi" }, { db, bot, botRow, fetchImpl: busy.fetchImpl });
    expect(b).toMatchObject({ ok: false, status: 429 });
  });

  it("a user cannot reach Qalam while it is owner-only; an empty message is refused", async () => {
    const db = fakeDb();
    const { bot } = fakeBot();
    const q = fakeQalam();
    await expect(appOp({ chatId: USER, tier: "user" }, "qalam_chat", { text: "hi" }, { db, bot, botRow, fetchImpl: q.fetchImpl })).rejects.toMatchObject({ status: 403 });
    await expect(appOp({ chatId: USER, tier: "user" }, "qalam_host", {}, { db, bot, botRow, fetchImpl: q.fetchImpl })).rejects.toMatchObject({ status: 403 });
    expect(q.calls).toHaveLength(0);
    await expect(appOp({ chatId: OWNER, tier: "owner" }, "qalam_chat", { text: "  " }, { db, bot, botRow, fetchImpl: q.fetchImpl })).rejects.toMatchObject({ status: 400 });
  });

  it("send as an agent task is refused while Qalam is selected (it answers in its own screen)", async () => {
    const db = fakeDb();
    const { bot } = fakeBot();
    const ctx = { db, bot, botRow };
    await appOp({ chatId: OWNER, tier: "owner" }, "settings", { model: "qalam" }, ctx);
    await expect(appOp({ chatId: OWNER, tier: "owner" }, "send", { text: "hello" }, ctx)).rejects.toMatchObject({ status: 400 });
  });

  it("qalam_host: the host's phase and the step it holds, plus what training published", async () => {
    const db = fakeDb();
    const { bot } = fakeBot();
    const q = fakeQalam({ health: { ok: true, model: "qalam", phase: "ready", loaded: true, step: 3483, sha: "1543c3b7e418", error: null } });
    const r = await appOp({ chatId: OWNER, tier: "owner" }, "qalam_host", {}, { db, bot, botRow, fetchImpl: q.fetchImpl });
    expect(r.host).toMatchObject({ reachable: true, phase: "ready", loaded: true, step: 3483, via: "internal" });
  });
});

describe("the host client", () => {
  it("tries the internal address, then the public one; QALAM_URL overrides; no CRON_SECRET means no key", async () => {
    expect(qalamBases({})).toEqual(["http://qalam:8800", "https://89-168-89-15.sslip.io/qalam-srv"]);
    expect(qalamBases({ QALAM_URL: "https://a.test/x/, https://b.test" })).toEqual(["https://a.test/x", "https://b.test"]);
    expect(qalamKey({})).toBe("");
    const seen: string[] = [];
    const f = (async (u: string) => { seen.push(String(u)); if (String(u).startsWith("http://")) throw new TypeError("no route"); return new Response(JSON.stringify({ ok: true, model: "qalam", phase: "ready", loaded: true, step: 9, sha: "x", error: null }), { status: 200 }); }) as unknown as typeof fetch;
    const h = await qalamHealth(f, {});
    expect(h).toMatchObject({ reachable: true, via: "public", step: 9 });
    expect(seen).toEqual(["http://qalam:8800/health", "https://89-168-89-15.sslip.io/qalam-srv/health"]);
    expect(await qalamChat("x", {}, f, {})).toMatchObject({ ok: false, status: 503 });
  });

  it("the screen's status line is honest for every phase", () => {
    const h = (o: object) => ({ reachable: true, phase: "idle", loaded: false, step: null, sha: null, error: null, ...o }) as never;
    expect(hostLine(null, true).dot).toBe("#9ca3af");
    expect(hostLine(h({ reachable: false, phase: "down" }), false).dot).toBe("#ef4444");
    expect(hostLine(h({ phase: "loading" }), false).text).toMatch(/loading/);
    expect(hostLine(h({ phase: "ready", loaded: true, step: 3483 }), true).text).toMatch(/3483/);
    expect(hostLine(h({}), false).dot).toBe("#22c55e");
  });
});
