// The second promotion channel: Athar, Zenobia (the old coin ZNB and the new ZNBt) and the Palmyra Launch platform.
// The general channel (channelRotation.ts) stays site-wide; this one only carries the owner's own projects.
// The poster is the old Zenobia bot (admin of that channel); the platform bot is the fallback. No hard-coded host: links come from SITE_URL and the gate.
import ZNBT from "@/lib/znbtBase.json";
import { prisma } from "@/lib/prisma";
import { supabaseAdmin } from "@/lib/supabase";
import { isSafeForChannel } from "@/lib/channelPublisher";
import { HOSTING } from "@/lib/hostingOps";
import { getConfig } from "@/lib/znbtConfig";
import { readSnapshot } from "@/lib/znbtIndex";
import { ensureHiddenTable } from "@/lib/znbtHideDb";
import platformFeatures from "../../promo/platform-features.json";
import { isEnglishOnlyPublicText } from "@/lib/publicChannelPolicy";

const STATE_KEY = "coins_channel_state";
const MIN_GAP_MS = 3 * 3600 * 1000;
const channelId = () => process.env.TELEGRAM_COINS_CHANNEL_ID || "@Zenobiaton";

type State = { seenAt: Record<string, string>; lastPostAt: string; cursor: number };

async function loadState(): Promise<State> {
  try {
    const { data } = await supabaseAdmin().from("bot_settings").select("value").eq("key", STATE_KEY).maybeSingle();
    const v = (data as { value?: Partial<State> } | null)?.value || {};
    return { seenAt: v.seenAt && typeof v.seenAt === "object" ? v.seenAt : {}, lastPostAt: typeof v.lastPostAt === "string" ? v.lastPostAt : "", cursor: typeof v.cursor === "number" ? v.cursor : 0 };
  } catch { return { seenAt: {}, lastPostAt: "", cursor: 0 }; }
}
async function saveState(s: State): Promise<void> {
  await supabaseAdmin().from("bot_settings").upsert({ key: STATE_KEY, value: s, updated_at: new Date().toISOString() });
}

export async function posterToken(): Promise<string> {
  for (const template of ["ZENOBIA_BOT", "ZNBT_PLATFORM_BOT"]) {
    const row = await prisma.bot.findFirst({ where: { template, isActive: true }, select: { token: true } }).catch(() => null);
    if (row?.token) return row.token;
  }
  return "";
}

export type CoinsResult = { ok: boolean; reason?: string; topic?: string; text?: string };

// This channel is English only (owner order 2026-10-18): fixed English wording, English buttons and hashtags, no Arabic anywhere.
type Item = { id: string; title: string; text: string; url: string; cta: string; target?: { url: string; label: string }; tags: string; repeatDays: number };

export function isEnglishOnlyCoinsItem(it: Item): boolean {
  return isEnglishOnlyPublicText(it.title, it.text, it.url, it.cta, it.target?.url || "", it.target?.label || "", it.tags);
}
const ZNBT_PAGE = `${HOSTING.gateUrl}/zenobia/trade.html?c=${ZNBT.curve}`; // the one coin we promote (owner, 2027-01-02)
const ZENOBIA_BOT = "https://t.me/Zenobia_Palmyrabot";
const ATHAR_BOT = (process.env.NEXT_PUBLIC_ATHAR_BOT_URL || "https://t.me/AtharDaysBot").trim();
const PLATFORM_BOT = (process.env.NEXT_PUBLIC_PLATFORM_BOT_URL || "https://t.me/PalmyraLaunchBot").trim();
const esc = (x: string) => x.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// Feature announcements of the platform: promo/platform-features.json (the supervisor checks that every public platform page is covered there).
type FeatureEntry = { id: string; title: string; text: string; path: string; cta: string; tags: string; repeatDays: number };
export function featureItems(): Item[] {
  const G = HOSTING.gateUrl;
  return (platformFeatures.features as FeatureEntry[]).map((f) => ({ id: f.id, title: f.title, text: f.text, url: `${G}/zenobia/${f.path}${f.path.includes("?") ? "&" : "?"}lang=en`, cta: f.cta, tags: f.tags, repeatDays: f.repeatDays }));
}

export function coinsPool(flags: { znbt: boolean; platform: boolean }): Item[] {
  const G = HOSTING.gateUrl;
  const items: Item[] = [
    { id: "znb:intro", title: "Zenobia of Tadmor (ZNBt)", text: "A community coin inspired by the queen of Palmyra and the Silk Road, on our own launch platform. Not financial advice; crypto is risky.", url: `${G}/zenobia/hall.html?lang=en`, cta: "🏆 Caravan board", target: { url: ZNBT_PAGE, label: "🛒 Buy ZNBt" }, tags: "#Zenobia #ZNBt #TON", repeatDays: 3 },
    { id: "znb:how-to-buy", title: "How to buy ZNBt", text: `Open the coin's page from the button, connect your wallet, choose the amount and confirm. Each trade pays a 3% fee and the contracts are not audited. Coin address: ${ZNBT.curve}. Only use what you can afford to lose.`, url: ZNBT_PAGE, cta: "🛒 Open ZNBt", tags: "#ZNBt #TON", repeatDays: 6 },
    { id: "passport", title: "Silk Road Passport from Palmyra", text: "Only 2,500 exist. It grows with its age (child, then queen, then warrior), stays locked for 30 days, then it is free to trade. For holders of ZNBt. A keepsake only, with no promise of any return.", url: `${G}/zenobia/silk.html?lang=en`, cta: "🪪 Get your passport", target: { url: ZENOBIA_BOT, label: "🤖 Zenobia bot" }, tags: "#Zenobia #NFT #TON", repeatDays: 4 },
    { id: "board", title: "The Caravan Board", text: "Who held longest? The board shows ranks and titles only, not profit. Join Zenobia's caravan from the bot.", url: `${G}/zenobia/hall.html?lang=en`, cta: "🏆 Open the board", target: { url: ZENOBIA_BOT, label: "🤖 Zenobia bot" }, tags: "#Zenobia #TON", repeatDays: 5 },
    { id: "athar:days", title: "Athar · a living token for every day", text: "Every day of the calendar has one token: your birthday, your anniversary, a day you love. Its picture is alive and matures the longer you hold it. A keepsake on TON, not an investment.", url: ATHAR_BOT, cta: "🕰 Open Athar", tags: "#Athar #TON", repeatDays: 4 },
    { id: "athar:today", title: "Today's token in Athar", text: "A new date every day could become your token. Open Athar, see today's token and claim it if it is free. A keepsake only.", url: ATHAR_BOT, cta: "📅 Today's token", tags: "#Athar #TON", repeatDays: 7 },
  ];
  if (flags.znbt) items.push({ id: "znbt", title: "ZNBt · Zenobia of Tadmor", text: "Zenobia's new coin on TON, launched on our own platform. Hold it and grow from Child to Queen to Warrior. Fees 1.5% platform + 1.5% creator. Not financial advice.", url: `${G}/zenobia/trade.html`, cta: "🪙 Open ZNBt", target: { url: PLATFORM_BOT, label: "🤖 Palmyra Launch" }, tags: "#ZNBt #TON", repeatDays: 3 });
  if (flags.znbt) items.push(...featureItems());   // the platform pages work as soon as ZNBt exists, whether or not launching is open
  if (flags.platform) items.push({ id: "palmyra-launch", title: "Palmyra Launch", text: "Launch your own coin on TON in a few taps, or browse coins others launched. Fees are fixed and shown before you confirm. Not financial advice; crypto is risky.", url: `${G}/zenobia/coins.html?lang=en`, cta: "🪙 Open Palmyra Launch", target: { url: PLATFORM_BOT, label: "🤖 Palmyra Launch bot" }, tags: "#PalmyraLaunch #TON", repeatDays: 3 });
  return items.filter(isEnglishOnlyCoinsItem);
}
// The contract address is set in <code> so it copies with one tap; a short nudge points at the buttons.
const fmtPost = (it: Item) => `<b>${esc(it.title)}</b>\n\n${esc(it.text).replace(new RegExp(ZNBT.curve, "g"), `<code>${ZNBT.curve}</code>`)}\n\n👇 Tap a button below\n${it.tags}`;

export async function publishCoinsChannel(opts: { dry?: boolean } = {}): Promise<CoinsResult> {
  const cfg = await getConfig().catch(() => null);
  const items = coinsPool({ znbt: !!cfg?.curve, platform: !!cfg?.curve && !!cfg?.open });
  const state = await loadState();
  if (!opts.dry && state.lastPostAt && Date.now() - Date.parse(state.lastPostAt) < MIN_GAP_MS) return { ok: false, reason: "too-soon" };
  const now = Date.now();
  const due = items
    .filter((it) => { const last = Date.parse(state.seenAt[it.id] || "") || 0; return !last || now - last >= it.repeatDays * 86400000; })
    .sort((a, b) => (Date.parse(state.seenAt[a.id] || "") || 0) - (Date.parse(state.seenAt[b.id] || "") || 0));
  const pick = due.find((it) => isEnglishOnlyCoinsItem(it) && isSafeForChannel(fmtPost(it)));
  if (!pick) return { ok: false, reason: "nothing-due" };
  const text = fmtPost(pick);
  if (opts.dry) return { ok: true, topic: pick.title, text, reason: "dry-run" };
  const token = await posterToken();
  if (!token) return { ok: false, reason: "no-bot-token" };
  const rows: { text: string; url: string }[][] = [[{ text: pick.cta, url: pick.url }]];
  if (pick.target) rows.unshift([{ text: pick.target.label, url: pick.target.url }]);
  rows.push([{ text: "📤 Share", url: `https://t.me/share/url?url=${encodeURIComponent(pick.url)}&text=${encodeURIComponent(pick.title)}` }]);
  const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chat_id: channelId(), text: text.slice(0, 4000), parse_mode: "HTML", reply_markup: { inline_keyboard: rows }, link_preview_options: { url: pick.url, prefer_large_media: true, show_above_text: true } }),
  }).catch(() => null);
  const data = res ? await res.json().catch(() => null) : null;
  if (data?.ok !== true) return { ok: false, topic: pick.title, reason: `telegram: ${String(data?.description || "request-failed").slice(0, 160)}` };
  state.seenAt[pick.id] = new Date().toISOString();
  state.lastPostAt = state.seenAt[pick.id];
  state.cursor += 1;
  await saveState(state).catch(() => null);
  return { ok: true, topic: pick.title, text };
}

/**
 * Launch feed: a short English post when a NEW coin appears on Palmyra Launch (created in the last 24h, never announced).
 * OFF unless COINS_LAUNCH_FEED=1 (the posts carry user-chosen names, so it ships disabled until the owner turns it on).
 * Safety: plain ASCII name/symbol only, the usual channel filter, never a hidden coin, at most one post per run, no price talk.
 */
export async function announceLaunch(opts: { dry?: boolean } = {}): Promise<CoinsResult> {
  if (process.env.COINS_LAUNCH_FEED !== "1" && !opts.dry) return { ok: false, reason: "feed-off" };
  const snap = await readSnapshot().catch(() => null);
  if (!snap) return { ok: false, reason: "no-index" };
  await ensureHiddenTable().catch(() => null);
  const hidden = new Set(((await prisma.$queryRawUnsafe(`SELECT curve FROM znbt_hidden LIMIT 1000`).catch(() => [])) as { curve: string }[]).map((h) => h.curve));
  const state = await loadState();
  const now = Date.now();
  const fresh = snap.coins.filter((c) => c.createdAt * 1000 > now - 24 * 3600_000 && !hidden.has(c.curve) && !state.seenAt[`launch:${c.curve}`]);
  const ascii = /^[\x20-\x7E]{1,32}$/;
  const pick = fresh.find((c) => ascii.test(c.name || "") && ascii.test(c.symbol || "") && isSafeForChannel(`${c.name} ${c.symbol}`));
  // coins that cannot be posted are marked so they are not retried forever
  for (const c of fresh) if (c !== pick && !opts.dry && !(ascii.test(c.name || "") && ascii.test(c.symbol || ""))) state.seenAt[`launch:${c.curve}`] = new Date().toISOString();
  if (!pick) { if (!opts.dry) await saveState(state).catch(() => null); return { ok: false, reason: "nothing-new" }; }
  const url = `${HOSTING.gateUrl}/zenobia/trade.html?c=${encodeURIComponent(pick.curve)}`;
  const card = `${HOSTING.gateUrl}/api/zenobia/card?c=${encodeURIComponent(pick.curve)}`;
  const fee = (pick.creatorFeeBps / 100).toFixed(2).replace(/\.?0+$/, "");
  const text = `<b>New launch: ${esc(pick.name)} (${esc(pick.symbol)})</b>\n\nA new coin just launched on Palmyra Launch. Creator fee ${fee}% per trade, platform fee 1.5%. Check the Trust check on its page before you decide. Not financial advice.\n\n#PalmyraLaunch #NewLaunch`;
  if (!isEnglishOnlyPublicText(text, url, card, "Open the coin")) return { ok: false, reason: "non-english-content-blocked" };
  if (opts.dry) return { ok: true, topic: pick.name, text, reason: "dry-run" };
  const token = await posterToken();
  if (!token) return { ok: false, reason: "no-bot-token" };
  const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chat_id: channelId(), text, parse_mode: "HTML", reply_markup: { inline_keyboard: [[{ text: "Open the coin", url }]] }, link_preview_options: { url: card, prefer_large_media: true, show_above_text: true } }),
  }).catch(() => null);
  const data = res ? await res.json().catch(() => null) : null;
  if (data?.ok !== true) return { ok: false, topic: pick.name, reason: `telegram: ${String(data?.description || "request-failed").slice(0, 160)}` };
  state.seenAt[`launch:${pick.curve}`] = new Date().toISOString();
  await saveState(state).catch(() => null);
  return { ok: true, topic: pick.name, text };
}
