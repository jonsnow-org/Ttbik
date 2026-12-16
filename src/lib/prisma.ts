import { PrismaClient } from "@prisma/client";
import { dbUrl } from "./dbUrl";
import { makeDdlGuard } from "./ddlGuard";

const globalForPrisma = globalThis as unknown as { prisma?: PrismaClient };

// Connection URL shaping (transaction-mode pooler, one connection per instance): see src/lib/dbUrl.ts for why.
const url = dbUrl(process.env.DATABASE_URL);
export const prisma = globalForPrisma.prisma ?? new PrismaClient(url ? { datasources: { db: { url } } } : undefined);

// Schema statements (CREATE ... IF NOT EXISTS / ADD COLUMN IF NOT EXISTS) already applied to this database are skipped instead of re-run by every new
// instance: see src/lib/ddlGuard.ts. Everything else goes to Prisma untouched (the same PrismaPromise, so $transaction keeps working).
if (!(prisma as unknown as { __ddlGuard?: boolean }).__ddlGuard && process.env.NODE_ENV !== "test") {
  const base = prisma.$executeRawUnsafe.bind(prisma);
  const guard = makeDdlGuard((sql, ...args) => (/^\s*select/i.test(sql) ? prisma.$queryRawUnsafe(sql, ...args) : base(sql, ...args)));
  (prisma as unknown as { $executeRawUnsafe: unknown }).$executeRawUnsafe = (sql: string, ...args: unknown[]) =>
    guard.applies(sql, args) ? guard.run(sql, () => base(sql), (h) => base(`INSERT INTO _ddl_done (h) VALUES ($1) ON CONFLICT (h) DO NOTHING`, h)) : base(sql, ...args);
  (prisma as unknown as { __ddlGuard?: boolean }).__ddlGuard = true;
}

// one client per process in production too (route bundles must not each open their own pool)
globalForPrisma.prisma = prisma;
