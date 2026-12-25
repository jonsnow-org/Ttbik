import { rewriteLegacyLinks } from "@/lib/siteUrl";
import { NextRequest, NextResponse } from "next/server";
import { channelBotToken, isSafeForChannel } from "@/lib/channelPublisher";
import { ensureEnglishFirst, isEnglishOnlyPublicText } from "@/lib/publicChannelPolicy";
import { posterToken } from "@/lib/coinsChannel";
import { uploadVideo, youtubeReady, commentWithLink } from "@/lib/youtubePublish";

export const maxDuration = 300; // a long video (up to 48 MB) is fetched from GitHub and sent to YouTube in one call

/**
 * Posts a rendered promo video (a pre-release asset of this repository, see .github/workflows/promo-remotion.yml) to a Telegram channel.
 * ?tag=promo-ep-N&asset=file.mp4&to=general|coins|youtube&caption=...&title=... ; to=youtube uploads to YouTube (Data API v3) instead of Telegram; the site fetches the public asset itself and sends it with the channel's own bot.
 * Telegram extras (2026-12-16): &link=https://…&button=label puts the link in a button under the video (no raw address in the caption);
 * &cover=file.jpg (an image asset of the same release) becomes the video's cover instead of Telegram's first-frame preview.
 * YouTube extra: &description=… replaces the caption-built description. ?to=caps answers which extras this deployment supports,
 * so the workflow can fall back to the old caption-with-link shape on a host that runs an older build.
 * General-content channel (2026-12-24, promo/content + content-engine.yml): tags content-YYYYMMDD-HHMM are accepted too, and YouTube takes
 * &tags=a,b,c &category=27|28 &synthetic=1 (AI voice and illustrations are disclosed to YouTube). A video with no link gets no comment.
 * &shorts=0 marks a long 16:9 video: no #Shorts in its title or description.
 */
const PROMO_PUBLISH_CAPS = ["button", "cover", "description", "content-tags", "long", "link2", "arabic-content", "wide"];
const REPO = "jonsnow-org/Ttbik";
const CHANNELS = { youtube: () => "", general: () => process.env.TELEGRAM_CHANNEL_ID || "@ttbik5", coins: () => process.env.TELEGRAM_COINS_CHANNEL_ID || "@Zenobiaton" } as const;

export async function GET(req: NextRequest) {
  const auth = req.headers.get("authorization");
  const q = req.nextUrl.searchParams;
  if (!process.env.CRON_SECRET || (auth !== `Bearer ${process.env.CRON_SECRET}`)) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }
  if (q.get("to") === "caps") return NextResponse.json({ ok: true, caps: PROMO_PUBLISH_CAPS });
  const tag = q.get("tag") || "", asset = q.get("asset") || "", to = (q.get("to") || "general") as keyof typeof CHANNELS;
  const coverAsset = q.get("cover") || "";
  if (coverAsset && !/^[\w.-]+\.jpe?g$/i.test(coverAsset)) return NextResponse.json({ ok: false, reason: "bad-cover" }, { status: 400 });
  const buttonLink = (q.get("link") || "").trim();
  const buttonLabel = (q.get("button") || "").trim().slice(0, 40);
  const validLink = (() => { try { return new URL(buttonLink).protocol === "https:"; } catch { return false; } })();
  // A second button (2026-12-25): the general channel's videos also carry a link to one of our own tools or bots.
  const link2 = (q.get("link2") || "").trim();
  const button2 = (q.get("button2") || "").trim().slice(0, 40);
  const validLink2 = (() => { try { const u = new URL(link2); return u.protocol === "https:"; } catch { return false; } })() && !!button2 && isSafeForChannel(`${button2}\n${link2}`);
  // Rewrite stale links to the configured public site; the mutation below is sent exactly once.
  let caption = rewriteLegacyLinks(q.get("caption") || "").slice(0, 1000);
  if (!/^(promo-ep-\d{1,4}|content-\d{8}-\d{4})$/.test(tag) || !/^[\w.-]+\.mp4$/.test(asset) || !Object.prototype.hasOwnProperty.call(CHANNELS, to)) return NextResponse.json({ ok: false, reason: "bad-request" }, { status: 400 });
  // The general-content videos (content-* tags) are Arabic only: the owner asked for no English opening line on them (2026-12-25).
  if (to === "general" && !tag.startsWith("content-")) caption = ensureEnglishFirst(caption);
  if (to === "coins" && !isEnglishOnlyPublicText(caption)) return NextResponse.json({ ok: false, reason: "coins-channel-must-be-english-only" }, { status: 400 });
  if (!caption || !isSafeForChannel(caption)) return NextResponse.json({ ok: false, reason: "caption-blocked" }, { status: 400 });
  const yt = to === "youtube";
  if (yt && !(await youtubeReady())) return NextResponse.json({ ok: false, reason: "youtube-not-set-up" });
  const token = yt ? "-" : to === "coins" ? (await posterToken()) || (await channelBotToken()) : await channelBotToken();
  if (!token) return NextResponse.json({ ok: false, reason: "no-bot-token" });

  const file = await fetch(`https://github.com/${REPO}/releases/download/${tag}/${asset}`).catch(() => null);
  if (!file?.ok) return NextResponse.json({ ok: false, reason: `asset-${file?.status ?? "unreachable"}` });
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (bytes.length > 48 * 1024 * 1024) return NextResponse.json({ ok: false, reason: "too-large" });

  if (yt) {
    const title = (q.get("title") || "").slice(0, 80) || "Palmyra Launch";
    const link = (q.get("link") || "").trim();
    const given = rewriteLegacyLinks(q.get("description") || "").slice(0, 4800);
    if (given && !isSafeForChannel(given)) return NextResponse.json({ ok: false, reason: "description-blocked" }, { status: 400 });
    const body = given || caption;
    const short = q.get("shorts") !== "0";
    const description = [body, link && !body.includes(link) ? link : "", short ? "#Shorts" : ""].filter(Boolean).join("\n\n");
    const tags = (q.get("tags") || "").split(",").map((t) => t.trim()).filter((t) => t && isSafeForChannel(t)).slice(0, 15);
    const category = /^\d{1,2}$/.test(q.get("category") || "") ? String(q.get("category")) : undefined;
    const r = await uploadVideo(bytes, { title: short ? `${title} #Shorts` : title, description, privacy: process.env.YOUTUBE_PRIVACY === "unlisted" ? "unlisted" : "public", lang: q.get("lang") || "en",
      tags, category, synthetic: q.get("synthetic") === "1" });
    if (!r.ok) return NextResponse.json(r);
    if (!link) return NextResponse.json({ ok: true, to, id: r.id, comment: "none" });
    const commentText = `الرابط: ${link}`;
    const c = await commentWithLink(r.id, commentText).catch((e) => ({ ok: false as const, reason: String(e).slice(0, 80) }));
    return NextResponse.json({ ok: true, to, id: r.id, comment: c.ok ? "posted" : c.reason });
  }
  let cover: Uint8Array<ArrayBuffer> | null = null;
  if (coverAsset) {
    // The designed cover replaces Telegram's first-frame preview; a missing cover never blocks the post.
    const img = await fetch(`https://github.com/${REPO}/releases/download/${tag}/${coverAsset}`).catch(() => null);
    if (img?.ok) {
      const b = new Uint8Array(await img.arrayBuffer());
      if (b.length > 0 && b.length < 9 * 1024 * 1024) cover = b;
    }
  }
  const markup = buttonLabel && validLink && isSafeForChannel(`${buttonLabel}\n${buttonLink}`)
    ? JSON.stringify({ inline_keyboard: [[{ text: buttonLabel, url: buttonLink }], ...(validLink2 ? [[{ text: button2, url: link2 }]] : []),
      [{ text: "📤 شاركها مع صديق", url: `https://t.me/share/url?url=${encodeURIComponent(buttonLink)}&text=${encodeURIComponent(buttonLabel)}` }]] }) : "";
  const send = async (withCover: boolean) => {
    const form = new FormData();
    form.append("chat_id", CHANNELS[to]());
    form.append("caption", caption);
    form.append("supports_streaming", "true");
    const wide = q.get("wide") === "1"; // the general channel's long videos are 16:9
    form.append("width", wide ? "1920" : "1080");
    form.append("height", wide ? "1080" : "1920");
    form.append("video", new Blob([bytes], { type: "video/mp4" }), asset);
    if (markup) form.append("reply_markup", markup);
    if (withCover && cover) {
      form.append("cover", "attach://cover_image");
      form.append("cover_image", new Blob([cover], { type: "image/jpeg" }), coverAsset);
    }
    const res = await fetch(`https://api.telegram.org/bot${token}/sendVideo`, { method: "POST", body: form }).catch(() => null);
    return res ? await res.json().catch(() => null) : null;
  };
  let data = await send(true);
  // Only an explicit rejection is safe to retry (an unknown result may already be posted): try once more without the cover.
  if (cover && data?.ok === false) data = await send(false);
  return NextResponse.json(data?.ok === true ? { ok: true, to, button: Boolean(markup), cover: Boolean(cover) } : { ok: false, reason: `telegram: ${String(data?.description || "request-failed").slice(0, 160)}` });
}
