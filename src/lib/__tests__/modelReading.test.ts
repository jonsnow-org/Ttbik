import { cleanReading, readingOf, recordReading, type Db } from "@/lib/modelReading";

function memoryDb() {
  const rows: { model: string; sha: string; text: string }[] = [];
  const db: Db = {
    exec: async (sql, ...a) => { if (/^INSERT/.test(sql) && !rows.some((r) => r.model === a[0] && r.sha === a[1])) rows.push({ model: String(a[0]), sha: String(a[1]), text: String(a[2]) }); },
    query: async <T,>(_s: string, ...a: unknown[]) => [...rows].reverse().filter((r) => r.model === a[0]) as never as T[],
  };
  return { db, rows };
}

const page = "مكتبة المدينة تفتح أبوابها من التاسعة صباحًا حتى الخامسة مساءً. ".repeat(10);

describe("what a model reads on the public web goes to its own training", () => {
  test("public reading is kept once, per model", async () => {
    const { db, rows } = memoryDb();
    await recordReading("sham", "fetch_page", page, db);
    await recordReading("sham", "fetch_page", page, db);
    await recordReading("qalam", "web_search", page, db);
    expect(rows.map((r) => r.model)).toEqual(["sham", "qalam"]);
    expect((await readingOf("qalam", db)).length).toBe(1);
  });
  test("private places, other models, errors and short lines are never kept", async () => {
    const { db, rows } = memoryDb();
    for (const tool of ["computer_read", "github_read_file", "conversation_search", "browser", "memory_search"]) await recordReading("sham", tool, page, db);
    await recordReading("sham_v2", "fetch_page", page, db);
    await recordReading("sham", "fetch_page", `error: ${page}`, db);
    await recordReading("sham", "fetch_page", "قصير", db);
    expect(rows).toEqual([]);
  });
  test("addresses of people, links and long keys are removed", () => {
    const out = cleanReading("راسل ali@example.com أو +963 944 123 456 على https://x.example/a?token=abc ومفتاح ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789");
    for (const secret of ["ali@example.com", "944", "https://", "ABCDEFGHIJKLMNOP"]) expect(out).not.toContain(secret);
  });
});
