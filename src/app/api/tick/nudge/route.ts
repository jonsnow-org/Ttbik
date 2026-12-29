// The minute-by-minute alarm of the scheduled work (owner 2026-12-29). The Oracle VM's sweeper used to ring it; with that VM down only GitHub's scheduler was
// left, which in practice runs every 7-9 hours, so scheduled tasks, promotion, project discovery and lost runs all waited. This address is called by a free
// database timer (Supabase pg_cron) and needs NO secret on purpose: it carries no input, returns nothing, only starts work that is already DUE (every item is
// claimed atomically), and runs at most once a minute however often it is called.
import { NextResponse } from "next/server";
import { claimNudge } from "@/lib/tickNudge";
import { runCoderTick } from "@/lib/coderTick";
import { shamResumeLost } from "@/lib/shamRun";

export const maxDuration = 300;
export const dynamic = "force-dynamic";

async function nudge() {
  if (await claimNudge().catch(() => false)) {
    await shamResumeLost().catch(() => undefined);
    await runCoderTick().catch((e) => console.warn("[nudge] tick failed:", String((e as Error)?.message || e).slice(0, 160)));
  }
  return NextResponse.json({ ok: true });
}
export const GET = nudge;
export const POST = nudge;
