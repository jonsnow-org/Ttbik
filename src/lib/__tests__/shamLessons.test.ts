import { buildLesson, clearLessons, exportLessons, lessonStats, recordLesson } from "@/lib/shamLessons";
import type { ShamMessage } from "@/lib/shamTypes";

const msgs = (tail: ShamMessage[]): ShamMessage[] => [{ role: "user", content: "ابحث لي عن أخبار اليوم" } as ShamMessage, ...tail];
const web: ShamMessage[] = [
  { role: "assistant", content: "", tool_calls: [{ id: "1", type: "function", function: { name: "web_search", arguments: "{\"query\":\"أخبار\"}" } }] } as ShamMessage,
  { role: "tool", name: "web_search", tool_call_id: "1", content: "نتيجة عامة عن الأخبار" } as ShamMessage,
  { role: "assistant", content: "هذه خلاصة الأخبار التي وجدتها في المصادر: ثلاثة أخبار رئيسية عن الاقتصاد والتقنية والرياضة، مع ذكر المصدر لكل خبر وتاريخه." } as ShamMessage,
];

describe("Sham's lessons (Nova's rule, kept after Nova)", () => {
  it("keeps a clean successful run as one lesson and drops the engine's own correction lines", () => {
    const l = buildLesson("r1", 2, msgs([{ role: "user", content: "[تصحيح من المحرك] اعمل" } as ShamMessage, ...web]));
    expect(l?.kind).toBe("research");   // web_search is research
    expect(l?.messages.some((m) => String(m.content || "").startsWith("[تصحيح من المحرك]"))).toBe(false);
  });

  it("never keeps a run that shows a secret-looking token", () => {
    expect(buildLesson("r2", 2, msgs([{ role: "assistant", content: "المفتاح ghp_abcdefghijklmnopqrstuvwxyz0123456789" } as ShamMessage]))).toBeNull();
  });

  it("records, counts, exports and clears through its own table", async () => {
    const rows: Record<string, unknown>[] = [];
    const db = {
      exec: async (sql: string, ...a: unknown[]) => { if (/INSERT INTO sham_lessons/.test(sql)) rows.push({ run_id: a[0], kind: a[1], steps: a[2], messages: JSON.parse(String(a[3])) }); if (/DELETE FROM sham_lessons/.test(sql)) rows.length = 0; },
      query: async <T,>(sql: string) => (/GROUP BY kind/.test(sql) ? [{ kind: "tools", n: rows.length }] : rows) as T[],
    };
    expect(await recordLesson("r3", 2, msgs(web), db)).toBe(true);
    expect((await lessonStats(db)).total).toBe(1);
    const out = await exportLessons(db);
    expect(out.count).toBe(1);
    expect(JSON.parse(out.jsonl.split("\n")[0]).run).toBe("r3");
    await clearLessons(db);
    expect((await lessonStats(db)).total).toBe(0);
  });
});
