// LIVE probe (run only by .github/workflows/sham-pro-path-probe.yml): every Sham Pro endpoint the bot uses, one call each, with seconds and the failure note, so a slow or
// failing chat is read from numbers (the 2026-12-09 «تعذّر مسار T-LDM» + slow chat). Nothing is written anywhere.
import { shamGenerateAgentStep, shamGenerateChat, shamGenerateTldm, shamGenerateChatStream, shamLastFailure, shamVariant } from "@/lib/shamStudio";
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";
import { generateShamMediaThroughRoute } from "@/lib/shamMediaRoutes";
import { desktopDo } from "@/lib/desktopComputer";
import { browserDo } from "@/lib/browserComputer";
import { boxDo, boxActionFor } from "@/lib/computerBox";
import { shamTools } from "@/lib/shamExec";
import { shamConversationPrompt } from "@/lib/shamPrompt";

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
    // The owner's rule: many users on ONE server. Two chats at the same moment must both be answered (the second on an extra slot), neither "busy".
    {
      const t0 = Date.now();
      const both = await Promise.all([0, 1].map((i) => shamVariant.run("v2", () => shamGenerateChat([{ role: "user", content: i ? "ما عاصمة فرنسا؟" : "مرحبا" }], 40, 150000)).then((r) => ({ i, s: Math.round((Date.now() - t0) / 1000), type: (r as { type?: string } | null)?.type || "null" }))));
      console.log("PROBE | two chats at once |", JSON.stringify(both), "| both answered:", both.every((b) => b.type === "text"));
    }
    // The Telegram Business secretary exactly as production sends it (compact rules, the no-identity marker, temperature 0.3), with the owner's real kind of instruction and the
    // four Sham Pro projects: the FULL reply text is printed so its quality is read, not guessed (live 2026-12-25: canned "reminder: I cannot send messages" replies).
    {
      const { businessShamTurns, systemForSham } = await import("@/lib/tgBusiness");
      const conn = { id: "probe", userId: "1", userChatId: "1", rights: {}, enabled: true, model: "sham_v2" as const, instructions: "كل حساب جديد يقوم بمراسلتي ارسل له ترحيب وسنقوم بالرد لاحقا وارسل له روابط البوتات للترويج لمواقعنا" };
      const projects = [{ title: "فضاء", link: "https://t.me/spacearabicbot" }, { title: "سلاسل يومية", link: "https://t.me/Slaselbot" }, { title: "فرص عمل ومتجر", link: "https://t.me/Saragptbotbot" }, { title: "اعترافات صارحني", link: "https://t.me/ie3terafatbot" }];
      const rules = systemForSham(conn as never, "المالك", "ضيف", new Date(), "instructions", projects);
      for (const [i, msg] of ["كيف حالك", "مرحبا صديقي وين غايب"].entries()) {
        const turns = businessShamTurns(rules, [], msg);
        const t0 = Date.now();
        const r = await shamVariant.run("v2", () => shamGenerateChat(turns, 600, 270000, { direct: true, temperature: 0.3 }));
        const { parseBusinessReply } = await import("@/lib/tgBusiness");
        const text = r && r.type === "text" ? String(r.text || "") : "";
        console.log(`PROBE | secretary turn ${i + 1} | ${Math.round((Date.now() - t0) / 1000)}s | rules ${rules.length} chars | type=${r?.type} | REPLY=${JSON.stringify(parseBusinessReply(text).reply)} | RAW=${JSON.stringify(text.slice(0, 500))}`);
      }
    }
    await timed("generate_chat_stream (short)", () => { let n = 0; return shamGenerateChatStream([{ role: "user", content: "مرحبا" }], 40, 120000, () => { n++; }, { direct: true }).then((r) => ({ r, pieces: n })); });
    await timed("agent_step", () => shamGenerateAgentStep("مرحبا", [], 40, 120000, "probe"));
    // 2026-12-12: the live suite answered computer tasks with an invented result and ZERO tool calls («النتيجة: ZX7Q-4821»): print what agent_step really returns for the same prompt and tool block
    for (const task of ["شغّل الأمر echo ZX7Q-4821 على حاسوبك واذكر ناتجه حرفياً.", "أنشئ على حاسوبك ملفاً باسم note.txt فيه النص QW9-5503 ثم اقرأه وأخبرني بمحتواه."]) {
      const t0 = Date.now();
      const r = await shamGenerateAgentStep(shamConversationPrompt([{ role: "user", content: task }] as never), shamTools(false) as never, 160, 280000, "probe-tools");
      console.log(`PROBE-TOOLS | ${Math.round((Date.now() - t0) / 1000)}s | ${task.slice(0, 24)} | type=${(r as { type?: string } | null)?.type} | ${JSON.stringify(r).slice(0, 700)} | note: ${shamLastFailure()}`);
    }
    // the promotion supervisor's own post writer (composes only; nothing is sent anywhere)
    await timed("promo compose", async () => {
      const { shamComposeFor } = await import("@/lib/promoStrategy");
      const project = { id: 1, title: "فضاء", link: "https://t.me/spacearabicbot", pitch: "بوت عربي لأخبار الفضاء ومعلوماته.", enabled: true };
      const text = await shamComposeFor("")(project, { title: "مجموعة عامة" } as never);
      const { acceptComposed } = await import("@/lib/promoSupervisor");
      return { accepted: Boolean(acceptComposed(text, project)), text: String(text).slice(0, 300), failure: shamLastFailure() };
    });
    await timed("generate_tldm (greeting)", () => shamGenerateTldm([{ role: "user", content: "مرحبا" }], "probe-tldm", 170000, { owner: true }));
    // media through the same route the bot uses (own token generator on the Studio): what comes back, its size and the route
    const media = async (kind: "image" | "audio", prompt: string) => {
      const r = (await generateShamMediaThroughRoute(kind, prompt, { timeoutMs: 600000, bypassContentHeuristics: true })) as { type?: string; b64?: string; route?: string; text?: string };
      return { type: r?.type, bytes: r?.b64 ? Math.round(r.b64.length * 0.75) : 0, route: r?.route, note: String(r?.text || "").slice(0, 80) };
    };
    await timed("make image", () => media("image", "قطة صغيرة تجلس على نافذة"));
    await timed("make audio", () => media("audio", "مرحبا بكم في شام"));
    // Sham Pro's computer on the strong hub (its own session): shell, browser and desktop
    await timed("computer_run (hub)", async () => { const m = boxActionFor("computer_run", { command: "echo hub-ok; nproc; free -m | head -2" }); return m ? String(await boxDo("sham_v2", "probe:sham_v2", m)).slice(0, 140) : "no action"; });
    await timed("browser open (hub)", async () => String(await browserDo("sham_v2", "probe:sham_v2", { action: "open", url: "https://example.com" })).slice(0, 140));
    await timed("desktop status (hub)", async () => JSON.stringify(await desktopDo("sham_v2", "probe:sham_v2", { action: "status" })).slice(0, 160));
    await timed("generate_tldm (date)", () => shamGenerateTldm([{ role: "user", content: "ما تاريخ اليوم؟" }], "probe-tldm2", 170000, { owner: true }));
  });
});
