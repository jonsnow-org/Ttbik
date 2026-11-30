/**
 * The `outreach` tool both Nova and Sham Pro can call (owner 2026-11-30: the model searches for its own audience; nobody supplies a list).
 * Two steps, so the owner always approves what leaves:
 *   prepare — the model searches the open web, reads the pages, keeps only published contact addresses it judges a fit, drafts each message, and stores the PLAN.
 *             Sends nothing; returns the plan in full (who, where the address came from, why, the exact text).
 *   send    — a write (the host asks the owner to confirm it, summarising the plan): sends the stored plan from the owner's own Gmail, within the caps
 *             (per hour / day / domain, 30-day cooldown, opt-out, bounce stop in src/lib/outreach.ts).
 * Model-neutral plumbing only: each model passes its OWN `ask` (its own Studio) and its own web helpers.
 */
import { prismaDb, coderChatKey, type Db } from "@/lib/coderAuth";
import { buildPlan, discoverProspects, ensureOutreachTables, importContacts, sendPlan, validEmail, OUTREACH_LIMITS, type Brief, type Chooser, type Contact, type Plan, type SearchHit } from "@/lib/outreach";
import { gmailMailer } from "@/lib/outreachMail";
import { connectorToken } from "@/lib/coderConnectors";

export type OutreachDeps = {
  chatId: number;
  db?: Db;
  ask: Chooser;
  search: (q: string) => Promise<SearchHit[]>;
  read: (url: string) => Promise<{ ok: boolean; text: string; url: string }>;
  fetchImpl?: typeof fetch;
};

export const OUTREACH_TOOL_DESC = "Write to people who would genuinely want a project (owner's own Gmail). action=prepare: YOU search the web for the audience, read the pages, keep only published contact addresses that fit, draft each message, and store a plan (nothing is sent). action=send with plan_id: after the owner confirms, sends that plan within the caps. Never invent or guess an address.";

const ensurePlans = (db: Db) => db.exec(`CREATE TABLE IF NOT EXISTS outreach_plans (id TEXT PRIMARY KEY, chat_key TEXT NOT NULL, plan JSONB NOT NULL, sent BOOLEAN NOT NULL DEFAULT false, created_at TIMESTAMPTZ NOT NULL DEFAULT now())`);

const briefOf = (a: Record<string, unknown>): Brief | null => {
  const project = String(a.project || "").trim().slice(0, 120), pitch = String(a.pitch || "").trim().slice(0, 600);
  if (!project || !pitch) return null;
  return { project, link: String(a.link || "").slice(0, 300), pitch, audience: String(a.audience || "people who would find it useful").slice(0, 300), count: Math.max(1, Math.min(OUTREACH_LIMITS.maxPlan, Math.floor(Number(a.count) || 20))), language: a.language ? String(a.language).slice(0, 8) : undefined };
};

/** The address the mail goes out from (the linked Gmail account), or "" if Gmail is not linked. */
async function senderOf(chatId: number, f: typeof fetch): Promise<string> {
  const t = await connectorToken(chatId, "gmail", undefined, f).catch(() => null);
  if (!t) return "";
  const r = await f("https://openidconnect.googleapis.com/v1/userinfo", { headers: { Authorization: `Bearer ${t.access}` }, signal: AbortSignal.timeout(8000) }).catch(() => null);
  const d = r && r.ok ? await r.json().catch(() => null) : null;
  return String(d?.email || "");
}

export const showPlan = (p: Plan): string =>
  `Plan ${p.id} — ${p.items.length} message(s) for «${p.brief.project}» (nothing sent yet):\n` +
  p.items.slice(0, 40).map((i, n) => `${n + 1}. ${i.email}${i.name ? ` (${i.name})` : ""}\n   ${i.subject}\n   ${i.body.replace(/\s+/g, " ").slice(0, 220)}`).join("\n") +
  `\nCaps: ${OUTREACH_LIMITS.perHour}/hour, ${OUTREACH_LIMITS.perDay}/day, ${OUTREACH_LIMITS.perDomain} per domain, ${OUTREACH_LIMITS.cooldownDays}-day cooldown; people who ask to stop are never written to again. To send, call outreach with action=send and plan_id=${p.id} (the owner confirms).`;

/** What the owner is asked to confirm before `send` runs (the host's confirm card shows this). */
export async function outreachConfirmSummary(a: Record<string, unknown>, db: Db = prismaDb): Promise<string> {
  if (String(a.action) !== "send") return "";
  await ensurePlans(db);
  const row = (await db.query<{ plan: Plan }>(`SELECT plan FROM outreach_plans WHERE id = $1`, String(a.plan_id || "")).catch(() => []))[0];
  return row ? showPlan(row.plan) : `no stored plan ${String(a.plan_id || "")}`;
}

export async function outreachDo(a: Record<string, unknown>, d: OutreachDeps): Promise<string> {
  const db = d.db || prismaDb, f = d.fetchImpl || globalThis.fetch, key = coderChatKey(d.chatId);
  await ensureOutreachTables(db); await ensurePlans(db);
  const from = await senderOf(d.chatId, f);
  if (!from) return "error: Gmail is not linked. Ask the owner to link Gmail in the app (Connectors → Gmail) and allow sending.";
  if (String(a.action) === "send") {
    const row = (await db.query<{ plan: Plan; sent: boolean }>(`SELECT plan, sent FROM outreach_plans WHERE id = $1 AND chat_key = $2`, String(a.plan_id || ""), key))[0];
    if (!row) return "error: no such plan";
    if (row.sent) return "error: this plan was already sent";
    const plan: Plan = { ...row.plan, approved: true };           // reaching send means the host's confirm card was accepted
    const cnt = async (iv: string) => Number((await db.query<{ n: string }>(`SELECT count(*)::text AS n FROM outreach_log WHERE ok AND at > now() - interval '${iv}'`))[0]?.n || 0);
    const rep = await sendPlan(plan, gmailMailer(d.chatId, from, f), {
      sentLastHour: await cnt("1 hour"), sentLastDay: await cnt("1 day"),
      headers: { "List-Unsubscribe": `<mailto:${from}?subject=stop>` },
      log: async (email, ok, note) => {
        await db.exec(`INSERT INTO outreach_log (plan_id, email, ok, note) VALUES ($1, $2, $3, $4)`, plan.id, email, ok, note);
        if (ok) await db.exec(`UPDATE outreach_contacts SET last_contacted_at = now() WHERE email = $1`, email);
        if (!ok && /bounce/.test(note)) await db.exec(`UPDATE outreach_contacts SET bounced = true WHERE email = $1`, email);
      },
    });
    if (!rep.remaining || rep.stopped === "bounce rate too high") await db.exec(`UPDATE outreach_plans SET sent = true WHERE id = $1`, plan.id);
    return `sent ${rep.sent}, failed ${rep.failed}, bounced ${rep.bounced}${rep.stopped ? `; stopped: ${rep.stopped}` : ""}; remaining ${rep.remaining}`;
  }
  const brief = briefOf(a);
  if (!brief) return "error: project and pitch are required";
  const known = new Set((await db.query<{ email: string }>(`SELECT email FROM outreach_contacts`)).map((r) => r.email));
  const found = await discoverProspects(brief, { search: d.search, read: d.read, ask: d.ask }, { want: brief.count, skip: known });
  for (const p of found.filter((x) => validEmail(x.email))) await importContacts(db, [{ email: p.email, name: p.name, tags: p.tags }], `web: ${p.source}`).catch(() => null);
  const rows = await db.query<{ email: string; name: string; tags: string[]; opted_out: boolean; bounced: boolean; last_contacted_at: string | null }>(`SELECT email, name, tags, opted_out, bounced, last_contacted_at FROM outreach_contacts WHERE email = ANY($1::text[])`, found.map((x) => x.email));
  const contacts: Contact[] = rows.map((r) => ({ email: r.email, name: r.name, tags: r.tags || [], optedOut: r.opted_out, bounced: r.bounced, lastContactedAt: r.last_contacted_at }));
  const plan = await buildPlan(brief, contacts, from, d.ask);
  if (!plan.items.length) return `I read the web and found ${found.length} published address(es) but none produced a message worth sending. Nothing stored.`;
  await db.exec(`INSERT INTO outreach_plans (id, chat_key, plan) VALUES ($1, $2, $3::jsonb)`, plan.id, key, JSON.stringify(plan));
  const why = new Map(found.map((x) => [x.email, `${x.why} (${x.source})`]));
  return showPlan(plan) + "\n\nWhere each address came from:\n" + plan.items.slice(0, 40).map((i) => `- ${i.email}: ${why.get(i.email) || ""}`).join("\n");
}
