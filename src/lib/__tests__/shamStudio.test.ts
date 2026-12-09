import { DEFAULT_V2_CN_URL, DEFAULT_V2_URL, parseShamReply, parseShamSse, readShamSse, readShamSseDeltas, shamBases, shamStudioToken, shamStudioEnabled, shamChatAuto, shamGenerate, shamGenerateAny, shamGenerateChatStream, shamGenerateMedia, shamJobResult, shamPendingText, shamStatusText, shamThink, shamThinkPatient, shamThinkUnavailable, shamVariant, shamV2CnFallbackOn, shamV2DefaultUrl } from "@/lib/shamStudio";

describe("shamStudio", () => {
  it("refuses inference without an explicit selected variant instead of choosing a default model", async () => {
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t";
    const real = global.fetch;
    let calls = 0;
    global.fetch = (async () => { calls++; throw new Error("should not be called"); }) as any;
    try {
      await expect(shamGenerateAny("من أنت؟")).resolves.toBeNull();
      await expect(shamGenerate("من أنت؟")).resolves.toBeNull();
      await expect(shamThink("من أنت؟", "test", null, 40, 1000)).resolves.toMatchObject({ reply: null, failure: "off" });
      expect(calls).toBe(0);
    } finally {
      global.fetch = real;
      delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    }
  });

  it("reads the first data list of an SSE body", () => {
    expect(parseShamSse('event: complete\ndata: ["نص من شام"]\n')).toBe("نص من شام");
    expect(parseShamSse("event: error\ndata: null\n")).toBeNull();
    expect(parseShamSse('event: complete\ndata: [{"type":"text","text":"كائن مباشر"}]\n')).toBe('{"type":"text","text":"كائن مباشر"}');
  });
  it("skips lines that are not data and data that is not JSON", () => {
    expect(parseShamSse('event: generating\ndata: not json\ndata: ["ثانٍ"]\n')).toBe("ثانٍ");
    expect(parseShamSse("")).toBeNull();
  });
  it("returns the first complete SSE data line without waiting for the stream to close", async () => {
    const encoder = new TextEncoder();
    let cancelled = false;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode("event: generating\n"));
        controller.enqueue(encoder.encode('data: ["streamed'));
        controller.enqueue(encoder.encode(' answer"]\n'));
        // Deliberately keep the stream open, matching a long-lived Gradio SSE response.
      },
      cancel() { cancelled = true; },
    });
    const response = {
      body,
      text: async () => { throw new Error("must not wait for EOF"); },
    } as unknown as Response;

    await expect(readShamSse(response)).resolves.toBe("streamed answer");
    expect(cancelled).toBe(true);
  });

  it("sends nothing without a token", async () => {
    delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    expect(await shamGenerate("مرحبا")).toBeNull();
  });
  it("reads the Studio's JSON reply (text, image, audio, notice)", () => {
    const body = (o: object) => `event: complete\ndata: [${JSON.stringify(JSON.stringify(o))}]\n`;
    expect(parseShamReply(body({ type: "text", text: "مرحبا" }))).toEqual({ type: "text", text: "مرحبا" });
    expect(parseShamReply(JSON.stringify({ type: "text", text: "محتوى SSE المفكوك" }))).toEqual({ type: "text", text: "محتوى SSE المفكوك" });
    expect(parseShamReply(body({ type: "image", mime: "image/png", b64: "AAAA" }))?.type).toBe("image");
    expect(parseShamReply(body({ type: "audio", mime: "audio/wav", b64: "BBBB" }))?.b64).toBe("BBBB");
  });
  it("is null for an older text-only Studio (plain text, no JSON) and for an empty body", () => {
    expect(parseShamReply('event: complete\ndata: ["نص عادي"]\n')).toBeNull();
    expect(parseShamReply("")).toBeNull();
  });
  it("sends nothing without a token (any / media)", async () => {
    delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    expect(await shamGenerateAny("ارسم قطة")).toBeNull();
    expect(await shamGenerateMedia("image", "قطة")).toBeNull();
  });
  it("reads a video reply and the chat_auto route; chat_auto sends nothing without a token", async () => {
    const body = (o: object) => `event: complete\ndata: [${JSON.stringify(JSON.stringify(o))}]\n`;
    const v = parseShamReply(body({ type: "video", mime: "video/mp4", b64: "CCCC", text: "🎬", route: "video" }));
    expect(v?.type).toBe("video");
    expect(v?.route).toBe("video");
    delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    expect(await shamChatAuto("مرحبا")).toBeNull();
  });
});

describe("shamStudio streamed chat", () => {
  const encoder = new TextEncoder();
  const sseBody = (pieces: string[]) => new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode("event: generating\n"));
      for (const piece of pieces) controller.enqueue(encoder.encode(`data: [${JSON.stringify(piece)}]\n`));
      controller.enqueue(encoder.encode("event: complete\ndata: null\n"));
      controller.close();
    },
  });

  it("hands each piece to onDelta as it arrives and keeps the spaces between words", async () => {
    const response = { body: sseBody(["مرح", "با ", "بالعالم"]), text: async () => { throw new Error("must not wait for EOF"); } } as unknown as Response;
    const seen: string[] = [];
    await expect(readShamSseDeltas(response, (p) => seen.push(p))).resolves.toBe("مرحبا بالعالم");
    expect(seen).toEqual(["مرح", "با ", "بالعالم"]);
  });

  it("falls back to one piece when the body cannot be streamed", async () => {
    const response = { body: null, text: async () => 'event: complete\ndata: ["جواب كامل"]\n' } as unknown as Response;
    const seen: string[] = [];
    await expect(readShamSseDeltas(response, (p) => seen.push(p))).resolves.toBe("جواب كامل");
    expect(seen).toEqual(["جواب كامل"]);
  });

  it("streams a v2 chat through generate_chat_stream", async () => {
    // Sham Pro never borrows Sham 1's endpoint or token: each v2 stream test names its own.
    process.env.SHAM_V2_URL = "https://v2-test.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V2_OVERFLOW_URL = "off";
    const real = global.fetch;
    const stream = sseBody(["أهلاً ", "بك"]);
    global.fetch = (async (url: string) => {
      if (/\/call\/(v2\/)?[a-z_]+$/.test(String(url))) return { ok: true, status: 200, json: async () => ({ event_id: "e1" }) } as any;
      return { ok: true, status: 200, body: stream, text: async () => "" } as any;
    }) as any;
    try {
      const seen: string[] = [];
      const reply = await shamVariant.run("v2", () => shamGenerateChatStream([{ role: "user", content: "مرحبا" }], 64, 5000, (p) => seen.push(p)));
      expect(reply).toMatchObject({ type: "text", text: "أهلاً بك" });
      expect(seen).toEqual(["أهلاً ", "بك"]);
    } finally {
      global.fetch = real;
      delete process.env.SHAM_V2_URL;
      delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      delete process.env.SHAM_V2_OVERFLOW_URL;
    }
  });

  // Real Gradio (live 2026-11-25): the generator's `complete` event repeats its LAST yielded piece.
  const gradioBody = (pieces: string[]) => new ReadableStream<Uint8Array>({
    start(controller) {
      for (const piece of pieces) controller.enqueue(encoder.encode(`event: generating\ndata: [${JSON.stringify(piece)}]\n\n`));
      controller.enqueue(encoder.encode(`event: complete\ndata: [${JSON.stringify(pieces[pieces.length - 1])}]\n\n`));
      controller.close();
    },
  });

  it("readShamSseDeltas: the complete event's repeat of the last piece is not appended («باريسيس»)", async () => {
    const response = { body: gradioBody(["العاصمة الفرنسية هي ", "بار", "يس"]), text: async () => "" } as unknown as Response;
    const seen: string[] = [];
    await expect(readShamSseDeltas(response, (p) => seen.push(p))).resolves.toBe("العاصمة الفرنسية هي باريس");
    expect(seen).toEqual(["العاصمة الفرنسية هي ", "بار", "يس"]);
  });

  it("deltas that look like the start or the end of the answer are kept as they are, and the answer is never written twice (live repeat bug)", async () => {
    // Sham Pro never borrows Sham 1's endpoint or token: each v2 stream test names its own.
    process.env.SHAM_V2_URL = "https://v2-test.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V2_OVERFLOW_URL = "off";
    const real = global.fetch;
    // «17» repeats the start, «ال» repeats the start of «التقاط», «1» after «5»: each broke the old per-delta merge
    const pieces = ["17", " ضرب 3 يساوي ", "**5", "1**", " و", "17", " ", "ال", "تقاط", " ال", "ضوء"];
    global.fetch = (async (url: string) => {
      if (/\/call\/(v2\/)?[a-z_]+$/.test(String(url))) return { ok: true, status: 200, json: async () => ({ event_id: "e1" }) } as any;
      return { ok: true, status: 200, body: gradioBody(pieces), text: async () => "" } as any;
    }) as any;
    try {
      const seen: string[] = [];
      const reply = await shamVariant.run("v2", () => shamGenerateChatStream([{ role: "user", content: "كم يساوي 17 ضرب 3؟" }], 64, 5000, (p) => seen.push(p)));
      expect(reply).toMatchObject({ type: "text", text: pieces.join("") });
      expect(seen.join("")).toBe(pieces.join(""));
    } finally {
      global.fetch = real;
      delete process.env.SHAM_V2_URL;
      delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      delete process.env.SHAM_V2_OVERFLOW_URL;
    }
  });

  it("a reconnect that replays the answer from the start shows only the new text", async () => {
    // Sham Pro never borrows Sham 1's endpoint or token: each v2 stream test names its own.
    process.env.SHAM_V2_URL = "https://v2-test.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V2_OVERFLOW_URL = "off";
    const real = global.fetch;
    let gets = 0;
    global.fetch = (async (url: string) => {
      if (/\/call\/(v2\/)?[a-z_]+$/.test(String(url))) return { ok: true, status: 200, json: async () => ({ event_id: "e1" }) } as any;
      gets++;
      if (gets === 1) {
        const body = new ReadableStream<Uint8Array>({
          start(c) { c.enqueue(encoder.encode('event: generating\ndata: ["أهلاً "]\n\n')); c.error(Object.assign(new Error("aborted"), { name: "TimeoutError" })); },
        });
        return { ok: true, status: 200, body, text: async () => "" } as any;
      }
      return { ok: true, status: 200, body: gradioBody(["أهلاً ", "بك"]), text: async () => "" } as any;
    }) as any;
    try {
      const seen: string[] = [];
      const reply = await shamVariant.run("v2", () => shamGenerateChatStream([{ role: "user", content: "مرحبا" }], 64, 5000, (p) => seen.push(p)));
      expect(reply).toMatchObject({ type: "text", text: "أهلاً بك" });
      expect(seen.join("")).toBe("أهلاً بك");
    } finally {
      global.fetch = real;
      delete process.env.SHAM_V2_URL;
      delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      delete process.env.SHAM_V2_OVERFLOW_URL;
    }
  });

  it("reconnects to the same Gradio event id after a dropped result stream", async () => {
    // Sham Pro never borrows Sham 1's endpoint or token: each v2 stream test names its own.
    process.env.SHAM_V2_URL = "https://v2-test.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V2_OVERFLOW_URL = "off";
    const real = global.fetch;
    let gets = 0;
    const stream = sseBody(["تابع"]);
    global.fetch = (async (url: string) => {
      if (/\/call\/(v2\/)?[a-z_]+$/.test(String(url))) return { ok: true, status: 200, json: async () => ({ event_id: "keep-me" }) } as any;
      gets++;
      if (gets === 1) throw Object.assign(new Error("aborted"), { name: "TimeoutError" });
      return { ok: true, status: 200, body: stream, text: async () => "" } as any;
    }) as any;
    try {
      const seen: string[] = [];
      const reply = await shamVariant.run("v2", () => shamGenerateChatStream([{ role: "user", content: "مرحبا" }], 64, 5000, (p) => seen.push(p)));
      expect(reply).toMatchObject({ type: "text", text: "تابع" });
      expect(seen).toEqual(["تابع"]);
      expect(gets).toBe(2);
    } finally {
      global.fetch = real;
      delete process.env.SHAM_V2_URL;
      delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      delete process.env.SHAM_V2_OVERFLOW_URL;
    }
  });

  it("never streams a typed busy reply as text", async () => {
    // Sham Pro never borrows Sham 1's endpoint or token: each v2 stream test names its own.
    process.env.SHAM_V2_URL = "https://v2-test.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V2_OVERFLOW_URL = "off";
    const real = global.fetch;
    const stream = new ReadableStream<Uint8Array>({
      start(controller) { controller.enqueue(encoder.encode('event: complete\ndata: [{"type":"busy","text":"مشغول"}]\n')); controller.close(); },
    });
    global.fetch = (async (url: string) => {
      if (/\/call\/(v2\/)?[a-z_]+$/.test(String(url))) return { ok: true, status: 200, json: async () => ({ event_id: "e1" }) } as any;
      return { ok: true, status: 200, body: stream, text: async () => "" } as any;
    }) as any;
    try {
      const seen: string[] = [];
      const busy = await shamVariant.run("v2", () => shamGenerateChatStream([{ role: "user", content: "مرحبا" }], 64, 5000, (p) => seen.push(p)));
      expect(busy?.type).toBe("busy");
      expect(seen).toEqual([]);
    } finally {
      global.fetch = real;
      delete process.env.SHAM_V2_URL;
      delete process.env.SHAM_V2_LIGHTNING_TOKEN;
      delete process.env.SHAM_V2_OVERFLOW_URL;
    }
  });
});

describe("shamStudio think", () => {
  const body = (o: object) => `event: complete\ndata: [${JSON.stringify(JSON.stringify(o))}]\n`;
  it("reads pending / later / decision", () => {
    const p = parseShamReply(body({ type: "pending", job: "abc", decision: "image", later: [{ type: "text", text: "قديم" }] }));
    expect(p?.job).toBe("abc");
    expect(p?.decision).toBe("image");
    expect(p?.later?.[0].text).toBe("قديم");
  });
  it("a network blip is tried once more; a timeout is not", async () => {
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V1_LIGHTNING_URLS = "https://v1-test.lightning.ai";
    const real = global.fetch;
    let n = 0;
    global.fetch = (async () => { n++; throw Object.assign(new Error("down"), { name: "TypeError" }); }) as any;
    const o = await shamVariant.run("v1", () => shamThink("مرحبا", "1", null, 80, 30000));
    expect(o.failure).toBe("network");
    expect(n).toBe(2);                       // the submit fetch, once more after the blip
    n = 0;
    global.fetch = (async () => { n++; throw Object.assign(new Error("slow"), { name: "TimeoutError" }); }) as any;
    expect((await shamVariant.run("v1", () => shamThink("مرحبا", "1", null, 80, 30000))).failure).toBe("timeout");
    expect(n).toBe(1);
    global.fetch = real;
    delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    delete process.env.SHAM_V1_LIGHTNING_URLS;
  });
  it("patient think: busy is asked again, an empty text once more, a good answer is passed on untouched", async () => {
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V1_LIGHTNING_URLS = "https://v1-test.lightning.ai";
    const real = global.fetch;
    const sse = (o: object) => `event: complete\ndata: [${JSON.stringify(JSON.stringify(o))}]\n`;
    const run = async (replies: object[]) => {
      let n = 0, sub = 0;
      global.fetch = (async (url: string) => {
        if (/call\/v2\//.test(url)) { sub++; return { ok: true, json: async () => ({ event_id: "e" }) } as any; }
        return { ok: true, text: async () => sse(replies[Math.min(n++, replies.length - 1)]) } as any;
      }) as any;
      const o = await shamVariant.run("v1", () => shamThinkPatient("مرحبا", "1", null, 80, 28000, 100000));
      return { o, sub };
    };
    let x = await run([{ type: "busy" }, { type: "busy" }, { type: "text", text: "أهلاً" }]);
    expect(x.o.reply).toEqual({ type: "text", text: "أهلاً" }); expect(x.sub).toBe(3);
    x = await run([{ type: "busy" }, { type: "busy" }, { type: "busy" }, { type: "text", text: "late" }]);
    expect(x.o.reply?.type).toBe("busy"); expect(x.sub).toBe(3);                  // two more tries at most
    x = await run([{ type: "text", text: "  " }, { type: "text", text: "الآن" }]);
    expect(x.o.reply?.text).toBe("الآن"); expect(x.sub).toBe(2);
    x = await run([{ type: "text", text: "  " }]);
    expect(x.sub).toBe(2);                                                         // one retry only, then it is passed on
    x = await run([{ type: "text", text: "مرحبا بك" }]);
    expect(x.sub).toBe(1);
    global.fetch = real;
    delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    delete process.env.SHAM_V1_LIGHTNING_URLS;
  });
  it("is off without a token and says why", async () => {
    delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    const o = await shamThink("مرحبا", "1");
    expect(shamThinkUnavailable({ reply: null, failure: "http" })).toBe(true);
    expect(shamThinkUnavailable({ reply: null, failure: "timeout" })).toBe(false);
    expect(o).toEqual({ reply: null, failure: "off" });
    expect((await shamJobResult("x")).failure).toBe("off");
  });
  it("says 'loading' only when the Studio says it is loading", () => {
    expect(shamStatusText({ reply: { type: "loading", text: "downloading" } })).toContain("يحمّل");
    expect(shamStatusText({ reply: null, failure: "timeout" })).not.toContain("يحمّل");
    expect(shamStatusText({ reply: { type: "busy" } })).toContain("مشغول");
    expect(shamPendingText("image")).toContain("الصورة");
  });
});

describe("Sham limits are settings, not code", () => {
  it("today's numbers by default; SHAM_LIMITS=open lifts them all at once; each can be set alone", () => {
    const { SHAM_LIM } = require("@/lib/shamPrompt");
    const { shamReplyTokens } = require("@/lib/shamStudio");
    const keys = ["SHAM_LIMITS", "SHAM_MAX_NEW_TOKENS", "SHAM_REPLY_TOKENS", "SHAM_PROMPT_CHARS"];
    const saved = keys.map((k) => process.env[k]); keys.forEach((k) => delete process.env[k]);
    expect([SHAM_LIM.maxNew, SHAM_LIM.turns, SHAM_LIM.sources, SHAM_LIM.promptChars, shamReplyTokens()]).toEqual([200, 6, 1800, 3200, 80]);
    process.env.SHAM_LIMITS = "open";
    expect(SHAM_LIM.maxNew).toBeGreaterThan(200); expect(SHAM_LIM.promptChars).toBeGreaterThan(3200); expect(shamReplyTokens()).toBeGreaterThan(80);
    process.env.SHAM_PROMPT_CHARS = "5000";
    expect(SHAM_LIM.promptChars).toBe(5000);
    keys.forEach((k, i) => (saved[i] === undefined ? delete process.env[k] : (process.env[k] = saved[i])));
  });
});

describe("shamStudio: more than one Studio, and the new body's own Studio", () => {
  const body = (o: object) => `event: complete\ndata: [${JSON.stringify(JSON.stringify(o))}]\n`;
  const mock = (answers: Record<string, object>, seen: string[]) => (async (url: string) => {
    const host = String(url).replace(/^(https:\/\/[^/]+).*$/, "$1");
    if (/call\/v2\//.test(url)) { seen.push(host); return { ok: true, json: async () => ({ event_id: host.replace("https://", "") }) } as any; }
    const ev = String(url).split("/").pop() as string;
    return { ok: true, text: async () => body(answers[ev] || { type: "text", text: "?" }) } as any;
  }) as any;
  it("Sham 1 serves from its own Chinese ModelScope Studio while Sham Pro never does", () => {
    const cn = "https://studio-novaai2026-sham-v1-server.api-inference.modelscope.net";
    process.env.SHAM_V1_LIGHTNING_URLS = cn;
    process.env.SHAM_V1_TOKEN = "v1-cn-token";
    expect(shamVariant.run("v1", () => shamBases())).toEqual([cn]);
    expect(shamVariant.run("v1", () => shamStudioToken(cn))).toBe("v1-cn-token");
    expect(shamVariant.run("v1", () => shamStudioEnabled())).toBe(true);
    process.env.SHAM_V2_URL = cn;
    expect(shamVariant.run("v2", () => shamBases())).toEqual([]);
    expect(shamVariant.run("v2", () => shamStudioToken(cn))).toBe("");
    delete process.env.SHAM_V1_LIGHTNING_URLS; delete process.env.SHAM_V1_TOKEN; delete process.env.SHAM_V2_URL;
  });
  it("Sham 1 reads its Chinese Studio from the Athar-bot secret names (AI_SHAM_V1_URL / AI_SHAM_V1_TOKEN)", () => {
    const cn = "https://studio-novaai2026-sham-v1-server.api-inference.modelscope.net";
    const keys = ["AI_SHAM_V1_URL", "AI_SHAM_V1_TOKEN", "SHAM_V1_URL", "SHAM_V1_LIGHTNING_URLS"];
    const saved = keys.map((k) => process.env[k]);
    for (const k of keys) delete process.env[k];
    process.env.AI_SHAM_V1_URL = cn;
    process.env.AI_SHAM_V1_TOKEN = "stored-cn-token";
    try {
      expect(shamVariant.run("v1", () => shamBases())).toEqual([cn]);
      expect(shamVariant.run("v1", () => shamStudioEnabled())).toBe(true);
      expect(shamVariant.run("v1", () => shamStudioToken(cn))).toBe("stored-cn-token");
      expect(shamVariant.run("v2", () => shamBases())).toEqual([]);
    } finally {
      keys.forEach((k, i) => (saved[i] === undefined ? delete process.env[k] : (process.env[k] = saved[i])));
    }
  });
  it("never routes Sham v1 to Nova's inference Studio even if a stale env value remains", () => {
    process.env.SHAM_V1_LIGHTNING_URLS = "https://studio-novaai2026-nova-inference-server.api-inference.modelscope.net";
    expect(shamVariant.run("v1", () => shamBases())).toEqual([]);
    delete process.env.SHAM_V1_LIGHTNING_URLS;
  });
  it("Sham 1 and Sham Pro use only their explicitly assigned Lightning Studio pools", () => {
    process.env.SHAM_V1_LIGHTNING_URLS = "https://old.lightning.ai"; delete process.env.SHAM_V2_URL;
    expect(shamVariant.run("v1", () => shamBases())).toEqual(["https://old.lightning.ai"]);
    expect(shamVariant.run("v2", () => shamBases())).toEqual([]);
    process.env.SHAM_V2_URL = "https://v2a.lightning.ai, https://v2b.lightning.ai/";
    process.env.SHAM_V2_OVERFLOW_URL = "off";                       // (the overflow Studio of Sham v2 has its own tests: shamPool.test.ts)
    expect(shamVariant.run("v2", () => shamBases()).sort()).toEqual(["https://v2a.lightning.ai", "https://v2b.lightning.ai"]);
    delete process.env.SHAM_V1_LIGHTNING_URLS; delete process.env.SHAM_V2_URL; delete process.env.SHAM_V2_OVERFLOW_URL;
  });
  it("Sham Pro has no ModelScope fallback and requires its dedicated Lightning URL and token", () => {
    delete process.env.SHAM_V2_URL;
    delete process.env.SHAM_V2_CN_FALLBACK;
    delete process.env.SHAM_V2_STUDIO_TOKEN;
    delete process.env.MODELSCOPE_AI_TOKEN;
    const prevNova = process.env.NOVA2_STUDIO_TOKEN;
    process.env.SHAM_V1_LIGHTNING_TOKEN = "cn-token";
    process.env.NOVA2_STUDIO_TOKEN = "nova-must-not-be-used";
    expect(shamStudioToken(DEFAULT_V2_URL)).toBe("");
    expect(shamV2DefaultUrl()).toBe(DEFAULT_V2_URL);
    expect(shamVariant.run("v2", () => shamBases())).toEqual([]);
    expect(shamV2CnFallbackOn()).toBe(false);
    process.env.SHAM_V2_CN_FALLBACK = "1";
    expect(shamV2CnFallbackOn()).toBe(true);
    expect(shamVariant.run("v2", () => shamBases())).toEqual([]);
    delete process.env.SHAM_V2_CN_FALLBACK;
    process.env.SHAM_V2_STUDIO_TOKEN = "sham-ai-token";
    expect(shamStudioToken(DEFAULT_V2_URL)).toBe("");
    expect(shamVariant.run("v2", () => shamBases())).toEqual([]);
    expect(DEFAULT_V2_URL).toBe(""); // no ModelScope default can be selected by accident
    delete process.env.SHAM_V2_STUDIO_TOKEN;
    if (prevNova === undefined) delete process.env.NOVA2_STUDIO_TOKEN; else process.env.NOVA2_STUDIO_TOKEN = prevNova;
  });
  it("a busy Studio hands the call to the next one at once", async () => {
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t"; process.env.SHAM_V1_LIGHTNING_URLS = "https://a.lightning.ai,https://b.lightning.ai";
    const real = global.fetch; const seen: string[] = [];
    global.fetch = mock({ "a.lightning.ai": { type: "busy" }, "b.lightning.ai": { type: "text", text: "من الثاني" } }, seen);
    for (let i = 0; i < 2; i++) {                                  // the start rotates, so one of the two calls starts at the busy Studio and must hop
      const o = await shamVariant.run("v1", () => shamThink("سؤال", "u1", null, 40, 20000));
      expect(o.reply).toEqual({ type: "text", text: "من الثاني" });
    }
    expect(new Set(seen)).toEqual(new Set(["https://a.lightning.ai", "https://b.lightning.ai"]));
    global.fetch = real; delete process.env.SHAM_V1_LIGHTNING_TOKEN; delete process.env.SHAM_V1_LIGHTNING_URLS;
  });
  it("a job is looked up on every Studio until the one that has it answers", async () => {
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t"; process.env.SHAM_V1_LIGHTNING_URLS = "https://a.lightning.ai,https://b.lightning.ai";
    const real = global.fetch; const seen: string[] = [];
    global.fetch = mock({ "a.lightning.ai": { type: "gone" }, "b.lightning.ai": { type: "text", text: "جاهز" } }, seen);
    const o = await shamVariant.run("v1", () => shamJobResult("j1"));
    expect(o.reply?.text).toBe("جاهز");
    global.fetch = real; delete process.env.SHAM_V1_LIGHTNING_TOKEN; delete process.env.SHAM_V1_LIGHTNING_URLS;
  });
});

describe("one end-to-end time limit per call", () => {
  const realFetch = global.fetch;
  const env = { ...process.env };
  afterEach(() => { global.fetch = realFetch; process.env = { ...env }; });
  const hang = (calls: string[]) => (async (u: any, init?: any) => {
    calls.push(String(u));
    return new Promise<Response>((_, rej) => init?.signal?.addEventListener("abort", () => rej(Object.assign(new Error("aborted"), { name: "TimeoutError" }))));
  }) as typeof fetch;
  it("a slow submit leaves only the remaining time for the result (not a second full limit)", async () => {
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t";
    let n = 0;
    global.fetch = (async (u: any, init?: any) => {
      n++;
      if (n === 1) { await new Promise((r) => setTimeout(r, 700)); return Response.json({ event_id: "e" }); }
      return new Promise<Response>((_, rej) => init?.signal?.addEventListener("abort", () => rej(Object.assign(new Error("aborted"), { name: "TimeoutError" }))));
    }) as typeof fetch;
    const t0 = Date.now();
    expect(await shamVariant.run("v1", () => shamGenerate("hi", 10, 1200))).toBeNull();
    expect(Date.now() - t0).toBeLessThan(1700);                 // 1200 limit in total, not 700 + 1200
  });
  it("several Studios in the pool share one limit: the second is not started with a fresh full limit", async () => {
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V1_LIGHTNING_URLS = "https://a.lightning.ai,https://b.lightning.ai";
    const calls: string[] = [];
    global.fetch = hang(calls);
    const t0 = Date.now();
    expect(await shamVariant.run("v1", () => shamGenerateAny("hi", 10, 1600))).toBeNull();
    expect(Date.now() - t0).toBeLessThan(2300);                 // one 1600 ms limit, not two
    expect(calls.length).toBe(1);                               // the first one used all of it: no second attempt
  });
  it("a Studio that refuses at once still hands the call to the next one with the time that is left", async () => {
    process.env.SHAM_V1_LIGHTNING_TOKEN = "t";
    process.env.SHAM_V1_LIGHTNING_URLS = "https://a.lightning.ai,https://b.lightning.ai";
    const hits: string[] = [];
    global.fetch = (async (u: any) => {
      const url = String(u); hits.push(url);
      if (url.startsWith("https://a.lightning.ai") || (hits.length > 0 && hits[0].startsWith("https://a.lightning.ai") && false)) return new Response("no", { status: 500 });
      if (/\/call\/(v2\/)?[a-z_]+$/.test(url)) return Response.json({ event_id: "e" });
      return new Response('event: complete\ndata: [' + JSON.stringify(JSON.stringify({ type: "text", text: "from b" })) + ']\n');
    }) as typeof fetch;
    const seen = new Set<string>();
    for (let i = 0; i < 2; i++) { const r = await shamVariant.run("v1", () => shamGenerateAny("hi", 10, 5000)); if (r?.type === "text") seen.add(r.text || ""); }
    expect([...seen]).toEqual(["from b"]);
  });
});


describe("Sham Pro Lightning endpoint isolation", () => {
  it("uses the dedicated Sham Pro bearer token and URL without borrowing ModelScope or Nova credentials", () => {
    const keys = ["SHAM_V2_URL", "SHAM_V2_LIGHTNING_TOKEN", "SHAM_V1_LIGHTNING_TOKEN", "MODELSCOPE_AI_TOKEN", "NOVA2_STUDIO_TOKEN", "AI_SHAM_V2_LIGHTNING_TOKEN"];
    const saved = keys.map((k) => process.env[k]);
    const base = "https://7861-dep-sham.cloudspaces.litng.ai";
    try {
      process.env.SHAM_V2_URL = base;
      process.env.SHAM_V2_LIGHTNING_TOKEN = "sham-pro-lightning-only";
      process.env.SHAM_V1_LIGHTNING_TOKEN = "old-cn-token";
      process.env.MODELSCOPE_AI_TOKEN = "old-international-token";
      process.env.NOVA2_STUDIO_TOKEN = "nova-token";
      delete process.env.AI_SHAM_V2_LIGHTNING_TOKEN;

      expect(shamStudioToken(base)).toBe("sham-pro-lightning-only");
      expect(shamStudioToken(DEFAULT_V2_URL)).toBe("");
      expect(shamVariant.run("v2", () => shamBases())).toEqual([base]);
      expect(shamVariant.run("v2", () => shamStudioEnabled())).toBe(true);
    } finally {
      keys.forEach((k, i) => saved[i] === undefined ? delete process.env[k] : process.env[k] = saved[i]!);
    }
  });
});
