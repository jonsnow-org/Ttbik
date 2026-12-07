// LIVE probe (run only by .github/workflows/sham-probe.yml): asks the REAL Sham 1 Studio a few plain questions through shamV1Reply and prints every step of its chain,
// so "no understandable reply" can be told apart: endpoint down, empty text, debris, or a tool call. It writes nothing anywhere.
import { shamV1Reply } from "@/lib/shamV1Reply";
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";
import { shamChatAuto, shamGenerateAny, shamLastFailure, shamVariant } from "@/lib/shamStudio";

jest.setTimeout(600_000);
(process.env as any).NODE_ENV = "production";

const V = (process.env.PROBE_VARIANT === "v2" ? "v2" : "v1") as "v1" | "v2";
const ASKS = ["مرحبا", "ما عاصمة مصر؟", "كم يساوي 17 × 23؟"];

it("Sham 1 answers", async () => {
  await syncEndpointEnv();
  await shamVariant.run(V, async () => {
  console.log("PROBE_ENV", (V === "v2" ? process.env.SHAM_V2_URL : process.env.SHAM_V1_LIGHTNING_URLS) ? "sham1 url set" : "NO sham1 url", (V === "v2" ? process.env.SHAM_V2_LIGHTNING_TOKEN : process.env.SHAM_V1_LIGHTNING_TOKEN) ? "token set" : "NO token");
  const base = String((V === "v2" ? process.env.SHAM_V2_URL : process.env.SHAM_V1_LIGHTNING_URLS) || "").split(",")[0].trim();
  const auth = { Authorization: `Bearer ${(V === "v2" ? process.env.SHAM_V2_LIGHTNING_TOKEN : process.env.SHAM_V1_LIGHTNING_TOKEN) || ""}` };
  for (const path of ["/gradio_api/info", "/gradio_api/call/v2/generate_text"]) {
    const r = await fetch(base + path, path.includes("call") ? { method: "POST", headers: { ...auth, "Content-Type": "application/json" }, body: JSON.stringify({ prompt: "مرحبا", max_new_tokens: 40 }) } : { headers: auth }).catch((e) => ({ status: -1, text: async () => String(e).slice(0, 120) } as any));
    const full = await r.text().catch(() => "");
    if (path === "/gradio_api/info") { try { console.log("PROBE_ENDPOINTS", Object.keys((JSON.parse(full) as any).named_endpoints || {}).join(" ")); } catch { console.log("PROBE_ENDPOINTS unreadable"); } }
    console.log("PROBE_HTTP", path, r.status, full.replace(/\s+/g, " ").slice(0, 200));
    if (path.includes("call") && r.status === 200) {
      const id = (JSON.parse(full || "{}") as any).event_id;
      const res = await fetch(`${base}/gradio_api/call/${path.split("/").pop()}/${id}`, { headers: auth }).catch(() => null as any);
      console.log("PROBE_RESULT", res?.status, String(await res?.text?.().catch(() => "")).replace(/\s+/g, " ").slice(0, 300));
    }
  }
  const msgs = JSON.stringify([{ role: "user", content: "مرحبا" }]);
  for (const [label, body] of [
    ["full", { messages_json: msgs, max_new_tokens: 64, temperature: 0.6, think_tokens: 0 }],
    ["no-knobs", { messages_json: msgs, max_new_tokens: 64 }],
    ["only-messages", { messages_json: msgs }],
    ["max-512-temp", { messages_json: msgs, max_new_tokens: 512, temperature: 0.6 }],
  ] as Array<[string, Record<string, unknown>]>) {
    const r = await fetch(`${base}/gradio_api/call/v2/generate_chat_stream`, { method: "POST", headers: { ...auth, "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch((e) => ({ status: -1, text: async () => String(e).slice(0, 100) } as any));
    console.log("PROBE_STREAM", label, r.status, (await r.text().catch(() => "")).replace(/\s+/g, " ").slice(0, 160));
  }
  for (const q of ASKS) {
    const steps: string[] = [];
    const r = await shamV1Reply(q, null, true, 52000, (s) => steps.push(s)).catch((e) => ({ text: "THREW " + String(e).slice(0, 120), said: false }));
    console.log("PROBE_FAIL", q, "|", shamLastFailure());
    console.log("PROBE_Q", q, "| said:", (r as any).said, "| text:", JSON.stringify(String((r as any).text || "").slice(0, 160)), "| steps:", steps.join(" ; "));
  }
  const raw = await shamChatAuto("مرحبا", 40, 40000, {}).catch((e) => ({ type: "threw", text: String(e).slice(0, 160) } as any));
  console.log("PROBE_RAW_CHAT", JSON.stringify(raw).slice(0, 400), "| failure:", shamLastFailure());
  const gen = await shamGenerateAny("مرحبا", 40, 40000, {}).catch((e) => ({ type: "threw", text: String(e).slice(0, 160) } as any));
  console.log("PROBE_RAW_GEN", JSON.stringify(gen).slice(0, 400), "| failure:", shamLastFailure());
  });
});
