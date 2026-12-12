/**
 * A small knowledge base (owner, 2026-12-12; idea from LangBot's knowledge bases) that works inside our limits: no vector database and no embedding model (the Oracle host has two cores
 * and its memory is taken). Documents are cut into chunks, stored per «scope» (one scope per bot, e.g. "bot:<id>"), and a question is matched with a BM25-style keyword score over
 * Arabic-normalised tokens. That is enough for FAQs, price lists and policies of one business. Tables are created on first use (like src/lib/hub/hubDb.ts) and the same SQL is in
 * prisma/migration_faq_bot.sql. Row-level security is on with no policies (blocks Supabase's anon REST). Pure helpers first, database after.
 */
import { prisma } from "@/lib/prisma";

export const KB_SQL = [
  `CREATE TABLE IF NOT EXISTS kb_chunks (id bigserial PRIMARY KEY, scope text NOT NULL, doc text NOT NULL, ord int NOT NULL, title text, body text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())`,
  `CREATE INDEX IF NOT EXISTS kb_chunks_scope_doc ON kb_chunks (scope, doc, ord)`,
  `ALTER TABLE kb_chunks ENABLE ROW LEVEL SECURITY`,
];

export const MAX_CHUNKS_PER_SCOPE = 400;
export const MAX_DOC_CHARS = 60_000;
export const CHUNK_CHARS = 700;

// ---------- pure helpers ----------
const STOP = new Set(("في من على الى إلى عن ما هل هو هي هم كيف ماذا متى اين أين لماذا كم هذا هذه ذلك تلك ان إن او أو و ثم لا لم لن قد كان يكون مع بين حتى اذا إذا the a an of to in is are and or for on with how what when where why do does can i you").split(/\s+/));

/** Lowercase, drop diacritics/tatweel, unify alef/ya/ta-marbuta forms, keep letters and digits only. Pure. */
export function normalizeAr(s: string): string {
  return String(s || "")
    .toLowerCase()
    .replace(/[ً-ٰٟـ]/g, "")
    .replace(/[أإآٱ]/g, "ا").replace(/ى/g, "ي").replace(/ة/g, "ه").replace(/ؤ/g, "و").replace(/ئ/g, "ي")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}

const PREFIXES = ["وبال", "وال", "بال", "كال", "فال", "لل", "ال"];
const SUFFIXES = ["ات", "ون", "ين", "ان", "ها", "هم", "كم", "نا", "ه", "ي"];

/** A light Arabic stem, the same on both sides of the match (question and document), so «الدفع» = «أدفع» = «يدفع» and «بالنجوم» = «نجوم». It is NOT linguistically exact
 *  (no broken plurals: «أسعار» and «سعر» stay different); it only has to make the two sides agree. Pure. */
export function stem(word: string): string {
  let x = word;
  for (const p of PREFIXES) if (x.startsWith(p) && x.length - p.length >= 2) { x = x.slice(p.length); break; }
  if (x.length >= 5 && "بوفلك".includes(x[0])) x = x.slice(1);
  if (x.length >= 4 && "اينت".includes(x[0])) x = x.slice(1);
  for (const sfx of SUFFIXES) if (x.endsWith(sfx) && x.length - sfx.length >= 3) { x = x.slice(0, -sfx.length); break; }
  return x;
}

/** Search tokens of a text: normalised, stop words removed, light-stemmed. Pure. */
export function tokens(s: string): string[] {
  const out: string[] = [];
  for (const w of normalizeAr(s).split(/\s+/)) {
    if (!w || STOP.has(w)) continue;
    const st = stem(w);
    if (st.length < 2 || STOP.has(st)) continue;
    out.push(st);
  }
  return out;
}

/** Cuts a document into chunks of about `max` characters: paragraphs first, then sentences, merging small neighbours. Pure. */
export function chunkText(text: string, max = CHUNK_CHARS): string[] {
  const src = String(text || "").replace(/\r/g, "").slice(0, MAX_DOC_CHARS);
  const pieces: string[] = [];
  for (const para of src.split(/\n\s*\n/)) {
    const p = para.trim();
    if (!p) continue;
    if (p.length <= max) { pieces.push(p); continue; }
    let cur = "";
    for (const sent of p.split(/(?<=[.!?؟۔\n])\s+/)) {
      if (sent.length > max) {                       // one huge sentence: hard split
        if (cur) { pieces.push(cur); cur = ""; }
        for (let i = 0; i < sent.length; i += max) pieces.push(sent.slice(i, i + max));
        continue;
      }
      if ((cur + " " + sent).trim().length > max) { pieces.push(cur); cur = sent; } else cur = (cur + " " + sent).trim();
    }
    if (cur) pieces.push(cur);
  }
  const merged: string[] = [];
  for (const p of pieces) {
    const last = merged[merged.length - 1];
    if (last !== undefined && last.length < 160 && (last + "\n" + p).length <= max) merged[merged.length - 1] = last + "\n" + p;
    else merged.push(p);
  }
  return merged.map((m) => m.trim()).filter((m) => m.length >= 12);
}

export type Chunk = { id: number | string; title?: string | null; body: string };
export type Hit = { chunk: Chunk; score: number; coverage: number };

/** BM25-style ranking of chunks for a question. `coverage` = the share of the question's distinct tokens found in the chunk. Pure. */
export function rankChunks(question: string, chunks: Chunk[], k = 4): Hit[] {
  const q = [...new Set(tokens(question))];
  if (!q.length || !chunks.length) return [];
  const docs = chunks.map((c) => { const t = tokens(`${c.title || ""} ${c.body}`); const tf = new Map<string, number>(); for (const w of t) tf.set(w, (tf.get(w) || 0) + 1); return { c, tf, len: t.length || 1 }; });
  const avg = docs.reduce((a, d) => a + d.len, 0) / docs.length;
  const N = docs.length;
  const df = new Map<string, number>();
  for (const w of q) df.set(w, docs.filter((d) => d.tf.has(w)).length);
  const k1 = 1.2, b = 0.75;
  const hits: Hit[] = [];
  for (const d of docs) {
    let score = 0, found = 0;
    for (const w of q) {
      const f = d.tf.get(w) || 0;
      if (!f) continue;
      found++;
      const idf = Math.log(1 + (N - (df.get(w) || 0) + 0.5) / ((df.get(w) || 0) + 0.5));
      score += idf * ((f * (k1 + 1)) / (f + k1 * (1 - b + b * (d.len / avg))));
    }
    if (found) hits.push({ chunk: d.c, score, coverage: found / q.length });
  }
  return hits.sort((x, y) => y.score - x.score).slice(0, k);
}

/** Is the best hit good enough to answer from? At least a third of the question's words (and two words when the question has several). Pure. */
export function confident(hits: Hit[], questionTokens: number): boolean {
  const h = hits[0];
  if (!h) return false;
  if (questionTokens >= 3 && h.coverage * questionTokens < 2) return false;
  return h.coverage >= 0.34;
}

// ---------- database ----------
let ready: Promise<void> | null = null;
export function ensureKbTables(): Promise<void> {
  if (!ready) {
    ready = (async () => { for (const s of KB_SQL) await prisma.$executeRawUnsafe(s); })().catch((e) => { ready = null; throw e; });
  }
  return ready;
}

export type AddResult = { ok: true; chunks: number } | { ok: false; error: string };

/** Replaces the document `doc` of the scope with the chunks of `text`. Refuses an empty text or a scope that would pass the chunk limit. */
export async function addDoc(scope: string, doc: string, title: string, text: string): Promise<AddResult> {
  await ensureKbTables();
  const chunks = chunkText(text);
  if (!chunks.length) return { ok: false, error: "النص قصير جدًا." };
  const have = await prisma.$queryRawUnsafe<{ n: number }[]>(`SELECT COUNT(*)::int AS n FROM kb_chunks WHERE scope=$1 AND doc<>$2`, scope, doc);
  if ((have[0]?.n ?? 0) + chunks.length > MAX_CHUNKS_PER_SCOPE) return { ok: false, error: `تجاوزت حدّ المعرفة (${MAX_CHUNKS_PER_SCOPE} مقطعًا). احذف مستندًا قديمًا أولًا.` };
  await prisma.$executeRawUnsafe(`DELETE FROM kb_chunks WHERE scope=$1 AND doc=$2`, scope, doc);
  for (let i = 0; i < chunks.length; i++) await prisma.$executeRawUnsafe(`INSERT INTO kb_chunks (scope, doc, ord, title, body) VALUES ($1,$2,$3,$4,$5)`, scope, doc, i, title.slice(0, 120), chunks[i]);
  return { ok: true, chunks: chunks.length };
}

export async function searchKnowledge(scope: string, question: string, k = 4): Promise<{ hits: Hit[]; total: number }> {
  await ensureKbTables();
  const rows = await prisma.$queryRawUnsafe<{ id: bigint; title: string | null; body: string }[]>(`SELECT id, title, body FROM kb_chunks WHERE scope=$1 ORDER BY doc, ord LIMIT ${MAX_CHUNKS_PER_SCOPE}`, scope);
  const chunks = rows.map((r) => ({ id: Number(r.id), title: r.title, body: r.body }));
  return { hits: rankChunks(question, chunks, k), total: chunks.length };
}

export async function listDocs(scope: string): Promise<{ doc: string; title: string; chunks: number }[]> {
  await ensureKbTables();
  const rows = await prisma.$queryRawUnsafe<{ doc: string; title: string | null; n: number }[]>(`SELECT doc, MAX(title) AS title, COUNT(*)::int AS n FROM kb_chunks WHERE scope=$1 GROUP BY doc ORDER BY MIN(created_at)`, scope);
  return rows.map((r) => ({ doc: r.doc, title: r.title || r.doc, chunks: r.n }));
}

export async function deleteDoc(scope: string, doc: string): Promise<number> {
  await ensureKbTables();
  return Number(await prisma.$executeRawUnsafe(`DELETE FROM kb_chunks WHERE scope=$1 AND doc=$2`, scope, doc));
}
