// Schema statements run once per database, not once per server instance.
// About 80 modules create their own tables on first use (CREATE TABLE / INDEX IF NOT EXISTS, ALTER TABLE ... ADD COLUMN IF NOT EXISTS: 267 statements).
// Each new Vercel instance (a cold start) ran them again, one round trip each, over the ONE database connection an instance has (src/lib/dbUrl.ts), so
// the first bot reply or Mini App screen of a fresh instance waited behind dozens of them. An ALTER TABLE also takes an exclusive lock and can queue
// behind a long query. Measured live 2026-12-17: Mini App ops on a fresh instance took 6-10 s ("me" 6.4 s, "chats" 10.1 s).
// Now a statement that already succeeded once is remembered in the table _ddl_done (one row per statement hash). A fresh instance reads that list
// with ONE query and skips the statements already applied. A new or changed statement still runs (and is then remembered). Nothing is ever dropped.
// Off switch: DDL_GUARD=off. To force a statement to run again, delete its row from _ddl_done.
import { createHash } from "crypto";

const DDL = /^\s*(CREATE\s+(UNIQUE\s+)?INDEX\s+(CONCURRENTLY\s+)?IF\s+NOT\s+EXISTS|CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS|ALTER\s+TABLE\s+(IF\s+EXISTS\s+)?\S+\s+ADD\s+COLUMN\s+IF\s+NOT\s+EXISTS)\b/i;
export const isIdempotentDdl = (sql: string): boolean => DDL.test(sql) && !/;\s*\S/.test(sql.trim().replace(/;\s*$/, ""));
export const ddlKey = (sql: string): string => createHash("sha1").update(sql.replace(/\s+/g, " ").trim()).digest("hex");

type Raw = (sql: string, ...args: unknown[]) => Promise<unknown>;

export function makeDdlGuard(raw: Raw, env: Record<string, string | undefined> = process.env) {
  let done: Promise<Set<string>> | null = null;
  const load = (): Promise<Set<string>> => {
    if (!done) {
      done = (async () => {
        await raw(`CREATE TABLE IF NOT EXISTS _ddl_done (h TEXT PRIMARY KEY, at TIMESTAMPTZ NOT NULL DEFAULT now())`);
        const rows = (await raw(`SELECT h FROM _ddl_done`)) as unknown;
        return new Set(Array.isArray(rows) ? rows.map((r) => String((r as { h?: unknown }).h)) : []);
      })().catch(() => { done = null; return new Set<string>(); });   // the guard never blocks a statement: on any error it just runs it
    }
    return done;
  };
  return {
    /** true when the statement is handled here (skipped or run and remembered); the caller passes everything else through untouched. */
    applies: (sql: unknown, args: unknown[]) => !/^(0|off|false|no)$/i.test(env.DDL_GUARD || "") && typeof sql === "string" && args.length === 0 && isIdempotentDdl(sql),
    async run(sql: string, exec: () => Promise<unknown>, remember: (h: string) => Promise<unknown>): Promise<unknown> {
      const h = ddlKey(sql);
      const seen = await load();
      if (seen.has(h)) return 0;
      const out = await exec();
      seen.add(h);
      await remember(h).catch(() => null);
      return out;
    },
  };
}
