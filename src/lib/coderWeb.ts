// Web tools for the coder agent — zero cost, no API keys (owner's rule, 2026-10-21):
//   web_search    : the public HTML result pages of Brave Search and Bing (fallback DuckDuckGo HTML), parsed here; Wikipedia's free API as a last resort.
//   fetch_page    : fetches a page itself and extracts the readable part as Markdown (no third-party reader service).
//   deep_research : several queries in parallel → ranked, de-duplicated sources → many pages read → passages scored against the question,
//                   cross-source corroboration → a numbered source list the model cites as [n].
// Safety: http(s) only; no .onion/.i2p/.loki (no dark web); no localhost / private / link-local / metadata addresses (checked after DNS);
// size and time caps; redirects followed by hand so every hop is checked again.
import { lookup } from "dns/promises";
import { isIP } from "net";

export type SearchHit = { title: string; url: string; snippet: string; source: string };
type Fetch = typeof fetch;
const UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36";
const MAX_BYTES = 2_500_000;

// ---------------------------------------------------------------- html helpers
const ENT: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", "#39": "'", hellip: "…", mdash: "—", ndash: "–", rsquo: "’", lsquo: "‘", rdquo: "”", ldquo: "“", copy: "©", reg: "®", trade: "™" };
export function decodeEntities(s: string): string {
  return s.replace(/&(#x[0-9a-f]+|#\d+|[a-z0-9]+);/gi, (m, e: string) => {
    if (e[0] === "#") {
      const n = e[1] === "x" || e[1] === "X" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
      return Number.isFinite(n) && n > 0 && n < 0x110000 ? String.fromCodePoint(n) : m;
    }
    return ENT[e.toLowerCase()] ?? m;
  });
}
export const stripTags = (s: string) => decodeEntities(s.replace(/<[^>]*>/g, " ")).replace(/\s+/g, " ").trim();

// ---------------------------------------------------------------- address safety
const BLOCKED_TLD = /\.(onion|i2p|loki|bit|exit)\.?$/i;
// live 2026-12-12 (bot): an Arabic query about Python versions got a pornography site as hit 1 from duckduckgo. Every engine is asked for strict safe search, and a hit whose address or title
// names adult content is dropped (a children's / family bot must never be shown one).
const ADULT_HIT = /\b(porn|porno|xxx|xvideos|xnxx|xhamster|pornhub|redtube|youporn|onlyfans|hentai|camgirl|sexcam)\w*|porzo|إباحي|إباحية|اباحي|اباحية|سكس/i;
export const adultHit = (h: { url: string; title: string; snippet?: string }) => ADULT_HIT.test(`${h.url} ${h.title} ${h.snippet || ""}`);
export function privateIp(ip: string): boolean {
  if (isIP(ip) === 4) {
    const [a, b] = ip.split(".").map(Number);
    return a === 0 || a === 10 || a === 127 || (a === 100 && b >= 64 && b <= 127) || (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 198 && (b === 18 || b === 19)) || a >= 224;
  }
  const g = v6Groups(ip);
  if (!g) return true;                                   // not an address we can read: never treat it as public
  const v4 = (hi: number, lo: number) => `${hi >> 8}.${hi & 255}.${lo >> 8}.${lo & 255}`;
  const head = g.slice(0, 5).every((n) => n === 0);
  if (head && g[5] === 0xffff) return privateIp(v4(g[6], g[7]));                                  // ::ffff:a.b.c.d  (new URL() prints it as ::ffff:7f00:1)
  if (g.slice(0, 6).every((n) => n === 0)) return g[6] === 0 && g[7] <= 1 ? true : privateIp(v4(g[6], g[7]));   // ::, ::1, ::a.b.c.d (IPv4-compatible)
  if (g[0] === 0x64 && g[1] === 0xff9b && g.slice(2, 6).every((n) => n === 0)) return privateIp(v4(g[6], g[7])); // NAT64 64:ff9b::/96
  if (g[0] === 0x2002) return privateIp(v4(g[1], g[2]));                                          // 6to4 2002:a.b.c.d::/48
  const f = g[0];
  return (f & 0xfe00) === 0xfc00 || (f & 0xffc0) === 0xfe80 || (f & 0xffc0) === 0xfec0 || (f & 0xff00) === 0xff00; // fc00::/7, fe80::/10, fec0::/10, ff00::/8
}
/** The eight 16-bit groups of an IPv6 address (handles "::" and a dotted IPv4 tail), or null. */
function v6Groups(ip: string): number[] | null {
  let x = ip.toLowerCase().replace(/^\[|\]$/g, "").replace(/%.*$/, "");
  if (isIP(x) !== 6) return null;
  const dot = x.match(/(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (dot) x = x.slice(0, dot.index) + ((+dot[1] << 8) | +dot[2]).toString(16) + ":" + ((+dot[3] << 8) | +dot[4]).toString(16);
  const [l, r] = x.split("::");
  const left = l ? l.split(":") : [], right = r === undefined ? [] : r ? r.split(":") : [];
  const fill = r === undefined ? 0 : 8 - left.length - right.length;
  if (fill < 0 || (r === undefined && left.length !== 8)) return null;
  const all = [...left, ...Array(fill).fill("0"), ...right].map((h) => parseInt(h, 16));
  return all.length === 8 && all.every((n) => Number.isFinite(n)) ? all : null;
}
export type UrlCheck = { ok: true; url: URL } | { ok: false; why: string };
export async function checkUrl(raw: string, resolve: (h: string) => Promise<string[]> = defaultResolve): Promise<UrlCheck> {
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    return { ok: false, why: "not a valid URL" };
  }
  if (u.protocol !== "https:" && u.protocol !== "http:") return { ok: false, why: "only http(s) URLs" };
  if (u.username || u.password) return { ok: false, why: "URLs with credentials are not allowed" };
  const host = u.hostname.replace(/^\[|\]$/g, "");
  if (BLOCKED_TLD.test(host)) return { ok: false, why: "dark-web / overlay network addresses are not allowed" };
  if (/^(localhost|.*\.local|.*\.internal|metadata\.google\.internal)$/i.test(host)) return { ok: false, why: "local / internal addresses are not allowed" };
  const ips = isIP(host) ? [host] : await resolve(host).catch(() => []);
  if (!ips.length) return { ok: false, why: "host not found" };
  if (ips.some(privateIp)) return { ok: false, why: "private / internal network addresses are not allowed" };
  return { ok: true, url: u };
}
async function defaultResolve(h: string): Promise<string[]> {
  return (await lookup(h, { all: true })).map((r) => r.address);
}

export type FetchOpts = { fetchImpl?: Fetch; resolve?: (h: string) => Promise<string[]>; timeoutMs?: number; accept?: string };
/** GET with every redirect hop re-checked, a byte cap and a deadline. */
export async function safeGet(raw: string, o: FetchOpts = {}): Promise<{ status: number; url: string; type: string; body: string }> {
  const f = o.fetchImpl || globalThis.fetch;
  const deadline = Date.now() + (o.timeoutMs || 15000);
  let url = raw;
  for (let hop = 0; hop < 6; hop++) {
    const c = await checkUrl(url, o.resolve);
    if (!c.ok) throw new Error(c.why);
    const r = await f(c.url.toString(), {
      redirect: "manual",
      headers: { "User-Agent": UA, Accept: o.accept || "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.5", "Accept-Language": "en,ar;q=0.8" },
      signal: AbortSignal.timeout(Math.max(1000, deadline - Date.now())),
    });
    if (r.status >= 300 && r.status < 400 && r.headers.get("location")) {
      url = new URL(r.headers.get("location")!, c.url).toString();
      continue;
    }
    const type = (r.headers.get("content-type") || "").toLowerCase();
    const len = Number(r.headers.get("content-length") || 0);
    if (len > MAX_BYTES) throw new Error(`too large (${len} bytes)`);
    const body = await readCapped(r, MAX_BYTES);
    return { status: r.status, url: c.url.toString(), type, body };
  }
  throw new Error("too many redirects");
}
/** Any HTTP method to a public address (an API the user wants called). Same guard as safeGet: http(s) only, no private / internal / dark-web hosts. GET / HEAD follow redirects with every hop re-checked;
 *  a write does not follow redirects (the status and Location are returned instead). Body sent <= 100 KB, answer capped. */
export async function safeRequest(method: string, raw: string, o: FetchOpts & { headers?: Record<string, string>; body?: string; maxBytes?: number } = {}): Promise<{ status: number; url: string; type: string; body: string; location?: string }> {
  const f = o.fetchImpl || globalThis.fetch;
  const m = method.toUpperCase();
  if (!["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"].includes(m)) throw new Error("method must be GET, HEAD, POST, PUT, PATCH or DELETE");
  if ((o.body || "").length > 100_000) throw new Error("request body too large (100 KB max)");
  const headers: Record<string, string> = { "User-Agent": UA, Accept: o.accept || "application/json,text/plain,*/*;q=0.5" };
  for (const [k, v] of Object.entries(o.headers || {})) if (!/^(host|connection|content-length|transfer-encoding|upgrade)$/i.test(k)) headers[k] = String(v).slice(0, 2000);
  const deadline = Date.now() + (o.timeoutMs || 20000);
  let url = raw;
  for (let hop = 0; hop < 6; hop++) {
    const c = await checkUrl(url, o.resolve);
    if (!c.ok) throw new Error(c.why);
    const r = await f(c.url.toString(), { method: m, redirect: "manual", headers, body: m === "GET" || m === "HEAD" ? undefined : o.body, signal: AbortSignal.timeout(Math.max(1000, deadline - Date.now())) });
    const loc = r.headers.get("location");
    if (r.status >= 300 && r.status < 400 && loc) {
      if (m !== "GET" && m !== "HEAD") return { status: r.status, url: c.url.toString(), type: "", body: "", location: new URL(loc, c.url).toString() };
      url = new URL(loc, c.url).toString();
      continue;
    }
    const type = (r.headers.get("content-type") || "").toLowerCase();
    const body = m === "HEAD" ? "" : await readCapped(r, o.maxBytes || 60_000);
    return { status: r.status, url: c.url.toString(), type, body };
  }
  throw new Error("too many redirects");
}
/** A picture or any file from a public address, as bytes (<= 8 MB), with the same address guard and per-hop checks as safeGet. */
export async function safeGetBytes(raw: string, o: FetchOpts & { maxBytes?: number } = {}): Promise<{ status: number; url: string; type: string; bytes: Buffer }> {
  const f = o.fetchImpl || globalThis.fetch;
  const max = o.maxBytes || 8_000_000;
  const deadline = Date.now() + (o.timeoutMs || 20000);
  let url = raw;
  for (let hop = 0; hop < 6; hop++) {
    const c = await checkUrl(url, o.resolve);
    if (!c.ok) throw new Error(c.why);
    const r = await f(c.url.toString(), { redirect: "manual", headers: { "User-Agent": UA, Accept: "image/*,*/*;q=0.5" }, signal: AbortSignal.timeout(Math.max(1000, deadline - Date.now())) });
    if (r.status >= 300 && r.status < 400 && r.headers.get("location")) { url = new URL(r.headers.get("location")!, c.url).toString(); continue; }
    const len = Number(r.headers.get("content-length") || 0);
    if (len > max) throw new Error(`too large (${len} bytes)`);
    const buf = Buffer.from(await r.arrayBuffer());
    if (buf.length > max) throw new Error(`too large (${buf.length} bytes)`);
    return { status: r.status, url: c.url.toString(), type: (r.headers.get("content-type") || "").toLowerCase(), bytes: buf };
  }
  throw new Error("too many redirects");
}
async function readCapped(r: Response, max: number): Promise<string> {
  if (!r.body || typeof (r.body as any).getReader !== "function") return (await r.text()).slice(0, max);
  const reader = (r.body as ReadableStream<Uint8Array>).getReader();
  const chunks: Uint8Array[] = [];
  let n = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    n += value.length;
    if (n >= max) {
      await reader.cancel().catch(() => null);
      break;
    }
  }
  return new TextDecoder("utf-8", { fatal: false }).decode(Buffer.concat(chunks.map((c) => Buffer.from(c))));
}

// ---------------------------------------------------------------- search providers (result pages parsed here)
export function parseBrave(html: string): SearchHit[] {
  const out: SearchHit[] = [];
  const parts = html.split(/data-type="web"/).slice(1);
  for (const p of parts) {
    const href = p.match(/<a[^>]+href="(https?:\/\/[^"]+)"/)?.[1];
    if (!href || /search\.brave\.com/.test(href)) continue;
    const title = p.match(/search-snippet-title[^>]*title="([^"]*)"/)?.[1] || stripTags(p.match(/search-snippet-title[^>]*>([\s\S]*?)<\/div>/)?.[1] || "");
    const snip = p.match(/class="content[^"]*"[^>]*>([\s\S]*?)<\/div>/)?.[1] || "";
    out.push({ title: decodeEntities(title).trim(), url: decodeEntities(href), snippet: stripTags(snip).replace(/^[A-Z][a-z]+ \d{1,2}, \d{4} -\s*/, ""), source: "brave" });
  }
  return out;
}
function bingTarget(href: string): string {
  const h = decodeEntities(href);
  const u = h.match(/[?&]u=a1([^&]+)/)?.[1];
  if (u) {
    try {
      const t = Buffer.from(u.replace(/-/g, "+").replace(/_/g, "/"), "base64").toString("utf8");
      if (/^https?:\/\//.test(t)) return t;
    } catch {
      /* keep the original */
    }
  }
  return h;
}
export function parseBing(html: string): SearchHit[] {
  const out: SearchHit[] = [];
  for (const blk of html.split(/<li class="b_algo"/).slice(1)) {
    const a = blk.match(/<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/);
    if (!a) continue;
    const snip = blk.match(/<p[^>]*class="[^"]*b_lineclamp[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] || blk.match(/<div class="b_caption"[^>]*>[\s\S]*?<p[^>]*>([\s\S]*?)<\/p>/)?.[1] || "";
    const url = bingTarget(a[1]);
    if (!/^https?:\/\//.test(url) || /bing\.com\//.test(url)) continue;
    out.push({ title: stripTags(a[2]), url, snippet: stripTags(snip).replace(/^\d{1,2} \w+ \d{4}\s*·\s*/, ""), source: "bing" });
  }
  return out;
}
export function parseDdg(html: string): SearchHit[] {
  const out: SearchHit[] = [];
  for (const blk of html.split(/class="result results_links/).slice(1)) {
    const a = blk.match(/class="result__a"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/);
    if (!a) continue;
    let url = decodeEntities(a[1]);
    const uddg = url.match(/[?&]uddg=([^&]+)/)?.[1];
    if (uddg) url = decodeURIComponent(uddg);
    if (url.startsWith("//")) url = "https:" + url;
    const snip = blk.match(/class="result__snippet"[^>]*>([\s\S]*?)<\/a>/)?.[1] || "";
    if (/^https?:\/\//.test(url) && !/duckduckgo\.com\/y\.js/.test(url)) out.push({ title: stripTags(a[2]), url, snippet: stripTags(snip), source: "duckduckgo" });
  }
  return out;
}

export function parseSearx(json: string): SearchHit[] {
  try {
    const d = JSON.parse(json);
    return (Array.isArray(d?.results) ? d.results : [])
      .filter((x: any) => /^https?:\/\//.test(String(x?.url || "")))
      .map((x: any) => ({ title: stripTags(String(x.title || "")), url: String(x.url), snippet: stripTags(String(x.content || "")), source: "searxng" }));
  } catch {
    return [];
  }
}
export function parseDdgLite(html: string): SearchHit[] {
  const out: SearchHit[] = [];
  const rx = /<a[^>]+href="([^"]+)"[^>]*class=['"]result-link['"][^>]*>([\s\S]*?)<\/a>[\s\S]*?class=['"]result-snippet['"][^>]*>([\s\S]*?)<\/td>/g;
  for (let m; (m = rx.exec(html)); ) {
    let url = decodeEntities(m[1]);
    const uddg = url.match(/[?&]uddg=([^&]+)/)?.[1];
    if (uddg) url = decodeURIComponent(uddg);
    if (url.startsWith("//")) url = "https:" + url;
    if (/^https?:\/\//.test(url) && !/duckduckgo\.com\//.test(url)) out.push({ title: stripTags(m[2]), url, snippet: stripTags(m[3]), source: "duckduckgo" });
  }
  return out;
}

type Provider = { name: string; tier: "primary" | "backup"; url: (q: string, lang: string) => string; parse: (html: string) => SearchHit[]; accept?: string };
/** Free engines, no keys. Primaries are asked together; backups only when the primaries left too little (or are cooling down).
 *  Optional: CODER_SEARXNG_URLS = comma list of SearXNG instances with the JSON format enabled (e.g. self-hosted on free compute). */
export function providers(): Provider[] {
  const list: Provider[] = [
    { name: "brave", tier: "primary", url: (q) => `https://search.brave.com/search?q=${encodeURIComponent(q)}&source=web&safesearch=strict`, parse: parseBrave },
    { name: "bing", tier: "primary", url: (q) => `https://www.bing.com/search?q=${encodeURIComponent(q)}`, parse: parseBing },   // live 2026-12-20: with setlang/count/adlt Bing answered «لا توجد نتائج» to 11 of 30 Arabic queries; the plain query returned 10 hits on the same ones (adult hits are still dropped by adultHit)
    { name: "duckduckgo", tier: "primary", url: (q) => `https://html.duckduckgo.com/html/?q=${encodeURIComponent(q)}&kp=1`, parse: parseDdg },
    { name: "duckduckgo-lite", tier: "backup", url: (q) => `https://lite.duckduckgo.com/lite/?q=${encodeURIComponent(q)}&kp=1`, parse: parseDdgLite },
  ];
  (process.env.CODER_SEARXNG_URLS || "")
    .split(",")
    .map((x) => x.trim().replace(/\/+$/, ""))
    .filter((x) => /^https:\/\//.test(x))
    .slice(0, 3)
    .forEach((base, i) => list.push({ name: `searxng${i + 1}`, tier: "backup", url: (q, lang) => `${base}/search?q=${encodeURIComponent(q)}&format=json&language=${lang}&safesearch=2`, parse: parseSearx, accept: "application/json" }));
  return list;
}

// health: an engine that failed twice in a row (error, block page, captcha, off-topic answers) rests for a while (per server instance)
const health = new Map<string, { fails: number; until: number; ok: number }>();
const REST_MS = 10 * 60000;
function mark(name: string, good: boolean): void {
  const h = health.get(name) || { fails: 0, until: 0, ok: 0 };
  if (good) Object.assign(h, { fails: 0, until: 0, ok: Date.now() });
  else if (++h.fails >= 2) h.until = Date.now() + REST_MS * Math.min(4, h.fails - 1);
  health.set(name, h);
}
const resting = (name: string, now = Date.now()) => (health.get(name)?.until || 0) > now;
export function searchHealth(now = Date.now()): { name: string; tier: string; ok: boolean; restingUntil: number | null; lastOk: number | null }[] {
  const rows = providers().map((p) => ({ name: p.name, tier: p.tier, ok: !resting(p.name, now), restingUntil: resting(p.name, now) ? health.get(p.name)!.until : null, lastOk: health.get(p.name)?.ok || null }));
  rows.push({ name: "wikipedia", tier: "backup", ok: !resting("wikipedia", now), restingUntil: resting("wikipedia", now) ? health.get("wikipedia")!.until : null, lastOk: health.get("wikipedia")?.ok || null });
  return rows;
}
/** Tests. */
export function resetSearchHealth(): void {
  health.clear();
  nextSlot.clear();
}

async function wikipedia(q: string, lang: string, o: FetchOpts): Promise<SearchHit[]> {
  const l = /^[a-z]{2}$/.test(lang) ? lang : "en";
  const r = await safeGet(`https://${l}.wikipedia.org/w/api.php?action=query&list=search&srsearch=${encodeURIComponent(q)}&format=json&srlimit=8`, { ...o, accept: "application/json" });
  const d = JSON.parse(r.body);
  return (d?.query?.search || []).map((x: any) => ({ title: String(x.title), url: `https://${l}.wikipedia.org/wiki/${encodeURIComponent(String(x.title).replace(/ /g, "_"))}`, snippet: stripTags(String(x.snippet || "")), source: "wikipedia" }));
}

export function normUrl(u: string): string {
  try {
    const x = new URL(u);
    x.hash = "";
    for (const k of [...x.searchParams.keys()]) if (/^(utm_|fbclid|gclid|ref$|ref_src)/.test(k)) x.searchParams.delete(k);
    return `${x.hostname.replace(/^www\./, "")}${x.pathname.replace(/\/+$/, "")}${x.search}`.toLowerCase();
  } catch {
    return u;
  }
}

const langOf = (q: string) => (/[\u0600-\u06FF]/.test(q) ? "ar" : "en");

// a tiny per-provider spacing so parallel research queries do not trip a provider's rate limit (Brave answers 429 quickly)
const GAP_MS: Record<string, number> = { brave: 1200, bing: 400, duckduckgo: 700 };
const nextSlot = new Map<string, number>();
/** The gap before the next call to a provider: its base gap, longer by one base gap for each failure in a row (429 / captcha / empty answers), up to 7x. Live 2026-12-20: 30 queries in a row got Brave
 * answering 429 and DuckDuckGo a check page after about 8; a provider that is being refused is asked less often instead of being hammered until it rests. */
export function gapFor(name: string): number {
  return (GAP_MS[name] || 500) * (1 + Math.min(6, health.get(name)?.fails || 0));
}
async function spaced(name: string): Promise<void> {
  const now = Date.now();
  const at = Math.max(now, nextSlot.get(name) || 0);
  nextSlot.set(name, at + gapFor(name));
  if (at > now) await new Promise((r) => setTimeout(r, at - now));
}
/** Arabic spelling made comparable: no diacritics or tatweel, one alef, one yaa, one haa. Other text is only lower-cased. */
export function normAr(s: string): string {
  return String(s || "")
    .toLowerCase()
    .replace(/[\u064B-\u065F\u0670\u0640]/g, "")
    .replace(/[\u0622\u0623\u0625\u0671]/g, "\u0627")
    .replace(/\u0649/g, "\u064A")
    .replace(/\u0629/g, "\u0647");
}
/** A term and its form without the Arabic definite article / one-letter prefix («الذهب» also finds «ذهب» and «للذهب»), after normAr. */
export function termForms(t: string): string[] {
  const n = normAr(t);
  const bare = n.replace(/^(?:وال|بال|لل|كال|فال|ال)(?=[\u0600-\u06FF]{2,})/, "");
  return bare && bare !== n ? [n, bare] : [n];
}
/** The hits that mention at least two of the query's words (or all of them, for a one-word query). Arabic spelling variants count as the same word. */
export function matching(q: string, hits: SearchHit[]): SearchHit[] {
  const qt = terms(q).map((t) => t.replace(/[.()]/g, ""));
  if (!qt.length) return hits;
  return hits.filter((h) => {
    const t = normAr(`${h.title} ${h.snippet} ${h.url}`);
    return qt.filter((x) => x && termForms(x).some((f) => t.includes(f))).length >= Math.min(2, qt.length);
  });
}
export function relevance(q: string, hits: SearchHit[]): number {
  if (!hits.length || !terms(q).length) return hits.length ? 1 : 0;
  return matching(q, hits).length / hits.length;
}

/**
 * One query: all providers at once, each provider's list kept only if it is actually about the query (some engines answer automated
 * clients with generic results), merged round-robin by rank, de-duplicated. Wikipedia's API fills in when little is left. Never throws.
 */
// results kept for a while so the same question asked twice (or a research round repeating a sub-query) does not hit the engines again: live questions (prices, weather, news) 2 minutes,
// everything else 15. Only real network calls are kept (a caller-supplied fetchImpl, i.e. a test, is never cached).
const searchCache = new Map<string, { at: number; value: { hits: SearchHit[]; tried: string[] } }>();
const LIVE_WORDS = /(سعر|اليوم|الان|الآن|اخبار|أخبار|طقس|نتيجة|مباراة|today|price|rate|weather|news|score|latest|now)/i;
export function clearSearchCache(): void {
  searchCache.clear();
}
export async function webSearch(query: string, opts: FetchOpts & { limit?: number; lang?: string } = {}): Promise<{ hits: SearchHit[]; tried: string[] }> {
  const q0 = query.trim().slice(0, 300);
  const key = `${opts.lang || ""}|${opts.limit || 8}|${normAr(q0)}`;
  const kept = opts.fetchImpl ? undefined : searchCache.get(key);
  if (kept && Date.now() - kept.at < (LIVE_WORDS.test(q0) ? 120_000 : 900_000)) return { hits: kept.value.hits, tried: [...kept.value.tried, "cache"] };
  const out = await webSearchUncached(query, opts);
  if (!opts.fetchImpl && out.hits.length) {
    if (searchCache.size > 200) searchCache.delete(searchCache.keys().next().value as string);
    searchCache.set(key, { at: Date.now(), value: out });
  }
  return out;
}
async function webSearchUncached(query: string, opts: FetchOpts & { limit?: number; lang?: string } = {}): Promise<{ hits: SearchHit[]; tried: string[] }> {
  const q = query.trim().slice(0, 300);
  const lang = opts.lang || langOf(q);
  const limit = Math.max(1, Math.min(20, opts.limit || 8));
  const tried: string[] = [];
  // live 2026-12-12 (bot): «أحدث إصدار مستقر من بايثون 2026» -- duckduckgo gave 10 English hits at relevance 0.1-0.2 (the Arabic words are not in English pages), every list was dropped,
  // and Sham Pro answered from its old memory. The hits of a rejected list that DO match the query are kept aside and used when nothing better came back.
  const partial: SearchHit[] = [];
  // owner screenshot 2026-12-17: «سعر الذهب اليوم» came back as a Syrian dollar page and the model said 2026 was "the future". A price / rate / weather query
  // also asks the free live sources (markets.ts) in parallel; their numbers lead the results, with the source and the update time.
  const live: Promise<SearchHit[]> = import("@/lib/markets").then((m) => m.liveSearchHits(q, { fetchImpl: opts.fetchImpl as typeof fetch | undefined })).catch(() => []);
  const ask = (list: Provider[]) =>
    Promise.all(
      list.map(async (p) => {
        try {
          await spaced(p.name);
          const r = await safeGet(p.url(q, lang), { ...opts, timeoutMs: opts.timeoutMs || 9000, ...(p.accept ? { accept: p.accept } : {}) });
          const got = r.status === 200 ? p.parse(r.body) : [];
          const rel = relevance(q, got);
          tried.push(`${p.name}:${r.status}/${got.length}${got.length ? `@${rel.toFixed(1)}` : ""}`);
          mark(p.name, got.length > 0 && rel >= 0.3);
          if (rel < 0.3 && rel > 0) partial.push(...matching(q, got));
          return rel >= 0.3 ? got : [];
        } catch (e) {
          tried.push(`${p.name}:error(${String((e as Error)?.message || e).slice(0, 60)})`);
          mark(p.name, false);
          return [];
        }
      }),
    );
  const all = providers();
  const now = Date.now();
  const up = all.filter((p) => !resting(p.name, now));
  const primaries = up.filter((p) => p.tier === "primary");
  const backups = up.filter((p) => p.tier === "backup");
  for (const p of all) if (resting(p.name, now)) tried.push(`${p.name}:resting`);
  // every engine resting = try them all anyway (better a slow answer than none)
  const first = primaries.length ? primaries : backups.length ? backups : all;
  const lists = await ask(first);
  if (lists.flat().length < 3 && first !== all) {
    const rest = (first === primaries ? backups : []).filter((p) => !first.includes(p));
    if (rest.length) lists.push(...(await ask(rest)));
  }
  const seen = new Set<string>();
  const hits: SearchHit[] = [];
  const add = (h: SearchHit) => {
    const k = normUrl(h.url);
    if (!h.url || seen.has(k) || BLOCKED_TLD.test(safeHost(h.url)) || adultHit(h)) return;
    seen.add(k);
    hits.push(h);
  };
  (await live).forEach(add);
  for (let i = 0; i < 20; i++) for (const l of lists) if (l[i]) add(l[i]);
  if (hits.length < 3) partial.forEach(add);
  if (hits.length < 3) {
    try {
      const w = await wikipedia(q, lang, opts);
      w.forEach(add);
      mark("wikipedia", w.length > 0);
      tried.push("wikipedia");
    } catch {
      mark("wikipedia", false);
      tried.push("wikipedia:error");
    }
  }
  return { hits: hits.slice(0, limit), tried };
}
const safeHost = (u: string) => {
  try {
    return new URL(u).hostname;
  } catch {
    return "";
  }
};

// ---------------------------------------------------------------- readable extraction -> Markdown
export function htmlToMarkdown(html: string, base = ""): { title: string; markdown: string } {
  const title = stripTags(html.match(/<title[^>]*>([\s\S]*?)<\/title>/i)?.[1] || "") || stripTags(html.match(/<h1[^>]*>([\s\S]*?)<\/h1>/i)?.[1] || "");
  let h = html
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/<head\b[\s\S]*?<\/head>/i, "")
    .replace(/<(script|style|noscript|svg|iframe|template|canvas|form|button|select)\b[\s\S]*?<\/\1>/gi, "")
    .replace(/<(link|meta|input|source)\b("[^"]*"|'[^']*'|[^'">])*>/gi, "")
    .replace(/<(sup|span)[^>]*class="[^"]*(mw-editsection|reference)[^"]*"[\s\S]*?<\/\1>/gi, "");
  const pick = h.match(/<article\b[\s\S]*?<\/article>/i)?.[0] || h.match(/<main\b[\s\S]*?<\/main>/i)?.[0] || h.match(/<div[^>]+(?:id|class)="[^"]*(?:content|article|post|markdown|docs?-body|entry)[^"]*"[\s\S]*$/i)?.[0] || h.match(/<body\b[\s\S]*<\/body>/i)?.[0] || h;
  h = pick.replace(/<(nav|header|footer|aside)\b[\s\S]*?<\/\1>/gi, "");
  const abs = (u: string) => {
    try {
      return base ? new URL(decodeEntities(u), base).toString() : decodeEntities(u);
    } catch {
      return decodeEntities(u);
    }
  };
  h = h
    .replace(/<pre\b[^>]*>([\s\S]*?)<\/pre>/gi, (_m, c: string) => `\n\n\`\`\`\n${decodeEntities(c.replace(/<br\s*\/?>/gi, "\n").replace(/<[^>]+>/g, "")).replace(/\n+$/, "")}\n\`\`\`\n\n`)
    .replace(/<code\b[^>]*>([\s\S]*?)<\/code>/gi, (_m, c: string) => `\`${stripTags(c)}\``)
    .replace(/<h([1-6])\b[^>]*>([\s\S]*?)<\/h\1>/gi, (_m, n: string, c: string) => `\n\n${"#".repeat(Number(n))} ${stripTags(c)}\n\n`)
    .replace(/<a\b[^>]*href="([^"#][^"]*)"[^>]*>([\s\S]*?)<\/a>/gi, (_m, u: string, c: string) => {
      const t = stripTags(c);
      return t ? `[${t}](${abs(u)})` : "";
    })
    .replace(/<img\b[^>]*alt="([^"]+)"[^>]*>/gi, (_m, a: string) => `[image: ${decodeEntities(a)}]`)
    .replace(/<li\b[^>]*>/gi, "\n- ")
    .replace(/<\/(p|div|section|ul|ol|table|blockquote|li)>/gi, "\n\n")
    .replace(/<tr\b[^>]*>/gi, "\n| ")
    .replace(/<\/t[dh]>/gi, " | ")
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<(strong|b)\b[^>]*>([\s\S]*?)<\/\1>/gi, (_m, _t, c: string) => `**${stripTags(c)}**`);
  // keep fenced code as-is, clean the rest
  const segs = h.split(/(\n```[\s\S]*?\n```\n)/);
  const md = segs
    .map((sg, i) => (i % 2 ? sg : decodeEntities(sg.replace(/<[^>]+>/g, " ")).replace(/[ \t\f\v]+/g, " ").replace(/ *\n */g, "\n").replace(/\n{3,}/g, "\n\n")))
    .join("")
    .trim();
  return { title, markdown: md };
}

// robots.txt (the rules for «*»), kept an hour per host. An unreachable or missing file allows everything; a page the site disallows is not read.
const robotsCache = new Map<string, { at: number; rules: { allow: boolean; path: string }[] }>();
export function parseRobots(txt: string): { allow: boolean; path: string }[] {
  const rules: { allow: boolean; path: string }[] = [];
  let star = false;
  let inAgents = false;
  for (const raw of String(txt || "").split(/\r?\n/)) {
    const line = raw.replace(/#.*/, "").trim();
    const m = line.match(/^([A-Za-z-]+)\s*:\s*(.*)$/);
    if (!m) continue;
    const k = m[1].toLowerCase();
    const v = m[2].trim();
    if (k === "user-agent") {
      if (!inAgents) star = false;
      inAgents = true;
      if (v === "*") star = true;
    } else {
      inAgents = false;
      if (star && (k === "disallow" || k === "allow") && v) rules.push({ allow: k === "allow", path: v });
    }
  }
  return rules;
}
export function robotsAllow(rules: { allow: boolean; path: string }[], pathAndQuery: string): boolean {
  let best: { allow: boolean; len: number } | null = null;
  for (const r of rules) {
    const end = r.path.endsWith("$");
    const body = (end ? r.path.slice(0, -1) : r.path).replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
    if (new RegExp("^" + body + (end ? "$" : "")).test(pathAndQuery) && (!best || r.path.length > best.len || (r.path.length === best.len && r.allow))) best = { allow: r.allow, len: r.path.length };
  }
  return best ? best.allow : true;
}
async function robotsOk(url: string, o: FetchOpts): Promise<boolean> {
  try {
    const u = new URL(url);
    const hit = robotsCache.get(u.origin);
    let rules = hit && Date.now() - hit.at < 3_600_000 ? hit.rules : undefined;
    if (!rules) {
      rules = [];
      try {
        const r = await safeGet(`${u.origin}/robots.txt`, { ...o, timeoutMs: 4000, accept: "text/plain,*/*;q=0.5" });
        if (r.status === 200 && /text|plain/.test(r.type || "text/plain")) rules = parseRobots(r.body.slice(0, 200_000));
      } catch {
        rules = [];
      }
      robotsCache.set(u.origin, { at: Date.now(), rules });
    }
    return robotsAllow(rules, u.pathname + u.search);
  } catch {
    return true;
  }
}
export function clearRobotsCache(): void {
  robotsCache.clear();
}
export async function fetchPage(url: string, opts: FetchOpts & { maxChars?: number; ignoreRobots?: boolean } = {}): Promise<{ ok: boolean; url: string; title: string; markdown: string; error?: string }> {
  const max = Math.max(1000, Math.min(60000, opts.maxChars || 20000));
  try {
    if (!opts.ignoreRobots && !(await robotsOk(url, opts))) return { ok: false, url, title: "", markdown: "", error: "disallowed by robots.txt" };
    const r = await safeGet(url, opts);
    if (r.status >= 400) return { ok: false, url: r.url, title: "", markdown: "", error: `HTTP ${r.status}` };
    if (/pdf|octet-stream|image\/|video\/|audio\/|zip/.test(r.type)) return { ok: false, url: r.url, title: "", markdown: "", error: `unsupported content type ${r.type}` };
    if (/json|text\/plain|markdown|x-yaml|javascript|typescript|csv/.test(r.type) || !/<html|<body|<div|<p[\s>]/i.test(r.body.slice(0, 5000))) {
      return { ok: true, url: r.url, title: "", markdown: r.body.slice(0, max) };
    }
    const { title, markdown } = htmlToMarkdown(r.body, r.url);
    return { ok: true, url: r.url, title, markdown: markdown.slice(0, max) };
  } catch (e) {
    return { ok: false, url, title: "", markdown: "", error: String((e as Error)?.message || e).slice(0, 200) };
  }
}

// ---------------------------------------------------------------- deep research
/** Keep every user term for deep-research matching; no stop-word or token-length exclusions. */
export const terms = (s: string) => [...new Set(String(s || "").toLowerCase().split(/[^\p{L}\p{N}_.+#-]+/u).filter(Boolean))];

/** Query variants when the model gave none: the question, a docs-oriented one, a recent one, a comparison/problem one. */
export function planQueries(question: string, given: string[] = [], now = new Date()): string[] {
  const q = question.trim().replace(/\s+/g, " ").slice(0, 200);
  const key = terms(q).slice(0, 6).join(" ");
  const out = [...given.map((x) => String(x).trim()).filter(Boolean)];
  if (!out.length) {
    out.push(q);
    if (key && key !== q.toLowerCase()) out.push(key);
    out.push(`${key || q} documentation`);
    out.push(`${key || q} ${now.getUTCFullYear()}`);
    if (/ vs |versus|compare|مقارنة|أفضل|best/i.test(q)) out.push(`${key} comparison benchmark`);
    else out.push(`${key || q} problems issues`);
  }
  return [...new Set(out.map((x) => x.slice(0, 200)))].slice(0, 8);
}

export function passages(markdown: string, qTerms: string[], n = 3): { text: string; score: number }[] {
  const linkShare = (p: string) => (p.match(/\[[^\]]*\]\([^)]*\)/g) || []).join("").length / Math.max(1, p.length);
  const paras = markdown
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter((p) => p.length > 60 && p.length < 2500 && linkShare(p) < 0.6 && !/(rel=|data-[a-z-]+=|class=|style=)"/.test(p));
  const df = new Map<string, number>();
  for (const p of paras) for (const t of new Set(terms(p))) df.set(t, (df.get(t) || 0) + 1);
  const scored = paras.map((p) => {
    const pt = terms(p);
    let s = 0;
    for (const t of qTerms) if (pt.includes(t)) s += Math.log(1 + paras.length / (1 + (df.get(t) || 0)));
    if (/```/.test(p)) s *= 1.1;
    return { text: p.slice(0, 900), score: s / Math.sqrt(1 + pt.length / 60) };
  });
  return scored.filter((x) => x.score > 0).sort((a, b) => b.score - a.score).slice(0, n);
}

const GOOD_DOMAINS = /(^|\.)(github\.com|docs\.|developer\.|mozilla\.org|wikipedia\.org|stackoverflow\.com|readthedocs\.io|python\.org|nodejs\.org|nextjs\.org|react\.dev|vercel\.com|microsoft\.com|google\.com|arxiv\.org|w3\.org|ietf\.org|npmjs\.com|pypi\.org)/i;
const WEAK_DOMAINS = /(pinterest|facebook|instagram|tiktok|quora|medium\.com\/tag|linkedin\.com\/posts)/i;

export type ResearchSource = { n: number; title: string; url: string; snippet: string; passages: string[]; ok: boolean; foundBy: number };
export async function deepResearch(
  question: string,
  opts: FetchOpts & { queries?: string[]; maxSources?: number; deadlineMs?: number } = {},
): Promise<{ question: string; queries: string[]; sources: ResearchSource[]; corroborated: { term: string; sources: number[] }[]; tried: string[] }> {
  const t0 = Date.now();
  const deadline = opts.deadlineMs || 28000;
  const left = () => deadline - (Date.now() - t0);
  const queries = planQueries(question, opts.queries);
  const qTerms = terms(question);
  const tried: string[] = [];
  const pool = new Map<string, { hit: SearchHit; count: number; rank: number }>();
  const results = await Promise.all(queries.map((q) => webSearch(q, { ...opts, limit: 10, timeoutMs: Math.min(9000, left()) }).catch(() => ({ hits: [], tried: ["error"] }))));
  results.forEach((r, qi) => {
    tried.push(`q${qi + 1}[${r.tried.join(",")}]`);
    r.hits.forEach((h, i) => {
      const k = normUrl(h.url);
      const cur = pool.get(k);
      if (cur) {
        cur.count++;
        cur.rank = Math.min(cur.rank, i);
      } else pool.set(k, { hit: h, count: 1, rank: i });
    });
  });
  const ranked = [...pool.values()]
    .map((x) => {
      const host = safeHost(x.hit.url);
      const rel = terms(`${x.hit.title} ${x.hit.snippet}`).filter((t) => qTerms.includes(t)).length;
      let path = "/";
      try {
        path = new URL(x.hit.url).pathname;
      } catch {
        /* keep "/" */
      }
      const thin = path === "/" || /\/(login|signin|signup|register|account|cart)\b/i.test(path);
      return { ...x, score: x.count * 1.5 + rel * 2.5 - x.rank * 0.3 + (GOOD_DOMAINS.test(host) ? 2 : 0) - (WEAK_DOMAINS.test(host) ? 4 : 0) - (thin ? 5 : 0) - (rel === 0 ? 4 : 0) };
    })
    .sort((a, b) => b.score - a.score);
  // at most 2 sources per site: breadth over depth
  const perHost = new Map<string, number>();
  const chosen = ranked.filter((x) => {
    const h = safeHost(x.hit.url).replace(/^www\./, "");
    const c = perHost.get(h) || 0;
    if (c >= 2) return false;
    perHost.set(h, c + 1);
    return true;
  }).slice(0, Math.max(3, Math.min(16, opts.maxSources || 10)));
  const pages = await Promise.all(chosen.map((x) => (left() > 3000 ? fetchPage(x.hit.url, { ...opts, timeoutMs: Math.min(12000, left() - 1500), maxChars: 40000 }) : Promise.resolve({ ok: false, url: x.hit.url, title: "", markdown: "", error: "deadline" }))));
  const sources: ResearchSource[] = chosen.map((x, i) => {
    const p = pages[i];
    const ps = p.ok ? passages(p.markdown, qTerms, 3).map((y) => y.text) : [];
    return { n: i + 1, title: p.title || x.hit.title, url: x.hit.url, snippet: x.hit.snippet, passages: ps, ok: p.ok && ps.length > 0, foundBy: x.count };
  });
  // which question terms several sources agree on (a cheap corroboration signal for the model)
  const corroborated = qTerms
    .map((t) => ({ term: t, sources: sources.filter((s) => s.passages.some((p) => p.toLowerCase().includes(t))).map((s) => s.n) }))
    .filter((x) => x.sources.length >= 2)
    .slice(0, 12);
  return { question, queries, sources, corroborated, tried };
}

export function formatResearch(r: Awaited<ReturnType<typeof deepResearch>>, maxChars = 24000): string {
  const lines: string[] = [
    `Deep research for: ${r.question}`,
    `Queries: ${r.queries.map((q) => `"${q}"`).join(" · ")}`,
    `Sources read: ${r.sources.filter((s) => s.ok).length}/${r.sources.length}`,
    "",
    "Write the answer from these sources only. Cite every claim as [n]. Compare where sources disagree, say which is newer/more authoritative, and say what remains uncertain.",
    "",
  ];
  for (const s of r.sources) {
    lines.push(`[${s.n}] ${s.title} — ${s.url}${s.foundBy > 1 ? ` (found by ${s.foundBy} queries)` : ""}`);
    if (s.passages.length) for (const p of s.passages) lines.push(`  > ${p.replace(/\n+/g, " ")}`);
    else if (s.snippet) lines.push(`  (not readable; search snippet) ${s.snippet}`);
    lines.push("");
  }
  if (r.corroborated.length) lines.push(`Corroboration: ${r.corroborated.map((c) => `${c.term}: [${c.sources.join("][")}]`).join(" · ")}`);
  const out = lines.join("\n");
  return out.length > maxChars ? out.slice(0, maxChars) + "\n…(truncated)" : out;
}

export function formatSearch(q: string, r: { hits: SearchHit[]; tried: string[] }): string {
  if (!r.hits.length)
    return `No results for "${q}" (tried ${r.tried.join(", ")}). Try other words (for an Arabic question, also the English name of the thing), or fetch_page a known URL. ` +
      "Do not answer from memory as if this search had found it, and do not cite a source that is not in a tool result.";
  return [`Results for "${q}":`, ...r.hits.map((h, i) => `${i + 1}. ${h.title}\n   ${h.url}\n   ${h.snippet.slice(0, 300)}`)].join("\n");
}
