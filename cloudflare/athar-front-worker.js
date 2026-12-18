// Cloudflare Worker: the permanent front door of Athar's token pictures and metadata.
// Its address is written into the token contract at launch, so it must never depend on one host of ours: this Worker asks our own
// server first, then the Vercel mirror, and if both are down it serves the last good copy it kept (up to 7 days). No account setting
// needed beyond pasting this file. Routes:  /collection   /m/<index>.json   /img/<file>.svg
// 2026-12-15 (owner): every other path is the Athar app itself (pages, its API, the TonConnect manifest), served from the first of our
// Athar servers that answers. ATHAR_APP_ORIGINS = "https://3100-xxxx.instabox.tech,https://athar.89-168-89-15.sslip.io" (priority order);
// unset = Oracle only, as before. So the app keeps one permanent address while servers come and go.
const ORACLE_APP = "https://athar.89-168-89-15.sslip.io";
export function appOrigins(env) {
  const list = String((env && env.ATHAR_APP_ORIGINS) || "").split(",").map((x) => x.trim().replace(/\/$/, "")).filter((x) => /^https:\/\/[a-z0-9.-]+(:\d+)?$/i.test(x));
  return list.length ? [...new Set(list)] : [ORACLE_APP];
}
// Owner 2026-12-18: one more Athar server after all of the above, the view-only backup on the Lightning Studio (no purchase opens there and its
// API refuses writes). Its tunnel address is read from the public model registry, used only while "ready", under 10 minutes old and a
// trycloudflare address. ATHAR_REGISTRY_ORIGINS = "lightning-athar" (file names on the model-endpoints branch); unset = nothing changes.
const REG_BASE = "https://raw.githubusercontent.com/jonsnow-org/ttbik/model-endpoints/";
const reg = { at: 0, urls: [] };
export function _resetRegistry() { reg.at = 0; reg.urls = []; }
export async function registryOrigins(env, now = Date.now()) {
  const names = String((env && env.ATHAR_REGISTRY_ORIGINS) || "").split(",").map((x) => x.trim()).filter((x) => /^[a-z0-9-]{3,40}$/.test(x));
  if (!names.length) return [];
  if (reg.at && now - reg.at < 60_000) return reg.urls;
  const urls = [];
  for (const n of names) {
    try {
      const r = await fetch(REG_BASE + n + ".json", { signal: AbortSignal.timeout(3000), cf: { cacheTtl: 30 } });
      if (!r.ok) continue;
      const d = await r.json();
      if (d && d.phase === "ready" && now / 1000 - Number(d.t || 0) < 600 && /^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/.test(String(d.url || ""))) urls.push(d.url);
    } catch { /* the registry is out of reach: no such server this minute */ }
  }
  reg.at = now; reg.urls = urls;
  return urls;
}
const metaOrigins = (env) => [
  ...appOrigins(env).map((o) => (p) => o + "/api" + p),        // 1) our Athar servers, in order
  (p) => "https://ttbik.vercel.app/api/athar" + p,             // 2) the Vercel mirror (asks Oracle, else draws by itself)
];
const APP_TIMEOUT_MS = 12000;        // a sleeping InstaBox machine wakes on the first request
const BODY_LIMIT = 5 * 1024 * 1024;
const isDown = (st) => [409, 410, 502, 503, 504].includes(st) || (st >= 520 && st <= 530);

// The app itself: the first server that answers. Reads are tried on every server; a write is sent again only when the previous server
// never took it (refused connection, or its platform said it is asleep/gone), never after a timeout (it may already be running).
export async function serveApp(request, env) {
  const u = new URL(request.url), origins = [...new Set([...appOrigins(env), ...(await registryOrigins(env))])];
  const safe = request.method === "GET" || request.method === "HEAD";
  const len = Number(request.headers.get("content-length") || 0);
  if (!safe && len > BODY_LIMIT) return new Response("request too large", { status: 413 });
  const body = safe ? undefined : await request.arrayBuffer();
  const h = new Headers(request.headers);
  for (const k of [...h.keys()]) if (k.startsWith("cf-")) h.delete(k);
  h.delete("host"); h.set("x-forwarded-host", u.host); h.set("x-forwarded-proto", "https");
  let last = null;
  for (let i = 0; i < origins.length; i++) {
    const base = origins[i], more = i < origins.length - 1;
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), APP_TIMEOUT_MS);
    try {
      const r = await fetch(base + u.pathname + u.search, { method: request.method, headers: h, body, redirect: "manual", signal: ctl.signal });
      if (more && isDown(r.status)) { last = r; continue; }
      const out = new Headers(r.headers);
      const loc = out.get("location");
      if (loc && loc.startsWith(base)) out.set("location", u.origin + loc.slice(base.length));
      out.set("x-athar-served-by", "app-" + (i + 1));
      return new Response(r.body, { status: r.status, statusText: r.statusText, headers: out });
    } catch (e) {
      const timedOut = e && e.name === "AbortError";
      if (more && (safe || !timedOut)) continue;
      return new Response("Athar is waking up, please retry in a moment.", { status: timedOut ? 504 : 502, headers: { "retry-after": "10", "cache-control": "no-store" } });
    } finally { clearTimeout(timer); }
  }
  return last ? new Response(last.body, { status: last.status, headers: last.headers }) : new Response("no upstream", { status: 502 });
}
const TIMEOUT_MS = 8000;             // the public chain API is slow when many people ask at once: wait for it
// a copy younger than this is served at once (spares our servers and the chain API when a market asks for many tokens together)
const FRESH = (path) => (path.startsWith("/img/") ? 3600 : 300);   // data changes now and then (age stage, owners): 5 minutes; pictures are fixed by their parameters: 1 hour
const KEEP_SECONDS = 7 * 24 * 3600;

const ok = /^\/(collection|m\/\d{1,5}(\.json)?|img\/[A-Za-z0-9._-]{1,40})$/;

async function tryOrigin(url) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const r = await fetch(url, { signal: ctl.signal, headers: { accept: "*/*" }, cf: { cacheTtl: 0 } });
    return r.ok ? r : null;
  } catch { return null; } finally { clearTimeout(timer); }
}

export default {
  async fetch(request, env, ctx) {
    const cors = { "access-control-allow-origin": "*" };
    const u = new URL(request.url);
    if (!ok.test(u.pathname)) return serveApp(request, env);   // everything that is not token metadata is the app itself
    if (request.method === "OPTIONS") return new Response(null, { headers: cors });
    if (request.method !== "GET" && request.method !== "HEAD") return new Response("method not allowed", { status: 405, headers: cors });
    // only the parameters the pictures understand are passed on (and in a fixed order): nobody can make us draw or keep endless variants
    const allowed = ["live", "ann", "t", "s", "g", "h", "e", "o", "sealed", "plain", "sp"], keep = new URLSearchParams();
    for (const k of allowed) { const v = u.searchParams.get(k); if (v !== null && /^[0-9A-Za-z_-]{1,12}$/.test(v)) keep.set(k, v); }
    { const v = u.searchParams.get("p"); if (v !== null && /^[0-9A-Za-z_-]{43}$/.test(v)) keep.set("p", v); }   // the id of a stored picture (43 characters)
    const qs = keep.toString();
    const path = u.pathname + (qs ? "?" + qs : "");
    const cache = caches.default;
    const key = new Request("https://athar-keep.invalid" + path);

    const kept0 = await cache.match(key);
    if (kept0) {
      const at = Number(kept0.headers.get("x-kept-at") || 0);
      if (at && Date.now() / 1000 - at < FRESH(u.pathname)) {
        return new Response(await kept0.arrayBuffer(), { headers: { ...cors, "content-type": kept0.headers.get("content-type") || "application/octet-stream", "cache-control": "public, max-age=60", "x-athar-served-by": "recent-copy" } });
      }
    }
    for (const make of metaOrigins(env)) {
      const r = await tryOrigin(make(path));
      if (!r) continue;
      const body = await r.arrayBuffer();
      const type = r.headers.get("content-type") || "application/octet-stream";
      // keep a long-lived copy for the day every origin is down
      ctx.waitUntil(cache.put(key, new Response(body, { headers: { "content-type": type, "cache-control": `public, max-age=${KEEP_SECONDS}`, "x-kept-at": String(Math.floor(Date.now() / 1000)) } })));
      return new Response(body, { headers: { ...cors, "content-type": type, "cache-control": "public, max-age=60", "x-athar-served-by": "live" } });
    }
    const kept = await cache.match(key);
    if (kept) {
      const body = await kept.arrayBuffer();
      return new Response(body, { headers: { ...cors, "content-type": kept.headers.get("content-type") || "application/octet-stream", "cache-control": "public, max-age=30", "x-athar-served-by": "kept-copy" } });
    }
    return new Response("temporarily unavailable", { status: 503, headers: { ...cors, "retry-after": "30" } });
  },
};
