import type { Metadata } from "next";
import AdvertiseForm from "@/components/AdvertiseForm";
import { SITE_URL } from "@/lib/siteUrl";

export const metadata: Metadata = {
  title: "Advertise on Sham AI",
  description: "Book a sitewide banner on Sham AI for 7, 15, or 30 days, choose a combined growth bundle, or sponsor tools and Telegram channels. Pay with crypto or Telegram Stars.",
  alternates: { canonical: `${SITE_URL}/en/advertise`, languages: { ar: `${SITE_URL}/advertise`, en: `${SITE_URL}/en/advertise` } },
};

const PACKAGES_EN = [
  { icon: "🖼", title: "Sitewide Banner", desc: "Image, short video, or code banner at the top of every page.", price: "7d $15 · 15d $25 · 30d $40", href: "#order" },
  { icon: "🧰", title: "Free Tool Sponsorship", desc: "Exclusive sponsor line above high-traffic daily utilities (Zakat, QR, VAT, Image Optimizer…).", price: "From $15 / week", href: "/sponsor" },
  { icon: "🏷", title: "White-Label Branded Tool", desc: "Your own branded QR or BMI calculator on a permanent link for one year.", price: "$10 / year", href: "/brand" },
  { icon: "📢", title: "Escrow Telegram Channel Ads", desc: "Pick vetted Arabic Telegram channels; funds stay in escrow until the post is verified live.", price: "From $5 / post", href: "/channels" },
  { icon: "🌙", title: "Group Khatma Sponsorship", desc: "Exclusive sponsor line in group Quran-completion updates and memorial pages.", price: "$30 / 10 days", href: "/khatma#sponsor" },
  { icon: "🏆", title: "Group Contest Sponsorship", desc: "Your brand and prize across every quiz round and weekly leaderboard.", price: "$15 / week + prize", href: "/contests#sponsor" },
  { icon: "📣", title: "Watch & Earn Campaigns", desc: "Reach real Telegram users who visit your channel or link for a reward.", price: "From $0.003 / task", href: "/watch-and-earn" },
  { icon: "🤖", title: "Ready Bot Templates & Mini Apps", desc: "Launch your own branded ads, jobs/store, streak, or FAQ bot (11+ templates).", price: "From $4 / mo · yearly & lifetime", href: "/bots" },
];

const BUNDLES_EN = [
  {
    name: "Starter Bundle",
    price: "$29",
    value: "Standalone value ~$30+",
    badge: "Quick launch",
    items: ["7-day sitewide banner ($15)", "1-week free-tool sponsorship ($15)", "Private views & clicks report link"],
    href: "#order",
  },
  {
    name: "Growth Bundle",
    price: "$59",
    value: "Best balance",
    badge: "Most popular",
    featured: true,
    items: ["15-day sitewide banner ($25)", "2-week free-tool sponsorship ($30)", "Watch & Earn or verified channel post"],
    href: "#order",
  },
  {
    name: "Dominance Bundle",
    price: "$99",
    value: "Maximum reach",
    badge: "For brands & launches",
    items: ["30-day sitewide banner ($40)", "10-day Khatma ($30) or contest sponsor ($15)", "Escrow Telegram promotion + report"],
    href: "#order",
  },
];

export default function AdvertiseEnPage() {
  return (
    <main className="mx-auto max-w-4xl px-4 py-8">
      <h1 className="text-2xl font-extrabold">Advertise on Sham AI</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">
        Promote across every page, free utility, and Telegram channel. Fixed banner pricing: 7 days $15, 15 days $25, 30 days $40. After payment, your order goes straight to Telegram for one-click approval.
      </p>

      <section className="mt-6" aria-label="Growth Bundles">
        <h2 className="text-lg font-extrabold text-slate-900">Combined Growth Bundles</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          {BUNDLES_EN.map((b) => (
            <div
              key={b.name}
              className={`flex flex-col rounded-2xl border p-4 ${b.featured ? "border-amber-400 bg-amber-50/60 shadow-sm" : "bg-white"}`}
            >
              <span className={`w-fit rounded-full px-2.5 py-0.5 text-[11px] font-bold ${b.featured ? "bg-amber-500 text-white" : "bg-slate-100 text-slate-700"}`}>
                {b.badge}
              </span>
              <p className="mt-2 text-base font-extrabold">{b.name}</p>
              <p className="mt-1 text-2xl font-black text-amber-700">{b.price}</p>
              <p className="text-[11px] text-slate-500">{b.value}</p>
              <ul className="mt-3 flex-1 space-y-1.5 text-xs leading-5 text-slate-700">
                {b.items.map((it) => (
                  <li key={it}>✓ {it}</li>
                ))}
              </ul>
              <a
                href={b.href}
                className={`mt-4 block rounded-xl px-3 py-2 text-center text-xs font-bold transition ${b.featured ? "bg-amber-500 text-white hover:bg-amber-600" : "bg-slate-900 text-white hover:bg-slate-800"}`}
              >
                Book now
              </a>
            </div>
          ))}
        </div>
      </section>

      <h2 className="mt-8 text-lg font-extrabold text-slate-900">Individual Promotion Products</h2>
      <section className="mt-3 grid gap-3 sm:grid-cols-2" aria-label="Promotion products">
        {PACKAGES_EN.map((p) => (
          <a key={p.href} href={p.href} className="rounded-2xl border bg-white p-4 hover:border-amber-400">
            <p className="font-extrabold">{p.icon} {p.title}</p>
            <p className="mt-1 text-sm text-slate-600">{p.desc}</p>
            <p className="mt-2 text-sm font-bold text-amber-700">{p.price}</p>
          </a>
        ))}
      </section>

      <p className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs leading-6 text-slate-600">
        Payment methods: 💎 Crypto (NOWPayments: USDT, TON, BTC, and more), ⭐ Telegram Stars, or direct USDT (TRC20) with a unique amount. Payments confirm automatically and every advertiser receives a private live stats link.
      </p>
      <div id="order" className="mt-6"><AdvertiseForm locale="en" /></div>
    </main>
  );
}
