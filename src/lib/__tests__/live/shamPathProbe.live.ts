// LIVE probe (run only by .github/workflows/sham-pro-path-probe.yml): every Sham Pro endpoint the bot uses, one call each, with seconds and the failure note, so a slow or
// failing chat is read from numbers (the 2026-12-09 «تعذّر مسار T-LDM» + slow chat). Nothing is written anywhere.
import { shamGenerateAgentStep, shamGenerateChat, shamGenerateTldm, shamGenerateChatStream, shamLastFailure, shamVariant } from "@/lib/shamStudio";
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";

jest.setTimeout(3_000_000);
(process.env as any).NODE_ENV = "production";

const line = (name: string, s: number, r: unknown, note: string) => console.log(`PROBE | ${name} | ${s}s | ${String(JSON.stringify(r) || "null").slice(0, 160)} | note: ${note.slice(0, 200)}`);
async function timed(name: string, f: () => Promise<unknown>) {
  const t0 = Date.now();
  let r: unknown = null;
  try { r = await f(); } catch (e) { r = "EXCEPTION " + String((e as Error)?.message || e).slice(0, 120); }
  line(name, Math.round((Date.now() - t0) / 1000), r, shamLastFailure());
}

it("each Sham Pro endpoint", async () => {
  console.log("PROBE | endpoints synced:", (await syncEndpointEnv()).join(","));
  await shamVariant.run("v2", async () => {
    await timed("generate_chat (short)", () => shamGenerateChat([{ role: "user", content: "مرحبا" }], 40, 120000));
    await timed("generate_chat_stream (short)", () => { let n = 0; return shamGenerateChatStream([{ role: "user", content: "مرحبا" }], 40, 120000, () => { n++; }, { direct: true }).then((r) => ({ r, pieces: n })); });
    await timed("agent_step", () => shamGenerateAgentStep("مرحبا", [], 40, 120000, "probe"));
    await timed("generate_tldm (greeting)", () => shamGenerateTldm([{ role: "user", content: "مرحبا" }], "probe-tldm", 170000, { owner: true }));
    await timed("generate_tldm (date)", () => shamGenerateTldm([{ role: "user", content: "ما تاريخ اليوم؟" }], "probe-tldm2", 170000, { owner: true }));
  });
});
