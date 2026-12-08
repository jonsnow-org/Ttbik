import { defaultModelId } from "@/lib/defaultModel";
import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { verifyTmaInitData } from "@/lib/tmaInitData";
import { listTasks, taskEvents, isTaskModelFilter, type TaskModelFilter } from "@/lib/coderTasks";
import { tasksOfModel } from "@/lib/coderChats";
import { loadState } from "@/lib/coderSections";
import { withEngineModel } from "@/lib/openCoderStudio";
import { prismaDb } from "@/lib/coderAuth";
import { terminalAllowed } from "@/lib/coderPlans";

export const dynamic = "force-dynamic";
export const maxDuration = 30;

let cached: { at: number; row: any } | null = null;
async function coderBot() {
  if (cached && Date.now() - cached.at < 60000) return cached.row;
  const id = process.env.CODER_BOT_ID || "";
  let row = id ? await prisma.bot.findUnique({ where: { id } }).catch(() => null) : null;
  // Must match /api/coder/app exactly so initData is verified against the same bot token.
  if (!row) row = await prisma.bot.findFirst({ where: { template: "NOVA_BOT", isActive: true }, orderBy: { created_at: "asc" } as any }).catch(() => null);
  cached = { at: Date.now(), row };
  return row;
}

/** Mini App terminal feed. Telegram initData is verified server-side; every runId is scoped to that Telegram user. */
export async function GET(req: NextRequest) {
  const botRow = await coderBot();
  if (!botRow) return NextResponse.json({ error: "terminal unavailable (no bot found)" }, { status: 503, headers: { "Cache-Control": "no-store" } });
  const user = verifyTmaInitData(req.headers.get("x-telegram-init-data") || "", botRow.token);
  if (!user) return NextResponse.json({ error: "open this from Telegram" }, { status: 401, headers: { "Cache-Control": "no-store" } });

  if (!(await terminalAllowed(user.id))) return NextResponse.json({ error: "not available on this plan", hidden: true }, { status: 403, headers: { "Cache-Control": "no-store" } });   // free plan: no terminal (owner and paid plans only)
  const q = req.nextUrl.searchParams;
  const runId = String(q.get("runId") || "").slice(0, 64);
  const after = Math.max(0, Math.min(2_000_000_000, Number(q.get("after") || 0) || 0));
  const limit = Math.max(1, Math.min(60, Number(q.get("limit") || 30) || 30));
  const requestedModel = String(q.get("model") || defaultModelId());
  if (!isTaskModelFilter(requestedModel)) return NextResponse.json({ error: "bad model" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  const modelFilter = requestedModel === "all" ? undefined : requestedModel as TaskModelFilter;
  try {
    if (!runId) {
      // Keep this read endpoint side-effect free: recovery runs when a new task starts, not on every UI poll.
      const raw = await listTasks(user.id, { limit: Math.max(limit, 100) });
      const shown = modelFilter === "coder" || modelFilter === "nova2"
        ? await tasksOfModel(Number(user.id), modelFilter, raw, prismaDb)
        : modelFilter ? await listTasks(user.id, { limit, model: modelFilter }) : raw;
      const state = modelFilter === "nova2"
        ? await withEngineModel("nova2", () => loadState(user.id, prismaDb)).catch(() => null)
        : await loadState(user.id, prismaDb).catch(() => null);
      const run = state?.run;
      const p = run?.pending;
      const pending = (!modelFilter || modelFilter === "coder" || modelFilter === "nova2") && run && p ? [{
        runId: run.id, nonce: p.nonce, reason: p.reason, summary: p.summary,
        tool: p.calls?.[0]?.function?.name || "", categories: p.categories || [],
        title: run.title || "", slot: run.slot || "", at: p.at || null,
      }] : [];
      const asking = (!modelFilter || modelFilter === "coder" || modelFilter === "nova2") && run && run.asking ? { runId: run.id, question: run.asking.question, at: run.asking.at } : null;
      return NextResponse.json({ tasks: shown, pending, asking }, { headers: { "Cache-Control": "no-store" } });
    }
    if (modelFilter) {
      const all = await listTasks(user.id, { limit: 100 });
      const visible = modelFilter === "coder" || modelFilter === "nova2"
        ? await tasksOfModel(Number(user.id), modelFilter, all, prismaDb)
        : await listTasks(user.id, { limit: 100, model: modelFilter });
      if (!visible.some((t) => t.run_id === runId)) return NextResponse.json({ error: "task not found in selected model" }, { status: 404, headers: { "Cache-Control": "no-store" } });
    }
    const eventFilter = modelFilter === "coder" || modelFilter === "nova2" ? undefined : modelFilter;
    const events = await taskEvents(user.id, runId, after, prismaDb, eventFilter);
    return NextResponse.json({ events: events.slice(0, 200) }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ error: "could not read terminal logs" }, { status: 500, headers: { "Cache-Control": "no-store" } });
  }
}
