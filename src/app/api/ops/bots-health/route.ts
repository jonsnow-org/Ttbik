import { publicSiteUrl } from "@/lib/siteUrl";
import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { frontDoorUrl, hookSecret, safeEqual } from "@/lib/mediaFrontDoor";
import { mediaBotToken } from "@/lib/mediaSocial";
import { findSiteBot } from "@/lib/siteAds";
import { gateUrl } from "@/lib/hostingOps";

// Live health of every hosted bot (template, @username, webhook registered correctly, pending updates,
// last Telegram delivery error). Read-only, no tokens in the output. Key = the same token-derived ops key.
export const dynamic = "force-dynamic";
export const maxDuration = 60;

const SITE_URL = publicSiteUrl();

// One retry: a single slow or dropped call to Telegram used to be reported as "token invalid" (the telegram-bots supervisor raised a needs-attention issue
// that cleared by itself). A 401/404 answer is definitive (the token is revoked or wrong), so that is not retried.
async function tg(token: string, method: string) {
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const r = await fetch(`https://api.telegram.org/bot${token}/${method}`, { signal: AbortSignal.timeout(8000) });
      const j = await r.json();
      if (j?.ok) return j.result;
      if (r.status === 401 || r.status === 404) return null;
    } catch {
      /* timeout or network: try once more */
    }
  }
  return null;
}

export async function GET(req: NextRequest) {
  const s = hookSecret();
  const cron = process.env.CRON_SECRET || "";
  // Also readable with the cron secret the GitHub supervisors already hold (owner's order 2026-11-01: live bot monitoring, no new secret).
  const okKey = !!s && safeEqual(req.headers.get("x-ops-key") || "", s);
  const okCron = !!cron && safeEqual(req.headers.get("authorization") || "", `Bearer ${cron}`);
  if (!okKey && !okCron) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  const db = await prisma.bot.findMany({ select: { id: true, token: true, template: true, isActive: true } });
  // The two bots that have no Bot-table row, each with the webhook its own registration sets: the site/platform bot (bindSiteBot, at the gate)
  // and the media bot (ensureFrontDoor, its front door). Same row shape as the others, so bots-diagnose.yml and the supervisors read them unchanged.
  // Only ACTIVE rows hide a token: the site bot's own token also sits on an old inactive SITE_BANNER_ADMIN row (live 2026-12-25), which used to make the
  // real site bot disappear from this check. That inactive row is dropped when it is the same bot, and the bot is checked at its real webhook.
  const known = new Set(db.filter((b) => b.isActive).map((b) => b.token));
  const extra: { token: string; template: string; hook: string; paths: RegExp[] }[] = [];
  const site = await findSiteBot().catch(() => null);
  if (site?.token && !known.has(site.token)) extra.push({ token: site.token, template: "SITE_BOT", hook: `${gateUrl().replace(/\/$/, "")}/api/ads/telegram`, paths: [/\/api\/ads\/telegram$/] });
  const media = mediaBotToken();
  // The media engine registers the front door through whichever of our hosts it reaches (gate or Vercel), or its own /tg/<hash> path when the front door is down.
  if (media && !known.has(media) && media !== site?.token) extra.push({ token: media, template: "MEDIA_BOT", hook: frontDoorUrl(), paths: [/\/api\/media-bot\/webhook$/, /\/tg\/[a-f0-9]{24}$/] });
  const extraTokens = new Set(extra.map((e) => e.token));
  const bots = [
    ...db.filter((b) => b.isActive || !extraTokens.has(b.token)).map((b) => ({ token: b.token, template: b.template as string, active: b.isActive, hook: `${SITE_URL}/api/telegram/${b.id}`, paths: [] as RegExp[] })),
    ...extra.map((b) => ({ ...b, active: true })),
  ];
  const hookOk = (url: string, b: { hook: string; paths: RegExp[] }) => {
    if (url === b.hook) return true;
    try { const path = new URL(url).pathname; return url.startsWith("https://") && b.paths.some((re) => re.test(path)); } catch { return false; }
  };
  const rows = await Promise.all(
    bots.map(async (b) => {
      const [me, wh] = await Promise.all([tg(b.token, "getMe"), tg(b.token, "getWebhookInfo")]);
      return {
        template: b.template,
        username: me?.username ?? null,
        active: b.active,
        tokenValid: !!me,
        webhookOk: !!wh && hookOk(String(wh.url || ""), b),
        pending: wh?.pending_update_count ?? null,
        lastError: wh?.last_error_message ? String(wh.last_error_message).slice(0, 120) : null,
        lastErrorAgoMin: wh?.last_error_date ? Math.round((Date.now() / 1000 - wh.last_error_date) / 60) : null,
      };
    }),
  );
  return NextResponse.json({ checked: rows.length, bad: rows.filter((r) => r.active && (!r.tokenValid || !r.webhookOk)).length, bots: rows });
}
