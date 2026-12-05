// Each Sham model has its OWN media engine (owner panel «ماذا يستخدم كل نموذج لتوليد الوسائط؟»), not one global route: Sham v2 on ready weights while the old Sham stays on its own choice.
import { shamEngine, setShamEngine, targetOf } from "@/lib/shamMediaEngine";
import { probeStudio, mediaEngineStatus } from "@/lib/mediaEngines";
import { appOp, AppError } from "@/lib/coderApp";
import { pgDb, resetPg } from "./pgDb";
import { fakeBot } from "./coderFakes";

beforeEach(async () => { await resetPg(); process.env.SUPER_ADMIN_TELEGRAM_ID = "4242"; process.env.MODELSCOPE_API_TOKEN = "t"; process.env.SHAM_V2_OVERFLOW_URL = "off"; });

describe("per-model media engine", () => {
  it("defaults each model to its own media Studio and has no shared engine", async () => {
    const db: any = pgDb();
    expect(await shamEngine("sham_v2", db)).toBe("internal");
    expect(await shamEngine("sham", db)).toBe("internal");
    expect(targetOf("sham", "internal")).toEqual({ route: "sham_v1", variant: "v1", backend: "internal" });
    expect(targetOf("sham_v2", "internal")).toEqual({ route: "sham_v2_internal", variant: "v2", backend: "internal" });
    expect(() => targetOf("sham_v2", "ready")).toThrow("engine not supported");   // the donor generators are retired: v2 is a copy of v1 and uses only its own
    expect(() => targetOf("sham", "ready")).toThrow("engine not supported");
  });
  it("choices are stored per model and cannot cross over", async () => {
    const db: any = pgDb();
    await setShamEngine("sham_v2", "internal", db);
    expect(await shamEngine("sham_v2", db)).toBe("internal");
    expect(await shamEngine("sham", db)).toBe("internal");
    await expect(setShamEngine("sham_v2", "borrow_v2" as any, db)).rejects.toThrow();
    await expect(setShamEngine("sham", "ready", db)).rejects.toThrow();
  });
  it("the owner op sets it; a user is refused", async () => {
    const db: any = pgDb(); const { bot } = fakeBot();
    const d: any = { db, bot, botRow: { id: "b", token: "T", webhookSecret: "w", isActive: true, template: "NOVA_BOT" } };
    expect(await appOp({ chatId: 4242, tier: "owner" }, "media_engine", { model: "sham_v2", engine: "internal" }, d)).toEqual({ model: "sham_v2", engine: "internal" });
    await expect(appOp({ chatId: 1, tier: "user" }, "media_engine", { model: "sham_v2", engine: "ready" }, d)).rejects.toThrow(AppError);
    await expect(appOp({ chatId: 4242, tier: "owner" }, "media_engine", { model: "coder", engine: "ready" }, d)).rejects.toThrow(AppError);
    await expect(appOp({ chatId: 1, tier: "user" }, "media_status", {}, d)).rejects.toThrow(AppError);
  });
  it("status: probes each Studio's own status and reports which Studio makes what", async () => {
    const f = (async (url: string, init?: any) => {
      if (init?.method === "POST") return new Response(JSON.stringify({ event_id: "e" }), { status: 200 });
      const down = String(url).includes("sham-v1-server");
      return new Response(`event: complete\ndata: [${JSON.stringify(JSON.stringify({ phase: down ? "loading models" : "ready", video: { ready: !down } }))}]\n`, { status: 200 });
    }) as unknown as typeof fetch;
    // Hosting moved from ModelScope to Lightning: a Studio is identified by its host name.
    process.env.NOVA_MEDIA_STUDIO_URL = "https://nova-media-server.lightning.ai";
    process.env.SHAM_V2_URL = "https://sham-v2-server.lightning.ai";
    process.env.SHAM_V1_URL = "https://sham-v1-server.lightning.ai";
    const r = await mediaEngineStatus(pgDb() as any, f);
    const by = Object.fromEntries(r.models.map((m) => [m.id, m]));
    expect(by.coder.options).toEqual([]);
    expect(by.coder.studios[0]).toMatchObject({ id: "nova-media-server.lightning.ai", ok: true });
    expect(by.coder.lines.find((l) => l.kind === "image")?.studio).toBe("epicrealism-image-test");   // Nova's picture is its own dedicated weight Studio
    expect(by.coder.lines.filter((l) => l.kind !== "image").every((l) => l.studio === "nova-media-server")).toBe(true);
    expect(by.sham_v2.lines.every((l) => l.studio === "sham-v2-server.lightning.ai")).toBe(true);                // v2 makes all its media itself, like v1
    expect(by.sham_v2.studios.map((s) => s.id)).toEqual(["sham-v2-server.lightning.ai"]);
    process.env.SHAM_V2_STUDIO_TOKEN = "sham-ai-token";
    const rAi = await mediaEngineStatus(pgDb() as any, f);
    const v2ai = Object.fromEntries(rAi.models.map((m) => [m.id, m])).sham_v2;
    expect(v2ai.lines.every((l) => l.studio === "sham-v2-server.lightning.ai")).toBe(true);
    expect(v2ai.studios.map((s) => s.id)).toEqual(["sham-v2-server.lightning.ai"]);
    delete process.env.SHAM_V2_STUDIO_TOKEN;
    expect(JSON.stringify(by.coder)).not.toMatch(/sham/i);                           // Nova never touches a Sham Studio
    expect(by.sham.engine).toBe("internal");
    expect(by.sham.studios.map((s) => s.id)).toEqual(["sham-v1-server.lightning.ai"]);
    expect(await probeStudio("", "t", f)).toMatchObject({ ok: false, phase: "off" });
    expect(await probeStudio("https://x.test", "t", (async () => { throw new Error("boom"); }) as any)).toMatchObject({ ok: false, phase: "down" });
  });
});
