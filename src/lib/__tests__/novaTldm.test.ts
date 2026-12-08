process.env.NOVA_LEGACY_ENGINE = "1";   // this suite is about the old Nova engine, kept only until it is deleted (src/lib/defaultModel.ts)
// Nova's own T-LDM path: Nova 1 (`coder`) and Nova 2 (`nova2`) each on their own, never Sham's, never each other's.
// These tests use the real module and the real Studio routing; they assert the independence rules, not mocks.
import { _resetPoolForTests } from "@/lib/shamPool";

// Lightning is the only serving platform now (ModelScope is blocked): the fixtures use Lightning hosts.
const NOVA1 = "https://8080-nova-one.lightning.ai";
const NOVA2 = "https://8080-nova-two.lightning.ai";
const saved = { ...process.env };

/** The Studio's two-step Gradio call: POST .../call/v2/<api> -> {event_id}, then GET .../call/<api>/<id> -> SSE. */
function studioFetch(obj: unknown, seen?: string[]) {
  return (async (input: any) => {
    const url = String(input);
    if (seen) seen.push(url);
    if (url.includes("/call/v2/") || url.endsWith("/call/generate_tldm")) return { ok: true, status: 200, json: async () => ({ event_id: "e1" }) } as unknown as Response;
    return { ok: true, status: 200, text: async () => `data: ${JSON.stringify([JSON.stringify(obj)])}\n` } as unknown as Response;
  }) as any;
}

beforeEach(() => {
  _resetPoolForTests();
  process.env.NOVA_STUDIO_URLS = NOVA1;
  process.env.NOVA_LIGHTNING_TOKEN = "t";
  process.env.NOVA2_STUDIO_URLS = NOVA2;
  process.env.NOVA2_LIGHTNING_TOKEN = "t";
  delete process.env.OPEN_CODER_STUDIO_URL;
  delete process.env.OPEN_CODER_STUDIO_URLS;
  delete process.env.SHAM_MODELSCOPE_URL;
  delete process.env.SHAM_V2_URL;
});
afterAll(() => { process.env = saved; });

describe("Nova T-LDM: independence", () => {
  it("imports nothing from Sham (the module is Nova's own)", async () => {
    const path = await import("node:path");
    const src = await import("node:fs").then((fs) => fs.readFileSync(path.join(__dirname, "..", "novaTldm.ts"), "utf8"));
    expect(src).not.toMatch(/from\s+"@\/lib\/sham/);
    expect(src).not.toMatch(/from\s+"@\/lib\/shamStudio"/);
    expect(src).not.toMatch(/shamGenerateTldm|shamVariant|shamTldmSessionId/);
  });

  it("builds a per-model workspace session: Nova 1 and Nova 2 never share a folder", async () => {
    const { novaTldmSessionId } = await import("@/lib/novaTldm");
    expect(novaTldmSessionId(42, "coder")).toBe("tldm-coder-42");
    expect(novaTldmSessionId(42, "nova2")).toBe("tldm-nova2-42");
    expect(novaTldmSessionId(42, "coder")).not.toBe(novaTldmSessionId(42, "nova2"));
    expect(novaTldmSessionId(null, "nova2")).toBe("tldm-nova2-default");
  });

  it("routes a Nova 1 T-LDM call to Nova 1's Studio only, and a Nova 2 call to Nova 2's", async () => {
    const seen: string[] = [];
    const real = global.fetch;
    global.fetch = studioFetch({ type: "done", text: "ok" }, seen);
    try {
      const { novaGenerateTldm, withNovaTldmModel } = await import("@/lib/novaTldm");
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      const r1 = await withEngineModel("coder", () => withNovaTldmModel("coder", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      const r2 = await withEngineModel("nova2", () => withNovaTldmModel("nova2", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      expect(r1.tldmModel).toBe("coder");
      expect(r2.tldmModel).toBe("nova2");
      expect(seen.some((u) => u.startsWith(NOVA1))).toBe(true);
      expect(seen.some((u) => u.startsWith(NOVA2))).toBe(true);
    } finally {
      global.fetch = real;
    }
  });

  it("a head answer {type:text} becomes a finished model turn the agent loop accepts (it has a job); a step it cannot serve yet is an honest error", async () => {
    const real = global.fetch;
    try {
      const { novaGenerateTldm, withNovaTldmModel } = await import("@/lib/novaTldm");
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      global.fetch = studioFetch({ type: "text", text: "مرحبا، أنا نوفا." });
      const ok = await withEngineModel("coder", () => withNovaTldmModel("coder", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      expect(ok.type).toBe("done");
      expect(ok.job).toBeTruthy();
      expect(ok.text).toBe("مرحبا، أنا نوفا.");
      global.fetch = studioFetch({ type: "tool_request", tool_name: "computer_run", tool_arguments: { command: "ls" }, tool_request_id: "abc123" });
      const tr = await withEngineModel("coder", () => withNovaTldmModel("coder", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      expect(tr.type).toBe("done");
      expect(tr.tool_calls?.[0].id).toBe("tldm:abc123");
      expect(tr.tool_calls?.[0].function.name).toBe("computer_run");
      expect(JSON.parse(tr.tool_calls![0].function.arguments)).toEqual({ command: "ls" });
      global.fetch = studioFetch({ type: "body" });
      const body = await withEngineModel("coder", () => withNovaTldmModel("coder", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      expect((body as any).error).toBe("body");
    } finally {
      global.fetch = real;
    }
  });

  it("tldmTurnFrom: the head gets the task only, and the result of a tool it asked for is handed back as resumeTool", async () => {
    const { tldmTurnFrom } = await import("@/lib/novaTldm");
    const plain = tldmTurnFrom([{ role: "system", content: "SYSTEM" }, { role: "user", content: "اعرض الملفات" }]);
    expect(plain.messages).toEqual([{ role: "user", content: "اعرض الملفات" }]);
    expect(plain.resumeTool).toBeUndefined();
    const resumed = tldmTurnFrom([
      { role: "system", content: "SYSTEM" }, { role: "user", content: "اعرض الملفات" },
      { role: "assistant", content: "", tool_calls: [{ id: "tldm:r1", type: "function", function: { name: "computer_run", arguments: "{\"command\":\"ls\"}" } }] },
      { role: "tool", tool_call_id: "tldm:r1", content: "a.txt b.txt" },
    ]);
    expect(resumed.resumeTool).toEqual({ requestId: "r1", name: "computer_run", arguments: { command: "ls" }, result: "a.txt b.txt", error: false });
    const other = tldmTurnFrom([{ role: "user", content: "x" }, { role: "assistant", content: "", tool_calls: [{ id: "call_9", function: { name: "web_search", arguments: "{}" } }] }, { role: "tool", tool_call_id: "call_9", content: "r" }]);
    expect(other.resumeTool).toBeUndefined();          // a tool the body asked for is never handed to the head
  });

  it("refuses when no Nova model is in scope (never guesses, never falls back to Sham)", async () => {
    const real = global.fetch;
    const bodies: any[] = [];
    const base = studioFetch({ type: "done", text: "x" });
    global.fetch = (async (i: any, init?: any) => {
      if (init?.body) bodies.push(JSON.parse(String(init.body)));
      return base(i, init);
    }) as any;
    try {
      const { novaGenerateTldm } = await import("@/lib/novaTldm");
      const r = await novaGenerateTldm([{ role: "user", content: "hi" }]);
      expect(r.type).toBe("error");
      expect(bodies.some((b) => b.tldm_flag === 1)).toBe(false);   // no T-LDM turn left the process
    } finally {
      global.fetch = real;
    }
  });

  it("sends each model its OWN owner deny-list, never the other's", async () => {
    const payloads: any[] = [];
    const real = global.fetch;
    const base = studioFetch({ type: "done", text: "ok" });
    global.fetch = (async (i: any, init?: any) => {
      if (init?.body) { const b = JSON.parse(String(init.body)); payloads.push(Array.isArray(b?.data) ? { deny_list: b.data[6], owner: b.data[7] } : b); }   // generate_tldm is posted positionally (deny_list is the 7th argument)
      return base(i, init);
    }) as any;
    try {
      const P = await import("@/lib/tldmPolicy");
      const { novaGenerateTldm, withNovaTldmModel } = await import("@/lib/novaTldm");
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      // Per-model policy (the nova2->coder alias was removed): each model gets ITS OWN list, never the other's, never Sham Pro's.
      P._setTldmPolicyForTests("coder", true, ["rm -rf /"]);
      P._setTldmPolicyForTests("nova2", true, ["mkfs"]);
      await withEngineModel("nova2", () => withNovaTldmModel("nova2", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      expect(payloads.some((p) => String(p.deny_list || "").includes("mkfs"))).toBe(true);
      expect(payloads.some((p) => String(p.deny_list || "").includes("rm -rf /"))).toBe(false);
      payloads.length = 0;
      await withEngineModel("coder", () => withNovaTldmModel("coder", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      expect(payloads.some((p) => String(p.deny_list || "").includes("rm -rf /"))).toBe(true);
      expect(payloads.some((p) => String(p.deny_list || "").includes("mkfs"))).toBe(false);
      expect(P.tldmOwnerDenyList("sham_v2")).toEqual([]);
      P._setTldmPolicyForTests("coder", false, []);
      P._setTldmPolicyForTests("nova2", false, []);
    } finally {
      global.fetch = real;
    }
  });

  it("returns an honest no-fallback error when the Studio is unreachable (never a different model)", async () => {
    const real = global.fetch;
    global.fetch = (async () => { throw new Error("ECONNREFUSED"); }) as any;
    try {
      const { novaGenerateTldm, withNovaTldmModel } = await import("@/lib/novaTldm");
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      const r = await withEngineModel("nova2", () => withNovaTldmModel("nova2", () => novaGenerateTldm([{ role: "user", content: "hi" }], "", 3000)));
      expect(r.type).toBe("error");
      expect(String(r.text)).toContain("Nova 2");
      expect(String(r.text)).toContain("لم يُستخدم");
    } finally {
      global.fetch = real;
    }
  });

  it("requires a final user turn (a malformed call is refused, not sent)", async () => {
    const real = global.fetch;
    const bodies: any[] = [];
    const base = studioFetch({ type: "done" });
    global.fetch = (async (i: any, init?: any) => {
      if (init?.body) bodies.push(JSON.parse(String(init.body)));
      return base(i, init);
    }) as any;
    try {
      const { novaGenerateTldm, withNovaTldmModel } = await import("@/lib/novaTldm");
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      const r = await withEngineModel("coder", () => withNovaTldmModel("coder", () => novaGenerateTldm([{ role: "assistant", content: "x" }])));
      expect(r.type).toBe("error");
      expect(bodies.some((b) => b.tldm_flag === 1)).toBe(false);
    } finally {
      global.fetch = real;
    }
  });
});

describe("Nova T-LDM: the switch is per model", () => {
  it("enabling T-LDM on one Nova never enables the other, and neither enables Sham", async () => {
    const { tldmEnabled, setTldmEnabled } = await import("@/lib/coderModels");
    const st: any = { perModel: {} };
    const keep = process.env.NOVA_TLDM;
    delete process.env.NOVA_TLDM;
    expect(tldmEnabled(st, "coder")).toBe(false);              // Nova's head is not served yet: plain chat, no extra Studio call
    process.env.NOVA_TLDM = "1";
    expect(tldmEnabled(st, "coder")).toBe(true);               // automatic once served
    setTldmEnabled(st, false, "coder");
    expect(tldmEnabled(st, "coder")).toBe(false);
    if (keep === undefined) delete process.env.NOVA_TLDM; else process.env.NOVA_TLDM = keep;
    expect(tldmEnabled(st, "sham_v2")).toBe(true);             // another model's setting is untouched
    expect(tldmEnabled(st, "sham")).toBe(false);               // Sham 1 never has one
  });

  it("a model with no head never reports a T-LDM switch", async () => {
    const { tldmEnabled, setTldmEnabled } = await import("@/lib/coderModels");
    const st: any = { perModel: {} };
    expect(setTldmEnabled(st, true, "sham")).toBe(false);
    expect(tldmEnabled(st, "sham")).toBe(false);
    expect(st.perModel.sham).toBeUndefined();
  });

  it("the audience gate is open on every T-LDM model and closed for anything else", async () => {
    const P = await import("@/lib/tldmPolicy");
    for (const m of ["coder", "nova2", "sham_v2"]) expect(P.tldmAllowedFor("pro", m)).toBe(true);
    expect(P.tldmAllowedFor("pro", "sham")).toBe(false);
  });
});

describe("Nova T-LDM: the loop stops on the model's own error", () => {
  it("the in-loop branch is wired to the chat's model and to no plain-chat fallback", async () => {
    const path = await import("node:path");
    const src = await import("node:fs").then((fs) => fs.readFileSync(path.join(__dirname, "..", "coderDrive.ts"), "utf8"));
    // the branch exists, is gated on the model's own switch, and scopes the call to that model
    expect(src).toMatch(/const tldmModel = !run\.agent && isTldmModel\(novaModelOf\(st\.model\)\) && tldmEnabled\(st, novaModelOf\(st\.model\)\)/);
    expect(src).toMatch(/withNovaTldmModel\(tldmModel, \(\) => novaGenerateTldm\(/);
    // a T-LDM error of a step the head already started ends the run with the model's own line (never another model). A FRESH task the head could not answer, and any request that is
    // not a terminal task, go to the SAME Nova's own body (live 2026-11-29: the head writes a made-up command for a greeting, and its route failed in 2 s)
    expect(src).toMatch(/if \(tldmModel && usedHead && r\?\.type === "error"\) \{/);
    expect(src).toMatch(/looksLikeTerminalTask\(turn\.messages/);
    expect(src).toMatch(/await endRun\(st, "failed", db, why, modelSessionChatKey\(chatId\)\);/);
    // and the error reply carries no `failure`, so the outage loop cannot swallow it
    expect(src).toMatch(/return \{ reply: r \} as CoderOutcome;/);
    // only the head's own "nothing for this task" signal reaches the SAME model's plain chat
    expect(src).toMatch(/\.error === "body"\) return plainChat\(\)/);
  });

  it("the /tldm command and its button follow the chat's model, not Sham's", async () => {
    const path = await import("node:path");
    const src = await import("node:fs").then((fs) => fs.readFileSync(path.join(__dirname, "..", "coderSections.ts"), "utf8"));
    expect(src).toMatch(/const want = novaModelOf\(stT\.model\);/);
    expect(src).toMatch(/setTldmEnabled\(stT, \/\^\(on\|1\)\$\/i\.test\(arg\), gate\)/);
    expect(src).toMatch(/هذا النموذج لا يملك مسار T-LDM/);
  });
});

describe("Nova T-LDM: its own reader Studio (owner decision 2026-11-25, T-5 option 2)", () => {
  const READER = "https://8080-nova-tldm-reader.lightning.ai";
  afterEach(() => { delete process.env.NOVA_TLDM_READER_URL; });
  it("generate_tldm goes to the reader Studio ONLY; chat stays on Nova's chat Studio", async () => {
    process.env.NOVA_TLDM_READER_URL = READER;
    const seen: string[] = [];
    const real = global.fetch;
    global.fetch = studioFetch({ type: "text", text: "ok" }, seen);
    try {
      const { novaGenerateTldm, withNovaTldmModel } = await import("@/lib/novaTldm");
      const { withEngineModel, coderCall } = await import("@/lib/openCoderStudio");
      await withEngineModel("coder", () => withNovaTldmModel("coder", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      expect(seen.length).toBeGreaterThan(0);
      expect(seen.every((u) => u.startsWith(READER))).toBe(true);
      seen.length = 0;
      await withEngineModel("coder", () => coderCall("chat", { messages: "[]" }, 5000));
      expect(seen.some((u) => u.startsWith(READER))).toBe(false);
    } finally {
      global.fetch = real;
    }
  });
  it("a reader that fails is an honest error: no failover to the chat Studio, no other model", async () => {
    process.env.NOVA_TLDM_READER_URL = READER;
    const seen: string[] = [];
    const real = global.fetch;
    global.fetch = (async (i: any) => { seen.push(String(i)); return { ok: false, status: 503, json: async () => ({}), text: async () => "" } as unknown as Response; }) as any;
    try {
      const { novaGenerateTldm, withNovaTldmModel } = await import("@/lib/novaTldm");
      const { withEngineModel } = await import("@/lib/openCoderStudio");
      const r = await withEngineModel("coder", () => withNovaTldmModel("coder", () => novaGenerateTldm([{ role: "user", content: "hi" }])));
      expect(r.type).toBe("error");
      expect((r as any).reason).toBe("no-fallback");
      expect(seen.every((u) => u.startsWith(READER))).toBe(true);
    } finally {
      global.fetch = real;
    }
  });
  it("retired 2026-11-29 (owner order, one Nova only): no built-in default any more, off without the env var", async () => {
    const { novaTldmReaderUrl } = await import("@/lib/openCoderStudio");
    const nodeEnv = process.env.NODE_ENV;
    process.env.NODE_ENV = "production";
    try {
      delete process.env.NOVA_TLDM_READER_URL;
      expect(novaTldmReaderUrl()).toBe("");
      process.env.NOVA_TLDM_READER_URL = READER;
      expect(novaTldmReaderUrl()).toBe(READER);
      process.env.NOVA_TLDM_READER_URL = "off";
      expect(novaTldmReaderUrl()).toBe("");
    } finally {
      process.env.NODE_ENV = nodeEnv;
      delete process.env.NOVA_TLDM_READER_URL;
    }
  });
  it("off / a Sham address / not https = no reader", async () => {
    const { novaTldmReaderUrl } = await import("@/lib/openCoderStudio");
    for (const v of ["off", "https://studio-x-sham-v2.api-inference.modelscope.ai", "http://x"]) { process.env.NOVA_TLDM_READER_URL = v; expect(novaTldmReaderUrl()).toBe(""); }
    process.env.NOVA_TLDM_READER_URL = READER + "/";
    expect(novaTldmReaderUrl()).toBe(READER);
  });
});

describe("Nova T-LDM wiring (live 2026-11-29)", () => {
  it("generate_tldm is posted positionally to the plain endpoint, never to the named /v2/ route that answers 500", async () => {
    const { tldmData } = await import("@/lib/openCoderStudio");
    expect(tldmData({ messages_json: "[]", session: "s", owner: 1, resume_tool_request_id: "r" })).toEqual(["[]", "s", 512, 1, "", 0, "", 1, "", "", "", 0, "r"]);
  });
  it("once the body has used a tool of its own in a task, the head is not asked again", async () => {
    const { bodyWorkedSinceUser, TLDM_CALL_PREFIX } = await import("@/lib/novaTldm");
    const u = { role: "user", content: "x" } as any;
    expect(bodyWorkedSinceUser([u])).toBe(false);
    expect(bodyWorkedSinceUser([u, { role: "assistant", content: "", tool_calls: [{ id: TLDM_CALL_PREFIX + "1", type: "function", function: { name: "computer_run", arguments: "{}" } }] }, { role: "tool", content: "ok", tool_call_id: TLDM_CALL_PREFIX + "1" }] as any)).toBe(false);
    expect(bodyWorkedSinceUser([u, { role: "assistant", content: "", tool_calls: [{ id: "abc", type: "function", function: { name: "delegate", arguments: "{}" } }] }, { role: "tool", content: "r", tool_call_id: "abc" }] as any)).toBe(true);
  });
  it("only a terminal or file request goes to the head; a greeting or a question stays with Nova's body", async () => {
    const { looksLikeTerminalTask } = await import("@/lib/novaTldm");
    for (const t of ["list the files in this folder", "ls -la", "اعرض الملفات في المجلد", "شغّل الأمر pwd", "read the file package.json", "git status"]) expect(looksLikeTerminalTask(t)).toBe(true);
    for (const t of ["اقرأ المستودع jonsnow-org/Ttbik على GitHub واشرح بنيته في فقرة قصيرة", "read the repository acme/site and explain it", "لخّص الملف README"]) expect(looksLikeTerminalTask(t)).toBe(false);
    for (const t of ["مرحبا", "من أنت؟", "ما عاصمة مصر؟", "17 × 23", "hello how are you", ""]) expect(looksLikeTerminalTask(t)).toBe(false);
  });
});
