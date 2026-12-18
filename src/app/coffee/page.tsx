import type { Metadata } from "next";
import { EDITORIAL_TABS } from "@/config/navigation";
import CopyText from "@/components/CopyText";
import { usdtAddress } from "@/lib/usdtWallet";

export const metadata: Metadata = {
  title: "قهوة للموقع",
  description: "تبرع اختياري بقيمة فنجان قهوة لدعم شام AI. ليس استثماراً ولا يمنح ميزة داخل الموقع.",
  alternates: { canonical: "/coffee" },
};

const WIDGET_SRC =
  "https://nowpayments.io/embeds/donation-widget?api_key=bf92c613-36ef-4e53-b43d-337698c76642";

// ?lang=en: the English tool pages link here. USDT (TRC20) straight to the owner's wallet comes first (no KYC, no holds); the NOWPayments widget stays for other coins.
export default async function CoffeePage({ searchParams }: { searchParams: Promise<{ lang?: string }> }) {
  const en = (await searchParams).lang === "en";
  const wallet = usdtAddress();
  return (
    <main className="mx-auto max-w-3xl px-4 py-8 text-slate-900" lang={en ? "en" : "ar"} dir={en ? "ltr" : "rtl"}>
      <p className="text-sm font-bold text-amber-700">{en ? "Optional support" : "دعم اختياري"}</p>
      <h1 className="mt-1 text-2xl font-extrabold">{en ? "Buy Sham AI a coffee" : "قهوة للموقع"}</h1>
      <p className="mt-3 text-sm leading-7 text-slate-600">
        {en
          ? "A coffee-sized donation keeps the free tools running. It is not a purchase or an investment and gives no access or profit."
          : "تبرع بقيمة فنجان قهوة لاستمرار الموقع. ليس شراء خدمة، ولا استثماراً، ولا يمنح صلاحية أو ربحاً."}
      </p>
      {wallet ? (
        <section className="mt-5 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm leading-7">
          <h2 className="font-extrabold text-emerald-900">{en ? "💵 USDT (TRC20), direct" : "💵 USDT ‏(TRC20) مباشرة"}</h2>
          <p className="text-slate-700">{en ? "Send any amount of USDT on the TRON (TRC20) network to this address. Only TRC20: other networks lose the coins." : "أرسل أي مبلغ USDT على شبكة TRON ‏(TRC20) إلى هذا العنوان. شبكة TRC20 فقط، فالإرسال عبر شبكة أخرى يُضيّع المبلغ."}</p>
          <div className="mt-2"><CopyText value={wallet} label={en ? "Copy address" : "نسخ العنوان"} done={en ? "✓ Copied" : "✓ نُسخ"} /></div>
        </section>
      ) : null}
      <p className="mt-5 text-sm text-slate-600">{en ? "Other coins, through NOWPayments:" : "عملات أخرى عبر NOWPayments:"}</p>
      <div className="mt-6 overflow-hidden rounded-2xl border border-slate-200 bg-white">
        <iframe
          src={WIDGET_SRC}
          title="تبرع قهوة"
          width="346"
          height="623"
          className="mx-auto block max-w-full"
          style={{ border: 0, overflowY: "hidden" }}
        />
      </div>
      <nav className="mt-8 flex flex-wrap gap-2 text-sm">
        {EDITORIAL_TABS.map((tab) => (
          <a key={tab.id} href={tab.href} className="rounded-full border border-slate-300 px-3 py-1 text-slate-700">
            {tab.label}
          </a>
        ))}
      </nav>
    </main>
  );
}
