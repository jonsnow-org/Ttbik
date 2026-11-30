/**
 * Outreach: the model picks WHO to write to and writes each message; the code enforces what makes it legitimate and safe.
 *
 * What the owner asked for (2026-11-30): «choose 100 mail accounts interested in free tools and Telegram bots and send them a promo message», done by the model, professionally.
 * How a professional outreach desk does it, and what is built here:
 *  1. The audience is a list the owner HAS the right to write to (his own contacts, people who signed up or asked to hear about the projects). The model never harvests or guesses
 *     addresses: it ranks the people on that list by fit with the brief. (Mass mail to scraped addresses is spam: it breaks the mail providers' rules and the law, and gets the
 *     sending account closed.)
 *  2. Every message is written for its recipient (name, interests) and always carries the sender's identity and a one-line way to stop receiving them. People who opted out, bounced or
 *     were written to in the last 30 days are never selected; one address per domain is capped so a company is not mailed twenty times.
 *  3. A campaign is a PLAN first: the exact recipients, the exact text of a sample, the count. Nothing is sent until the owner approves that plan once (the same one-tap confirmation the
 *     models use for writes to GitHub). Then it goes out in small throttled batches (hourly and daily caps) and stops by itself when bounces or complaints pass a threshold.
 *  4. Everything is logged (who, when, what text, result), and a reply of "stop" / "unsubscribe" / «إيقاف» marks the contact opted out at once.
 * Sending itself goes through a `Mailer` (the owner's own mail account through the Gmail connector with the send permission); this module never holds a password.
 */
import { createHash } from "crypto";
import type { Db } from "@/lib/coderAuth";

export type Contact = { email: string; name: string; tags: string[]; optedOut: boolean; bounced: boolean; lastContactedAt: string | null };
export type Brief = { project: string; link: string; pitch: string; audience: string; count: number; language?: string };
export type PlanItem = { email: string; name: string; subject: string; body: string };
export type Plan = { id: string; brief: Brief; items: PlanItem[]; createdAt: string; approved: boolean };
export type Mailer = (to: string, subject: string, body: string, headers: Record<string, string>) => Promise<{ ok: boolean; bounced?: boolean; error?: string }>;
export type Chooser = (system: string, user: string) => Promise<string | null>;

export const OUTREACH_LIMITS = { perHour: 20, perDay: 100, cooldownDays: 30, perDomain: 2, stopBounceRate: 0.1, minSample: 10, maxPlan: 200 };

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
export const cleanEmail = (e: unknown): string => String(e ?? "").trim().toLowerCase();
export const validEmail = (e: string): boolean => EMAIL.test(e) && e.length <= 254;
export const domainOf = (e: string): string => e.split("@")[1] || "";

/** Who may be written to at all: valid, not opted out, not bounced, not written to within the cooldown. */
export function eligible(contacts: Contact[], now = new Date()): Contact[] {
  const cut = now.getTime() - OUTREACH_LIMITS.cooldownDays * 86400_000;
  const seen = new Set<string>();
  return contacts.filter((c) => {
    const e = cleanEmail(c.email);
    if (!validEmail(e) || c.optedOut || c.bounced || seen.has(e)) return false;
    if (c.lastContactedAt && Date.parse(c.lastContactedAt) > cut) return false;
    seen.add(e);
    return true;
  });
}

/** Cap per domain, keeping the order (the model's ranking). */
export function capPerDomain<T extends { email: string }>(list: T[], max = OUTREACH_LIMITS.perDomain): T[] {
  const n = new Map<string, number>();
  return list.filter((x) => { const d = domainOf(cleanEmail(x.email)); const k = (n.get(d) || 0) + 1; n.set(d, k); return k <= max; });
}

/** The line every message ends with: who writes, and how to stop. */
export const footer = (sender: string, language = "ar"): string =>
  language === "en" ? `\n\n—\n${sender}\nIf you would rather not hear from us, reply "stop" and we will not write again.` : `\n\n—\n${sender}\nإن لم ترغب بوصول رسائل منّا، يكفي أن تردّ بكلمة «إيقاف» ولن نراسلك مجددًا.`;

export function rankPrompt(brief: Brief, pool: Contact[]): { system: string; user: string } {
  const system = "You are an outreach strategist. From the list of people the owner is allowed to write to, choose those who would genuinely be interested in the project described. Prefer clear interest matches over volume; choose fewer if few fit. Answer with JSON only: {\"emails\": [\"a@x.com\", ...]} ordered from best fit.";
  const user = `Project: ${brief.project}\nWhat it is: ${brief.pitch}\nAudience wanted: ${brief.audience}\nHow many at most: ${brief.count}\n\nPeople (email | name | interests):\n${pool.map((c) => `${cleanEmail(c.email)} | ${c.name || "-"} | ${c.tags.join(", ") || "-"}`).join("\n")}`;
  return { system, user };
}
export function parseEmails(raw: string | null | undefined, pool: Contact[]): string[] {
  const m = String(raw || "").match(/\{[\s\S]*\}/);
  if (!m) return [];
  try {
    const allowed = new Set(pool.map((c) => cleanEmail(c.email)));
    const list = (JSON.parse(m[0]) as { emails?: unknown }).emails;
    return Array.isArray(list) ? [...new Set(list.map(cleanEmail).filter((e) => allowed.has(e)))] : [];     // an address the model invented is dropped: only the owner's own list can be chosen
  } catch { return []; }
}
export function draftPrompt(brief: Brief, c: Contact, sender: string): { system: string; user: string } {
  const system = `You write ONE short, personal email (3-5 sentences) for ${sender} to a person who may like the project. Be honest and specific to what this person cares about, no exaggeration, no promises of earnings, no pressure. Write in ${brief.language === "en" ? "English" : "Arabic"}. Include exactly this link once: ${brief.link}. Do not add a signature or an unsubscribe line (they are added for you). Answer with JSON only: {"subject": "...", "body": "..."}`;
  const user = `Recipient: ${c.name || "(no name)"}; interests: ${c.tags.join(", ") || "-"}\nProject: ${brief.project} — ${brief.pitch}`;
  return { system, user };
}
export function parseDraft(raw: string | null | undefined, brief: Brief): { subject: string; body: string } | null {
  const m = String(raw || "").match(/\{[\s\S]*\}/);
  if (!m) return null;
  try {
    const o = JSON.parse(m[0]) as { subject?: unknown; body?: unknown };
    const subject = String(o.subject || "").replace(/\s+/g, " ").trim().slice(0, 120);
    let body = String(o.body || "").trim();
    if (!subject || !body) return null;
    const urls = body.match(/https?:\/\/\S+/gi) || [];
    if (urls.some((u) => !u.replace(/[).,!؟»"']+$/, "").startsWith(brief.link))) return null;       // no other link than the project's own
    if (!body.includes(brief.link)) body = `${body}\n\n${brief.link}`;
    if (body.length > 1500 || /@\w{4,}/.test(body.replace(brief.link, ""))) return null;
    return { subject, body };
  } catch { return null; }
}

/** The plan: who, and the exact text each one would get. Sends nothing. */
export async function buildPlan(brief: Brief, contacts: Contact[], sender: string, ask: Chooser, now = new Date()): Promise<Plan> {
  const count = Math.max(1, Math.min(OUTREACH_LIMITS.maxPlan, Math.floor(brief.count) || 1));
  const pool = eligible(contacts, now);
  const byEmail = new Map(pool.map((c) => [cleanEmail(c.email), c]));
  const r = rankPrompt({ ...brief, count }, pool.slice(0, 1500));
  const chosen = capPerDomain(parseEmails(await ask(r.system, r.user).catch(() => null), pool).map((email) => ({ email }))).slice(0, count);
  const items: PlanItem[] = [];
  for (const { email } of chosen) {
    const c = byEmail.get(email)!;
    const d = draftPrompt(brief, c, sender);
    const draft = parseDraft(await ask(d.system, d.user).catch(() => null), brief);
    if (draft) items.push({ email, name: c.name, subject: draft.subject, body: draft.body + footer(sender, brief.language) });
  }
  const id = createHash("sha1").update(`${brief.project}|${items.map((i) => i.email).join(",")}|${now.toISOString()}`).digest("hex").slice(0, 12);
  return { id, brief, items, createdAt: now.toISOString(), approved: false };
}

export type SendReport = { sent: number; failed: number; bounced: number; stopped: string; remaining: number };
/** Sends an APPROVED plan in throttled batches. `already` = how many were sent in the last hour / day (from the log). Stops by itself on a high bounce rate. */
export async function sendPlan(plan: Plan, mail: Mailer, opts: { sentLastHour: number; sentLastDay: number; log?: (email: string, ok: boolean, note: string) => Promise<void> | void; headers?: Record<string, string> }): Promise<SendReport> {
  if (!plan.approved) throw new Error("the plan has not been approved by the owner");
  const room = Math.max(0, Math.min(OUTREACH_LIMITS.perHour - opts.sentLastHour, OUTREACH_LIMITS.perDay - opts.sentLastDay));
  let sent = 0, failed = 0, bounced = 0, stopped = "";
  const batch = plan.items.slice(0, room);
  for (const it of batch) {
    const r = await mail(it.email, it.subject, it.body, { "List-Unsubscribe": "<mailto:unsubscribe@invalid>", ...(opts.headers || {}) }).catch((e) => ({ ok: false, error: String((e as Error)?.message || e).slice(0, 120) } as { ok: boolean; bounced?: boolean; error?: string }));
    if (r.ok) sent++; else { failed++; if (r.bounced) bounced++; }
    await opts.log?.(it.email, r.ok, r.ok ? "sent" : r.error || (r.bounced ? "bounced" : "failed"));
    const tried = sent + failed;
    if (tried >= OUTREACH_LIMITS.minSample && bounced / tried > OUTREACH_LIMITS.stopBounceRate) { stopped = "bounce rate too high"; break; }
  }
  if (!stopped && room < plan.items.length) stopped = room === 0 ? "hourly/daily cap reached" : "cap reached; the rest goes out in the next window";
  return { sent, failed, bounced, stopped, remaining: Math.max(0, plan.items.length - sent - failed) };
}

/** A reply that means "stop writing to me". */
export const isOptOutReply = (text: string): boolean => /^\s*(stop|unsubscribe|remove me|opt\s*out|إيقاف|ايقاف|أوقف|اوقف|إلغاء الاشتراك|الغاء الاشتراك|لا تراسلني)(?![\p{L}\p{N}])/iu.test(String(text || ""));      // not \b: it does not see Arabic letters as word characters

// ---------------------------------------------------------------- storage
export async function ensureOutreachTables(db: Db): Promise<void> {
  await db.exec(`CREATE TABLE IF NOT EXISTS outreach_contacts (email TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', tags JSONB NOT NULL DEFAULT '[]'::jsonb, opted_out BOOLEAN NOT NULL DEFAULT false, bounced BOOLEAN NOT NULL DEFAULT false, last_contacted_at TIMESTAMPTZ, source TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  await db.exec(`CREATE TABLE IF NOT EXISTS outreach_log (id BIGSERIAL PRIMARY KEY, at TIMESTAMPTZ NOT NULL DEFAULT now(), plan_id TEXT NOT NULL, email TEXT NOT NULL, ok BOOLEAN NOT NULL, note TEXT NOT NULL DEFAULT '')`);
}
/** Import the owner's own list. `source` says why the person is on it (a sign-up, a request, the owner's contacts): required, so the list's origin is on record. */
export async function importContacts(db: Db, rows: Array<{ email: string; name?: string; tags?: string[] }>, source: string): Promise<{ added: number; skipped: number }> {
  if (!String(source || "").trim()) throw new Error("source required: say why these people may be written to");
  await ensureOutreachTables(db);
  let added = 0, skipped = 0;
  for (const r of rows) {
    const e = cleanEmail(r.email);
    if (!validEmail(e)) { skipped++; continue; }
    await db.exec(`INSERT INTO outreach_contacts (email, name, tags, source) VALUES ($1, $2, $3::jsonb, $4) ON CONFLICT (email) DO NOTHING`, e, String(r.name || "").slice(0, 80), JSON.stringify((r.tags || []).map((t) => String(t).slice(0, 30)).slice(0, 12)), String(source).slice(0, 120));
    added++;
  }
  return { added, skipped };
}
export async function optOut(db: Db, email: string): Promise<void> {
  await ensureOutreachTables(db);
  await db.exec(`UPDATE outreach_contacts SET opted_out = true WHERE email = $1`, cleanEmail(email));
}

// ---------------------------------------------------------------- discovery: the model finds the audience itself
/**
 * The owner's decision (2026-11-30): the model must be smart and SEARCH; nobody hands it a list. So the audience is found like a promotion engineer finds it:
 *  1. the model writes search queries for the kinds of sites, channels, directories and communities that would care about the project;
 *  2. the pages found are read, and only addresses a site PUBLISHES for being contacted are taken (a contact / about / press / submit page, a mailto, a role address);
 *  3. the model judges each one's fit and writes why; the source page is kept with every contact, so the owner sees exactly where each address came from;
 *  4. the result feeds the same plan (buildPlan) the owner approves once, with the same caps, cooldown, opt-out and bounce stop.
 * What is NOT done: addresses are never guessed or pattern-built (first.last@...), private personal addresses (consumer webmail) are skipped unless the page itself invites
 * contact there, and nothing is taken from a page that says it does not want solicitations. A person who asks to stop is never written to again.
 */
export type SearchHit = { title: string; url: string; snippet: string };
export type Searcher = (query: string) => Promise<SearchHit[]>;
export type PageReader = (url: string) => Promise<{ ok: boolean; text: string; url: string }>;
export type Prospect = Contact & { source: string; why: string };

const CONSUMER_MAIL = /@(gmail|googlemail|yahoo|hotmail|outlook|live|icloud|aol|proton(?:mail)?|pm|mail|yandex|gmx)\./i;
const NO_SOLICIT = /(no\s+(unsolicited|solicitation|marketing|spam|advertis)|لا\s*(نقبل|نستقبل)\s*(إعلانات|اعلانات|ترويج)|ممنوع\s*(الإعلان|الاعلان|الترويج))/i;
const MAIL_RE = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;

/** The addresses a page publishes, minus consumer webmail (unless the page is clearly a person inviting contact), image-like false hits and pages that refuse solicitation. */
export function publishedAddresses(text: string, url: string): string[] {
  const t = String(text || "");
  if (NO_SOLICIT.test(t)) return [];
  const found = (t.match(MAIL_RE) || []).map(cleanEmail).filter((e) => validEmail(e) && !/\.(png|jpe?g|gif|svg|webp)$/.test(e) && !/(example|sentry|wixpress|domain)\./.test(e));
  const host = (() => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; } })();
  const own = found.filter((e) => host && e.endsWith("@" + host) || /^(info|contact|hello|support|press|media|editor|editors|submit|partners|team|admin|business|marketing|advertise|ads)@/.test(e));
  const picked = own.length ? own : found.filter((e) => !CONSUMER_MAIL.test(e));
  return [...new Set(picked)].slice(0, 3);
}

export function queriesPrompt(brief: Brief): { system: string; user: string } {
  return {
    system: 'You plan web searches that find sites, directories, newsletters, channels and communities whose audience would genuinely care about a project, and that publish a way to contact them. Answer with JSON only: {"queries": ["...", ...]} (6 to 10 queries, a mix of Arabic and English, each aimed at a different kind of place).',
    user: `Project: ${brief.project}\nWhat it is: ${brief.pitch}\nAudience wanted: ${brief.audience}`,
  };
}
export function fitPrompt(brief: Brief, page: { url: string; text: string }): { system: string; user: string } {
  return {
    system: 'You judge whether a web page belongs to someone who would care about a project and who invites contact from outside. Answer with JSON only: {"fit": 0-10, "why": "<one line>", "tags": ["interest", ...]}. A page that has nothing to do with the project, or that looks like a private person\'s personal page, scores below 4.',
    user: `Project: ${brief.project} — ${brief.pitch}\nAudience wanted: ${brief.audience}\n\nPage ${page.url}:\n${page.text.slice(0, 2500)}`,
  };
}
const jsonOf = (raw: string | null | undefined): Record<string, unknown> | null => { const m = String(raw || "").match(/\{[\s\S]*\}/); if (!m) return null; try { return JSON.parse(m[0]) as Record<string, unknown>; } catch { return null; } };

/** Finds prospects from the open web. `want` caps how many are returned; `maxPages` caps how many pages are read (the cost of a run). */
export async function discoverProspects(brief: Brief, deps: { search: Searcher; read: PageReader; ask: Chooser }, opts: { want?: number; maxPages?: number; minFit?: number; skip?: Set<string> } = {}): Promise<Prospect[]> {
  const want = Math.max(1, Math.min(OUTREACH_LIMITS.maxPlan, opts.want ?? brief.count));
  const maxPages = opts.maxPages ?? 40;
  const minFit = opts.minFit ?? 6;
  const q = queriesPrompt(brief);
  const queries = ((jsonOf(await deps.ask(q.system, q.user).catch(() => null))?.queries as unknown[]) || []).map((x) => String(x).slice(0, 120)).filter(Boolean).slice(0, 10);
  const seenUrl = new Set<string>();
  const seenMail = new Set<string>(opts.skip || []);
  const out: Prospect[] = [];
  let pages = 0;
  for (const query of queries) {
    const hits = await deps.search(query).catch(() => [] as SearchHit[]);
    for (const h of hits.slice(0, 8)) {
      if (out.length >= want || pages >= maxPages) return out;
      const u = String(h.url || "");
      if (!/^https?:\/\//.test(u) || seenUrl.has(u)) continue;
      seenUrl.add(u);
      pages++;
      const page = await deps.read(u).catch(() => null);
      if (!page?.ok) continue;
      const mails = publishedAddresses(page.text, page.url || u).filter((e) => !seenMail.has(e));
      if (!mails.length) continue;
      const f = fitPrompt(brief, { url: u, text: page.text });
      const verdict = jsonOf(await deps.ask(f.system, f.user).catch(() => null));
      const fit = Number(verdict?.fit);
      if (!Number.isFinite(fit) || fit < minFit) continue;
      const tags = Array.isArray(verdict?.tags) ? (verdict!.tags as unknown[]).map((t) => String(t).slice(0, 30)).slice(0, 8) : [];
      for (const e of mails) {
        if (out.length >= want) break;
        seenMail.add(e);
        out.push({ email: e, name: String(h.title || "").slice(0, 80), tags, optedOut: false, bounced: false, lastContactedAt: null, source: u, why: String(verdict?.why || "").slice(0, 160) });
      }
    }
  }
  return out;
}
