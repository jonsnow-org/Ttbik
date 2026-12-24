import fs from "fs";
import path from "path";

const queryRaw = jest.fn();
const executeRawUnsafe = jest.fn();
jest.mock("@/lib/prisma", () => ({ prisma: { $queryRaw: (...a: unknown[]) => queryRaw(...a), $executeRawUnsafe: (...a: unknown[]) => executeRawUnsafe(...a) } }));

import { sweepRowSecurity } from "@/lib/autoApprove/sweeps";
const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

// 2026-12-23: 37 lazily created tables were found without row security. The scheduled step now switches it on for any public table that lacks it.
describe("row security sweep", () => {
  beforeEach(() => { queryRaw.mockReset(); executeRawUnsafe.mockReset(); executeRawUnsafe.mockResolvedValue(1); });
  it("enables RLS on every public table that lacks it, quoting the name", async () => {
    queryRaw.mockResolvedValue([{ relname: "new_table" }, { relname: "Another_1" }]);
    const r = await sweepRowSecurity(true);
    expect(r.enabled).toBe(2);
    expect(executeRawUnsafe.mock.calls.map((c) => c[0])).toEqual(['ALTER TABLE public."new_table" ENABLE ROW LEVEL SECURITY', 'ALTER TABLE public."Another_1" ENABLE ROW LEVEL SECURITY']);
  });
  it("never interpolates an unusual table name", async () => {
    queryRaw.mockResolvedValue([{ relname: 'x"; drop table "User' }, { relname: "ok_name" }]);
    const r = await sweepRowSecurity(true);
    expect(r.enabled).toBe(1);
    expect(executeRawUnsafe).toHaveBeenCalledTimes(1);
  });
  it("a table it cannot alter does not stop the others", async () => {
    queryRaw.mockResolvedValue([{ relname: "a" }, { relname: "b" }]);
    executeRawUnsafe.mockRejectedValueOnce(new Error("must be owner")).mockResolvedValueOnce(1);
    expect((await sweepRowSecurity(true)).enabled).toBe(1);
  });
  it("runs at most once every 30 minutes unless forced, and does nothing when all tables are protected", async () => {
    queryRaw.mockResolvedValue([]);
    await sweepRowSecurity(true);
    queryRaw.mockClear();
    expect((await sweepRowSecurity()).enabled).toBe(0);
    expect(queryRaw).not.toHaveBeenCalled();
  });
  it("is part of the scheduled auto-money step", () => {
    expect(rd("../autoApprove/sweeps.ts")).toMatch(/const rls = await step\(\(\) => sweepRowSecurity\(\)\)/);
  });
});
