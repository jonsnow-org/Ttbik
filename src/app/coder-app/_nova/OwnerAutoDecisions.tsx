"use client";
// Owner panel → Telegram → 🤖: the automatic decisions of the bots (dating, ads, jobs, media, paid orders). Monitoring only: every approval the
// owner used to give by hand is now decided by the bots' own rules (src/lib/autoApprove/*); this list shows what was decided and why.
import { useCallback, useEffect, useState } from "react";
import { Caption, Cell, Section, Spinner } from "@telegram-apps/telegram-ui";

type Api = <T = any>(op: string, body?: Record<string, unknown>) => Promise<T>;
type Row = { id: number; at: string; bot: string; kind: string; ref: string; verdict: string; reasons: string[] };
type Stat = { bot: string; verdict: string; n: number };
const BOT: Record<string, string> = { match: "💞 التعارف والزواج", ads: "📢 الإعلانات", jobs: "💼 فرص العمل", media: "🎬 الوسائط", orders: "🧾 الطلبات المدفوعة" };
const V: Record<string, string> = { approve: "✅", reject: "⛔", retry: "⏳", error: "⚠️" };

export default function OwnerAutoDecisions({ ar, api }: { ar: boolean; api: Api }) {
  const [d, setD] = useState<{ rows: Row[]; stats: Stat[] } | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    try { setD(await api<{ rows: Row[]; stats: Stat[] }>("auto_decisions", { limit: 60 })); setErr(""); } catch (e: any) { setErr(String(e?.message || e)); }
  }, [api]);
  useEffect(() => { void load(); }, [load]);
  if (err) return <Section><Cell multiline before="⚠️">{err}</Cell></Section>;
  if (!d) return <Section><Cell before={<Spinner size="s" />}>{ar ? "جارٍ التحميل…" : "Loading…"}</Cell></Section>;
  const bots = Array.from(new Set(d.stats.map((s) => s.bot)));
  return (
    <>
      <Section header={ar ? "🤖 القرارات الآلية (7 أيام)" : "🤖 Automatic decisions (7 days)"}
        footer={ar ? "كل الموافقات تُتخذ آلياً الآن؛ هذه القائمة للمتابعة فقط ولا شيء ينتظر قرارك." : "Every approval is automatic now; this is for monitoring only."}>
        {bots.length === 0 && <Cell>{ar ? "لا قرارات بعد" : "No decisions yet"}</Cell>}
        {bots.map((b) => (
          <Cell key={b} multiline after={d.stats.filter((s) => s.bot === b).map((s) => `${V[s.verdict] || s.verdict} ${s.n}`).join("  ")}>{BOT[b] || b}</Cell>
        ))}
      </Section>
      <Section header={ar ? "آخر القرارات" : "Latest decisions"}>
        {d.rows.map((r) => (
          <Cell key={r.id} multiline before={V[r.verdict] || "•"} subtitle={new Date(r.at).toLocaleString(ar ? "ar" : "en", { timeZone: "Europe/Istanbul" })}>
            {(BOT[r.bot] || r.bot) + " · " + r.kind}
            {r.reasons.length > 0 && <Caption>{" — " + r.reasons.join("، ")}</Caption>}
          </Cell>
        ))}
      </Section>
    </>
  );
}
