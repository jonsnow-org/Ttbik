process.env.NOVA_LEGACY_ENGINE = "1";   // this suite is about the old Nova engine, kept only until it is deleted (src/lib/defaultModel.ts)
import {
  memoryStore, normLink, normProject, normTargetSettings, forbidsLinks, inQuiet, handleMyChatMember, runPromoTick, pickProject, dueTargets,
  acceptComposed, PERMANENT_SEND_ERROR, templateText, textHash, newTarget, verifyTarget, LIMITS, postNow, checkDeletions, looksDeleted, type Target,
} from "@/lib/promoSupervisor";
import { refreshTgFeatures, setTgAudience, _resetTgFeatures } from "@/lib/tgFeatures";

process.env.SUPER_ADMIN_TELEGRAM_ID = process.env.SUPER_ADMIN_TELEGRAM_ID || "777";
const OWNER = process.env.SUPER_ADMIN_TELEGRAM_ID!.split(",")[0].trim();

// noon in Istanbul (UTC+3) = 09:00Z: outside the default quiet hours 23–9
const NOON = new Date("2026-11-25T09:00:00Z");

function fakeApi(over: Partial<Record<string, (p: any) => any>> = {}) {
  const calls: { m: string; p: any }[] = [];
  const handler = (m: string) => async (p: any) => { calls.push({ m, p }); if (over[m]) return over[m]!(p); return m === "getChat" ? { id: p.chat_id, type: "supergroup", title: "Group", description: "" } : m === "getChatMember" ? { status: "member" } : true; };
  const api: any = { raw: new Proxy({}, { get: (_t, m: string) => handler(m) }) };
  return { api, calls };
}
const ready = (over: Partial<Target> = {}): Target => ({ ...newTarget("-1001", "bot1"), title: "Group", type: "supergroup", status: "member", allowLinks: true, enabled: true, ...over });

describe("promotion supervisor: validation", () => {
  it("normalises links and refuses non-https", () => {
    expect(normLink("@JobsBot")).toBe("https://t.me/JobsBot");
    expect(normLink("t.me/StoreBot")).toBe("https://t.me/StoreBot");
    expect(() => normLink("http://x.com")).toThrow("https");
    expect(() => normLink("not a link")).toThrow();
    expect(() => normProject({ title: " ", link: "@JobsBot" })).toThrow("title");
  });
  it("clamps the owner's settings to the safe ranges", () => {
    expect(normTargetSettings({ cadenceH: 1, maxPerDay: 50, quietFrom: 30 })).toEqual({ cadenceH: LIMITS.minCadenceH, maxPerDay: LIMITS.maxPerDayCap, quietFrom: 23 });
  });
  it("spots a group description that forbids links (Arabic and English)", () => {
    expect(forbidsLinks("قوانين: يمنع نشر الروابط")).toBe(true);
    expect(forbidsLinks("ممنوع الإعلانات")).toBe(true);
    expect(forbidsLinks("No links please")).toBe(true);
    expect(forbidsLinks("مجموعة للبرمجة، شاركوا مشاريعكم")).toBe(false);
  });
  it("quiet hours are read in Istanbul time, across midnight too", () => {
    expect(inQuiet(new Date("2026-11-25T21:00:00Z"), 23, 9)).toBe(true);   // 00:00 TRT
    expect(inQuiet(NOON, 23, 9)).toBe(false);                              // 12:00 TRT
    expect(inQuiet(NOON, 10, 14)).toBe(true);
  });
  it("a model text must carry only our link; a missing link is appended", () => {
    const p = { id: 1, title: "Jobs", link: "https://t.me/JobsBot", pitch: "", enabled: true };
    expect(acceptComposed("جرّب بوت الوظائف", p)).toContain("https://t.me/JobsBot");
    expect(acceptComposed("جرّب https://t.me/JobsBot و https://evil.example", p)).toBe("");
    expect(acceptComposed("تابع @someone https://t.me/JobsBot", p)).toBe("");
    expect(acceptComposed("x".repeat(LIMITS.maxText + 5), p)).toBe("");
  });
  it("templates never repeat a text already posted in the group", () => {
    const p = { id: 1, title: "Jobs", link: "https://t.me/JobsBot", pitch: "وظائف يومية", enabled: true };
    const a = templateText(p, new Set(), 0);
    const b = templateText(p, new Set([textHash(a)]), 0);
    expect(a).toContain(p.link);
    expect(b).not.toBe(a);
  });
});

describe("promotion supervisor: groups", () => {
  it("joining registers a DISABLED group with links not allowed; the owner is told only when he added it", async () => {
    const store = memoryStore(); const { api, calls } = fakeApi();
    expect(await handleMyChatMember(api, { chat: { id: -100, type: "supergroup", title: "G" }, from: { id: 999 }, new_chat_member: { status: "member" } }, "bot1", store)).toBe("registered");
    const t = (await store.target("-100"))!;
    expect([t.enabled, t.allowLinks, t.status]).toEqual([false, false, "member"]);
    expect(calls.filter((c) => c.m === "sendMessage")).toHaveLength(0);
    await handleMyChatMember(api, { chat: { id: -200, type: "group", title: "H" }, from: { id: Number(OWNER) }, new_chat_member: { status: "administrator" } }, "bot1", store);
    expect(calls.filter((c) => c.m === "sendMessage")).toHaveLength(1);
  });
  it("owner 2026-12-19: a group the owner added starts ENABLED; another starts enabled only when its rules welcome ads", async () => {
    const store = memoryStore();
    await handleMyChatMember(fakeApi().api, { chat: { id: -400, type: "supergroup", title: "Mine" }, from: { id: Number(OWNER) }, new_chat_member: { status: "member" } }, "bot1", store);
    expect([(await store.target("-400"))!.enabled, (await store.target("-400"))!.allowLinks]).toEqual([true, true]);
    await handleMyChatMember(fakeApi({ getChat: (p) => ({ id: p.chat_id, type: "supergroup", description: "مجموعة إعلانات مجانية: انشر روابط قناتك" }) }).api,
      { chat: { id: -500, type: "supergroup", title: "Ads" }, from: { id: 999 }, new_chat_member: { status: "member" } }, "bot1", store);
    expect((await store.target("-500"))!.enabled).toBe(true);
    await handleMyChatMember(fakeApi({ getChat: (p) => ({ id: p.chat_id, type: "supergroup", description: "دردشة عامة للأصدقاء" }) }).api,
      { chat: { id: -600, type: "supergroup", title: "Chat" }, from: { id: 999 }, new_chat_member: { status: "member" } }, "bot1", store);
    expect((await store.target("-600"))!.enabled).toBe(false);                 // a group that only lets members write is not one that asked for ads
    await handleMyChatMember(fakeApi({ getChat: (p) => ({ id: p.chat_id, type: "supergroup", description: "مجموعة إعلانات. يمنع نشر الروابط" }) }).api,
      { chat: { id: -700, type: "supergroup", title: "NoLinks" }, from: { id: 999 }, new_chat_member: { status: "member" } }, "bot1", store);
    expect((await store.target("-700"))!.enabled).toBe(false);
  });
  it("private chats are ignored; being removed disables the group", async () => {
    const store = memoryStore(); const { api } = fakeApi();
    expect(await handleMyChatMember(api, { chat: { id: 5, type: "private" }, new_chat_member: { status: "member" } }, "bot1", store)).toBe("ignored");
    await store.putTarget(ready({ chatId: "-300" }));
    await handleMyChatMember(api, { chat: { id: -300, type: "supergroup" }, from: { id: 1 }, new_chat_member: { status: "kicked" } }, "bot1", store);
    expect((await store.target("-300"))!.enabled).toBe(false);
  });
  it("verification blocks a group whose rules forbid links, or where the bot is no longer a member", async () => {
    const t = ready();
    expect((await verifyTarget(fakeApi({ getChat: () => ({ type: "supergroup", description: "يمنع نشر الروابط" }) }).api, t, 42)).ok).toBe(false);
    const gone = await verifyTarget(fakeApi({ getChatMember: () => ({ status: "left" }) }).api, t, 42);
    expect([gone.ok, gone.t.enabled]).toEqual([false, false]);
    expect((await verifyTarget(fakeApi().api, t, 42)).ok).toBe(true);
  });
});

describe("promotion supervisor: the tick", () => {
  const on = async () => true;
  async function setup(n = 2) {
    const store = memoryStore();
    for (let i = 1; i <= n; i++) await store.addProject({ title: `P${i}`, link: `https://t.me/Bot${i}`, pitch: `pitch ${i}`, enabled: true });
    await store.putTarget(ready());
    const { api, calls } = fakeApi();
    return { store, api, calls, apiFor: async () => ({ api, botUserId: 42 }) };
  }

  it("is silent while the switch is off", async () => {
    const s = await setup();
    expect((await runPromoTick({ store: s.store, now: NOON, on: async () => false, apiFor: s.apiFor, compose: null })).result).toBe("off");
    expect(s.calls).toHaveLength(0);
  });
  it("posts ONE message, logs it, and schedules the next post after the cadence", async () => {
    const s = await setup();
    const r = await runPromoTick({ store: s.store, now: NOON, on, apiFor: s.apiFor, compose: null, random: () => 0 });
    expect(r.result).toBe("sent");
    expect(s.calls.filter((c) => c.m === "sendMessage")).toHaveLength(1);
    const t = (await s.store.target("-1001"))!;
    expect(Date.parse(t.nextAt!) - NOON.getTime()).toBe(LIMITS.defCadenceH * 3600_000);
    expect(s.store._logs.find((l) => l.status === "sent")!.composer).toBe("template");
  });
  it("respects the global gap, the cadence and quiet hours", async () => {
    const s = await setup();
    await runPromoTick({ store: s.store, now: NOON, on, apiFor: s.apiFor, compose: null });
    expect((await runPromoTick({ store: s.store, now: new Date(NOON.getTime() + 60000), on, apiFor: s.apiFor, compose: null })).result).toBe("gap");
    expect((await runPromoTick({ store: s.store, now: new Date(NOON.getTime() + 3600_000), on, apiFor: s.apiFor, compose: null })).result).toBe("idle");
    const night = memoryStore(); await night.addProject({ title: "P", link: "https://t.me/P1", pitch: "", enabled: true }); await night.putTarget(ready());
    expect((await runPromoTick({ store: night, now: new Date("2026-11-25T22:00:00Z"), on, apiFor: s.apiFor, compose: null })).result).toBe("idle");
  });
  it("never posts where links are not confirmed or the group is disabled", async () => {
    const s = await setup();
    await s.store.putTarget(ready({ allowLinks: false }));
    expect((await runPromoTick({ store: s.store, now: NOON, on, apiFor: s.apiFor, compose: null })).result).toBe("idle");
    await s.store.putTarget(ready({ enabled: false }));
    expect((await runPromoTick({ store: s.store, now: new Date(NOON.getTime() + 60000), on, apiFor: s.apiFor, compose: null })).result).toBe("idle");
  });
  it("rotates projects and does not repeat one in the same group within the dedup window", async () => {
    const s = await setup(2);
    let now = NOON.getTime();
    const posted: number[] = [];
    for (let i = 0; i < 3; i++) {
      const r = await runPromoTick({ store: s.store, now: new Date(now), on, apiFor: s.apiFor, compose: null, random: () => 0 });
      if (r.result === "sent") posted.push(r.projectId!);
      now += 25 * 3600_000;
    }
    expect(posted.slice(0, 2).sort()).toEqual([1, 2]);
    expect(posted).toHaveLength(2);                        // the third day: both were posted within 7 days -> nothing
  });
  it("uses the model text when it passes the checks", async () => {
    const s = await setup(1);
    await runPromoTick({ store: s.store, now: NOON, on, apiFor: s.apiFor, compose: async () => "بوت رائع للتجربة https://t.me/Bot1", random: () => 0 });
    expect(s.store._logs.find((l) => l.status === "sent")!.composer).toBe("nova");
  });
  it("a 429 pauses everything; a kick disables the group", async () => {
    const s = await setup(1);
    const err: any = Object.assign(new Error("Too Many Requests: retry after 120"), { parameters: { retry_after: 120 } });
    const { api } = fakeApi({ sendMessage: () => { throw err; } });
    expect((await runPromoTick({ store: s.store, now: NOON, on, apiFor: async () => ({ api, botUserId: 42 }), compose: null })).result).toBe("failed");
    expect((await runPromoTick({ store: s.store, now: new Date(NOON.getTime() + 60000), on, apiFor: async () => ({ api, botUserId: 42 }), compose: null })).result).toBe("backoff");
    const s2 = await setup(1);
    const k = fakeApi({ sendMessage: () => { throw new Error("Forbidden: bot was kicked from the supergroup chat"); } });
    await runPromoTick({ store: s2.store, now: NOON, on, apiFor: async () => ({ api: k.api, botUserId: 42 }), compose: null });
    expect((await s2.store.target("-1001"))!.enabled).toBe(false);
  });
  it("pure helpers: due targets honour the per-day limit; pickProject skips disabled projects", () => {
    const t = ready({ maxPerDay: 1 });
    const logs = [{ at: new Date(NOON.getTime() - 3600_000).toISOString(), chatId: t.chatId, projectId: 1, status: "sent" as const, text: "", note: "", composer: "", hash: "" }];
    expect(dueTargets([t], logs, NOON)).toHaveLength(0);
    expect(pickProject([{ id: 1, title: "a", link: "https://t.me/a", pitch: "", enabled: false }], t.chatId, [], NOON)).toBeNull();
  });
});

describe("promotion switch", () => {
  beforeEach(() => _resetTgFeatures());
  it("Sham Pro's switch is independent, off by default, and never opens to everyone", async () => {
    const t = new Map<string, string>();
    const db: any = { async exec(sql: string, ...a: any[]) { if (/INSERT INTO coder_flags/.test(sql)) t.set(a[0], a[1]); }, async query(_s: string, ...keys: string[]) { return keys.filter((k) => t.has(k)).map((k) => ({ key: k, value: t.get(k)! })); } };
    expect((await refreshTgFeatures(db, true)).promoSham).toBe("off");
    await expect(setTgAudience("tg_promo_sham", "all", db)).rejects.toThrow("owner only");
    await setTgAudience("tg_promo_sham", "owner", db);
    expect((await refreshTgFeatures(db, true)).promoSham).toBe("owner");
    expect((await refreshTgFeatures(db, true)).promo).toBe("off");
  });
  it("is off by default and can never be opened to everyone", async () => {
    const t = new Map<string, string>();
    const db: any = { async exec(sql: string, ...a: any[]) { if (/INSERT INTO coder_flags/.test(sql)) t.set(a[0], a[1]); }, async query(_s: string, ...keys: string[]) { return keys.filter((k) => t.has(k)).map((k) => ({ key: k, value: t.get(k)! })); } };
    expect((await refreshTgFeatures(db, true)).promo).toBe("off");
    await expect(setTgAudience("tg_promo", "all", db)).rejects.toThrow("owner only");
    await setTgAudience("tg_promo", "owner", db);
    expect((await refreshTgFeatures(db, true)).promo).toBe("owner");
  });
});

describe("promotion supervisor: one tick at a time", () => {
  it("a second tick within the hold window does nothing", async () => {
    const store = memoryStore();
    expect(await store.claimTick(1000_000, 50000)).toBe(true);
    expect(await store.claimTick(1010_000, 50000)).toBe(false);
    expect(await store.claimTick(1060_000, 50000)).toBe(true);
  });
});

describe("promotion supervisor: Mini App operations", () => {
  it("are owner only", async () => {
    const { appOp } = await import("@/lib/coderApp");
    const deps: any = { db: { exec: async () => undefined, query: async () => [] }, bot: { api: {} }, botRow: { id: "b", token: "1:x" } };
    await expect(appOp({ chatId: 1, tier: "user" }, "promo", {}, deps)).rejects.toThrow("owner only");
    await expect(appOp({ chatId: 1, tier: "user" }, "promo_set", { what: "switch", value: "owner" }, deps)).rejects.toThrow("owner only");
  });
});

describe("promotion supervisor: pinned rules, deletion, post-now, clicks", () => {
  const on = async () => true;
  const readyT = (over: Partial<Target> = {}): Target => ({ ...newTarget("-1001", "bot1"), title: "Group", type: "supergroup", status: "member", allowLinks: true, enabled: true, ...over });
  function apiOf(over: Partial<Record<string, (p: any) => any>> = {}) {
    const calls: { m: string; p: any }[] = [];
    const handler = (m: string) => async (p: any) => { calls.push({ m, p }); if (over[m]) return over[m]!(p); return m === "getChat" ? { id: p.chat_id, type: "supergroup", title: "Group", description: "", pinned_message: null } : m === "getChatMember" ? { status: "member" } : { message_id: 77 }; };
    return { api: { raw: new Proxy({}, { get: (_t, m: string) => handler(m) }) } as any, calls };
  }

  it("blocks a group whose pinned rules forbid links, even when the description is clean", async () => {
    const t = readyT();
    const { api } = apiOf({ getChat: () => ({ type: "supergroup", description: "مجموعة للبرمجة", pinned_message: { text: "يمنع نشر الروابط والإعلانات" } }) });
    const v = await verifyTarget(api, t, 42);
    expect(v.ok).toBe(false);
    expect(v.note).toMatch(/pinned/);
    expect(v.t.pinnedRules).toMatch(/الروابط/);
  });

  it("records a deletion and pauses the group after three deleted posts", async () => {
    const store = memoryStore();
    const t = readyT();
    await store.putTarget(t);
    for (let i = 1; i <= 3; i++) {
      await store.log({ at: new Date().toISOString(), chatId: t.chatId, projectId: 1, status: "sent", text: "x", note: "", composer: "t", hash: `h${i}`, messageId: 100 + i });
    }
    const notices: string[] = [];
    const { api } = apiOf({
      editMessageReplyMarkup: () => { throw new Error("Bad Request: message to edit not found"); },
      sendMessage: (p: any) => { notices.push(p.text); return { message_id: 1 }; },
    });
    // checkDeletions notifies via ownerIds; fake api still records sendMessage
    expect(looksDeleted("Bad Request: message to edit not found")).toBe(true);
    expect(looksDeleted("Bad Request: message can't be edited")).toBe(false);
    const n = await checkDeletions(api, store, new Date());
    expect(n).toBe(3);
    expect((await store.target(t.chatId))!.enabled).toBe(false);
    expect((await store.target(t.chatId))!.note).toMatch(/deleted/);
  });

  it("post-now skips quiet hours but still refuses a group that is not enabled, and respects the short flood gap", async () => {
    const store = memoryStore();
    await store.addProject({ title: "P", link: "https://t.me/P1", pitch: "", enabled: true });
    const { api, calls } = apiOf();
    const apiFor = async () => ({ api, botUserId: 42 });
    await store.putTarget(readyT({ enabled: false }));
    expect((await postNow({ store, chatId: "-1001", now: NOON, on, apiFor, compose: null })).result).toBe("skipped");
    await store.putTarget(readyT({ quietFrom: 0, quietTo: 23 })); // quiet all day — post-now still allowed
    const r = await postNow({ store, chatId: "-1001", now: NOON, on, apiFor, compose: null, random: () => 0 });
    expect(r.result).toBe("sent");
    expect(r.note).toBe("post-now");
    expect(calls.some((c) => c.m === "sendMessage" && c.p.text.includes("https://t.me/P1"))).toBe(true);
    expect((await postNow({ store, chatId: "-1001", now: new Date(NOON.getTime() + 30_000), on, apiFor, compose: null })).result).toBe("gap");
  });

  it("wraps the project link in a tracked /p/<code> URL and counts a click", async () => {
    const { memoryClicks, applyTrackedLink, trackUrl } = await import("@/lib/promoTrack");
    const clicks = memoryClicks();
    const store = memoryStore();
    await store.addProject({ title: "P", link: "https://t.me/P1", pitch: "", enabled: true });
    await store.putTarget(readyT());
    const { api, calls } = apiOf();
    const r = await runPromoTick({ store, now: NOON, on, apiFor: async () => ({ api, botUserId: 42 }), compose: null, clicks, random: () => 0 });
    expect(r.result).toBe("sent");
    const text = calls.find((c) => c.m === "sendMessage")!.p.text as string;
    expect(text).toMatch(/\/p\/[A-Za-z0-9]+/);
    expect(text).not.toContain("https://t.me/P1");
    const code = (text.match(/\/p\/([A-Za-z0-9]+)/) || [])[1];
    const before = await clicks.peek(code);
    expect(before?.clicks).toBe(0);
    const after = await clicks.resolve(code);
    expect(after?.clicks).toBe(1);
    expect(after?.targetUrl).toBe("https://t.me/P1");
    expect(applyTrackedLink("x https://t.me/P1", "https://t.me/P1", trackUrl("abc"))).toContain("/p/abc");
  });
});

describe("promotion supervisor: Sham Pro is independent, and authorised webhooks", () => {
  const on = async () => true;
  const readyT = (over: Partial<Target> = {}): Target => ({ ...newTarget("-1001", "bot1"), title: "Group", type: "supergroup", status: "member", allowLinks: true, enabled: true, ...over });

  it("Nova's store and Sham Pro's store do not share projects or logs", async () => {
    const nova = memoryStore();
    const sham = memoryStore();
    await nova.addProject({ title: "Nova only", link: "https://t.me/NovaP", pitch: "", enabled: true });
    await sham.addProject({ title: "Sham only", link: "https://t.me/ShamP", pitch: "", enabled: true });
    expect((await nova.projects()).map((p) => p.title)).toEqual(["Nova only"]);
    expect((await sham.projects()).map((p) => p.title)).toEqual(["Sham only"]);
    const { api } = (() => {
      const handler = (m: string) => async (p: any) => m === "getChat" ? { type: "supergroup", title: "G", description: "" } : m === "getChatMember" ? { status: "member" } : { message_id: 1 };
      return { api: { raw: new Proxy({}, { get: (_t, m: string) => handler(m) }) } as any };
    })();
    await sham.putTarget(readyT());
    const r = await runPromoTick({ store: sham, model: "sham_v2", now: NOON, on, apiFor: async () => ({ api, botUserId: 42 }), compose: null, strategist: null, random: () => 0 });
    expect(r.result).toBe("sent");
    expect((await sham.logs(10)).some((l) => l.status === "sent" && l.note.includes("Sham only"))).toBe(true);
    expect((await nova.logs(10)).length).toBe(0);
  });

  it("posts to an owner-enabled HTTPS webhook and never to one that is still off", async () => {
    const { memoryOutlets, newOutlet, normWebhook } = await import("@/lib/promoOutlets");
    expect(() => normWebhook("http://evil.example/hook")).toThrow("https");
    const store = memoryStore();
    const outlets = memoryOutlets();
    await store.addProject({ title: "P", link: "https://t.me/P1", pitch: "", enabled: true });
    const posted: any[] = [];
    const off = newOutlet("coder", "off", "https://hooks.example/a");
    const onWh = { ...newOutlet("coder", "on", "https://hooks.example/b"), enabled: true };
    await outlets.put(off);
    await outlets.put(onWh);
    const r = await runPromoTick({
      store, now: NOON, on, compose: null, strategist: null, random: () => 0,
      outlets, postOutlet: async (url, body) => { posted.push({ url, body }); },
      apiFor: async () => null,
    } as any);
    expect(r.result).toBe("sent");
    expect(r.note).toBe("outlet");
    expect(posted).toHaveLength(1);
    expect(posted[0].url).toBe("https://hooks.example/b");
    expect(posted[0].body.link).toBe("https://t.me/P1");
  });
});

describe("permanent send errors (live 2026-12-07: 157 retries on a channel direct messages chat)", () => {
  it("switches off the group instead of retrying", () => {
    expect(PERMANENT_SEND_ERROR.test("Call to 'sendMessage' failed! (400: Bad Request: channel direct messages chat is not supported)")).toBe(true);
    expect(PERMANENT_SEND_ERROR.test("Forbidden: bot was blocked by the user")).toBe(true);
    expect(PERMANENT_SEND_ERROR.test("Too Many Requests: retry after 30")).toBe(false);
  });
});

describe("channel direct-messages chats (Bot API 9.2) are never promo targets", () => {
  it("my_chat_member for a direct-messages chat is ignored; verifyTarget disables one already stored", async () => {
    const P = await import("@/lib/promoSupervisor");
    const store = P.memoryStore();
    const api = { raw: { sendMessage: async () => true, getChat: async () => ({ id: -100, type: "supergroup", is_direct_messages: true, title: "DM" }), getChatMember: async () => ({ status: "member" }) } } as any;
    const upd = { chat: { id: -100, type: "supergroup", is_direct_messages: true, title: "DM" }, from: { id: 1 }, new_chat_member: { status: "member" } };
    expect(await P.handleMyChatMember(api, upd, "b1", store)).toBe("ignored");
    expect(await store.target("-100")).toBeNull();
    const v = await P.verifyTarget(api, { ...P.newTarget("-100", "b1"), enabled: true, allowLinks: true, status: "member" }, 42);
    expect(v.ok).toBe(false);
    expect(v.t.enabled).toBe(false);
    expect(v.note).toMatch(/direct-messages/);
  });
});
