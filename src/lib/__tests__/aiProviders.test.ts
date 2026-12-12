import { callOpenAiCompat, configuredProviders, providerLabel } from "@/lib/aiProviders";

describe("configuredProviders", () => {
  it("is empty without keys", () => expect(configuredProviders({})).toEqual([]));
  it("lists the providers whose key is set, in the fixed order, with model overrides", () => {
    const p = configuredProviders({ CEREBRAS_API_KEY: "c", GEMINI_API_KEY: "g", GEMINI_MODEL: "gemini-x", OPENROUTER_API_KEY: "o" });
    expect(p.map((x) => x.id)).toEqual(["gemini", "openrouter", "cerebras"]);
    expect(p[0]).toMatchObject({ model: "gemini-x", baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai" });
    expect(p[1].model).toMatch(/:free$/);
  });
  it("the custom provider needs an https base URL, a key and a model", () => {
    expect(configuredProviders({ AI_CUSTOM_BASE_URL: "https://x.example/v1/", AI_CUSTOM_API_KEY: "k" })).toEqual([]);
    expect(configuredProviders({ AI_CUSTOM_BASE_URL: "http://x.example/v1", AI_CUSTOM_API_KEY: "k", AI_CUSTOM_MODEL: "m" })).toEqual([]);
    expect(configuredProviders({ AI_CUSTOM_BASE_URL: "https://x.example/v1/", AI_CUSTOM_API_KEY: "k", AI_CUSTOM_MODEL: "m" })[0]).toMatchObject({ id: "custom", baseUrl: "https://x.example/v1", model: "m" });
  });
  it("blank or whitespace keys do not count", () => expect(configuredProviders({ GEMINI_API_KEY: "   " })).toEqual([]));
});

describe("callOpenAiCompat", () => {
  const p = configuredProviders({ OPENROUTER_API_KEY: "sk-test" })[0];
  const reply = (status: number, body: unknown) => (async () => ({ ok: status >= 200 && status < 300, status, json: async () => body })) as unknown as typeof fetch;
  it("posts the chat request with the key and returns the message text", async () => {
    let seen: any;
    const f = (async (url: string, init: any) => { seen = { url, init }; return { ok: true, status: 200, json: async () => ({ choices: [{ message: { content: "  مرحبا  " } }] }) }; }) as unknown as typeof fetch;
    expect(await callOpenAiCompat(p, "sys", "hi", 50, f)).toBe("مرحبا");
    expect(seen.url).toBe("https://openrouter.ai/api/v1/chat/completions");
    expect(seen.init.headers.authorization).toBe("Bearer sk-test");
    const body = JSON.parse(seen.init.body);
    expect(body).toMatchObject({ model: p.model, max_tokens: 50 });
    expect(body.messages).toEqual([{ role: "system", content: "sys" }, { role: "user", content: "hi" }]);
  });
  it("strips <think> blocks", async () => {
    expect(await callOpenAiCompat(p, "s", "i", 5, reply(200, { choices: [{ message: { content: "<think>x</think>الجواب" } }] }))).toBe("الجواب");
  });
  it("throws on an HTTP error and on an empty answer", async () => {
    await expect(callOpenAiCompat(p, "s", "i", 5, reply(429, {}))).rejects.toThrow(/HTTP 429/);
    await expect(callOpenAiCompat(p, "s", "i", 5, reply(200, { choices: [{ message: { content: "" } }] }))).rejects.toThrow(/empty/);
    await expect(callOpenAiCompat(p, "s", "i", 5, reply(200, {}))).rejects.toThrow(/empty/);
  });
  it("labels", () => { expect(providerLabel("sham_pro")).toBe("Sham Pro"); expect(providerLabel("zzz")).toBe("zzz"); });
});
