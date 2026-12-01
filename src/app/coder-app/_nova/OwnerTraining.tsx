"use client";
// Owner panel, Training tab: how many training notebooks / Studios / scheduled trainers REALLY work, per platform (working / stalled / stopped), plus Sham 1's and the shared ones so the
// totals add up, the weekly GPU quota and the Kaggle monitor. Read from the last real runs (src/lib/trainingCensus.ts). UI only.
import { Button, Caption, Cell, Section, Spinner } from "@telegram-apps/telegram-ui";
import { HEALTH_ICON, MODEL_LABEL, PLATFORM_LABEL, counts, healthWord, when, type Overview } from "./ownerTrainingView";

export default function OwnerTraining({ ar, ov, err, busy, msg, act, reload }: { ar: boolean; ov: Overview | null; err: string; busy: string; msg: string; act: (a: string) => void; reload: () => void }) {
  if (!ov) return <Section>{err ? <Cell multiline before="⚠️">{err}</Cell> : <Cell before={<Spinner size="s" />}>{ar ? "جارٍ الحساب من التشغيلات الفعلية…" : "Counting from the real runs…"}</Cell>}</Section>;
  const c = ov.census, g = ov.gpu;
  const total = c.platforms.reduce((a, p) => ({ working: a.working + p.working, stalled: a.stalled + p.stalled, stopped: a.stopped + p.stopped }), { working: 0, stalled: 0, stopped: 0 });
  return (
    <>
      <Section header={`🏋️ ${ar ? "دفاتر التدريب العاملة بحسب المنصة" : "Working training units per platform"}`}
        footer={ar ? `عاملة = تعمل الآن أو نجح آخر تشغيل في موعده. متعثرة = موجودة لكنها تفشل أو تتأخر أو تنتظر. متوقفة = اكتملت أو نائمة أو غير منشورة أو لم تُشغَّل منذ أيام. ${c.tokenOk ? "" : "تحتاج PANEL_GITHUB_TOKEN على الموقع لقراءة التشغيلات."}`
          : `Working = running now or its last run succeeded on time. Stalled = exists but failing, late or waiting. Stopped = finished, asleep, not deployed or not run for days. ${c.tokenOk ? "" : "Needs PANEL_GITHUB_TOKEN on the site to read the runs."}`}>
        <Cell multiline subtitle={counts(total, ar)} after={String(total.working)}>{ar ? "المجموع العامل بالكامل" : "Fully working in total"}</Cell>
        {c.platforms.map((p) => (
          <Cell key={p.id} multiline subtitle={`${counts(p, ar)} — ${ar ? PLATFORM_LABEL[p.id].role.ar : PLATFORM_LABEL[p.id].role.en}`} after={`${p.working}/${p.total}`}>{ar ? PLATFORM_LABEL[p.id].ar : PLATFORM_LABEL[p.id].en}</Cell>
        ))}
        <Cell><Caption>{`${ar ? "آخر قراءة" : "Read"}: Kaggle ${when(c.asOf.kaggle, ar)} · ModelScope ${when(c.asOf.studios, ar)}`}</Caption></Cell>
      </Section>
      {(["nova", "sham_pro"] as const).map((m) => (
        <Section key={m} header={`${m === "nova" ? "🔵" : "🟣"} ${ar ? MODEL_LABEL[m].ar : MODEL_LABEL[m].en}`}>
          <Cell multiline subtitle={counts(c.byModel[m], ar)} after={`${c.byModel[m].working}/${c.byModel[m].total}`}>{ar ? "وحدات تدريبه" : "Its training units"}</Cell>
        </Section>
      ))}
      <Section header={`📋 ${ar ? "كل وحدة على حدة" : "Every unit"}`}
        footer={ar ? "شام 1 والمشترك للعدّ فقط ولا يُمسّان من هنا." : "Sham 1 and shared units are listed for the count only and are not touched from here."}>
        {c.platforms.flatMap((p) => p.items).map((i) => (
          <Cell key={i.platform + i.name} multiline before={HEALTH_ICON[i.health]} subtitle={`${ar ? PLATFORM_LABEL[i.platform].ar : PLATFORM_LABEL[i.platform].en} · ${i.note}${i.at ? ` · ${when(i.at, ar)}` : ""}`} after={ar ? MODEL_LABEL[i.model].ar : MODEL_LABEL[i.model].en}>
            {`${i.name} — ${healthWord(i.health, ar)}`}
          </Cell>
        ))}
        {!c.items.length && <Cell><Caption>{ar ? "لا وحدات مقروءة الآن." : "No units readable now."}</Caption></Cell>}
      </Section>
      <Section header={ar ? "حصة GPU الأسبوعية والمراقب" : "Weekly GPU quota and the monitor"} footer={ov.logsReadable ? undefined : (ar ? "سجلات المراقب تحتاج PANEL_GITHUB_TOKEN على الموقع." : "Monitor logs need PANEL_GITHUB_TOKEN on the site.")}>
        {g && <Cell multiline subtitle={`${ar ? "إعادة الضبط" : "Reset"}: ${when(g.nextReset, ar)} · ${g.rule}`}>{`GPU: ${ar ? "شام" : "Sham"} ${g.shamHours}h · ${ar ? "الباقي" : "left"} ~${g.leftHours}h / ${g.quotaHours}h`}</Cell>}
        <Cell multiline subtitle={ov.monitor ? `${when(ov.monitor.at, ar)} · ${ov.monitor.conclusion}` : "—"} after={<Button size="s" mode="bezeled" loading={busy === "monitor_run"} onClick={() => act("monitor_run")}>🛰</Button>}>{ar ? "مراقب كاكل" : "Kaggle monitor"}</Cell>
        {msg && <Cell multiline before="ℹ️">{msg}</Cell>}
        <Cell><Button size="s" mode="bezeled" onClick={reload}>{ar ? "🔄 تحديث" : "🔄 Refresh"}</Button></Cell>
      </Section>
    </>
  );
}
