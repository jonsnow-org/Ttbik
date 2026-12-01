"use client";
// Owner panel: ONE section per model (Nova, Sham Pro), kept apart: the model's own self-training result (version, last round, acceptance numbers, history) read from ITS core only,
// and the training places that belong to it. No model ever shows the other's numbers. UI only: nothing here decides or trains anything.
import { Caption, Cell, Section, Spinner } from "@telegram-apps/telegram-ui";
import { HEALTH_ICON, MODEL_LABEL, PLATFORM_LABEL, counts, healthWord, when, type Overview } from "./ownerTrainingView";

const DECISION: Record<string, { ar: string; en: string }> = {
  candidate: { ar: "مرشَّح اجتاز كل الفحوص", en: "candidate passed every check" }, "no-change": { ar: "بلا تغيير", en: "no change" }, "rolled-back": { ar: "أُرجع", en: "rolled back" },
};

export default function OwnerModelSection({ model, ar, ov, err, reload }: { model: "nova" | "sham_pro"; ar: boolean; ov: Overview | null; err: string; reload: () => void }) {
  const name = ar ? MODEL_LABEL[model].ar : MODEL_LABEL[model].en;
  if (!ov) return <Section>{err ? <Cell multiline before="⚠️">{err}</Cell> : <Cell before={<Spinner size="s" />}>{ar ? "جارٍ القراءة…" : "Reading…"}</Cell>}</Section>;
  const v = ov.selfTrain[model];
  const st = v.status;
  const last = st?.last_round || null;
  const mine = ov.census.items.filter((i) => i.model === model);
  const dec = (d: string | null) => (d && DECISION[d] ? (ar ? DECISION[d].ar : DECISION[d].en) : d || "—");
  const accept = (r: NonNullable<typeof last>) => (r.mean_diff == null ? "—" : `${r.mean_diff >= 0 ? "+" : ""}${r.mean_diff.toFixed(5)} ± ${(r.se ?? 0).toFixed(5)} · ${r.verdict || "—"}${r.guards_ok == null ? "" : r.guards_ok ? (ar ? " · الحرّاس سليمة" : " · guards ok") : (ar ? " · حارس تدهور" : " · guard worse")}`);
  return (
    <>
      <Section header={`🧪 ${ar ? "التدريب الذاتي" : "Self-training"} — ${name}`}
        footer={ar ? "قراءة فقط من نواة التدريب الذاتي لهذا النموذج وحده. لا شيء يدخل الأوزان بلا رقم قياس، والتراجع آلي." : "Read-only from this model's own self-training core. Nothing enters the weights without a measured number; rollback is automatic."}>
        {!v.available || !st ? (
          <Cell multiline before="⏳" subtitle={v.why}>{ar ? "لا جولة منشورة بعد" : "No round published yet"}</Cell>
        ) : (<>
          <Cell after={`v${st.version}`} subtitle={st.lineage}>{ar ? "النسخة الحالية" : "Current version"}</Cell>
          <Cell multiline subtitle={`${ar ? "جولات" : "rounds"} ${st.rounds} · ${ar ? "دُمجت" : "merged"} ${st.promoted} · ${ar ? "أُرجعت" : "rolled back"} ${st.rolled_back} · ${ar ? "بلا تغيير" : "no change"} ${st.no_change}`}>{ar ? "الحصيلة" : "Totals"}</Cell>
          {last ? (
            <Cell multiline subtitle={`${when(last.at, ar)} · ${last.source || "—"}`} description={last.reason || undefined}>
              {`${last.promoted ? "✅" : last.decision === "rolled-back" ? "↩️" : "▫️"} ${ar ? "آخر جولة" : "Last round"}: ${dec(last.decision)}`}
            </Cell>
          ) : <Cell>{ar ? "لم تجرِ جولة بعد" : "No round yet"}</Cell>}
          {last && <Cell multiline subtitle={accept(last)}>{ar ? "مقياس القبول (فرق الخسارة المزدوج ± الهامش)" : "Acceptance (paired loss difference ± margin)"}</Cell>}
          <Cell multiline subtitle={`${ar ? "آخر دمج" : "last merge"}: ${when(st.last_promotion_at, ar)} · ${ar ? "قراءة منتظرة" : "reading waiting"} ${st.reading_pending} · ${ar ? "مانحون: تم" : "donors: done"} ${st.donors_done} / ${ar ? "بالانتظار" : "queued"} ${st.donors_queued}${st.in_flight ? (ar ? " · جولة جارية" : " · round in flight") : ""}`}>{ar ? "الحالة" : "State"}</Cell>
        </>)}
      </Section>
      {st && st.history.length > 0 && (
        <Section header={`📜 ${ar ? "تاريخ الجولات" : "Round history"}`}>
          {[...st.history].reverse().slice(0, 10).map((r, i) => (
            <Cell key={i} multiline subtitle={`${when(r.at, ar)} · ${r.source || "—"}`}>
              {`${r.promoted ? "✅" : r.decision === "rolled-back" ? "↩️" : "▫️"} ${dec(r.decision)}${r.mean_diff == null ? "" : ` · ${r.mean_diff.toFixed(5)}`}`}
            </Cell>
          ))}
        </Section>
      )}
      <Section header={`🏋️ ${ar ? "أماكن تدريب" : "Where"} ${name} ${ar ? "" : "trains"}`}
        footer={ar ? `${counts(ov.census.byModel[model], ar)}. الحالة محسوبة من آخر تشغيل فعلي لا من الافتراض.` : `${counts(ov.census.byModel[model], ar)}. Computed from the last real runs, not assumed.`}>
        {!mine.length && <Cell multiline before="—"><Caption>{ar ? `لا دفتر ولا Studio تدريب يخص ${name} ظاهر الآن. تدريبه الذاتي يعمل حيث يُشغَّل المضيف (Kaggle أو Studio صيني) ولم يُوصَل بعد.` : `No notebook or training Studio of ${name} is visible. Its self-training runs where its host runs (Kaggle or a cn Studio) and is not wired yet.`}</Caption></Cell>}
        {mine.map((i) => (
          <Cell key={i.platform + i.name} multiline before={HEALTH_ICON[i.health]} subtitle={`${i.note}${i.at ? ` · ${when(i.at, ar)}` : ""}`} after={ar ? PLATFORM_LABEL[i.platform].ar : PLATFORM_LABEL[i.platform].en}>
            {`${i.name} — ${healthWord(i.health, ar)}`}
          </Cell>
        ))}
        <Cell><Caption><a onClick={reload} style={{ cursor: "pointer" }}>{ar ? "🔄 تحديث" : "🔄 Refresh"}</a></Caption></Cell>
      </Section>
    </>
  );
}
