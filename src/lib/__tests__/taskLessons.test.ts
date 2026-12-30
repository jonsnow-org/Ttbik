import { lessonLine, recallLesson, recordTask, score, similarity, withLesson, type Db } from "@/lib/taskLessons";

function memoryDb(): Db {
  const rows: { chat_id: string; model: string; request: string; used: string; failed: string; ok: boolean; created_at: Date }[] = [];
  return {
    exec: async (sql, ...a) => {
      if (/^INSERT/.test(sql)) rows.push({ chat_id: String(a[0]), model: String(a[1]), request: String(a[2]), used: String(a[3]), failed: String(a[4]), ok: Boolean(a[5]), created_at: new Date() });
    },
    query: async <T,>(_sql: string, ...a: unknown[]) => [...rows].reverse().filter((r) => r.chat_id === a[0] && r.model === a[1]) as never as T[],
  };
}

describe("a model's memory of its own tasks", () => {
  test("a similar request brings back what worked and what failed; another model never sees it", async () => {
    const db = memoryDb();
    await recordTask(7, "sham", { request: "لخص صفحة example.org من فضلك", used: ["fetch_page", "web_search"], failed: ["fetch_page"], ok: true }, db);
    expect(await recallLesson(7, "sham", "لخص صفحة example.org", db)).toBe("خبرة سابقة في طلب مشابه: نجحت الأدوات web_search. وفشلت fetch_page.");
    expect(await recallLesson(7, "qalam", "لخص صفحة example.org", db)).toBe("");
    expect(await recallLesson(8, "sham", "لخص صفحة example.org", db)).toBe("");
    expect(await recallLesson(7, "sham", "احسب مجموع الأعداد في الملف", db)).toBe("");
  });
  test("a failure says to try another way; chat without tools is not stored", async () => {
    const db = memoryDb();
    await recordTask(7, "sham", { request: "مرحبا كيف حالك اليوم", used: [], failed: [], ok: true }, db);
    expect(await recallLesson(7, "sham", "مرحبا كيف حالك اليوم", db)).toBe("");
    expect(lessonLine({ ok: false, used: ["computer_run"], failed: [] })).toBe("خبرة سابقة في طلب مشابه: لم تنجح computer_run، فجرّب طريقة أخرى.");
    expect(withLesson("", "x")).toBe("x");
  });
  test("old experience fades, an important one more slowly; unlike requests score nothing", () => {
    const now = Date.now(), old = now - 2000 * 86_400_000;
    const e = { request: "run the tests in repo acme", used: ["computer_run"], failed: [] as string[], ok: true, at: old };
    expect(score(e.request, { ...e, failed: ["computer_run"] }, now)).toBeGreaterThan(score(e.request, e, now));
    expect(score("write a poem", e, now)).toBe(0);
    expect(similarity("Run the tests", "run the tests")).toBe(1);
  });
});

describe("many experiences become one rule", () => {
  test("a tool that failed more often than it worked is named as failed", async () => {
    const db = memoryDb();
    const req = "لخص صفحة example.org من فضلك";
    await recordTask(1, "sham", { request: req, used: ["fetch_page"], failed: ["fetch_page"], ok: true }, db);
    await recordTask(1, "sham", { request: req, used: ["fetch_page", "web_search"], failed: ["fetch_page"], ok: true }, db);
    await recordTask(1, "sham", { request: req, used: ["fetch_page"], failed: [], ok: true }, db);
    expect(await recallLesson(1, "sham", req, db)).toBe("خبرة سابقة في طلب مشابه: نجحت الأدوات web_search. وفشلت fetch_page.");
  });
});
