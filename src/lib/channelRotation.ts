import { publicSiteUrl } from "@/lib/siteUrl";
import { channelBotToken } from "@/lib/channelPublisher";
import { fetchTopStories } from "@/lib/newsRss";
import { ARTICLE_ITEMS } from "@/lib/articlesIndex";
import { EVENT_ITEMS } from "@/lib/eventsIndex";
import { CHANNEL_CHANGELOG } from "@/lib/channelChangelog";
import { isSafeForChannel } from "@/lib/channelPublisher";
import { supabaseAdmin } from "@/lib/supabase";
import { buildPool, formatPost, ROTATION, type PoolFlags, type PoolItem } from "@/lib/channelPool";
import { getConfig } from "@/lib/znbtConfig";
import { ensureArabicOpening } from "@/lib/publicChannelPolicy";

/**
 * Channel rotation. Owner list, 2026-10-09:
 *   1. Sham AI news, events, articles, tools
 *   2. Literium https://literium.ai.studio/ (owner 2026-10-19: not often, once a week, with image + video)
 *   3. Athar on Getgems once every 3 days
 * No title or link repeated inside 48 hours.
 * Athar text must not promise profit.
 * Images are one uploaded card each. No Pollinations, no random fetch.
 * Cards are real renders (public/promo/*.png, Arabic shaped by a browser). The earlier AI-drawn cards showed mirrored Arabic.
 * Literium and Athar captions are fixed texts: a model-written caption once leaked "**" markdown into the channel.
 */

const SITE_URL = publicSiteUrl();
const STATE_KEY = "channel_rotation_state";
const LITERIUM_URL = "https://literium.ai.studio/";
const ATHAR_GETGEMS = "https://getgems.io/collection/EQAuIOwjzSmGQfL925LjD5eG0Qk1zJNRk4Ap8jzSOwnCRIYf";
const TWO_DAYS_MS = 48 * 3600 * 1000;
const LITERIUM_EVERY_MS = 7 * 24 * 3600 * 1000;   // not often: once a week
const ATHAR_EVERY_MS = 72 * 3600 * 1000;
const MIN_GAP_MS = 90 * 60 * 1000;

const TOOLS: { title: string; blurb: string; url: string }[] = [
  { title: "بطاقة أعمال رقمية", blurb: "صفحة روابط مجانية مع عداد مشاهدات حقيقي.", url: `${SITE_URL}/free-tools/digital-card` },
  { title: "مصغّر روابط", blurb: "رابط قصير مع عداد نقرات، مجاناً.", url: `${SITE_URL}/free-tools/url-shortener` },
  { title: "ضغط الصور", blurb: "ضغط وتحويل الصور داخل المتصفح بلا رفع.", url: `${SITE_URL}/free-tools/image-optimizer` },
  { title: "رابط واتساب", blurb: "مولّد رسالة طلب جاهزة عبر واتساب.", url: `${SITE_URL}/free-tools/whatsapp-link` },
  { title: "أسماء المشاريع", blurb: "اقتراح أسماء مشاريع بالذكاء الاصطناعي.", url: `${SITE_URL}/free-tools/business-name-generator` },
  { title: "مساعد الكتابة", blurb: "منشورات وأوصاف منتجات وترجمة.", url: `${SITE_URL}/free-tools/writing-assistant` },
  { title: "محلل النصوص", blurb: "تلخيص ونقاط من نص طويل.", url: `${SITE_URL}/free-tools/text-analyzer` },
  { title: "عدّاد عمرك الحيّ", blurb: "عمرك بالثواني مع بطاقة يمكن مشاركتها.", url: `${SITE_URL}/free-tools/life-counter` },
  { title: "خمّن الكلمة", blurb: "كلمة عربية يومية بست محاولات.", url: `${SITE_URL}/guess-word` },
  { title: "مركز الأخبار", blurb: "عناوين من عدة مصادر بلا نسخ للمقالات.", url: `${SITE_URL}/news` },
  { title: "الأحداث", blurb: "مناسبات موثّقة بمصادرها.", url: `${SITE_URL}/events` },
  { title: "المقالات", blurb: "شروحات قصيرة مستقلة عن شريط العاجل.", url: `${SITE_URL}/articles` },
];

const ATHAR_BANNED =
  /(ربح|أرباح|اربح|استثمار|عائد|ضمانة|فرصة ذهبية|اثراء|إثراء|مضاعفة|نصيحة مالية|سعر يرتفع|floor|profit|invest|guaranteed)/i;

type Recent = { title: string; link: string; at: string };
type State = {
  recent: Recent[];
  lastLiteriumAt: string;
  lastAtharAt: string;
  lastPostAt: string;
  cursor: number;
  postedChangelog: string[];
  seenAt: Record<string, string>; // pool id -> ISO of last post
};

export type RotationResult = {
  ok: boolean;
  slot: number;
  topic?: string;
  kind?: string;
  reason?: string;
  text?: string;
};

function emptyState(): State {
  return { recent: [], lastLiteriumAt: "", lastAtharAt: "", lastPostAt: "", cursor: 0, postedChangelog: [], seenAt: {} };
}

async function loadState(): Promise<State> {
  try {
    const { data } = await supabaseAdmin().from("bot_settings").select("value").eq("key", STATE_KEY).maybeSingle();
    const v = (data as { value?: Partial<State> } | null)?.value || {};
    return {
      recent: Array.isArray(v.recent) ? v.recent : [],
      lastLiteriumAt: typeof v.lastLiteriumAt === "string" ? v.lastLiteriumAt : "",
      lastAtharAt: typeof v.lastAtharAt === "string" ? v.lastAtharAt : "",
      lastPostAt: typeof v.lastPostAt === "string" ? v.lastPostAt : "",
      cursor: typeof v.cursor === "number" ? v.cursor : 0,
      postedChangelog: Array.isArray(v.postedChangelog) ? v.postedChangelog : [],
      seenAt: v.seenAt && typeof v.seenAt === "object" ? (v.seenAt as Record<string, string>) : {},
    };
  } catch {
    return emptyState();
  }
}

async function saveState(state: State): Promise<void> {
  const trimmed = { ...state, recent: state.recent.slice(-200), postedChangelog: state.postedChangelog.slice(-100), seenAt: Object.fromEntries(Object.entries(state.seenAt).slice(-800)) };
  await supabaseAdmin().from("bot_settings").upsert({ key: STATE_KEY, value: trimmed, updated_at: new Date().toISOString() });
}

function canon(url: string): string {
  try {
    const u = new URL(url);
    u.search = "";
    u.hash = "";
    return u.toString().replace(/\/$/, "");
  } catch {
    return url.trim();
  }
}

function fresh(state: State): Recent[] {
  const cut = Date.now() - TWO_DAYS_MS;
  return state.recent.filter((r) => Date.parse(r.at) > cut);
}

function seen(state: State, title: string, link: string): boolean {
  const t = title.trim();
  const l = canon(link);
  return fresh(state).some((r) => r.title.trim() === t || canon(r.link) === l);
}

function due(iso: string, every: number): boolean {
  const t = iso ? Date.parse(iso) : 0;
  return !t || Date.now() - t >= every;
}

type Item = { kind: string; title: string; blurb: string; url: string; athar?: boolean; label: string };

function changelogItem(state: State): Item | null {
  const entry = CHANNEL_CHANGELOG.find((e) => !state.postedChangelog.includes(e.id) && !seen(state, e.title, e.url));
  if (!entry) return null;
  return { kind: "tool", title: entry.title, blurb: entry.body, url: entry.url, label: entry.title };
}

async function shamItem(state: State): Promise<Item | null> {
  const kinds = ["news", "event", "article", "tool"] as const;
  for (let i = 0; i < kinds.length; i++) {
    const kind = kinds[(state.cursor + i) % kinds.length];
    if (kind === "news") {
      const stories = await fetchTopStories(8).catch(() => []);
      for (const s of stories) {
        const top = s.items[0];
        const url = top.link;
        if (!seen(state, top.title, url)) {
          return { kind, title: top.title, blurb: `المصدر: ${top.source}`, url, label: "خبر" };
        }
      }
    } else if (kind === "event") {
      for (const e of EVENT_ITEMS) {
        const url = `${SITE_URL}/events/${e.slug}`;
        if (!seen(state, e.title, url)) return { kind, title: e.title, blurb: e.blurb || e.description, url, label: "حدث" };
      }
    } else if (kind === "article") {
      for (const a of ARTICLE_ITEMS) {
        const url = `${SITE_URL}/articles/${a.slug}`;
        if (!seen(state, a.title, url)) return { kind, title: a.title, blurb: a.description, url, label: "مقال" };
      }
    } else {
      const freshTool = changelogItem(state);
      if (freshTool) return freshTool;
      for (const t of TOOLS) {
        if (!seen(state, t.title, t.url)) return { kind, title: t.title, blurb: t.blurb, url: t.url, label: t.title };
      }
    }
  }
  return null;
}

async function literiumArticleItem(state: State): Promise<Item | null> {
  try {
    const response = await fetch(`${LITERIUM_URL}api/public/promo-feed?limit=12`, {
      headers: { accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000)
    });
    if (!response.ok) return null;
    const payload = await response.json() as { items?: Array<{ id?: string; title?: string; description?: string; url?: string; publishedAt?: string }> };
    for (const article of Array.isArray(payload.items) ? payload.items : []) {
      const title = String(article.title || "").trim().slice(0, 100);
      const blurb = String(article.description || "").trim().slice(0, 240);
      const url = String(article.url || "");
      const id = String(article.id || "");
      if (!id || !title || !url.startsWith(LITERIUM_URL + "?article=") || seen(state, title, url)) continue;
      return { kind: "literium_article", title, blurb: blurb || "مقال وافق كاتبه على مشاركته مع القراء.", url, label: "مقال من ليتيريوم" };
    }
  } catch {
    // Feed is optional: the existing general Literium campaign remains the fallback.
  }
  return null;
}

function literiumItem(): Item {
  return {
    kind: "literium",
    title: "ليتيريوم",
    blurb: "منصة عربية للأدب والمقالات: اقرأ نصوصاً وأفكاراً، وانشر مقالاتك وتغريداتك القصيرة، وللمعلنين مساحتهم.",
    url: LITERIUM_URL,
    label: "ليتيريوم · قراءة وكتابة",
  };
}

function atharItem(): Item {
  return {
    kind: "athar",
    title: "أثر على Getgems",
    blurb: "مجموعة أثر على شبكة TON: رمز لكل يوم في التقويم بين 1950 و2049. الصفحة للعرض والتعريف بالمجموعة فقط.",
    url: ATHAR_GETGEMS,
    athar: true,
    label: "أثر · رمز لكل يوم",
  };
}

/** Telegram's own share sheet for a page (the reader picks the chat). */
export const shareUrl = (url: string, text: string) => `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`;

const escHtml = (v: string) => String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const escAttr = (v: string) => escHtml(v).replace(/"/g, "&quot;");

/** What the reader is invited to do with the link, per kind (the link is a short anchor text, never a raw URL). */
const LINK_TEXT: Record<string, string> = { news: "اقرأ الخبر كاملاً", event: "تفاصيل المناسبة", article: "اقرأ المقال", tool: "جرّبها الآن مجاناً", literium_article: "اقرأ المقال على ليتيريوم" };
const EN_LINE: Record<string, string> = { news: "News · Sham AI", event: "Dates · Sham AI", article: "Guide · Sham AI", tool: "Free tool · Sham AI", literium_article: "Author-approved article · Literium" };
const KIND_EMOJI: Record<string, string> = { news: "📰", event: "📅", article: "📖", tool: "🛠", literium_article: "📚" };

function plainCaption(item: Item): string {
  const lead = /^\p{Extended_Pictographic}/u.test(item.title.trim()) ? "" : `${KIND_EMOJI[item.kind] || "✨"} `;
  return `<i>${EN_LINE[item.kind] || "Sham AI"}</i>\n\n<b>${lead}${escHtml(item.title)}</b>\n\n${escHtml(item.blurb)}\n\n👉 <a href="${escAttr(item.url)}">${LINK_TEXT[item.kind] || "التفاصيل"}</a>`;
}

function captionOk(item: Item, text: string): boolean {
  return Boolean(text) && text.includes(item.url) && isSafeForChannel(text) && !(item.athar && ATHAR_BANNED.test(text)) && !/pollinations/i.test(text);
}

async function caption(item: Item): Promise<string> {
  if (item.kind === "literium") {
    return `<i>Literium · An Arabic home for reading and writing</i>\n\n<b>📚 ليتيريوم: حيث تلتقي الكلمة بالقرّاء</b>\n\nاقرأ كل يوم نصوصاً ومقالات وأفكاراً جديدة بالعربية، وانشر مقالاتك وخواطرك القصيرة، وتابع كتّابك المفضلين.\n\n✍️ اقرأ · اكتب · شارك\n👉 <a href="${escAttr(item.url)}">افتح ليتيريوم الآن</a>\n\n#ليتيريوم #أدب_عربي`;
  }
  if (item.kind === "athar") {
    return `<i>Athar · One token for every day, on TON</i>\n\n<b>🗓 أثر: ليومك رمز لا يتكرر</b>\n\nلكل يوم في التقويم من 1950 إلى 2049 رمز واحد فقط على شبكة TON: يوم ميلادك، يوم زواجك، أو يوم لا تنساه.\n\n🔎 صفحة المجموعة للعرض والتعريف فقط.\n👉 <a href="${escAttr(item.url)}">شاهد المجموعة على Getgems</a>\n\n#أثر #TON`;
  }
  return plainCaption(item);
}

/** The button under an image post (a media group cannot carry one, its caption carries the link instead). */
function buttonFor(item: Item): { text: string; url: string } {
  // (the share row is added where the post is sent)
  if (item.kind === "literium") return { text: "📚 افتح ليتيريوم", url: item.url };
  if (item.kind === "athar") return { text: "🗓 شاهد المجموعة", url: item.url };
  return { text: `👉 ${LINK_TEXT[item.kind] || "التفاصيل"}`, url: item.url };
}

/** Public, pre-rendered media for an item (served from /public/promo). */
function mediaFor(item: Item): { photo: string; video?: string } | null {
  if (item.kind === "literium") return { photo: `${SITE_URL}/promo/literium-card.png`, video: `${SITE_URL}/promo/literium.mp4` };
  if (item.kind === "athar") return { photo: `${SITE_URL}/promo/athar-card.png` };
  return null;
}

const channelId = () => process.env.TELEGRAM_CHANNEL_ID || "@ttbik5";

async function sendMedia(captionText: string, media: { photo: string; video?: string }, button?: { text: string; url: string }): Promise<boolean> {
  const token = await channelBotToken();
  const channel = channelId();
  if (!token || !channel) return false;
  const call = async (method: string, body: Record<string, unknown>): Promise<"sent" | "rejected" | "unknown"> => {
    const res = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: channel, ...body }),
    }).catch(() => null);
    if (!res) return "unknown"; // Telegram may have accepted the request before the connection failed.
    const data = await res.json().catch(() => null);
    if (data?.ok === true) return "sent";
    return data?.ok === false ? "rejected" : "unknown";
  };
  const cap = ensureArabicOpening(captionText).slice(0, 1000);
  if (!isSafeForChannel(cap)) return false;
  if (media.video) {
    // image + video in one album; the caption sits on the first item
    const result = await call("sendMediaGroup", {
      media: [
        { type: "photo", media: media.photo, caption: cap, parse_mode: "HTML" },
        { type: "video", media: media.video, supports_streaming: true, width: 720, height: 720 },
      ],
    });
    if (result === "sent") return true;
    // Only an explicit Telegram rejection is safe to fall back from. A timeout/unknown result may already be published.
    if (result === "unknown") return false;
  }
  return (await call("sendPhoto", { photo: media.photo, caption: cap, parse_mode: "HTML", ...(button ? { reply_markup: { inline_keyboard: [[button], [{ text: "📤 شاركها مع صديق", url: shareUrl(button.url, button.text) }]] } } : {}) })) === "sent";
}

async function sendText(captionText: string, button?: { text: string; url: string }): Promise<boolean> {
  const token = await channelBotToken();
  const channel = channelId();
  if (!token || !channel) return false;
  const safeText = ensureArabicOpening(captionText).slice(0, 4000);
  if (!isSafeForChannel(safeText)) return false;
  const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      chat_id: channel, text: safeText, parse_mode: "HTML",
      ...(button ? { reply_markup: { inline_keyboard: [[button], [{ text: "📤 شاركها مع صديق", url: shareUrl(button.url, button.text) }]] }, link_preview_options: { url: button.url, prefer_large_media: true, show_above_text: true } } : { link_preview_options: { is_disabled: true } }),
    }),
  }).catch(() => null);
  const data = res ? await res.json().catch(() => null) : null;
  return data?.ok === true;
}

// What the owner has switched on right now (ZNBt launched, platform open); read once per run, so posts about them start by themselves and never before.
let promoFlags: PoolFlags = { znbt: false, platform: false };

function pickPool(state: State): PoolItem | null {
  const pool = buildPool(promoFlags);
  const now = Date.now();
  for (let i = 0; i < ROTATION.length; i++) {
    const kind = ROTATION[(state.cursor + i) % ROTATION.length];
    const ranked = [...pool[kind]].sort((a, b) => (Date.parse(state.seenAt[a.id] || "") || 0) - (Date.parse(state.seenAt[b.id] || "") || 0));
    for (const it of ranked) {
      const last = Date.parse(state.seenAt[it.id] || "") || 0;
      if (last && now - last < it.repeatDays * 86400000) continue;
      if (seen(state, it.title, it.url)) continue;
      if (!isSafeForChannel(`${it.title}\n${it.blurb}`)) continue;
      return it;
    }
  }
  return null;
}

async function sendPost(item: PoolItem, text: string): Promise<{ ok: boolean; error?: string }> {
  const safeText = ensureArabicOpening(text).slice(0, 4000);
  if (!isSafeForChannel(safeText)) return { ok: false, error: "blocked-by-public-channel-policy" };
  const token = await channelBotToken();
  if (!token) return { ok: false, error: "no-bot-token" };
  const rows: { text: string; url: string }[][] = [[{ text: item.cta, url: item.url }]];
  if (item.target) rows.unshift([{ text: item.target.label, url: item.target.url }]);
  // Every post can be passed on in one tap: shares are how a small channel reaches new readers.
  rows.push([{ text: "📤 شاركها مع صديق", url: shareUrl(item.url, item.title) }]);
  const call = async (method: string, body: Record<string, unknown>) => {
    const res = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: channelId(), parse_mode: "HTML", reply_markup: { inline_keyboard: rows }, ...body }),
    }).catch(() => null);
    return res ? await res.json().catch(() => null) : null;
  };
  // A designed card goes out as a photo with the text as its caption (Telegram allows 1024 characters there).
  if (item.image && safeText.length <= 1024) {
    const photo = await call("sendPhoto", { photo: item.image, caption: safeText });
    if (photo?.ok === true) return { ok: true };
    // Only an explicit rejection (e.g. the image could not be fetched) is safe to fall back from; an unknown result may already be posted.
    if (photo?.ok !== false) return { ok: false, error: "telegram-photo-unknown" };
  }
  const data = await call("sendMessage", { text: safeText, link_preview_options: { url: item.url, prefer_large_media: true, show_above_text: true } });
  return data?.ok === true ? { ok: true } : { ok: false, error: String(data?.description || "telegram-request-failed").slice(0, 160) };
}

export async function publishRotation(slot: number, opts: { dry?: boolean } = {}): Promise<RotationResult> {
  const cfg = await getConfig().catch(() => null);
  promoFlags = { znbt: !!cfg?.curve, platform: !!cfg?.curve && !!cfg?.open };
  const state = await loadState();
  state.recent = fresh(state);
  if (state.lastPostAt && Date.now() - Date.parse(state.lastPostAt) < MIN_GAP_MS) {
    return { ok: false, slot, reason: "too-soon" };
  }

  let item: Item | null = null;
  if (due(state.lastLiteriumAt, LITERIUM_EVERY_MS) && !seen(state, "ليتيريوم", LITERIUM_URL)) item = (await literiumArticleItem(state)) || literiumItem();
  else if (due(state.lastAtharAt, ATHAR_EVERY_MS) && !seen(state, "أثر على Getgems", ATHAR_GETGEMS)) item = atharItem();
  else {
    // Whole-site rotation: tools, bots, news, events, articles (see channelPool.ts).
    const log = changelogItem(state);
    const pick: PoolItem | null = log
      ? { kind: "tool", id: `log:${log.title}`, title: log.title, en: "New on Sham AI", blurb: log.blurb, url: log.url, cta: "🚀 جرّبه الآن", tags: ["#جديد", "#شام_AI"], repeatDays: 3650 }
      : pickPool(state);
    if (pick) {
      const text = formatPost(pick, state.cursor);
      if (!isSafeForChannel(text)) {
        // One blocked item must never freeze the channel (the "#شام_AI" tag did exactly that for two weeks): skip it from now on.
        if (!opts.dry) {
          state.seenAt[pick.id] = new Date().toISOString();
          const blockedLog = CHANNEL_CHANGELOG.find((e) => e.title === pick.title && e.url === pick.url);
          if (blockedLog) state.postedChangelog.push(blockedLog.id);
          await saveState(state).catch(() => null);
        }
        return { ok: false, slot, topic: pick.title, kind: pick.kind, reason: "blocked" };
      }
      if (opts.dry) return { ok: true, slot, topic: pick.title, kind: pick.kind, text, reason: "dry-run" };
      const sent = await sendPost(pick, text);
      if (!sent.ok) return { ok: false, slot, topic: pick.title, kind: pick.kind, reason: `telegram: ${sent.error}` };
      const now = new Date().toISOString();
      state.recent.push({ title: pick.title, link: pick.url, at: now });
      state.seenAt[pick.id] = now;
      state.lastPostAt = now;
      state.cursor += 1;
      const clog = CHANNEL_CHANGELOG.find((e) => e.title === pick.title && e.url === pick.url);
      if (clog) state.postedChangelog.push(clog.id);
      await saveState(state).catch((e) => console.error("[channel-rotation] state save failed", e));
      return { ok: true, slot, topic: pick.title, kind: pick.kind, text };
    }
    item = await shamItem(state); // last resort: live RSS headline
  }

  if (!item) {
    await saveState(state).catch(() => null);
    return { ok: false, slot, reason: "nothing-new" };
  }

  let text = await caption(item);
  if (!captionOk(item, text)) {
    // A blocked Literium/Athar caption must not hold the whole channel: before
    // 2026-10-14 the Athar fallback itself matched ATHAR_BANNED, Athar stayed
    // "due" forever and every run returned "blocked" without posting anything.
    // Postpone that item one cycle and post the next pool item instead.
    if (item.kind === "athar") state.lastAtharAt = new Date().toISOString();
    if (item.kind === "literium" || item.kind === "literium_article") state.lastLiteriumAt = new Date().toISOString();
    const pick = pickPool(state);
    const alt = pick ? formatPost(pick, state.cursor) : "";
    if (!pick || !isSafeForChannel(alt)) {
      if (!opts.dry) await saveState(state).catch(() => null);
      return { ok: false, slot, topic: item.title, kind: item.kind, reason: "blocked" };
    }
    if (opts.dry) return { ok: true, slot, topic: pick.title, kind: pick.kind, text: alt, reason: "dry-run" };
    const sent = await sendPost(pick, alt);
    if (!sent.ok) return { ok: false, slot, topic: pick.title, kind: pick.kind, reason: `telegram: ${sent.error}` };
    const at = new Date().toISOString();
    state.recent.push({ title: pick.title, link: pick.url, at });
    state.seenAt[pick.id] = at;
    state.lastPostAt = at;
    state.cursor += 1;
    await saveState(state).catch((e) => console.error("[channel-rotation] state save failed", e));
    return { ok: true, slot, topic: pick.title, kind: pick.kind, text: alt };
  }

  if (opts.dry) return { ok: true, slot, topic: item.title, kind: item.kind, text, reason: "dry-run" };

  const media = mediaFor(item);
  const posted = media ? await sendMedia(text, media, buttonFor(item)) : await sendText(text, buttonFor(item));
  if (!posted) return { ok: false, slot, topic: item.title, kind: item.kind, reason: "media-failed" };

  const now = new Date().toISOString();
  state.recent.push({ title: item.title, link: item.url, at: now });
  state.lastPostAt = now;
  if (item.kind === "literium" || item.kind === "literium_article") state.lastLiteriumAt = now;
  if (item.kind === "athar") state.lastAtharAt = now;
  if (item.kind !== "literium" && item.kind !== "literium_article" && item.kind !== "athar") state.cursor += 1;
  const changelog = CHANNEL_CHANGELOG.find((e) => e.title === item!.title && e.url === item!.url);
  if (changelog) state.postedChangelog.push(changelog.id);
  await saveState(state).catch((e) => console.error("[channel-rotation] state save failed", e));
  return { ok: true, slot, topic: item.title, kind: item.kind, text };
}
