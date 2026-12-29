import { claimNudge, NUDGE_EVERY_MS } from "@/lib/tickNudge";
import type { Db } from "@/lib/coderAuth";

// a tiny stand-in that follows the statement's rule: take the row when it is absent, old, or from the future
function fakeDb(): Db {
  let value = "";
  return {
    async exec() { return 0; },
    async query(_sql: string, ...p: any[]) {
      const [now, min, max] = p.map(Number);
      if (value && !(Number(value) < min || Number(value) > max)) return [] as any;
      value = String(now);
      return [{ key: "tick:nudge" }] as any;
    },
  } as unknown as Db;
}

describe("the public tick alarm", () => {
  it("runs the work once a minute however often it is called", async () => {
    const db = fakeDb();
    const t = 1_800_000_000_000;
    expect(await claimNudge(t, db)).toBe(true);
    expect(await claimNudge(t + 1000, db)).toBe(false);
    expect(await claimNudge(t + NUDGE_EVERY_MS + 1, db)).toBe(true);
  });
});
