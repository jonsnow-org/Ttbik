// The owner's ONE report: a summary and one message per model (Sham 1, Sham Pro, Qalam), never a Nova line, and it survives unreadable sources.
import { ownerReports } from "@/lib/ownerReport";

const db = { exec: async () => undefined, query: async () => [] } as never;

describe("owner report", () => {
  it("sends a summary and one message per model even when every source is unreadable", async () => {
    const down = (async () => { throw new Error("offline"); }) as unknown as typeof fetch;
    const parts = await ownerReports(db, down, Date.UTC(2026, 11, 8, 12, 0));
    expect(parts).toHaveLength(4);
    expect(parts[0]).toContain("تقرير المالك");
    expect(parts[1]).toContain("شام 1");
    expect(parts[2]).toContain("شام برو");
    expect(parts[3]).toContain("قلم");
    for (const p of parts) { expect(p.length).toBeLessThanOrEqual(3900); expect(p).not.toMatch(/نوفا|Nova/); }
  });
  it("reads each model's own registry record and Qalam's last slice", async () => {
    const now = Date.UTC(2026, 11, 8, 12, 0);
    const reg = (phase: string) => ({ ok: true, json: async () => ({ phase, t: String(now / 1000 - 120), started: String(now / 1000 - 3600) }), text: async () => "" });
    const f = (async (url: string) => {
      if (url.includes("model-endpoints/shampro")) return reg("ready");
      if (url.includes("model-endpoints/sham1")) return reg("booting");
      if (url.includes("last_slice.json")) return { ok: true, text: async () => JSON.stringify({ end_step: 2098, total_steps: 60000, held_before: 9.636, held_after: 7.414, governor: { recommendation: "plateau", why: "no unmet suite is improving" } }) };
      if (url.includes("progress.jsonl")) return { ok: true, text: async () => [{ step: 1000, held_loss: 8.1 }, { step: 2098, held_loss: 7.414 }].map((x) => JSON.stringify(x)).join("\n") };
      return { ok: false, text: async () => "", json: async () => null };
    }) as unknown as typeof fetch;
    const parts = await ownerReports(db, f, now);
    expect(parts[1]).toContain("⏳ يقلع");
    expect(parts[2]).toContain("✅ جاهز");
    expect(parts[3]).toContain("2098 من 60000");
    expect(parts[3]).toContain("7.414");
    expect(parts[3]).toContain("ثبات");
  });
});
