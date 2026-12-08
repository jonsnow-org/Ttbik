"use client";
// Owner panel, Qalam tab: how far Qalam's pre-training has got. Read-only: the numbers come from the public release `qalam-state` that .github/workflows/qalam-train.yml writes after every slice
// (last_slice.json, progress.jsonl); nothing is trained or changed from here. The Governor only RECOMMENDS.
import { useCallback, useEffect, useState } from "react";
import { Button, Caption, Cell, Section, Spinner } from "@telegram-apps/telegram-ui";

type Api = <T = any>(op: string, body?: Record<string, unknown>) => Promise<T>;
type St = { started: boolean; last: any; curve: { step: number; held_loss: number; t?: number }[]; samples?: { step: number; held_loss: number; samples: { prompt: string; completion: string }[] } | null };

const REC: Record<string, { ar: string; en: string }> = {
  continue: { ar: "استمر: ما زال يتحسن", en: "continue: still improving" }, plateau: { ar: "ثبات: غيّر البيانات لا الخطوات", en: "plateau: change the data, not the step count" },
  investigate: { ar: "افحص: تراجع مقياس", en: "investigate: a metric regressed" }, candidate_to_stop: { ar: "مرشح للتوقف: القرار لك", en: "candidate to stop: your decision" },
  measure: { ar: "يلزم مزيد من القياسات", en: "needs more measurements" },
};

export default function OwnerQalam({ ar, api }: { ar: boolean; api: Api }) {
  const [s, setS] = useState<St | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(async () => { setErr(""); try { setS(await api<St>("qalam_status")); } catch (e: any) { setErr(String(e?.message || e)); } }, [api]);
  useEffect(() => { void load(); }, [load]);
  if (!s) return <Section>{err ? <Cell multiline before="⚠️">{err}</Cell> : <Cell before={<Spinner size="s" />}>{ar ? "جارٍ قراءة آخر شريحة…" : "Reading the last slice…"}</Cell>}</Section>;
  const l = s.last;
  const rec = l?.governor?.recommendation as string | undefined;
  return (
    <>
      <Section header={`🪶 ${ar ? "قلم: التدريب الأولي" : "Qalam: pre-training"}`}
        footer={ar ? "نموذج من الصفر بلا أي وزن من خارجنا. ثلاث شرائح يوميًا على مشغّل GitHub المجاني؛ القراءة من الإصدار العام qalam-state. المقياس: خسارة المحجوز (أقل أفضل)." : "From scratch, no weights from anywhere else. Three slices a day on the free GitHub runner; read from the public release qalam-state. Metric: held-out loss (lower is better)."}>
        {!s.started || !l ? <Cell multiline before="⏳">{ar ? "لم تنتهِ شريحة بعد." : "No slice has finished yet."}</Cell> : (<>
          <Cell after={String(l.end_step)} subtitle={`${ar ? "من" : "of"} ${l.total_steps} ${ar ? "خطوة مخطَّطة" : "planned steps"}`}>{ar ? "الخطوة الحالية" : "Current step"}</Cell>
          <Cell multiline after={Number(l.held_after).toFixed(3)} subtitle={`${ar ? "قبل الشريحة" : "before this slice"}: ${Number(l.held_before).toFixed(3)} · ${l.slice_steps ?? l.end_step - l.start_step} ${ar ? "خطوة في" : "steps in"} ${Math.round((l.seconds || 0) / 60)} ${ar ? "دقيقة" : "min"}`}>{ar ? "خسارة المحجوز" : "Held-out loss"}</Cell>
          <Cell multiline before="🧭" subtitle={l.governor?.why}>{rec ? (ar ? REC[rec]?.ar : REC[rec]?.en) || rec : "—"}</Cell>
          {l.data?.quality && <Cell multiline subtitle={Object.entries(l.data.quality).map(([k, v]) => `${k}: ${v}`).join(" · ")}>{`${ar ? "جودة البيانات" : "Data quality"} (${l.data.train_docs} ${ar ? "وثيقة تدريب" : "train docs"})`}</Cell>}
        </>)}
        <Cell><Button size="s" mode="bezeled" onClick={() => void load()}>{ar ? "🔄 تحديث" : "🔄 Refresh"}</Button></Cell>
      </Section>
      {s.samples?.samples?.length ? (
        <Section header={`✍️ ${ar ? "ماذا يكتب الآن" : "What it writes now"} (${ar ? "خطوة" : "step"} ${s.samples.step})`}
          footer={ar ? "إكمال حرفي (بلا حرارة) لجمل ثابتة بعد كل شريحة، لترى تغيّر كلامه مع التدريب. ليس نموذج محادثة بعد، ولا أوامر ولا بوت." : "Greedy completions of fixed prompts after every slice, to see its text change as it trains. Not a chat model yet; no commands, no bot."}>
          {s.samples.samples.map((x) => <Cell key={x.prompt} multiline subtitle={<span dir="auto">{x.completion || "—"}</span>}><span dir="auto">{x.prompt.replace(/\n/g, " ⏎ ")}</span></Cell>)}
        </Section>
      ) : null}
      {s.curve.length > 0 && (
        <Section header={`📉 ${ar ? "منحنى خسارة المحجوز" : "Held-out loss curve"}`}>
          {[...s.curve].reverse().map((p) => <Cell key={p.step} after={p.held_loss.toFixed(3)} subtitle={p.t ? new Date(p.t * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC" : undefined}>{`${ar ? "خطوة" : "step"} ${p.step}`}</Cell>)}
        </Section>
      )}
      {err && <Section><Cell multiline before="⚠️"><Caption>{err}</Caption></Cell></Section>}
    </>
  );
}
