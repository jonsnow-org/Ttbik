import { ddlKey, isIdempotentDdl, makeDdlGuard } from "@/lib/ddlGuard";

describe("ddl guard: schema statements run once per database", () => {
  it("recognises only idempotent schema statements", () => {
    expect(isIdempotentDdl("CREATE TABLE IF NOT EXISTS a (x int)")).toBe(true);
    expect(isIdempotentDdl("  create unique index if not exists i on a (x)")).toBe(true);
    expect(isIdempotentDdl("ALTER TABLE coder_tasks ADD COLUMN IF NOT EXISTS thread_id TEXT")).toBe(true);
    expect(isIdempotentDdl("CREATE TABLE a (x int)")).toBe(false);
    expect(isIdempotentDdl("ALTER TABLE a DROP COLUMN x")).toBe(false);
    expect(isIdempotentDdl("UPDATE a SET x = 1")).toBe(false);
    expect(isIdempotentDdl("CREATE TABLE IF NOT EXISTS a (x int); DROP TABLE b")).toBe(false);
    expect(ddlKey("CREATE  TABLE IF NOT EXISTS a\n (x int)")).toBe(ddlKey("CREATE TABLE IF NOT EXISTS a (x int)"));
  });
  it("a fresh instance skips what is already applied, runs and remembers what is new", async () => {
    const applied = new Set<string>([ddlKey("CREATE TABLE IF NOT EXISTS old (x int)")]);
    const calls: string[] = [];
    const raw = async (sql: string) => { calls.push(sql); return sql.startsWith("SELECT h") ? [...applied].map((h) => ({ h })) : 0; };
    const g = makeDdlGuard(raw, {});
    const ran: string[] = [];
    const run = (sql: string) => g.run(sql, async () => { ran.push(sql); return 0; }, async (h) => { applied.add(h); });
    await Promise.all([run("CREATE TABLE IF NOT EXISTS old (x int)"), run("CREATE TABLE IF NOT EXISTS new (x int)")]);
    expect(ran).toEqual(["CREATE TABLE IF NOT EXISTS new (x int)"]);
    expect(calls.filter((c) => c.startsWith("SELECT h")).length).toBe(1);   // one read per instance
    await run("CREATE TABLE IF NOT EXISTS new (x int)");
    expect(ran.length).toBe(1);
    expect(g.applies("CREATE TABLE IF NOT EXISTS a (x int)", [])).toBe(true);
    expect(g.applies("SELECT 1", [])).toBe(false);
    expect(makeDdlGuard(raw, { DDL_GUARD: "off" }).applies("CREATE TABLE IF NOT EXISTS a (x int)", [])).toBe(false);
  });
  it("never blocks a statement when the marks table cannot be read", async () => {
    const g = makeDdlGuard(async () => { throw new Error("db down"); }, {});
    let ran = 0;
    await g.run("CREATE TABLE IF NOT EXISTS z (x int)", async () => { ran++; return 0; }, async () => 0);
    expect(ran).toBe(1);
  });
});
