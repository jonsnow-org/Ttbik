// AI Agent from the Nova bot — its own path, apart from every model (Nova, Sham, Sham v2).
// The owner writes /ai, /build, /fix or /full in the bot; this opens a GitHub issue in the repository whose workflow `AI Agent` answers it
// (.github/workflows/ai-agent.yml, see ai-agent/README.md). The answer comes back to the same chat through ai-telegram-bridge.yml, which sends
// with the bot's own token to the chat id written in the issue. No model of this app is involved and nothing here calls a model.
//   /build <text>, /fix <text>, /ai <text>   normal mode: AI answers with a comment (plan, analysis, code in the comment)
//   /full <text>                               adds the label `ai-full`: AI may create a branch, commit and open a pull request (never writes to main)
// Owner only. Needs AI_GITHUB_TOKEN (a token that can create issues in AI_REPO) and AI_REPO ("owner/name").

import { tierFor } from "@/lib/coderAuth";
import { getSecret } from "@/lib/hostedSecrets";

export type AICmd = "build" | "fix" | "full" | "ai";

/** "free i" (the AI Agent path: /ai /build /fix /full and the picker entry) is OFF unless FREE_I_ON=1 (owner 2026-12-08: not offered now, but kept in the repository for later use). Nothing is deleted:
 *  the agent, its workflows (ai-agent.yml, ai-telegram-bridge.yml), ai-agent/ and the secrets stay; one setting turns it back on. */
export const freeIOn = (): boolean => (process.env.FREE_I_ON || "").trim() === "1";

/** "/full do x" -> {cmd:"full", body:"do x"}; anything that is not one of the four commands -> null (the message goes on to the models as before). */
export function parseAiCommand(text: string): { cmd: AICmd; body: string } | null {
  const m = /^\/(build|fix|full|ai)(?:@\w+)?(?:\s+([\s\S]*))?$/i.exec((text || "").trim());
  return m ? { cmd: m[1].toLowerCase() as AICmd, body: (m[2] || "").trim() } : null;
}

/** The issue the bridge opens: title "Telegram: [text]", the labels, and the chat marker the relay needs to answer the right chat. */
export function aiAgentIssue(cmd: AICmd, body: string, chatId: number | string, updateId: number | string) {
  const line = body.split(/\s+/).filter(Boolean).join(" ");
  const title = `Telegram: [${line.slice(0, 90)}${line.length > 90 ? "…" : ""}]`;
  const labels = ["from-telegram", ...(cmd === "full" ? ["ai-full"] : []), ...(cmd === "build" || cmd === "fix" ? [cmd] : [])];
  const text = cmd === "ai" ? body : `/${cmd} ${body}`;
  return { title, labels, body: `${text}\n\n<!-- tg-chat:${chatId} -->\n<!-- tg-update:${updateId} -->` };
}

const HELP = "AI Agent:\n/build <ما تريد بناءه>\n/fix <ما تريد إصلاحه>\n/ai <أي طلب>\n/full <مهمة بصلاحيات كاملة: فرع + طلب دمج، لا يُكتب على main>";

type Api = { sendMessage: (chatId: number, text: string) => Promise<unknown> };

/** Never let a secret reach a chat: tokens and Authorization values are cut out of any text first. */
export const redact = (t: string): string => t.replace(/(github_pat_|ghp_|gho_|ghs_|sk-or-v1-)[\w-]+/g, "[مخفي]").replace(/Bearer\s+\S+/gi, "Bearer [مخفي]");

type OpenResult = { ok: true; number?: number } | { ok: false; error: string };

/** Opens the GitHub issue the AI Agent workflow answers. The answer comes back to the chat through ai-telegram-bridge.yml. */
export async function openAiIssue(cmd: AICmd, body: string, chatId: number | string, updateId: number | string, fetchImpl: typeof fetch = fetch): Promise<OpenResult> {
  // a secret pasted into a chat or a server file often carries a newline, quotes or stray characters after it (a leaked message showed "...YwEEUe" followed by "/s"):
  // keep only the token itself. GitHub tokens are letters, digits and "_" after their prefix.
  const rawToken = String((await getSecret("AI_GITHUB_TOKEN")) || "");
  const found = /(github_pat_|ghp_|gho_|ghu_|ghs_)[A-Za-z0-9_]+/.exec(rawToken);
  const token = found ? found[0] : rawToken.replace(/[^\x21-\x7E]/g, "").replace(/^["']+|["']+$/g, "");
  const repo = (await getSecret("AI_REPO")) || "jonsnow-org/Ttbik";
  if (!token) return { ok: false, error: "AI Agent غير مفعّل بعد: أرسل /secret AI_GITHUB_TOKEN <القيمة> في بوت أثر (انظر ai-agent/README.md)." };
  try {
    const r = await fetchImpl(`https://api.github.com/repos/${repo}/issues`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "nova-ai-bridge" },
      body: JSON.stringify(aiAgentIssue(cmd, body, chatId, updateId)),
      signal: AbortSignal.timeout(20000),
    });
    if (r.status === 401) return { ok: false, error: "GitHub رفض التوكن (401): ملغى أو قيمته خاطئة. أنشئ توكنًا جديدًا (Issues: Read and write على المستودع فقط) وأرسل في بوت أثر: /secret AI_GITHUB_TOKEN <التوكن>. إن كان AI_GITHUB_TOKEN مضبوطًا في بيئة Oracle فهو يغلب المخزَّن: غيّره هناك أو أزله." };
    if (r.status === 403 || r.status === 404) return { ok: false, error: `GitHub رفض الطلب (${r.status}): تأكد أن التوكن يملك صلاحية Issues على المستودع ${repo} وأن المنظمة وافقت على التوكن.` };
    if (!r.ok) return { ok: false, error: `تعذّر فتح القضية (HTTP ${r.status}).` };
    return { ok: true, number: ((await r.json()) as { number?: number }).number };
  } catch (e) {
    return { ok: false, error: `تعذّر الوصول إلى جيتهوب: ${redact(String((e as Error)?.message || e)).slice(0, 120)}` };
  }
}

const received = (n: number | undefined, cmd: AICmd) => `استلمتُ طلبك في free i — القضية #${n}، الوضع: ${cmd === "full" ? "صلاحيات كاملة (فرع + طلب دمج)" : "عادي (تعليق وتحليل)"}. سيصلك الرد هنا خلال دقائق.`;

/** Mini App send while the owner has "free i" selected. */
export async function sendToFreeI(text: string, chatId: number | string, fetchImpl: typeof fetch = fetch): Promise<{ queued: boolean; message: string; issue?: number }> {
  if (!freeIOn()) return { queued: false, message: "free i متوقف الآن (FREE_I_ON)." };
  const r = await openAiIssue("ai", text, chatId, Date.now(), fetchImpl);
  return r.ok ? { queued: true, message: received(r.number, "ai"), issue: r.number } : { queued: false, message: r.error };
}

/** true = the update was ours (answered here); false = not ours, the normal flow continues.
 *  Ours: the four commands, and — when the owner picked the "free i" model — every plain text message. */
export async function handleAiAgentUpdate(bot: { api: Api }, update: any, fetchImpl: typeof fetch = fetch, selectedModel?: (chatId: number) => Promise<string | undefined>): Promise<boolean> {
  if (!freeIOn()) return false;                                        // off: the four commands are ordinary messages again
  const msg = update?.message;
  const text = typeof msg?.text === "string" ? msg.text : "";
  const chatId = msg?.chat?.id;
  if (!chatId || !text) return false;
  if (tierFor(chatId) !== "owner") return false;                      // for anyone else these remain ordinary messages
  let parsed = parseAiCommand(text);
  if (!parsed && !text.trim().startsWith("/") && selectedModel && (await selectedModel(chatId).catch(() => undefined)) === "freei") parsed = { cmd: "ai", body: text.trim() };
  if (!parsed) return false;
  const say = (t: string) => bot.api.sendMessage(chatId, t).catch(() => null);
  if (!parsed.body) { await say(HELP); return true; }
  const r = await openAiIssue(parsed.cmd, parsed.body, chatId, update.update_id ?? Date.now(), fetchImpl);
  await say(r.ok ? received(r.number, parsed.cmd) : r.error);
  return true;
}
