// Uploads the promo videos to the owner's YouTube channel with the YouTube Data API v3 (resumable upload, scope youtube.upload).
// Credentials: YOUTUBE_CLIENT_ID + YOUTUBE_CLIENT_SECRET (Google Cloud, set by the owner) and one refresh token, from YOUTUBE_REFRESH_TOKEN or
// from the one-time consent at /api/youtube/oauth (stored in the database). Nothing here is ever printed or returned.
import { publicSiteUrl } from "@/lib/siteUrl";
import crypto from "crypto";
import { prisma } from "@/lib/prisma";

const KEY = "youtube_publish_refresh_token";
const SCOPE = "https://www.googleapis.com/auth/youtube.upload";
let ready: Promise<void> | null = null;
const ensure = () => (ready ??= prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS youtube_publish_state (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`).then(() => undefined).catch((e) => { ready = null; throw e; }));

const site = () => publicSiteUrl();
// A Desktop-type OAuth client only accepts loopback redirects, so by default the consent ends on http://localhost (the page fails to load on purpose);
// the owner pastes that address into /api/youtube/oauth and the code in it is exchanged here. A Web-type client can set YOUTUBE_REDIRECT_URI to <site>/api/youtube/oauth instead.
export const redirectUri = () => process.env.YOUTUBE_REDIRECT_URI || "http://localhost";
export const youtubeKeysPresent = () => Boolean(process.env.YOUTUBE_CLIENT_ID && process.env.YOUTUBE_CLIENT_SECRET);

const sign = (s: string) => crypto.createHmac("sha256", process.env.CRON_SECRET || "").update(s).digest("base64url");
/** A signed, 15-minute state so only the owner (who holds the cron secret) can start the consent and only our own callback can finish it. */
export const makeState = () => { const t = String(Date.now() + 15 * 60 * 1000); return `${t}.${sign(t)}`; };
export const stateOk = (s: string) => { const [t, m] = s.split("."); return Boolean(process.env.CRON_SECRET && t && m && Number(t) > Date.now() && sign(t) === m); };

export function consentUrl(): string | null {
  if (!youtubeKeysPresent()) return null;
  const q = new URLSearchParams({ client_id: process.env.YOUTUBE_CLIENT_ID!, redirect_uri: redirectUri(), response_type: "code", scope: SCOPE, access_type: "offline", prompt: "consent", state: makeState() });
  return `https://accounts.google.com/o/oauth2/v2/auth?${q}`;
}

/** Returns null on success, otherwise a short reason (Google's own error code, never a credential). */
export async function saveRefreshFromCode(code: string): Promise<string | null> {
  if (!youtubeKeysPresent()) return "YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET are not set in this deployment (add them in Vercel for Production and redeploy)";
  const r = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ code, client_id: process.env.YOUTUBE_CLIENT_ID || "", client_secret: process.env.YOUTUBE_CLIENT_SECRET || "", redirect_uri: redirectUri(), grant_type: "authorization_code" }),
  }).catch(() => null);
  const j = r ? await r.json().catch(() => null) : null;
  if (!j?.refresh_token) return j?.error ? `${String(j.error)}: ${String(j.error_description || "").slice(0, 160)}` : "Google returned no refresh token (revoke the app at myaccount.google.com/permissions and retry)";
  await ensure();
  await prisma.$executeRawUnsafe(`INSERT INTO youtube_publish_state (key, value) VALUES ($1,$2) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()`, KEY, String(j.refresh_token));
  return null;
}

async function refreshToken(): Promise<string | null> {
  if (process.env.YOUTUBE_REFRESH_TOKEN) return process.env.YOUTUBE_REFRESH_TOKEN;
  await ensure();
  return ((await prisma.$queryRawUnsafe(`SELECT value FROM youtube_publish_state WHERE key=$1`, KEY)) as { value: string }[])[0]?.value ?? null;
}

export async function youtubeReady(): Promise<boolean> { return youtubeKeysPresent() && Boolean(await refreshToken().catch(() => null)); }

/** Exchanges the stored refresh token for an access token. On failure returns Google's own reason (never a credential), so the logs say WHY
 *  ("invalid_grant" = the refresh token was revoked or expired, "invalid_client" = wrong client id/secret ...) instead of a bare "not authorised". */
export async function accessTokenOrReason(): Promise<{ token: string } | { why: string }> {
  const rt = await refreshToken().catch(() => null);
  if (!rt) return { why: "no-refresh-token" };
  if (!youtubeKeysPresent()) return { why: "no-client-keys" };
  let r: Response | null = null;
  try {
    r = await fetch("https://oauth2.googleapis.com/token", {
      method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ client_id: process.env.YOUTUBE_CLIENT_ID!, client_secret: process.env.YOUTUBE_CLIENT_SECRET!, refresh_token: rt, grant_type: "refresh_token" }),
      signal: AbortSignal.timeout(15000),
    });
  } catch { return { why: "network" }; }
  const j = await r.json().catch(() => null);
  if (j?.access_token) return { token: String(j.access_token) };
  return { why: j?.error ? `${String(j.error)}${j.error_description ? `: ${String(j.error_description).slice(0, 80)}` : ""}` : `http-${r.status}` };
}

/** What the weekly promo upload would hit, without uploading anything (the /api/cron/youtube-check route and its manual workflow). */
export async function youtubeCheck(): Promise<{ clientKeys: boolean; refreshToken: boolean; google: string }> {
  const a = await accessTokenOrReason();
  return { clientKeys: youtubeKeysPresent(), refreshToken: Boolean(await refreshToken().catch(() => null)), google: "token" in a ? "ok" : a.why };
}

export type UploadResult = { ok: true; id: string } | { ok: false; reason: string };

/** Vertical clips under a minute become Shorts automatically; #Shorts in the title helps. privacy: public | unlisted | private. */
export async function uploadVideo(bytes: Uint8Array, o: {
  title: string; description: string; privacy?: "public" | "unlisted" | "private"; lang?: string;
  /** search tags, YouTube category (27 Education, 28 Science & Technology) and the altered/synthetic-content disclosure */
  tags?: string[]; category?: string; synthetic?: boolean;
}): Promise<UploadResult> {
  const a = await accessTokenOrReason();
  if (!("token" in a)) return { ok: false, reason: `youtube-not-authorised (${a.why})` };
  const token = a.token;
  const meta = {
    snippet: { title: o.title.slice(0, 95), description: o.description.slice(0, 4900), categoryId: o.category || "28", defaultLanguage: o.lang || "en",
      defaultAudioLanguage: o.lang || "en", ...(o.tags?.length ? { tags: o.tags } : {}) },
    status: { privacyStatus: o.privacy || "public", selfDeclaredMadeForKids: false, ...(o.synthetic ? { containsSyntheticMedia: true } : {}) },
  };
  const init = await fetch("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", {
    method: "POST",
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json; charset=UTF-8", "x-upload-content-type": "video/mp4", "x-upload-content-length": String(bytes.length) },
    body: JSON.stringify(meta),
  }).catch(() => null);
  const loc = init?.headers.get("location");
  if (!init?.ok || !loc) {
    const j = init ? await init.json().catch(() => null) : null;
    return { ok: false, reason: `youtube-init-${init?.status ?? "unreachable"}: ${String(j?.error?.message || "").slice(0, 120)}` };
  }
  const up = await fetch(loc, { method: "PUT", headers: { "content-type": "video/mp4", "content-length": String(bytes.length) }, body: bytes as unknown as BodyInit }).catch(() => null);
  const j = up ? await up.json().catch(() => null) : null;
  return j?.id ? { ok: true, id: String(j.id) } : { ok: false, reason: `youtube-upload-${up?.status ?? "unreachable"}: ${String(j?.error?.message || "").slice(0, 120)}` };
}

/** Posts a top-level comment with the topic link. Needs a broader scope than youtube.upload (youtube.force-ssl).
 *  Non-fatal: if the stored consent cannot comment, returns a reason and the video still stays published. */
export async function commentWithLink(videoId: string, text: string): Promise<{ ok: true } | { ok: false; reason: string }> {
  const a = await accessTokenOrReason();
  if (!("token" in a)) return { ok: false, reason: `youtube-comment-not-authorised (${a.why})` };
  const body = {
    snippet: {
      videoId,
      topLevelComment: { snippet: { textOriginal: text.slice(0, 1000) } },
    },
  };
  const r = await fetch("https://www.googleapis.com/youtube/v3/commentThreads?part=snippet", {
    method: "POST",
    headers: { authorization: `Bearer ${a.token}`, "content-type": "application/json; charset=UTF-8" },
    body: JSON.stringify(body),
  }).catch(() => null);
  if (!r) return { ok: false, reason: "youtube-comment-unreachable" };
  const j = await r.json().catch(() => null);
  if (r.ok && j?.id) return { ok: true };
  const msg = String(j?.error?.message || "").slice(0, 160);
  return { ok: false, reason: `youtube-comment-${r.status}: ${msg}` };
}
