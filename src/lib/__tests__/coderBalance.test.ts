import { coderChat } from "@/lib/openCoderStudio";

const realFetch = global.fetch;
afterEach(() => { global.fetch = realFetch; delete process.env.OPEN_CODER_STUDIO_URL; delete process.env.OPEN_CODER_STUDIO_URLS; delete process.env.CODER_STUDIO_BALANCE; });

function studios(status: Record<string, Record<string, unknown> | "down">, hits: string[]) {
  global.fetch = (async (u: any) => {
    const url = String(u);
    hits.push(url);
    const base = url.slice(0, url.indexOf("/gradio_api"));
    const api = url.includes("/status") ? "status" : "chat";
    if (status[base] === "down") throw new TypeError("fetch failed");
    if (url.includes("/call/v2/")) return Response.json({ event_id: `${api}-e` });
    const body = api === "status" ? status[base] : { type: "pending", job: "j1" };
    return new Response(`data: ${JSON.stringify([JSON.stringify(body)])}\n`);
  }) as typeof fetch;
}
const chats = (hits: string[]) => hits.filter((h) => h.includes("/call/v2/chat")).map((h) => h.slice(0, h.indexOf("/gradio_api")));

describe("both Studios serve (idle one first)", () => {
  beforeEach(() => { process.env.OPEN_CODER_STUDIO_URL = "https://a.example.lightning.ai"; process.env.OPEN_CODER_STUDIO_URLS = "https://b.example.lightning.ai"; });
  it("the primary is busy, the replica idle: the completion goes to the replica", async () => {
    const hits: string[] = [];
    studios({ "https://a.example.lightning.ai": { phase: "ready", queue: 2 }, "https://b.example.lightning.ai": { phase: "ready", queue: 0 } }, hits);
    const o = await coderChat([{ role: "user", content: "hi" }], { waitS: 1 });
    expect(chats(hits)).toEqual(["https://b.example.lightning.ai"]);
    expect(o.reply?.job).toBe("s1~j1");
  });
  it("both idle: the primary keeps it", async () => {
    const hits: string[] = [];
    studios({ "https://a.example.lightning.ai": { phase: "ready", queue: 0 }, "https://b.example.lightning.ai": { phase: "ready", queue: 0 } }, hits);
    expect((await coderChat([{ role: "user", content: "hi" }], { waitS: 1 })).reply?.job).toBe("j1");
  });
  it("a Studio still loading goes last", async () => {
    const hits: string[] = [];
    studios({ "https://a.example.lightning.ai": { phase: "loading", queue: 0 }, "https://b.example.lightning.ai": { phase: "ready", queue: 1 } }, hits);
    await coderChat([{ role: "user", content: "hi" }], { waitS: 1 });
    expect(chats(hits)[0]).toBe("https://b.example.lightning.ai");
  });
  it("CODER_STUDIO_BALANCE=off: no status probe, primary first", async () => {
    process.env.CODER_STUDIO_BALANCE = "off";
    const hits: string[] = [];
    studios({ "https://a.example.lightning.ai": { phase: "ready", queue: 5 }, "https://b.example.lightning.ai": { phase: "ready", queue: 0 } }, hits);
    await coderChat([{ role: "user", content: "hi" }], { waitS: 1 });
    expect(hits.some((h) => h.includes("status"))).toBe(false);
    expect(chats(hits)).toEqual(["https://a.example.lightning.ai"]);
  });
});

describe("Studio status", () => {
  it("is read although it carries no `type` (it used to come back null, so quiet-time work always saw 'studio busy or down')", async () => {
    const { coderStatus, parseStatusSse } = await import("@/lib/openCoderStudio");
    expect(parseStatusSse(`data: ${JSON.stringify([JSON.stringify({ phase: "ready", queue: 0 })])}\n`)).toEqual({ phase: "ready", queue: 0 });
    process.env.OPEN_CODER_STUDIO_URL = "https://a.example.lightning.ai";
    studios({ "https://a.example.lightning.ai": { phase: "ready", queue: 0, model: "m" } }, []);
    expect(await coderStatus(2000)).toMatchObject({ phase: "ready", queue: 0 });
  });
});

describe("queue priority is sent to the Studio", () => {
  beforeEach(() => { process.env.OPEN_CODER_STUDIO_URL = "https://a.example.lightning.ai"; process.env.CODER_STUDIO_BALANCE = "off"; });
  const bodies = (sent: any[]) => sent.map((b) => (b ? JSON.parse(b) : null)).filter((b) => b && "messages" in b);
  function recording(rejectPriority = false) {
    const sent: any[] = [];
    global.fetch = (async (u: any, init?: any) => {
      const url = String(u);
      if (url.includes("/call/v2/chat")) {
        sent.push(init?.body);
        if (rejectPriority && String(init?.body).includes("priority")) return new Response("unexpected input", { status: 422 });
        return Response.json({ event_id: "e" });
      }
      return new Response(`data: ${JSON.stringify([JSON.stringify({ type: "pending", job: "j1" })])}\n`);
    }) as typeof fetch;
    return sent;
  }
  it("priority 1 is in the payload; no priority leaves the payload exactly as before (old Studios)", async () => {
    const sent = recording();
    await coderChat([{ role: "user", content: "hi" }], { waitS: 1, priority: 1 });
    await coderChat([{ role: "user", content: "hi" }], { waitS: 1 });
    const b = bodies(sent);
    expect(b[0].priority).toBe(1);
    expect("priority" in b[1]).toBe(false);
  });
  it("an old Studio that rejects the new field still answers: the call is repeated without it", async () => {
    const sent = recording(true);
    const o = await coderChat([{ role: "user", content: "hi" }], { waitS: 1, priority: 1 });
    expect(o.reply?.job).toBe("j1");
    const b = bodies(sent);
    expect(b.length).toBe(2);
    expect("priority" in b[1]).toBe(false);
  });
});

describe("a conversation stays on the Studio that holds its prompt cache", () => {
  beforeEach(() => { process.env.OPEN_CODER_STUDIO_URL = "https://a.example.lightning.ai"; process.env.OPEN_CODER_STUDIO_URLS = "https://b.example.lightning.ai"; });
  afterEach(() => { delete process.env.CODER_STUDIO_STICKY_QUEUE; });
  const home = async (key: string) => (await import("@/lib/openCoderStudio")).homeStudio(key, ["https://a.example.lightning.ai", "https://b.example.lightning.ai"]);
  it("two jobs ahead on its own Studio still beat a cold read on an idle one", async () => {
    const key = "sticky-conv-1"; const mine = await home(key); const other = mine === "https://a.example.lightning.ai" ? "https://b.example.lightning.ai" : "https://a.example.lightning.ai";
    const hits: string[] = [];
    studios({ [mine]: { phase: "ready", queue: 2 }, [other]: { phase: "ready", queue: 0 } }, hits);
    await coderChat([{ role: "user", content: "hi" }], { waitS: 1, affinity: key });
    expect(chats(hits)).toEqual([mine]);
  });
  it("too many jobs ahead (or the strict setting) moves it to the idle Studio", async () => {
    const key = "sticky-conv-2"; const mine = await home(key); const other = mine === "https://a.example.lightning.ai" ? "https://b.example.lightning.ai" : "https://a.example.lightning.ai";
    const hits: string[] = [];
    studios({ [mine]: { phase: "ready", queue: 5 }, [other]: { phase: "ready", queue: 0 } }, hits);
    await coderChat([{ role: "user", content: "hi" }], { waitS: 1, affinity: key });
    expect(chats(hits)).toEqual([other]);
  });
});
