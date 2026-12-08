process.env.FREE_I_ON = "1";   // free i is off by default (owner 2026-12-08); these tests cover it switched on
import { parseAiCommand, aiAgentIssue, handleAiAgentUpdate, redact } from "@/lib/aiAgentBridge";

jest.mock("@/lib/prisma", () => ({ prisma: { $executeRawUnsafe: async () => 0, $queryRawUnsafe: async () => [] } }));
jest.mock("@/lib/coderAuth", () => ({ tierFor: (id: number) => (id === 42 ? "owner" : "user") }));

describe("aiBridge", () => {
  it("parses only its four commands", () => {
    expect(parseAiCommand("/build صفحة login")).toEqual({ cmd: "build", body: "صفحة login" });
    expect(parseAiCommand("/full@NovaBot قم بإعادة هيكلة المشروع")).toEqual({ cmd: "full", body: "قم بإعادة هيكلة المشروع" });
    expect(parseAiCommand("/ai")).toEqual({ cmd: "ai", body: "" });
    expect(parseAiCommand("/start")).toBeNull();
    expect(parseAiCommand("hello")).toBeNull();
  });

  it("builds the issue: Telegram title, labels, chat marker; /full adds ai-full", () => {
    const f = aiAgentIssue("full", "refactor all", 42, 7);
    expect(f.title).toBe("Telegram: [refactor all]");
    expect(f.labels).toEqual(["from-telegram", "ai-full"]);
    expect(f.body).toContain("<!-- tg-chat:42 -->");
    expect(aiAgentIssue("build", "login", 42, 8).labels).not.toContain("ai-full");
    expect(aiAgentIssue("ai", "x".repeat(300), 1, 1).title.length).toBeLessThan(110);
  });

  it("answers only the owner, opens one issue, and leaves other messages to the models", async () => {
    const sent: string[] = [];
    const bot = { api: { sendMessage: async (_c: number, t: string) => { sent.push(t); } } };
    process.env.AI_GITHUB_TOKEN = "t";
    process.env.AI_REPO = "o/r";
    const calls: { url: string; body: any }[] = [];
    const fake = (async (url: string, init: any) => { calls.push({ url, body: JSON.parse(init.body) }); return { ok: true, status: 201, json: async () => ({ number: 12 }) }; }) as unknown as typeof fetch;
    expect(await handleAiAgentUpdate(bot, { update_id: 1, message: { text: "/full hack", chat: { id: 999 } } }, fake)).toBe(false);   // not the owner: ordinary message
    expect(calls).toHaveLength(0);
    expect(await handleAiAgentUpdate(bot, { update_id: 2, message: { text: "hello", chat: { id: 42 } } }, fake)).toBe(false);
    expect(await handleAiAgentUpdate(bot, { update_id: 3, message: { text: "/full قم بإعادة هيكلة المشروع", chat: { id: 42 } } }, fake)).toBe(true);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe("https://api.github.com/repos/o/r/issues");
    expect(calls[0].body.labels).toContain("ai-full");
    expect(sent[sent.length - 1]).toContain("#12");
    delete process.env.AI_GITHUB_TOKEN;
    expect(await handleAiAgentUpdate(bot, { update_id: 4, message: { text: "/build x", chat: { id: 42 } } }, fake)).toBe(true);
    expect(sent[sent.length - 1]).toContain("AI_GITHUB_TOKEN");
  });
  test("free i selected: owner's plain text goes to the AI Agent; another model or a stranger does not", async () => {
    process.env.AI_GITHUB_TOKEN = "t"; process.env.AI_REPO = "o/r";
    const sent: string[] = [];
    const bot = { api: { sendMessage: async (_c: number, t: string) => { sent.push(t); } } };
    const calls: any[] = [];
    const fake = (async (_u: string, init: any) => { calls.push(JSON.parse(init.body)); return { ok: true, status: 201, json: async () => ({ number: 7 }) }; }) as unknown as typeof fetch;
    const upd = (id: number, chat: number, text: string) => ({ update_id: id, message: { text, chat: { id: chat } } });
    expect(await handleAiAgentUpdate(bot, upd(1, 42, "اشرح لي"), fake, async () => "freei")).toBe(true);
    expect(calls[0].labels).toContain("from-telegram");
    expect(calls[0].body).toContain("اشرح لي");
    expect(sent[sent.length - 1]).toContain("#7");
    expect(await handleAiAgentUpdate(bot, upd(2, 42, "اشرح لي"), fake, async () => "coder")).toBe(false);    // Nova stays Nova
    expect(await handleAiAgentUpdate(bot, upd(3, 999, "x"), fake, async () => "freei")).toBe(false);          // not the owner
    expect(await handleAiAgentUpdate(bot, upd(4, 42, "/models"), fake, async () => "freei")).toBe(false);     // other commands pass through
    expect(calls).toHaveLength(1);
    delete process.env.AI_GITHUB_TOKEN;
  });
  test("a secret never reaches the chat: the token is cleaned and error text is redacted", async () => {
    expect(redact('Headers.append: "Bearer github_pat_ABC123_xyz-9 more" ok sk-or-v1-abcdef')).not.toMatch(/github_pat_|sk-or-v1-|ABC123/);
    process.env.AI_GITHUB_TOKEN = '"github_pat_AAA\n"  ';                       // newline and quotes, as pasted
    const sent: string[] = [];
    const bot = { api: { sendMessage: async (_c: number, t: string) => { sent.push(t); } } };
    let auth = "";
    const fake = (async (_u: string, init: any) => { auth = init.headers.Authorization; return { ok: true, status: 201, json: async () => ({ number: 3 }) }; }) as unknown as typeof fetch;
    expect(await handleAiAgentUpdate(bot, { update_id: 9, message: { text: "/ai x", chat: { id: 42 } } }, fake)).toBe(true);
    expect(auth).toBe("Bearer github_pat_AAA");
    const boom = (async () => { throw new TypeError('Headers.append: "Bearer github_pat_SECRET123" is an invalid header value'); }) as unknown as typeof fetch;
    await handleAiAgentUpdate(bot, { update_id: 10, message: { text: "/ai y", chat: { id: 42 } } }, boom);
    expect(sent[sent.length - 1]).not.toContain("SECRET123");
    delete process.env.AI_GITHUB_TOKEN;
  });
  test("a 401 from GitHub tells the owner how to fix the token", async () => {
    process.env.AI_GITHUB_TOKEN = "github_pat_x";
    const sent: string[] = [];
    const bot = { api: { sendMessage: async (_c: number, t: string) => { sent.push(t); } } };
    const f401 = (async () => ({ ok: false, status: 401, json: async () => ({}) })) as unknown as typeof fetch;
    expect(await handleAiAgentUpdate(bot, { update_id: 11, message: { text: "/ai x", chat: { id: 42 } } }, f401)).toBe(true);
    expect(sent[sent.length - 1]).toContain("/secret AI_GITHUB_TOKEN");
    expect(sent[sent.length - 1]).not.toContain("github_pat_x");
    delete process.env.AI_GITHUB_TOKEN;
  });
  test("stray characters after the token are cut off (a pasted token once ended with /s)", async () => {
    process.env.AI_GITHUB_TOKEN = 'Bearer github_pat_AAA_bbb9\n/s';
    const bot = { api: { sendMessage: async () => undefined } };
    let auth = "";
    const fake = (async (_u: string, init: any) => { auth = init.headers.Authorization; return { ok: true, status: 201, json: async () => ({ number: 5 }) }; }) as unknown as typeof fetch;
    await handleAiAgentUpdate(bot, { update_id: 12, message: { text: "/ai x", chat: { id: 42 } } }, fake);
    expect(auth).toBe("Bearer github_pat_AAA_bbb9");
    delete process.env.AI_GITHUB_TOKEN;
  });
});

describe("free i is off unless FREE_I_ON=1 (owner 2026-12-08: kept in the repository, not offered)", () => {
  afterEach(() => { process.env.FREE_I_ON = "1"; });
  test("off: the four commands are ordinary messages, the picker does not list it and nobody can pick it", async () => {
    process.env.FREE_I_ON = "0";
    const { handleAiAgentUpdate, sendToFreeI } = await import("@/lib/aiAgentBridge");
    const sent: string[] = [];
    const bot = { api: { sendMessage: async (_c: number, t: string) => { sent.push(t); } } };
    expect(await handleAiAgentUpdate(bot as any, { message: { chat: { id: 1 }, text: "/full اعمل شيئًا" } }, (async () => new Response("{}")) as any)).toBe(false);
    expect(sent).toEqual([]);
    expect((await sendToFreeI("x", 1)).queued).toBe(false);
    const M = await import("@/lib/coderModels");
    expect((await M.listModels({ query: async () => [], exec: async () => undefined } as any)).some((m) => m.id === "freei")).toBe(false);
  });
});
