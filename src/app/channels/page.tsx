import type { Metadata } from "next";
import { publicListings } from "@/lib/channels/exchange";
import { GRADE_LABEL, normalizeChannel, type Grade } from "@/lib/channels/auditRules";
import { JoinForm, OrderForm } from "@/components/channels/ExchangeClient";
import AuditForm from "@/components/channels/AuditForm";
import { SITE_URL } from "@/lib/siteUrl";
import { CREATOR_COIN_BUTTON, CREATOR_COIN_PITCH, creatorCoinUrl } from "@/lib/botApp/buttons";
import { exchangeShowcase } from "@/lib/liveContent/channelShowcase";

export const metadata: Metadata = {
  title: "بورصة القنوات: إعلانات تيليجرام بضمان الدفع",
  description: "أعلن في قنوات تيليجرام عربية بأرقام مشاهدة مفحوصة، وادفع بضمان: المبلغ محفوظ حتى يُنشر إعلانك ونتحقق منه. وأصحاب القنوات يستلمون 85% من كل صفقة.",
  alternates: { canonical: `${SITE_URL}/channels` },
};
export const dynamic = "force-dynamic";

const fmt = (n: number | null) => (n == null ? "—" : n.toLocaleString("ar-EG"));

export default async function ChannelsExchange({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const [listings, params, showcase] = await Promise.all([publicListings().catch(() => []), searchParams, exchangeShowcase("ar").catch(() => null)]);
  const rawChannel = typeof params.channel === "string" ? params.channel : "";
  const initialChannel = normalizeChannel(rawChannel) || "";
  const initialAdText = typeof params.adText === "string" ? params.adText.slice(0, 1500) : "";
  let initialTargetUrl = "";
  try {
    const candidate = new URL(typeof params.targetUrl === "string" ? params.targetUrl : "");
    if (candidate.protocol === "https:" && candidate.hostname === "literium.ai.studio") initialTargetUrl = candidate.toString();
  } catch { /* ignore invalid or untrusted prefill URLs */ }
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-2xl font-extrabold">📣 بورصة القنوات</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">إعلانات في قنوات تيليجرام عربية بأرقام مفحوصة. ادفع بالنجوم أو العملات الرقمية، والمبلغ يبقى لدى المنصة حتى يُنشر إعلانك ونتحقق من المنشور. لم يُنشر؟ يُعاد إليك.</p>
      <section className="mt-5 rounded-2xl border bg-white p-4">
        <p className="mb-2 text-sm font-bold">🔎 افحص أي قناة مجاناً قبل أن تدفع</p>
        <AuditForm />
      </section>
      <section className="mt-6" aria-label="القنوات المعروضة">
        <h2 className="text-lg font-extrabold">القنوات المعروضة</h2>
        {listings.length === 0 && <p className="mt-2 text-sm text-slate-500">البورصة جديدة. كن أول قناة معروضة من الأسفل.</p>}
        <div className="mt-3 space-y-3">
          {listings.map((l) => (
            <div key={l.username} className="rounded-2xl border bg-white p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-extrabold">{l.verifiedUntil ? "☑️ " : ""}{l.title} <a dir="ltr" className="text-sm text-sky-700" href={`https://t.me/${l.username}`} target="_blank" rel="noopener noreferrer">@{l.username}</a></p>
                  <p className="text-xs text-slate-500">مشتركون {fmt(l.subscribers)} · مشاهدات المنشور {fmt(l.medianViews)} · وصول {l.reachPct ?? "—"}% ({GRADE_LABEL[l.grade as Grade] || "—"}) · <a className="underline" href={`/channel-audit/${l.username}`}>التقرير</a></p>
                </div>
              </div>
              <OrderForm listing={{ ...l, gradeLabel: GRADE_LABEL[l.grade as Grade] || "" }} initialAdText={initialAdText} initialTargetUrl={initialTargetUrl} />
            </div>
          ))}
        </div>
      </section>
      {showcase && listings.length < 4 && (
        <section className="mt-6" aria-label="قنوات من مشاريع شام AI">
          <h2 className="text-lg font-extrabold">📚 دليل: قنوات من مشاريع شام AI</h2>
          <p className="mt-1 text-xs text-slate-500">قنوات حقيقية يديرها فريق شام AI، بأرقامها العامة من تيليجرام. هذا دليل وليس عرض بيع.</p>
          <div className="mt-3 space-y-3">
            {showcase.channels.map((c) => (
              <a key={c.username} href={c.url} target="_blank" rel="noopener noreferrer" className="block rounded-2xl border bg-white p-4 hover:border-sky-400">
                <span className="rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-bold text-sky-800">{c.badge}</span>
                <p className="mt-1 font-extrabold">{c.title} <span dir="ltr" className="text-sm text-sky-700">@{c.username}</span></p>
                <p className="text-xs text-slate-500">{c.about}{c.subscribers ? " · مشتركون " + fmt(c.subscribers) : ""}{c.medianViews ? " · مشاهدات المنشور " + fmt(c.medianViews) : ""}</p>
              </a>
            ))}
            {listings.length === 0 && showcase.educational.map((x) => (
              <div key={x.id} className="rounded-2xl border border-dashed bg-amber-50/40 p-4" data-kind="educational">
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-900">{x.badge}</span>
                <p className="mt-1 font-extrabold">{x.icon} {x.title}</p>
                <p className="text-xs text-slate-500">{x.sub}</p>
              </div>
            ))}
          </div>
          <div className="mt-4 rounded-2xl border bg-amber-50 p-4">
            <p className="font-extrabold">📣 أعلن هنا</p>
            <p className="mt-1 text-sm text-slate-600">ضع قناتك أو منتجك أمام جمهور حقيقي. الدفع بـ USDT (TRC20) أولاً.</p>
            <div className="mt-2 flex flex-wrap gap-2 text-sm font-bold">
              <a href="/sponsor" className="rounded-xl bg-amber-500 px-3 py-2 text-white">رعاية من $15</a>
              <a href="/advertise" className="rounded-xl border px-3 py-2">كل الباقات</a>
            </div>
          </div>
        </section>
      )}
      <section id="join" className="mt-8 rounded-2xl border bg-white p-4">
        <h2 className="text-lg font-extrabold">صاحب قناة؟ اعرضها مجاناً</h2>
        <p className="mb-3 mt-1 text-sm text-slate-600">حدد سعر منشورك، أثبت ملكيتك بكود صغير في الوصف، واستلم طلبات مدفوعة مسبقاً. تستلم 85% بعد التحقق من النشر.</p>
        <JoinForm initialChannel={initialChannel} />
      </section>
      <section className="mt-4 rounded-2xl border bg-white p-4">
        <h2 className="text-lg font-extrabold">🪙 عملة لجمهورك</h2>
        <p className="mb-3 mt-1 text-sm leading-7 text-slate-600">{CREATOR_COIN_PITCH}</p>
        <a href={creatorCoinUrl("channels")} className="inline-block rounded-xl bg-slate-900 px-4 py-2 text-sm font-bold text-white">{CREATOR_COIN_BUTTON}</a>
      </section>
    </main>
  );
}
