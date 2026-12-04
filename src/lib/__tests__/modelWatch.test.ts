import { modelStates, modelTargets, runModelWatch, watchMessage, type ProbeResult } from "../modelWatch";

describe("modelWatch", () => {
  it("groups the three models and refuses another model's or an unconfigured host", () => {
    const targets = modelTargets({
      NOVA_STUDIO_URLS: "https://nova-cpu.lightning.ai,https://sham-pro.lightning.ai",
      SHAM_V2_URL: "https://sham-pro.lightning.ai/",
      SHAM_MODELSCOPE_URL: "https://studio-novaai2026-sham-v1-server.api-inference.modelscope.net",
      SHAM_V1_URL: "https://nova-cpu.lightning.ai",
      NOVA2_STUDIO_URLS: "https://nova2-chat.lightning.ai",
    });
    expect(targets.map((t) => `${t.model} ${t.url}`)).toEqual([
      "nova https://nova-cpu.lightning.ai",
      "sham-pro https://sham-pro.lightning.ai",
      "sham https://studio-novaai2026-sham-v1-server.api-inference.modelscope.net",
    ]);
  });

  it("marks a model down only when all of its endpoints fail, and unconfigured when none is set", () => {
    const targets = [
      { model: "nova" as const, url: "https://a.lightning.ai" },
      { model: "nova" as const, url: "https://b.lightning.ai" },
    ];
    const results: ProbeResult[] = [
      { model: "nova", url: "https://a.lightning.ai", status: "503", ok: false },
      { model: "nova", url: "https://b.lightning.ai", status: "200", ok: true },
    ];
    expect(modelStates(targets, results)).toEqual({ nova: "ok", "sham-pro": "unconfigured", sham: "unconfigured" });
    expect(modelStates(targets, results.map((r) => ({ ...r, ok: false }))).nova).toBe("down");
  });

  it("speaks once per change, never repeating a model that is still down", () => {
    expect(watchMessage(null, { nova: "ok", "sham-pro": "unconfigured", sham: "ok" })).toBeNull();
    const down = watchMessage(null, { nova: "down", "sham-pro": "ok", sham: "unconfigured" });
    expect(down).toContain("نوفا");
    expect(down).toContain("publish_both.sh");
    expect(watchMessage({ nova: "down", "sham-pro": "ok", sham: "unconfigured" }, { nova: "down", "sham-pro": "ok", sham: "unconfigured" })).toBeNull();
    expect(watchMessage({ nova: "down", "sham-pro": "ok", sham: "unconfigured" }, { nova: "ok", "sham-pro": "ok", sham: "unconfigured" })).toBe("✅ رجع للعمل: نوفا.");
  });

  it("probes each configured endpoint with its own token and never logs a token", async () => {
    const seen: string[] = [];
    const fetchFn = (async (url: string, init?: RequestInit) => {
      seen.push(`${url} ${(init?.headers as Record<string, string>)?.Authorization || ""}`);
      return new Response("ready", { status: 200 });
    }) as unknown as typeof fetch;
    const notices: string[] = [];
    const report = await runModelWatch(fetchFn, {
      NOVA_STUDIO_URLS: "https://nova-cpu.lightning.ai",
      NOVA_LIGHTNING_TOKEN: "nova-token",
      SHAM_V2_URL: "https://sham-pro.lightning.ai",
      SHAM_V2_LIGHTNING_TOKEN: "sham-token",
    }, async (text) => { notices.push(text); });
    expect(report.states).toEqual({ nova: "ok", "sham-pro": "ok", sham: "unconfigured" });
    expect(report.noToken).toEqual([]);
    expect(seen).toEqual([
      "https://nova-cpu.lightning.ai/ Bearer nova-token",
      "https://sham-pro.lightning.ai/ Bearer sham-token",
    ]);
    expect(notices).toEqual([]);
  });

  it("sends one alert when a model stops answering, and none when nothing is configured", async () => {
    const down = (async () => new Response("bad gateway", { status: 502 })) as unknown as typeof fetch;
    const notices: string[] = [];
    const notice = async (text: string) => { notices.push(text); };
    await runModelWatch(down, { SHAM_V2_URL: "https://sham-pro.lightning.ai", SHAM_V2_LIGHTNING_TOKEN: "t" }, notice);
    expect(notices).toHaveLength(1);
    expect(notices[0]).toContain("شام برو");
    await runModelWatch(down, { SHAM_V2_URL: "https://sham-pro.lightning.ai", SHAM_V2_LIGHTNING_TOKEN: "t" }, notice);
    expect(notices).toHaveLength(1);
    const none: string[] = [];
    await runModelWatch(down, {}, async (text) => { none.push(text); });
    expect(none).toEqual([]);
  });
});
