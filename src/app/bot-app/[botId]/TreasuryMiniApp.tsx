"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// «الخزينة»: owner-only money page of the platform bot (@Admen10bot). Read-only; the server refuses anyone but the owner.
import React, { useCallback, useEffect, useState } from "react";
import { AppFrame, AppProvider, Empty, Loading, Row, ScreenTitle, Section, getTg, money, useApp, type Screen } from "./ui";

export default function TreasuryMiniApp({ botId }: { botId: string }) {
  const [ready, setReady] = useState(false);
  const setLang = useCallback(() => {}, []);
  useEffect(() => {
    const tg = getTg();
    try { tg?.ready(); tg?.expand(); } catch { /* old clients */ }
    setReady(true);
  }, []);
  const initial: Screen = { name: "home" };
  return (
    <AppFrame lang="ar">
      {ready && <AppProvider botId={botId} initial={initial} lang="ar" setLang={setLang}><Shell /></AppProvider>}
    </AppFrame>
  );
}

function Shell() {
  const { api, copy } = useApp();
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    const r: any = await api("init");
    if (!r.ok) { setErr(r.error || "تعذّر التحميل"); return; }
    setErr(null); setD(r);
  }, [api]);
  useEffect(() => { void load(); }, [load]);
  if (err && !d) return <div className="mx-auto max-w-md p-4"><Empty icon="🔒" title={err} sub="افتح التطبيق من بوت المنصة بحساب المالك." /></div>;
  if (!d) return <div className="mx-auto max-w-md p-4"><Loading lines={4} /></div>;
  const m = d.last30, y = d.last365;
  const sum = (x: any) => (x?.byVia || []).reduce((a: number, v: any) => a + v.usd, 0);
  return (
    <div className="mx-auto max-w-md p-4">
      <ScreenTitle icon="🏦" title="الخزينة" sub="كل المدفوعات في مكان واحد. للقراءة فقط: لا مفاتيح ولا تحويلات." />
      <Section title="العناوين الثابتة لاستلام الدفع">
        {d.addresses.map((a: any) => (
          <Row key={a.coin} icon={a.coin === "TON" ? "💎" : a.coin === "DOGE" ? "🐕" : "💵"} title={`${a.coin} · ${a.network}`} sub={a.address} onClick={() => copy(a.address)} right={<a href={a.explorer} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>🔍</a>} />
        ))}
      </Section>
      <Section title={`المثبت بالإثبات: آخر 30 يومًا ${money(sum(m))} · آخر سنة ${money(sum(y))}`} hint="لا تُحسب دفعة بلا إثبات.">
        {(m?.byVia || []).length === 0 && <Empty icon="📭" title="لا دفعات مثبتة بعد" sub="كل دفعة تدخل سجل الإثبات تظهر هنا بطريقتها." />}
        {(m?.byVia || []).map((v: any) => <Row key={v.via} icon="🧾" title={`${v.via} · ${v.count} دفعة · ${money(v.usd)}`} sub={`${v.whereItSits}${v.unproven ? ` · بلا إثبات: ${v.unproven}` : ""}`} />)}
        {(m?.paidWithoutRecord || []).map((b: any) => <Row key={b.code} icon="⚠️" danger title={`بانر مدفوع بلا سجل: ${b.code}`} sub={money(b.usd)} />)}
      </Section>
      <Section title={`طلبات دفع مفتوحة (${d.openRequests.length})`}>
        {d.openRequests.length === 0 && <Empty icon="✅" title="لا طلبات مفتوحة" />}
        {d.openRequests.map((r: any, i: number) => <Row key={i} icon="⏳" title={`${r.chain} · ${money(r.usd)}`} sub={`ينتهي ${new Date(r.expiresAt).toLocaleString("ar")}`} />)}
      </Section>
      <Section title="حالات البانرات">
        {d.banners.map((b: any, i: number) => <Row key={i} icon="🖼" title={`${b.paymentStatus} · ${b.status}`} right={<b>{b.count}</b>} />)}
      </Section>
      <p className="px-1 text-xs leading-5" style={{ color: "var(--app-hint)" }}>{d.note}</p>
    </div>
  );
}
