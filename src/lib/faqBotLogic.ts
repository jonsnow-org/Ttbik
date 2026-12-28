/**
 * FAQ_BOT («بوت المعرفة», owner's order 2026-12-12, idea from LangBot's «look after your community / answer customer questions»): a bot that answers its members from the
 * documents its owner teaches it. The owner sends text or a .txt/.md/.csv file; members ask in plain text (in a group: mention the bot or reply to it). The answer is written by
 * the AI bridge (project "faq": Groq first, Sham Pro backup, owner switch in the models Mini App) from the best matching chunks ONLY (src/lib/knowledge.ts); when nothing
 * matches well, the bot says so, keeps the question in the owner's «أسئلة بلا جواب» list and tells the owner. Without any engine it still shows the best matching passage.
 * Owner-only template (creator password) for now; tables are created on first use (prisma/migration_faq_bot.sql has the same SQL).
 */
import { Bot as TelegramBot, Keyboard } from "grammy";
import type { Bot as BotRow } from "@prisma/client";
import { prisma } from "@/lib/prisma";
import { isRateLimited } from "@/lib/rateLimit";
import { aiAssist } from "@/lib/aiAssist";
import { addDoc, confident, deleteDoc, listDocs, searchKnowledge, tokens, type Hit } from "@/lib/knowledge";

export const FAQ_TEMPLATE = "FAQ_BOT";
export const isFaqTemplate = (t: string): boolean => t === FAQ_TEMPLATE;

export const FAQ_SQL = [
  `CREATE TABLE IF NOT EXISTS faq_log (id bigserial PRIMARY KEY, bot_id text NOT NULL, uid text NOT NULL, question text NOT NULL, answered boolean NOT NULL, engine text, ms int, created_at timestamptz NOT NULL DEFAULT now())`,
  `CREATE INDEX IF NOT EXISTS faq_log_bot ON faq_log (bot_id, created_at DESC)`,
  `CREATE TABLE IF NOT EXISTS faq_state (bot_id text NOT NULL, uid text NOT NULL, state jsonb NOT NULL DEFAULT '{}'::jsonb, updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (bot_id, uid))`,
  `ALTER TABLE faq_log ENABLE ROW LEVEL SECURITY`,
  `ALTER TABLE faq_state ENABLE ROW LEVEL SECURITY`,
];
let ready: Promise<void> | null = null;
function ensureFaqTables(): Promise<void> {
  if (!ready) ready = (async () => { for (const s of FAQ_SQL) await prisma.$executeRawUnsafe(s); })().catch((e) => { ready = null; throw e; });
  return ready;
}

// ---------- pure helpers ----------
export const FAQ_SYSTEM =
  "أنت مساعد خدمة عملاء لبوت تيليجرام. أجب عن سؤال المستخدم فقط من «المعرفة» المعطاة. إن لم تكفِ المعرفة للإجابة فقل بوضوح إنك لا تعرف واقترح التواصل مع صاحب البوت. " +
  "لا تخترع معلومات أو أسعارًا أو روابط أو أرقامًا أو مواعيد غير موجودة فيها. أجب بلغة السؤال وبإيجاز (حتى 6 أسطر) وبنبرة ودودة، ولا تذكر أنك تقرأ من مقاطع.";

/** The model's input: numbered passages and the question. Pure. */
export function buildFaqInput(question: string, hits: Hit[]): string {
  const passages = hits.map((h, i) => `[${i + 1}] ${h.chunk.title ? h.chunk.title + ": " : ""}${h.chunk.body}`).join("\n\n");
  return `المعرفة:\n${passages}\n\nسؤال المستخدم: ${question.slice(0, 500)}`;
}

/** Does this group message address the bot (a mention of its username, or a reply to one of its messages)? Pure. */
export function addressesBot(msg: any, botUsername: string | null): boolean {
  if (msg?.chat?.type === "private") return true;
  const text = String(msg?.text || "");
  if (botUsername && text.toLowerCase().includes("@" + botUsername.toLowerCase())) return true;
  const rep = msg?.reply_to_message?.from;
  return Boolean(rep?.is_bot && botUsername && String(rep.username || "").toLowerCase() === botUsername.toLowerCase());
}

/** Removes the bot's own mention from a group question. Pure. */
export function stripMention(text: string, botUsername: string | null): string {
  return botUsername ? text.replace(new RegExp("@" + botUsername.replace(/[^\w]/g, "") + "\\b", "ig"), "").replace(/\s+/g, " ").trim() : text.trim();
}

const TEXT_FILE = /\.(txt|md|csv)$/i;
export const MAX_FILE_BYTES = 500_000;
export const isTextFile = (name: string | undefined, size: number | undefined): boolean => Boolean(name && TEXT_FILE.test(name) && (size ?? 0) <= MAX_FILE_BYTES);

const OWNER_MENU = [["➕ إضافة معرفة", "📚 معرفتي"], ["📥 أسئلة بلا جواب", "📊 إحصاءات"], ["✏️ رسالة الترحيب", "👤 وضع العضو"]];
const MEMBER_MENU = [["ℹ️ كيف أسأل؟"]];
const OWNER_AS_MEMBER_MENU = [["ℹ️ كيف أسأل؟", "🛠 وضع المالك"]];   // the owner trying member view keeps the way back on every reply
/** Which reply keyboard a message carries: the owner's, a member's, or a member's with «🛠 وضع المالك» (the owner in member view). */
type Menu = boolean | "ownerAsMember";
const kb = (rows: string[][]): Keyboard => { const k = new Keyboard(); rows.forEach((r, i) => { r.forEach((t) => k.text(t)); if (i < rows.length - 1) k.row(); }); return k.resized(); };

// ---------- state, log, helpers (database) ----------
type St = { mode?: "add" | "welcome" | null; asMember?: boolean };
async function getState(botId: string, uid: string): Promise<St> {
  await ensureFaqTables();
  const r = await prisma.$queryRawUnsafe<{ state: St }[]>(`SELECT state FROM faq_state WHERE bot_id=$1 AND uid=$2`, botId, uid);
  return r[0]?.state || {};
}
async function setState(botId: string, uid: string, state: St): Promise<void> {
  await ensureFaqTables();
  await prisma.$executeRawUnsafe(`INSERT INTO faq_state (bot_id, uid, state, updated_at) VALUES ($1,$2,$3::jsonb, now()) ON CONFLICT (bot_id, uid) DO UPDATE SET state=EXCLUDED.state, updated_at=now()`, botId, uid, JSON.stringify(state));
}
async function logQuestion(botId: string, uid: string, question: string, answered: boolean, engine?: string, ms?: number): Promise<void> {
  await ensureFaqTables();
  await prisma.$executeRawUnsafe(`INSERT INTO faq_log (bot_id, uid, question, answered, engine, ms) VALUES ($1,$2,$3,$4,$5,$6)`, botId, uid, question.slice(0, 500), answered, engine ?? null, ms ?? null);
}
async function welcomeText(botId: string): Promise<string | null> {
  const r = await prisma.$queryRawUnsafe<{ state: { welcome?: string } }[]>(`SELECT state FROM faq_state WHERE bot_id=$1 AND uid='_cfg'`, botId).catch(() => []);
  return r[0]?.state?.welcome || null;
}

// per-bot daily cap on AI answers: one bot cannot drain the shared engines (in memory, per server instance)
const BOT_DAILY = Math.max(10, Number(process.env.FAQ_BOT_DAILY) || 300);
const botUsed = new Map<string, number>();
function takeBotAllowance(botId: string): boolean {
  const day = new Date().toISOString().slice(0, 10);
  const k = `${day}|${botId}`;
  if (botUsed.size > 2000) for (const key of botUsed.keys()) if (!key.startsWith(day)) botUsed.delete(key);
  const n = (botUsed.get(k) || 0) + 1;
  if (n > BOT_DAILY) return false;
  botUsed.set(k, n);
  return true;
}
const usernames = new Map<string, string | null>();
async function botUsername(bot: TelegramBot, botId: string): Promise<string | null> {
  if (usernames.has(botId)) return usernames.get(botId) ?? null;
  const me = await bot.api.getMe().catch(() => null);
  usernames.set(botId, me?.username ?? null);
  return me?.username ?? null;
}

async function send(bot: TelegramBot, chatId: number, text: string, owner: Menu, extra: Record<string, unknown> = {}) {
  const t = text.length > 4000 ? text.slice(0, 3990) + "…" : text;
  await bot.api.sendMessage(chatId, t, { reply_markup: kb(owner === true ? OWNER_MENU : owner === "ownerAsMember" ? OWNER_AS_MEMBER_MENU : MEMBER_MENU), link_preview_options: { is_disabled: true }, ...extra } as any);
}

// ---------- the answer ----------
async function answer(bot: TelegramBot, botRow: BotRow, chatId: number, from: any, question: string, view: Menu, replyTo?: number) {
  const ownerView = view === true;
  const scope = `bot:${botRow.id}`;
  const uid = String(from.id);
  const opts = replyTo ? { reply_parameters: { message_id: replyTo } } : {};
  const { hits, total } = await searchKnowledge(scope, question);
  if (!total) return send(bot, chatId, ownerView ? "لم تضف معرفة بعد. اضغط «➕ إضافة معرفة» أو أرسل ملف .txt/.md." : "لم يُجهَّز هذا البوت بعد. حاول لاحقًا.", view, opts);
  if (!confident(hits, tokens(question).length)) {
    await logQuestion(botRow.id, uid, question, false).catch(() => null);
    await send(bot, chatId, "لا أملك جوابًا موثوقًا عن هذا السؤال. أبلغتُ صاحب البوت وسيرد عليك عند الإمكان.", view, opts);
    if (!isRateLimited(`faqnotify:${botRow.id}`, 20, 60 * 60_000)) {
      const who = [from.first_name, from.username ? "@" + from.username : ""].filter(Boolean).join(" ");
      await bot.api.sendMessage(Number(botRow.ownerId), `❓ سؤال بلا جواب في بوتك:\n«${question.slice(0, 300)}»\nمن: ${who || uid}`).catch(() => null);
    }
    return;
  }
  const best = hits[0].chunk;
  let text = "";
  let engine: string | undefined;
  let ms: number | undefined;
  if (takeBotAllowance(botRow.id)) {
    const r = await aiAssist({ project: "faq", system: FAQ_SYSTEM, input: buildFaqInput(question, hits), maxTokens: 420, userKey: `faq:${botRow.id}:${uid}`, dailyLimit: 25 });
    if (r.ok) { text = r.text; engine = r.engine; ms = r.ms; }
  }
  if (!text) text = `هذا أقرب ما وجدته:\n\n${best.title ? best.title + "\n" : ""}${best.body}`;   // no engine: the passage itself is still an answer
  await logQuestion(botRow.id, uid, question, true, engine, ms).catch(() => null);
  await send(bot, chatId, text, view, opts);
}

async function stats(botId: string): Promise<string> {
  await ensureFaqTables();
  const r = await prisma.$queryRawUnsafe<{ n: number; ok: number; users: number }[]>(`SELECT COUNT(*)::int AS n, COUNT(*) FILTER (WHERE answered)::int AS ok, COUNT(DISTINCT uid)::int AS users FROM faq_log WHERE bot_id=$1 AND created_at > now() - interval '7 days'`, botId);
  const s = r[0] || { n: 0, ok: 0, users: 0 };
  const rate = s.n ? Math.round((s.ok / s.n) * 100) : 0;
  const docs = await listDocs(`bot:${botId}`);
  return `📊 آخر 7 أيام\nالأسئلة: ${s.n}\nأُجيب عنها: ${s.ok} (${rate}%)\nعدد السائلين: ${s.users}\n\n📚 المعرفة: ${docs.length} مستند، ${docs.reduce((a, d) => a + d.chunks, 0)} مقطع`;
}
async function unanswered(botId: string): Promise<string> {
  await ensureFaqTables();
  const r = await prisma.$queryRawUnsafe<{ question: string; n: number }[]>(`SELECT question, COUNT(*)::int AS n FROM faq_log WHERE bot_id=$1 AND NOT answered AND created_at > now() - interval '30 days' GROUP BY question ORDER BY MAX(created_at) DESC LIMIT 10`, botId);
  if (!r.length) return "لا أسئلة بلا جواب في آخر 30 يومًا 👌";
  return "📥 أسئلة بلا جواب (أضف معرفة تجيب عنها):\n\n" + r.map((x, i) => `${i + 1}. ${x.question}${x.n > 1 ? ` (×${x.n})` : ""}`).join("\n");
}

// ---------- the entry ----------
export async function handleFaqBotUpdate(bot: TelegramBot, botRow: BotRow, update: any) {
  const msg = update.message;
  if (!msg?.from || !msg.chat || msg.from.is_bot) return;
  const chatId = msg.chat.id as number;
  const uid = String(msg.from.id);
  const isOwner = uid === String(botRow.ownerId) || (!!process.env.SUPER_ADMIN_TELEGRAM_ID && uid === process.env.SUPER_ADMIN_TELEGRAM_ID);
  const priv = msg.chat.type === "private";
  const uname = await botUsername(bot, botRow.id);
  if (!addressesBot(msg, uname)) return;                       // in a group the bot answers only when addressed
  if (isRateLimited(`faqbot:${botRow.id}:${uid}`, 12, 60_000)) { if (priv) await send(bot, chatId, "⏳ رسائل كثيرة، انتظر دقيقة.", isOwner); return; }

  const st = priv && isOwner ? await getState(botRow.id, uid).catch(() => ({} as St)) : ({} as St);
  const ownerView = priv && isOwner && !st.asMember;
  const view: Menu = ownerView ? true : priv && isOwner ? "ownerAsMember" : false;
  const scope = `bot:${botRow.id}`;

  // a file from the owner is knowledge
  if (priv && isOwner && msg.document) {
    const d = msg.document;
    if (!isTextFile(d.file_name, d.file_size)) return send(bot, chatId, "أرسل ملفًا نصيًا (.txt أو .md أو .csv) حجمه أقل من 500 كيلوبايت.", true);
    try {
      const f = await bot.api.getFile(d.file_id);
      const res = await fetch(`https://api.telegram.org/file/bot${botRow.token}/${f.file_path}`, { signal: AbortSignal.timeout(20_000) });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const text = Buffer.from(await res.arrayBuffer()).toString("utf8");
      const r = await addDoc(scope, `file:${String(d.file_name).slice(0, 80)}`, String(d.file_name), text);
      return send(bot, chatId, r.ok ? `✅ أُضيف «${d.file_name}» (${r.chunks} مقطعًا). جرّب سؤالًا في «👤 وضع العضو».` : `⚠️ ${r.error}`, true);
    } catch { return send(bot, chatId, "تعذّر تنزيل الملف الآن، أعد المحاولة.", true); }
  }

  const raw = String(msg.text || "").trim();
  if (!raw) return;
  const text = priv ? raw : stripMention(raw, uname);

  if (raw === "/start" || raw.startsWith("/start ")) {
    const w = await welcomeText(botRow.id);
    if (ownerView) return send(bot, chatId, "👋 أهلاً بك في بوت المعرفة.\n\n١) أضف معرفتك: «➕ إضافة معرفة» أو أرسل ملف .txt / .md.\n٢) جرّب الأسئلة في «👤 وضع العضو».\n٣) شارك رابط البوت أو أضفه لمجموعتك: يجيب حين يُذكر أو يُرد عليه.", true);
    return send(bot, chatId, w || "👋 أهلاً! اسألني أي سؤال وسأجيبك من معلومات هذا المكان.", view);
  }

  if (priv && isOwner) {
    if (text === "👤 وضع العضو") { await setState(botRow.id, uid, { ...st, asMember: true, mode: null }); return send(bot, chatId, "أنت الآن بوضع العضو: اسأل كأي عضو. للعودة اضغط «🛠 وضع المالك».", "ownerAsMember"); }
    if (text === "🛠 وضع المالك") { await setState(botRow.id, uid, { ...st, asMember: false, mode: null }); return send(bot, chatId, "عدتَ لوضع المالك.", true); }
  }
  if (ownerView) {
    if (text === "➕ إضافة معرفة") { await setState(botRow.id, uid, { ...st, mode: "add" }); return send(bot, chatId, "أرسل النص الذي تريد أن يتعلّمه البوت (أسعار، سياسات، أسئلة شائعة…)، أو أرسل ملف .txt / .md.", true); }
    if (text === "✏️ رسالة الترحيب") { await setState(botRow.id, uid, { ...st, mode: "welcome" }); return send(bot, chatId, "أرسل نص رسالة الترحيب التي تظهر للأعضاء عند /start.", true); }
    if (text === "📚 معرفتي") {
      const docs = await listDocs(scope);
      return send(bot, chatId, docs.length ? "📚 معرفتك:\n\n" + docs.map((d, i) => `${i + 1}. ${d.title} (${d.chunks} مقطعًا)`).join("\n") + "\n\nللحذف أرسل: حذف <رقم>" : "لا معرفة بعد.", true);
    }
    const del = /^حذف\s+(\d{1,3})$/.exec(text);
    if (del) {
      const docs = await listDocs(scope);
      const d = docs[Number(del[1]) - 1];
      if (!d) return send(bot, chatId, "لا يوجد مستند بهذا الرقم.", true);
      await deleteDoc(scope, d.doc);
      return send(bot, chatId, `🗑 حُذف «${d.title}».`, true);
    }
    if (text === "📥 أسئلة بلا جواب") return send(bot, chatId, await unanswered(botRow.id), true);
    if (text === "📊 إحصاءات") return send(bot, chatId, await stats(botRow.id), true);
    if (st.mode === "welcome") {
      await ensureFaqTables();
      await prisma.$executeRawUnsafe(`INSERT INTO faq_state (bot_id, uid, state) VALUES ($1,'_cfg',$2::jsonb) ON CONFLICT (bot_id, uid) DO UPDATE SET state = faq_state.state || EXCLUDED.state, updated_at=now()`, botRow.id, JSON.stringify({ welcome: text.slice(0, 800) }));
      await setState(botRow.id, uid, { ...st, mode: null });
      return send(bot, chatId, "✅ حُفظت رسالة الترحيب.", true);
    }
    if (st.mode === "add") {
      const title = text.split("\n")[0].slice(0, 60) || "نص";
      const r = await addDoc(scope, `text:${Date.now()}`, title, text);
      if (r.ok) await setState(botRow.id, uid, { ...st, mode: null });
      return send(bot, chatId, r.ok ? `✅ تعلّم البوت (${r.chunks} مقطعًا). أضف المزيد أو جرّب سؤالًا في «👤 وضع العضو».` : `⚠️ ${r.error}`, true);
    }
  }
  if (text === "ℹ️ كيف أسأل؟") return send(bot, chatId, "اكتب سؤالك بجملة واضحة، مثل: «كم سعر…؟» أو «كيف أدفع؟».", view);
  if (text.length < 3) return;
  await answer(bot, botRow, chatId, msg.from, text.slice(0, 500), view, priv ? undefined : msg.message_id);
}
