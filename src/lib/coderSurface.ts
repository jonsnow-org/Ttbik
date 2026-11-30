import type { Bot as BotRow } from "@prisma/client";
import type { Db } from "@/lib/coderAuth";
import type { ChatState, Run } from "@/lib/coderSections";
import type { AgentTask } from "@/lib/coderAgents";
import type { LimitCheck } from "@/lib/coderPlans";

/**
 * What Nova's run can show, and where (docs/MODEL_CODE_BOUNDARY.md). Nova's loop (coderDrive.ts) calls only this; Telegram implements it (telegramNovaSurface in
 * coderSections.ts: cards, drafts, keyboards). `io` is for the run's own surface (quiet for a Mini App task); `real` is always the user's Telegram chat.
 */
export interface NovaIo {
  send(chatId: number, text: string, extra?: Record<string, unknown>): Promise<unknown>;
  typing(chatId: number): Promise<void>;
  draftPulse(chatId: number, run: Run): Promise<void>;
  draftPhase(chatId: number, run: Run, phase: string): Promise<void>;
  progressLine(chatId: number, run: Run, line: string): Promise<void>;
  progressDone(chatId: number, run: Run, outs: string[]): Promise<void>;
  closeCard(chatId: number, run: Run | null | undefined, text: string, atEnd?: boolean): Promise<void>;
  pushCard(chatId: number, run: Run, force?: boolean): Promise<void>;
  refreshCard(chatId: number, run: Run, key: string, label: string): Promise<void>;
  sendParts(chatId: number, text: string, run: Run, final: boolean, db?: Db): Promise<unknown>;
  withHeartbeat<T>(chatId: number, run: Run, label: string, work: () => Promise<T>): Promise<T>;
  sendLimit(chatId: number, c: Exclude<LimitCheck, { ok: true }>, tz?: string, prefix?: string): Promise<void>;
  startSegment(chatId: number, st: ChatState, run: Run, text: string, db: Db): Promise<void>;
  editMessage(chatId: number, messageId: number, text: string): Promise<void>;
  /** a message asking the user to approve a tool call (approve / cancel / allow the rest of the task); returns the sent message, if any */
  sendConfirm(chatId: number, text: string, runId: string, nonce: string): Promise<{ message_id?: number } | null>;
}
export interface NovaSurface {
  forRun(run: Run): NovaIo;
  real: Pick<NovaIo, "send" | "sendConfirm"> & {
    sendPhoto(chatId: number, bytes: Buffer, name: string): Promise<void>;
    sendDocument(chatId: number, bytes: Buffer, name: string, caption?: string): Promise<void>;
    sendVideo(chatId: number, bytes: Buffer, name: string): Promise<void>;
    sendAudio(chatId: number, bytes: Buffer, name: string): Promise<void>;
  };
  typing(chatId: number): Promise<void>;
  openCard(chatId: number, run: Run, request: string, db: Db): Promise<void>;
  /** the media job's one message ends as a notice instead of the file; false = no card to write into */
  cardSay(chatId: number, run: Run, text: string): Promise<boolean>;
  /** the file is the reply: the job's message goes */
  cardDrop(chatId: number, run: Run): Promise<void>;
  /** start Nova's loop for a stored chain in the background (the surface owns "later") */
  launchDrive(botRow: BotRow, chatId: number, chain: string, db: Db, legMs: number, engine: string): void;
  startAgents(botRow: BotRow, chatId: number, parent: ChatState, run: Run, tasks: AgentTask[], db: Db): Promise<string[]>;
  mediaJobStep(botRow: BotRow, chatId: number, st: ChatState, run: Run, db: Db, budgetMs: number, t0: number): Promise<void>;
  mediaFastLane(botRow: BotRow, chatId: number, st: ChatState, content: string, db: Db): Promise<boolean>;
}
