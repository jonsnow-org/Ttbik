# Model code boundary (owner's standing order, 2026-11-29)

**The Telegram bot, the Mini App and any other front are transports.** They receive the message, call the model, and show what the model returns. Everything that makes a model answer —
memory, thinking, agents and their loops, tools, chat, generation, media routing, T-LDM, the speed lanes, the computer — lives in **that model's own code**, and applies to **every** model
(Sham 1, Sham Pro, Nova). A transport never decides *how* a model thinks; a model never knows *where* its answer is shown.

## Target shape

```
src/lib/models/<model>/            Sham 1 · Sham Pro · Nova: one folder each, the model's whole brain
    answer(request, ctx) -> AsyncIterable<ModelEvent>     text deltas, tool steps, confirmations, media, done / failed
src/lib/models/types.ts            ModelRequest, ModelEvent, MemoryContext (shared by all three)
src/lib/transports/telegram/       sends / edits messages, cards, typing, keyboards, callbacks: renders ModelEvents
src/lib/transports/miniapp/        task rows + live text for the Mini App: renders the same ModelEvents
```

A transport may: authenticate, pick the chat's model, build a `ModelRequest`, render events, send files, record the delivery outcome (tg_send_log). It may not: build prompts, read or write the
model's memory, call a Studio, run a tool loop, strip or rewrite the model's words, or fall back from one model to another.

## Inventory (what is in the wrong place today)

| Where now | What it is | Belongs to |
|---|---|---|
| `novaBotLogic.ts` `shamV1Reply`, `shamThinkAndSend`, the legacy chain in `handleNovaBotUpdate` | Sham 1's answer (think, memory, chat, generate) | Sham 1 (`shamV1Reply.ts` done in #1403; the old chain goes once the new path is proven live) |
| `novaBotLogic.ts` `shamAgentAndSend`, `startShamDurableTask`, `continueShamRun`, `runShamMiniAppTask`, `shamKickNextLeg`, `shamQueueNote` | Sham Pro's agent run, its durable legs, the Mini App run | Sham Pro (`shamAgent.ts`) |
| `novaBotLogic.ts` `shamMediaFastLane`, `shamMediaJobStep`, `shamDeliverMedia`, `shamUnderstand` | media routing for the Shams | Sham (`shamMediaEngine.ts`) |
| `novaBotLogic.ts` `shamDeliver`, `sendShamReply`, `shamCardSteps` | showing the result | stays in the transport, but only rendering |
| `coderSections.ts` `driveLoop` (about 1,000 lines), `startSegment`, `drive`, `continueRun`, `startScheduledRun`, `novaMemoryPrompt`, `isSmallTalk` / `smallTalkReply`, `mediaFastLane`, `mediaJobStep`, `prewarmChat`, `frontAck` | Nova's engine, memory, small talk, media lane | Nova (`models/nova/`) |
| `coderSections.ts` cards, `deliverToChat`, `sendRich`, `typing`, `welcomeText`, `surfaceBot`, keyboards | rendering | stays in the transport |
| `src/app/api/coder/*`, `src/app/api/sham/continue` | Mini App routes and legs | thin: auth + call the model |

## Order of work (one PR each, with tests; nothing is removed before its replacement is proven live)

1. **Sham 1** — the answer in `shamV1Reply.ts` (done), the old v1 chain deleted from the bot file after a live proof that replies reach Telegram and the Mini App.
2. **Sham Pro** — agent run, durable legs and the Mini App run move into `shamAgent.ts` behind one `answer()`.
3. **Nova** — `driveLoop` and its helpers move out of `coderSections.ts` into `models/nova/`; the file keeps only the Telegram section (cards, delivery, commands).
4. The shared `ModelEvent` type and the two renderers replace the per-model delivery code.

Rule for every future change: if a line decides what a model says or how it reaches it, it goes in the model's folder; if it decides where it is shown, it goes in a transport.
- **Nova — the loop moved (2026-11-30).** `driveLoop` is `src/lib/coderDrive.ts` (never imports Telegram); everything it shows goes through `NovaSurface` (`src/lib/coderSurface.ts`), implemented for Telegram by `telegramNovaSurface` in `coderSections.ts` (`io` = the run's own surface, quiet for a Mini App task; `real` = the user's chat). A boundary test fails if either model's run imports grammy. Still to move from `coderSections.ts`: `startSegment`, `drive`, `continueRun`, `mediaFastLane`/`mediaJobStep`, `novaMemoryPrompt` and small talk.

## Progress (2026-11-30)
- **Sham 1 — done.** The answer is `shamV1Reply.ts`; the old chain and its flags (`SHAM_V1_DIRECT`, `SHAM_THINK`) are deleted; proven live on Telegram and the Mini App.
- **Sham Pro — done for the run.** `src/lib/shamRun.ts` is Sham's own code and never imports Telegram: what a run decides (stop, background hand-over, approval of writes, what the user may see via `shamOutput.ts`, what is remembered, the Mini App's task rows), the agent round, the durable task start, the media lane, the continuation of long tasks, the approval taps, the Mini App run, and which path answers a chat message (`shamChatTurn`). Where it is shown is `ShamSurface`; Telegram implements it (`telegramSurface` in the bot file: cards, live edits, keyboards). Platform services (task rows, the signed hand-over, limits, media helpers) come through `ShamRunHost`, implemented in `shamHost.ts`, the one adapter that may touch Nova's modules.
- **The Mini App only routes.** The terminal looks a model's starter up in a registry (`modelStarters.ts`); starting a Sham task (gate, task row, thread, run) is `shamStartAppTask` in Sham's code.
- **Nova — not started.** `driveLoop` (about 1,000 lines), `startSegment`, `drive`, `continueRun`, `mediaFastLane`, `novaMemoryPrompt` and small talk still sit in `coderSections.ts` beside Telegram's cards; they move to `models/nova/` behind the same kind of surface (next).
- Still in `appOp` (`coderApp.ts`): chats / threads / memories / settings management (control plane), no model logic found beyond routing.
