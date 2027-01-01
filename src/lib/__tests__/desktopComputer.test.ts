import { cleanDesktopArgs, desktopDo, desktopLive } from "@/lib/desktopComputer";

const HUB_ENV = ["COMPUTER_STUDIO_URL", "NOVA_COMPUTER_STUDIO_URL"];
let savedHubEnv: Record<string, string | undefined> = {};
beforeEach(() => { savedHubEnv = Object.fromEntries(HUB_ENV.map((k) => [k, process.env[k]])); });
afterEach(() => { for (const k of HUB_ENV) { if (savedHubEnv[k] === undefined) delete process.env[k]; else process.env[k] = savedHubEnv[k]; } });
const noHub = () => { for (const k of HUB_ENV) delete process.env[k]; };

describe("the graphical Linux desktop RPC contract", () => {
  test("opens the bounded live stream using the selected model's private session", async () => {
    const previousUrl = process.env.COMPUTER_STUDIO_URL;
    process.env.COMPUTER_STUDIO_URL = "https://computer.test.lightning.ai";
    try {
      const calls: Array<{ url: string; init?: RequestInit }> = [];
      const fetchMock = (async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(input), init });
        if (init?.method === "POST") return new Response(JSON.stringify({ event_id: "live-1" }), { status: 200 });
        return new Response("event: generating\ndata: []\n\n", { status: 200, headers: { "content-type": "text/event-stream" } });
      }) as typeof fetch;
      const response = await desktopLive("coder", "77:coder", 40, fetchMock);
      expect(response.ok).toBe(true);
      expect(calls).toHaveLength(2);
      expect(calls[0].url).toBe("https://computer.test.lightning.ai/gradio_api/call/live");
      const encoded = JSON.parse(String(calls[0].init?.body)).data[0] as string;
      const args = JSON.parse(Buffer.from(encoded.slice(4), "base64").toString("utf8"));
      expect(args).toMatchObject({ session: "77:coder", seconds: 25, interval: 0.4, quality: 68, scale: 1 });
      expect(calls[1].url).toBe("https://computer.test.lightning.ai/gradio_api/call/live/live-1");
    } finally {
      if (previousUrl === undefined) delete process.env.COMPUTER_STUDIO_URL;
      else process.env.COMPUTER_STUDIO_URL = previousUrl;
    }
  });

  test("retries a transient gateway 502 on the event stream using the same live event id", async () => {
    const previousUrl = process.env.COMPUTER_STUDIO_URL;
    process.env.COMPUTER_STUDIO_URL = "https://computer.test.lightning.ai";
    try {
      const calls: Array<{ url: string; method: string }> = [];
      let reads = 0;
      const fetchMock = (async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = String(init?.method || "GET");
        calls.push({ url, method });
        if (method === "POST") return new Response(JSON.stringify({ event_id: "live-retry" }), { status: 200 });
        reads += 1;
        if (reads === 1) return new Response("upstream gateway", { status: 502 });
        return new Response("event: generating\ndata: []\n\n", { status: 200, headers: { "content-type": "text/event-stream" } });
      }) as typeof fetch;
      const response = await desktopLive("coder", "77:coder", 20, fetchMock);
      expect(response.ok).toBe(true);
      expect(calls.map((item) => item.method)).toEqual(["POST", "GET", "GET"]);
      expect(calls[1].url).toBe(calls[2].url);
      expect(calls[1].url).toContain("/gradio_api/call/live/live-retry");
    } finally {
      if (previousUrl === undefined) delete process.env.COMPUTER_STUDIO_URL;
      else process.env.COMPUTER_STUDIO_URL = previousUrl;
    }
  });

  test("retries a transient gateway 502 while opening the read-only live stream", async () => {
    const previousUrl = process.env.COMPUTER_STUDIO_URL;
    process.env.COMPUTER_STUDIO_URL = "https://computer.test.lightning.ai";
    try {
      const calls: string[] = [];
      let submits = 0;
      const fetchMock = (async (input: RequestInfo | URL, init?: RequestInit) => {
        const method = String(init?.method || "GET");
        calls.push(method);
        if (method === "POST" && ++submits === 1) return new Response("upstream gateway", { status: 502 });
        if (method === "POST") return new Response(JSON.stringify({ event_id: "live-after-retry" }), { status: 200 });
        return new Response("event: generating\ndata: []\n\n", { status: 200, headers: { "content-type": "text/event-stream" } });
      }) as typeof fetch;
      const response = await desktopLive("coder", "77:coder", 20, fetchMock);
      expect(response.ok).toBe(true);
      expect(calls).toEqual(["POST", "POST", "GET"]);
    } finally {
      if (previousUrl === undefined) delete process.env.COMPUTER_STUDIO_URL;
      else process.env.COMPUTER_STUDIO_URL = previousUrl;
    }
  });

  test("retries a transient 412 while opening Sham 2's own live desktop stream (no hub configured)", async () => {
    const saved = { hub: process.env.COMPUTER_STUDIO_URL, v2: process.env.SHAM_V2_URL, v2Token: process.env.SHAM_V2_LIGHTNING_TOKEN };
    noHub();
    process.env.SHAM_V2_URL = "https://sham2.test.lightning.ai"; process.env.SHAM_V2_LIGHTNING_TOKEN = "test-token";
    try {
      const calls: Array<{ url: string; method: string }> = [];
      let submits = 0;
      const fetchMock = (async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = String(init?.method || "GET");
        calls.push({ url, method });
        if (method === "POST" && ++submits === 1) {
          return new Response(JSON.stringify({ detail: "Studio is deploying" }), { status: 412 });
        }
        if (method === "POST") return new Response(JSON.stringify({ event_id: "sham2-live" }), { status: 200 });
        return new Response("event: generating\ndata: []\n\n", { status: 200, headers: { "content-type": "text/event-stream" } });
      }) as typeof fetch;
      const response = await desktopLive("sham_v2", "77:sham_v2", 20, fetchMock);
      expect(response.ok).toBe(true);
      expect(calls.map((call) => call.method)).toEqual(["POST", "POST", "GET"]);
      expect(calls.every((call) => call.url.includes("sham2.test"))).toBe(true);
      expect(calls.every((call) => !call.url.includes("hub.test.lightning.ai"))).toBe(true);
    } finally {
      if (saved.hub === undefined) delete process.env.COMPUTER_STUDIO_URL; else process.env.COMPUTER_STUDIO_URL = saved.hub;
      if (saved.v2 === undefined) delete process.env.SHAM_V2_URL; else process.env.SHAM_V2_URL = saved.v2; if (saved.v2Token === undefined) delete process.env.SHAM_V2_LIGHTNING_TOKEN; else process.env.SHAM_V2_LIGHTNING_TOKEN = saved.v2Token;
    }
  });

  test("a screen read on Sham 1's own host asks for «state», the name that host knows", async () => {
    const saved = { v1: process.env.SHAM_V1_LIGHTNING_URLS, token: process.env.SHAM_V1_LIGHTNING_TOKEN };
    noHub();
    process.env.SHAM_V1_LIGHTNING_URLS = "https://sham1.test.lightning.ai"; process.env.SHAM_V1_LIGHTNING_TOKEN = "test-token";
    try {
      const sent: string[] = [];
      const fetchMock = (async (_input: RequestInfo | URL, init?: RequestInit) => {
        if (String(init?.method || "GET") === "POST") {
          sent.push(String(init?.body || ""));
          return new Response(JSON.stringify({ event_id: "e" }), { status: 200 });
        }
        return new Response('event: complete\ndata: ["{}"]\n\n', { status: 200, headers: { "content-type": "text/event-stream" } });
      }) as typeof fetch;
      await desktopDo("sham", "1:sham", { action: "frame" } as never, fetchMock);
      const body = JSON.parse(sent[0]).data[0] as string;
      expect(JSON.parse(Buffer.from(body.replace(/^b64:/, ""), "base64").toString("utf-8")).action).toBe("state");
    } finally {
      if (saved.v1 === undefined) delete process.env.SHAM_V1_LIGHTNING_URLS; else process.env.SHAM_V1_LIGHTNING_URLS = saved.v1;
      if (saved.token === undefined) delete process.env.SHAM_V1_LIGHTNING_TOKEN; else process.env.SHAM_V1_LIGHTNING_TOKEN = saved.token;
    }
  });

  test("does not retry a non-transient 412 for Sham 2 or enable 412 retries for Sham v1", async () => {
    const saved = { v1: process.env.SHAM_V1_LIGHTNING_URLS, v2: process.env.SHAM_V2_URL , v1Token: process.env.SHAM_V1_LIGHTNING_TOKEN, v2Token: process.env.SHAM_V2_LIGHTNING_TOKEN};
    process.env.SHAM_V1_LIGHTNING_URLS = "https://sham1.test.lightning.ai";
    process.env.SHAM_V2_URL = "https://sham2.test.lightning.ai";
    try {  process.env.SHAM_V1_LIGHTNING_TOKEN = "test-token"; process.env.SHAM_V2_LIGHTNING_TOKEN = "test-token";
      for (const model of ["sham_v2", "sham"] as const) {
        const calls: string[] = [];
        const fetchMock = (async (input: RequestInfo | URL) => {
          calls.push(String(input));
          return new Response(JSON.stringify({ detail: "precondition failed by policy" }), { status: 412 });
        }) as typeof fetch;
        await expect(desktopLive(model, "77:" + model, 20, fetchMock)).rejects.toThrow("Studio HTTP 412");
        expect(calls).toHaveLength(1);
        expect(calls[0]).toContain(model === "sham_v2" ? "sham2.test" : "sham1.test");
      }
    } finally {
      if (saved.v1 === undefined) delete process.env.SHAM_V1_LIGHTNING_URLS; else process.env.SHAM_V1_LIGHTNING_URLS = saved.v1;
      if (saved.v2 === undefined) delete process.env.SHAM_V2_URL; else process.env.SHAM_V2_URL = saved.v2; if (saved.v1Token === undefined) delete process.env.SHAM_V1_LIGHTNING_TOKEN; else process.env.SHAM_V1_LIGHTNING_TOKEN = saved.v1Token; if (saved.v2Token === undefined) delete process.env.SHAM_V2_LIGHTNING_TOKEN; else process.env.SHAM_V2_LIGHTNING_TOKEN = saved.v2Token;
    }
  });

  test("translates the Mini App frame fallback to Sham 2's supported state read only", async () => {
    const saved = { hub: process.env.COMPUTER_STUDIO_URL, v2: process.env.SHAM_V2_URL };
    noHub();
    process.env.SHAM_V2_URL = "https://sham2.lightning.ai";
    try {
      const calls: Array<{ url: string; args?: Record<string, unknown> }> = [];
      const fetchMock = (async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (init?.method === "POST") {
          const wire = JSON.parse(String(init.body)).data[0] as string;
          calls.push({ url, args: JSON.parse(Buffer.from(wire.slice(4), "base64").toString("utf8")) });
          return new Response(JSON.stringify({ event_id: "frame-fallback" }), { status: 200 });
        }
        return new Response('event: complete\ndata: ["{\\\"ok\\\":true,\\\"phase\\\":\\\"running\\\",\\\"width\\\":640,\\\"height\\\":1000}"]\n\n', {
          status: 200, headers: { "content-type": "text/event-stream" },
        });
      }) as typeof fetch;
      const reply = await desktopDo("sham_v2", "77:sham_v2", { action: "frame" }, fetchMock);
      expect(reply).toMatchObject({ ok: true, phase: "running" });
      expect(calls[0].url).toBe("https://sham2.lightning.ai/gradio_api/call/desktop_do");
      expect(calls[0].args).toMatchObject({ action: "state", session: "77:sham_v2" });
    } finally {
      if (saved.hub === undefined) delete process.env.COMPUTER_STUDIO_URL; else process.env.COMPUTER_STUDIO_URL = saved.hub;
      if (saved.v2 === undefined) delete process.env.SHAM_V2_URL; else process.env.SHAM_V2_URL = saved.v2;
    }
  });

  test("accepts only supported actions and validates keyboard events", () => {
    expect(cleanDesktopArgs({ action: "status" })).toEqual({ action: "status" });
    expect(cleanDesktopArgs({ action: "start" })).toEqual({ action: "start" });
    expect(cleanDesktopArgs({ action: "key", key: "alt+Tab" })).toEqual({ action: "key", key: "alt+Tab" });
    expect(cleanDesktopArgs({ action: "key", key: "Return;touch /tmp/x" })).toBeNull();
    expect(cleanDesktopArgs({ action: "rm -rf" })).toBeNull();
  });

  test("clamps mouse coordinates and validates buttons", () => {
    expect(cleanDesktopArgs({ action: "click", x: 99999, y: -12, button: "right" }))
      .toEqual({ action: "click", x: 1599, y: 0, button: "right" });
    expect(cleanDesktopArgs({ action: "click", x: 10, y: 5000, button: "left" }))
      .toEqual({ action: "click", x: 10, y: 1499, button: "left" });
    expect(cleanDesktopArgs({ action: "move", x: 20.8, y: 40.2 }))
      .toEqual({ action: "move", x: 20, y: 40 });
    expect(cleanDesktopArgs({ action: "click", x: 1, y: 1, button: "shell" })).toBeNull();
    expect(cleanDesktopArgs({ action: "click", x: "not-a-number", y: 1 })).toBeNull();
  });

  test("exposes native drag, double-click, clipboard and approved workstation apps", () => {
    expect(cleanDesktopArgs({ action: "dblclick", x: 400, y: 250 })).toEqual({ action: "dblclick", x: 400, y: 250 });
    expect(cleanDesktopArgs({ action: "drag", x: 10, y: 20, x2: 2000, y2: 800 })).toEqual({ action: "drag", x: 10, y: 20, x2: 1599, y2: 800 });
    expect(cleanDesktopArgs({ action: "mousedown", x: 10, y: 20, button: "right" })).toEqual({ action: "mousedown", x: 10, y: 20, button: "right" });
    expect(cleanDesktopArgs({ action: "mouseup", x: 10, y: 20, button: "middle" })).toEqual({ action: "mouseup", x: 10, y: 20, button: "middle" });
    expect(cleanDesktopArgs({ action: "clipboard_set", text: "copied" })).toEqual({ action: "clipboard_set", text: "copied" });
    expect(cleanDesktopArgs({ action: "clipboard_get" })).toEqual({ action: "clipboard_get" });
    expect(cleanDesktopArgs({ action: "pointer" })).toEqual({ action: "pointer" });
    expect(cleanDesktopArgs({ action: "launch", app: "writer" })).toEqual({ action: "launch", app: "writer" });
    expect(cleanDesktopArgs({ action: "launch", app: "gimp" })).toEqual({ action: "launch", app: "gimp" });
    expect(cleanDesktopArgs({ action: "launch", app: "arbitrary-shell" as any })).toBeNull();
    expect(cleanDesktopArgs({ action: "drag", x: 1, y: 1, x2: "bad" as any, y2: 2 })).toBeNull();
  });

  test("bounds text, scrolling, browser launch and file/terminal launch", () => {
    const typed = cleanDesktopArgs({ action: "type", text: "x".repeat(5000) });
    expect(String(typed?.text).length).toBe(1200);
    expect(cleanDesktopArgs({ action: "scroll", direction: "up", amount: 99 }))
      .toEqual({ action: "scroll", direction: "up", amount: 8 });
    expect(cleanDesktopArgs({ action: "scroll", direction: "diagonal", amount: 2 })).toBeNull();
    expect(cleanDesktopArgs({ action: "launch", app: "browser", url: "https://example.com" }))
      .toEqual({ action: "launch", app: "browser", url: "https://example.com" });
    expect(cleanDesktopArgs({ action: "launch", app: "terminal" }))
      .toEqual({ action: "launch", app: "terminal" });
    expect(cleanDesktopArgs({ action: "launch", app: "notepad" as any })).toBeNull();
  });
});

describe("richer desktop input actions", () => {
  test("double click, drag, scroll at a point and the clipboard pass the bounded cleaner", () => {
    expect(cleanDesktopArgs({ action: "dblclick", x: 10, y: 20 })).toEqual({ action: "dblclick", x: 10, y: 20 });
    expect(cleanDesktopArgs({ action: "drag", x: 10, y: 20, x2: 300, y2: 400 })).toEqual({ action: "drag", x: 10, y: 20, x2: 300, y2: 400 });
    expect(cleanDesktopArgs({ action: "drag", x: 10, y: 20 })).toBeNull();
    expect(cleanDesktopArgs({ action: "scroll", direction: "left", amount: 2, x: 5, y: 6 })).toMatchObject({ direction: "left", amount: 2, x: 5, y: 6 });
    expect(cleanDesktopArgs({ action: "scroll", direction: "sideways" as any })).toBeNull();
    expect(cleanDesktopArgs({ action: "clipboard_set", text: "x".repeat(30000) })?.text).toHaveLength(20000);
    expect(cleanDesktopArgs({ action: "clipboard_get" })).toEqual({ action: "clipboard_get" });
    expect(cleanDesktopArgs({ action: "type", text: "x".repeat(2000) })?.text).toHaveLength(1200);
  });
});

describe("where each model's graphical desktop runs", () => {
  test("Sham (v1) reaches its OWN Studio; Sham Pro and Nova reach the shared hub when one is configured; Sham Pro falls back to its own Studio without a hub", async () => {
    const saved = { v1: process.env.SHAM_V1_LIGHTNING_URLS, v2: process.env.SHAM_V2_URL };
    process.env.SHAM_V1_LIGHTNING_URLS = "https://sham1.lightning.ai";
    process.env.SHAM_V2_URL = "https://sham2.lightning.ai";
    try {
      const { desktopTargetFor, desktopDo } = await import("@/lib/desktopComputer");
      noHub();
      expect(desktopTargetFor("sham")).toEqual({ base: "https://sham1.lightning.ai", own: true });
      expect(desktopTargetFor("sham_v2")).toEqual({ base: "https://sham2.lightning.ai", own: true });      // no hub: its own Studio
      process.env.COMPUTER_STUDIO_URL = "https://hub.test.lightning.ai";
      expect(desktopTargetFor("sham")).toEqual({ base: "https://sham1.lightning.ai", own: true });          // Sham 1 never uses the hub
      expect(desktopTargetFor("sham_v2")).toEqual({ base: "https://hub.test.lightning.ai", own: false });   // owner 2026-12-10: Sham Pro's desktop runs on the strong hub (its own session)
      expect(desktopTargetFor("coder")).toEqual({ base: "https://hub.test.lightning.ai", own: false });
      expect(desktopTargetFor("nope")).toBeNull();
      const urls: string[] = [];
      const fetchMock = (async (input: RequestInfo | URL, init?: RequestInit) => {
        urls.push(String(input));
        if (init?.method === "POST") return new Response(JSON.stringify({ event_id: "e1" }), { status: 200 });
        return new Response('event: complete\ndata: ["{\\"ok\\":true,\\"phase\\":\\"stopped\\"}"]\n\n', { status: 200, headers: { "content-type": "text/event-stream" } });
      }) as typeof fetch;
      await desktopDo("sham_v2", "1:sham_v2", { action: "status" }, fetchMock);
      expect(urls[0]).toBe("https://hub.test.lightning.ai/gradio_api/call/desktop_do");
      urls.length = 0;
      await desktopDo("sham", "1:sham", { action: "status" }, fetchMock);
      expect(urls[0]).toBe("https://sham1.lightning.ai/gradio_api/call/desktop_do");
    } finally {
      for (const [k, v] of [["SHAM_V1_LIGHTNING_URLS", saved.v1], ["SHAM_V2_URL", saved.v2]] as const) {
        if (v === undefined) delete process.env[k]; else process.env[k] = v;
      }
    }
  });
});
