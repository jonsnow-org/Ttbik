/**
 * ↩️ Rewind pre-check (2026-12-25): runs BEFORE purchaseRewind charges anything. Skipped profiles that can no
 * longer be shown (blocked, no longer approved, hidden, banned) are dropped from the member's skip log, so the
 * paid rewind never charges for a card that is then refused. The charge itself stays in purchaseRewind.
 */
import { prisma } from "@/lib/prisma";
import { ensureMatchAppTables } from "@/lib/match/appStore";

/** Returns the skipped profile that purchaseRewind will pop next, or null when none is showable (nothing is charged). */
export async function prepareRewind(userId: string, showable: (targetId: string) => Promise<boolean>): Promise<string | null> {
  await ensureMatchAppTables();
  const rows = await prisma.$queryRaw<{ id: bigint; target_id: string }[]>`
    SELECT id, target_id FROM match_app_passes_log WHERE user_id = ${userId} ORDER BY id DESC LIMIT 20`;
  const gone: bigint[] = [];
  let found: string | null = null;
  for (const r of rows) {
    if (await showable(r.target_id)) { found = r.target_id; break; }
    gone.push(r.id);
  }
  for (const id of gone) await prisma.$executeRaw`DELETE FROM match_app_passes_log WHERE id = ${id}`;
  return found;
}
