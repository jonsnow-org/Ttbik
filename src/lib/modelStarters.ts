/**
 * The control plane's registry of how a Mini App message starts each model that has its own runner (docs/MODEL_CODE_BOUNDARY.md).
 * Neutral by name on purpose: it is the one place that may know both a model's runner and the terminal that routes to it.
 * Importing this module registers the starters; nothing here decides what a model says.
 */
import { registerAppTaskStarter } from "@/lib/coderSections";
import { shamStartAppTask } from "@/lib/shamRun";

registerAppTaskStarter(["sham", "sham_v2", "sham_loop"], async ({ bot, botRow, chatId, text, db, tz }) => {
  const { runShamMiniAppTask } = await import("@/lib/novaBotLogic");                      // the bot's surface: files go to Telegram, everything else is the task rows
  const st = await (await import("@/lib/coderSections")).loadStateStrict(chatId, db);
  return shamStartAppTask({ chatId, text, botId: botRow.id, modelId: String(st.model), tz, db, run: (variant, mode, runId) => runShamMiniAppTask(bot, chatId, text, botRow.id, runId, variant, mode) });
});

// Qalam (owner t144u): the Mini App's send for Qalam is the same call as for every model; the starter only opens the run row and lets Qalam's own code answer it.
registerAppTaskStarter(["qalam"], async ({ bot, botRow, chatId, text, db }) => {
  const Q = await import("@/lib/qalamRun");
  const { later } = await import("@/lib/coderRuntime");
  const { runId, threadId } = await Q.qalamBeginRun(chatId, text, botRow.id, db);
  later(async () => {
    const r = await Q.qalamAnswerTurn({ chatId, text, runId, threadId, db });
    if (r.confirm || r.files) await Q.qalamSendAnswer(bot, chatId, r, async () => null);       // the app shows the words itself; the tap is in the chat
  });
  return { runId, queued: false };
});
