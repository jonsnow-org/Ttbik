import { memoryStore, runPromoTick, newTarget, type Target } from "@/lib/promoSupervisor";
import {
  memoryConnectors, newConnector, applyConnector, approveDraft, rejectDraft, dueConnectors, defaultSend, publicOf,
} from "@/lib/promoConnectors";

const NOON = new Date("2026-06-15T10:00:00+03:00");
const on = async () => true;

describe("promotion connectors (per model, draft by default)", () => {
  it("a new connector defaults to draft approval and never returns the secret", async () => {
    const store = memoryConnectors("coder");
    const c = newConnector("coder", "x", "our X");
    expect(c.approval).toBe("draft");
    await store.put({ ...c, enabled: true }, "SECRET-TOKEN");
    const listed = await store.list();
    expect(listed).toHaveLength(1);
    expect(listed[0].linked).toBe(true);
    expect(JSON.stringify(listed[0])).not.toMatch(/SECRET-TOKEN/);
    expect(await store.secretOf(c.id)).toBe("SECRET-TOKEN");
  });

  it("Nova's connectors and Sham Pro's connectors do not share secrets, drafts or posts", async () => {
    const nova = memoryConnectors("coder");
    const sham = memoryConnectors("sham_v2");
    const a = newConnector("coder", "gmail", "Nova mail", "a@example.com");
    const b = newConnector("sham_v2", "gmail", "Sham mail", "b@example.com");
    await nova.put({ ...a, enabled: true }, "nova-secret");
    await sham.put({ ...b, enabled: true }, "sham-secret");
    expect((await nova.list()).map((c) => c.name)).toEqual(["Nova mail"]);
    expect((await sham.list()).map((c) => c.name)).toEqual(["Sham mail"]);
    expect(await nova.secretOf(a.id)).toBe("nova-secret");
    expect(await sham.secretOf(b.id)).toBe("sham-secret");
    expect(await nova.secretOf(b.id)).toBe("");
  });

  it("an out-of-name post is queued as a draft by default and is not sent until the owner approves", async () => {
    const promo = memoryStore();
    const connectors = memoryConnectors("coder");
    await promo.addProject({ title: "P", link: "https://t.me/P1", pitch: "", enabled: true });
    const c = { ...newConnector("coder", "x", "X"), enabled: true, linked: true };
    await connectors.put(c, "tok");
    const posted: any[] = [];
    const r = await runPromoTick({
      store: promo, now: NOON, on, compose: null, strategist: null, random: () => 0,
      connectors, sendConnector: async (_c, secret, body) => { posted.push({ secret, body }); },
      apiFor: async () => null,
    } as any);
    expect(r.result).toBe("draft");
    expect(r.note).toBe("draft pending approval");
    expect(posted).toHaveLength(0);
    const drafts = await connectors.listDrafts("pending");
    expect(drafts).toHaveLength(1);
    expect(drafts[0].text).toContain("https://t.me/P1");
    const sent = await approveDraft({
      draftId: drafts[0].id, store: connectors, now: NOON, model: "coder",
      log: (row) => promo.log(row),
      send: async (_c, secret, body) => { posted.push({ secret, body }); },
      project: (await promo.projects())[0],
    });
    expect(sent.result).toBe("sent");
    expect(posted).toHaveLength(1);
    expect(posted[0].secret).toBe("tok");
    expect(posted[0].body.link).toBe("https://t.me/P1");
    expect((await connectors.listDrafts("pending"))).toHaveLength(0);
  });

  it("rejecting a draft does not send it", async () => {
    const connectors = memoryConnectors("coder");
    const promo = memoryStore();
    const c = { ...newConnector("coder", "facebook", "Page", "123"), enabled: true, linked: true };
    await connectors.put(c, "page-token");
    await applyConnector({
      connector: (await connectors.get(c.id))!, project: { id: 1, title: "P", link: "https://t.me/P", pitch: "", enabled: true },
      text: "hello https://t.me/P", composer: "template", now: NOON, store: connectors, log: (row) => promo.log(row), model: "coder",
      send: async () => { throw new Error("should not send"); },
    });
    const d = (await connectors.listDrafts("pending"))[0];
    await rejectDraft(connectors, d.id);
    expect((await connectors.getDraft(d.id))?.status).toBe("rejected");
    expect((await promo.logs(10)).some((l) => l.status === "sent")).toBe(false);
  });

  it("auto approval sends on the tick, and a disabled or unlinked connector is skipped", async () => {
    const promo = memoryStore();
    const connectors = memoryConnectors("coder");
    await promo.addProject({ title: "P", link: "https://t.me/P1", pitch: "", enabled: true });
    const off = newConnector("coder", "x", "off");
    const onC = { ...newConnector("coder", "webhook", "hook", "https://hooks.example/b"), enabled: true, approval: "auto" as const, linked: true };
    await connectors.put(off, "x");
    await connectors.put(onC, "https://hooks.example/b");
    const posted: any[] = [];
    const r = await runPromoTick({
      store: promo, now: NOON, on, compose: null, strategist: null, random: () => 0,
      connectors, sendConnector: async (c, _s, body) => { posted.push({ id: c.id, url: c.target, body }); },
      apiFor: async () => null,
    } as any);
    expect(r.result).toBe("sent");
    expect(posted).toHaveLength(1);
    expect(posted[0].url).toBe("https://hooks.example/b");
  });

  it("owner instructions are stored per model and passed into the composer", async () => {
    const nova = memoryStore();
    const sham = memoryStore();
    await nova.setState("instructions", "نبرة هادئة بلا وعود ربح");
    await sham.setState("instructions", "تحدث بالفصحى فقط");
    expect(await nova.getState("instructions")).toBe("نبرة هادئة بلا وعود ربح");
    expect(await sham.getState("instructions")).toBe("تحدث بالفصحى فقط");
    const seen: string[] = [];
    const t: Target = { ...newTarget("-1001", "bot1"), title: "G", type: "supergroup", status: "member", allowLinks: true, enabled: true };
    await nova.addProject({ title: "P", link: "https://t.me/P1", pitch: "", enabled: true });
    await nova.putTarget(t);
    const api = { raw: { getChat: async () => ({ type: "supergroup", title: "G", description: "" }), getChatMember: async () => ({ status: "member" }), sendMessage: async (p: any) => ({ message_id: 1, ...p }), editMessageReplyMarkup: async () => true } } as any;
    const r = await runPromoTick({
      store: nova, now: NOON, on, apiFor: async () => ({ api, botUserId: 42 }), strategist: null, random: () => 0,
      compose: async (p, _t) => {
        // the default path uses novaComposeFor(instructions); this override still sees the stored value in the store
        seen.push(await nova.getState("instructions"));
        return `منشور هادئ ${p.link}`;
      },
    });
    expect(r.result).toBe("sent");
    expect(seen[0]).toBe("نبرة هادئة بلا وعود ربح");
  });
});

describe("promotion default send adapters (no secrets in errors)", () => {
  it("gmail, x and facebook call the official endpoints; youtube refuses a text post", async () => {
    const calls: { url: string; body: any }[] = [];
    const real = global.fetch;
    global.fetch = (async (url: any, init?: any) => {
      calls.push({ url: String(url), body: init?.body ? JSON.parse(String(init.body)) : null });
      return { ok: true, status: 200, json: async () => ({ id: "1" }) } as any;
    }) as any;
    try {
      const base = { id: "1", model: "coder" as const, enabled: true, approval: "auto" as const, name: "c", label: "", cadenceH: 24, lastPostAt: null, nextAt: null, note: "", linked: true };
      await defaultSend({ ...base, kind: "gmail", target: "you@example.com" }, "ya29.access", { text: "hi", title: "T", link: "https://t.me/P", projectId: 1, model: "coder", at: NOON.toISOString() });
      await defaultSend({ ...base, kind: "x", target: "" }, "bearer-x", { text: "hi", title: "T", link: "https://t.me/P", projectId: 1, model: "coder", at: NOON.toISOString() });
      await defaultSend({ ...base, kind: "facebook", target: "99" }, "page-tok", { text: "hi", title: "T", link: "https://t.me/P", projectId: 1, model: "coder", at: NOON.toISOString() });
      await expect(defaultSend({ ...base, kind: "youtube", target: "" }, "yt", { text: "hi", title: "T", link: "https://t.me/P", projectId: 1, model: "coder", at: NOON.toISOString() })).rejects.toThrow(/no public text-post API/);
    } finally { global.fetch = real; }
    expect(calls[0].url).toContain("gmail.googleapis.com");
    expect(JSON.stringify(calls[0].body)).not.toMatch(/ya29\.access/);
    expect(calls[1].url).toBe("https://api.twitter.com/2/tweets");
    expect(calls[2].url).toContain("graph.facebook.com");
    void publicOf;
    void dueConnectors;
  });
});
