const exec = jest.fn();
const query = jest.fn();
jest.mock("@/lib/prisma", () => ({ prisma: { $executeRawUnsafe: (...a: unknown[]) => exec(...a), $queryRawUnsafe: (...a: unknown[]) => query(...a) } }));
jest.mock("@/lib/znbtEngage", () => ({ platformToken: jest.fn() }));
jest.mock("@/lib/znbtRefs", () => ({ MIN_PAYOUT_NANO: 1n, ensureRefTables: jest.fn(), accountOf: jest.fn(), fmtNano: String }));

import { runPayouts } from "@/lib/znbtPayout";

it("does not pay while another payout run holds the lock", async () => {
  exec.mockImplementation((sql: string) => Promise.resolve(sql.includes("INSERT INTO znbt_ref_state") ? 0 : 1));
  const r = await runPayouts(true);
  expect(r).toMatchObject({ sent: 0, total: 0n, note: "a payout run is already in progress" });
  expect(query).not.toHaveBeenCalled();
});
