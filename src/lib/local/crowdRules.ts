/**
 * Pure rules for the reports that visitors send (2026-12-25): the lira's market price per Syrian city and «حيّي» (is power,
 * water or the internet on right now in my neighbourhood). Every number and state shown from these is labelled as a user report,
 * never as an official figure. No security information: only the three services below, and a neighbourhood name that mentions
 * checkpoints, fighting or the like is refused.
 */
export const SERVICE_KINDS = ["power", "water", "internet"] as const;
export type ServiceKind = (typeof SERVICE_KINDS)[number];
export const SERVICE_LABEL: Record<ServiceKind, string> = { power: "⚡ الكهرباء", water: "💧 الماء", internet: "🌐 الإنترنت" };
export type ServiceState = "on" | "off";

/** Words that turn a neighbourhood field into security news. Such reports are refused (the board stays about services). */
const SECURITY_WORDS = new Set([
  "حاجز", "حواجز", "اشتباك", "اشتباكات", "قصف", "غاره", "غارات", "انفجار", "تفجير", "اعتقال", "اعتقالات", "مداهمه", "قناص", "قناصه",
  "جيش", "امن", "امنيه", "مخابرات", "دوريه", "دوريات", "كمين", "رصاص", "checkpoint", "shelling", "army", "police",
]);
const fold = (s: string) => s.toLowerCase().replace(/[\u064B-\u065F\u0670\u0640]/g, "").replace(/[أإآٱ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي");
function mentionsSecurity(s: string): boolean {
  const f = fold(s);
  if (/اطلاق نار/.test(f)) return true;
  return f.split(/[\s\-]+/).some((w) => SECURITY_WORDS.has(w) || (w.startsWith("ال") && SECURITY_WORDS.has(w.slice(2))) || (/^[وب]ال/.test(w) && SECURITY_WORDS.has(w.slice(3))));
}

/** A neighbourhood name, cleaned: letters and spaces only, 2..30 characters, or null. */
export function normalizeArea(raw: unknown): string | null {
  const s = String(raw ?? "")
    .replace(/https?:\/\/\S+/gi, " ")
    .replace(/[^\p{L}\s\-]/gu, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 30)
    .trim();
  if (s.length < 2) return null;
  if (mentionsSecurity(s)) return null;
  return s;
}

export function isServiceKind(k: unknown): k is ServiceKind {
  return typeof k === "string" && (SERVICE_KINDS as readonly string[]).includes(k);
}

export function median(xs: number[]): number | null {
  const v = xs.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const m = Math.floor(v.length / 2);
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
}

/**
 * A reported lira price for one US dollar. With the official rate known, a report far from it (under half or over four times)
 * is a typo or an old-lira figure and is refused. Without it, any positive figure up to 1,000,000 passes.
 */
export function validSypRate(v: unknown, official: number | null): number | null {
  const n = typeof v === "string" ? Number(v.replace(/[,\s٬]/g, "").replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))) : Number(v);
  if (!Number.isFinite(n) || n <= 0 || n > 1_000_000) return null;
  if (official && official > 0 && (n < official * 0.5 || n > official * 4)) return null;
  return Math.round(n * 100) / 100;
}

export type StateReport = { area: string; kind: ServiceKind; state: ServiceState; at: Date };
export type AreaStatus = { area: string; services: Partial<Record<ServiceKind, { state: ServiceState; at: string; reports: number }>>; lastAt: string };

/**
 * The state of each service per neighbourhood: the newest reports decide. Reports in the last 90 minutes are counted; when they
 * disagree the majority wins and a tie goes to the newest one. Older than that, only the newest report stands (shown with its time).
 */
export function areaStatuses(reports: StateReport[], now = Date.now()): AreaStatus[] {
  const byArea = new Map<string, { key: string; name: string; list: StateReport[] }>();
  for (const r of reports) {
    const key = r.area.trim().toLowerCase();
    const g = byArea.get(key) || { key, name: r.area.trim(), list: [] };
    g.list.push(r);
    byArea.set(key, g);
  }
  const out: AreaStatus[] = [];
  for (const g of byArea.values()) {
    const services: AreaStatus["services"] = {};
    let last = 0;
    for (const kind of SERVICE_KINDS) {
      const list = g.list.filter((r) => r.kind === kind).sort((a, b) => b.at.getTime() - a.at.getTime());
      if (!list.length) continue;
      const newest = list[0];
      const recent = list.filter((r) => now - r.at.getTime() <= 90 * 60_000);
      let state = newest.state;
      if (recent.length > 1) {
        const on = recent.filter((r) => r.state === "on").length;
        const off = recent.length - on;
        state = on > off ? "on" : off > on ? "off" : newest.state;
      }
      services[kind] = { state, at: newest.at.toISOString(), reports: recent.length || 1 };
      last = Math.max(last, newest.at.getTime());
    }
    out.push({ area: g.name, services, lastAt: new Date(last).toISOString() });
  }
  return out.sort((a, b) => b.lastAt.localeCompare(a.lastAt));
}

/** «قبل 5 دقائق» style age in Arabic. */
export function agoAr(iso: string | Date, now = Date.now()): string {
  const t = typeof iso === "string" ? Date.parse(iso) : iso.getTime();
  const m = Math.max(0, Math.round((now - t) / 60_000));
  if (m < 1) return "الآن";
  if (m < 60) return `قبل ${m} دقيقة`;
  const h = Math.round(m / 60);
  if (h < 24) return `قبل ${h} ساعة`;
  return `قبل ${Math.round(h / 24)} يوم`;
}
