import type { Metadata } from "next";
import AdvertiseForm from "@/components/AdvertiseForm";
import { SITE_URL } from "@/lib/siteUrl";

export const metadata: Metadata = {
  title: "Advertise on Sham AI",
  description: "Book a sitewide banner on Sham AI for 7, 15, or 30 days, or sponsor tools and Telegram channels. Pay with crypto or Telegram Stars.",
  alternates: { canonical: `${SITE_URL}/en/advertise`, languages: { ar: `${SITE_URL}/advertise`, en: `${SITE_URL}/en/advertise` } },
  openGraph: { type: "website", url: `${SITE_URL}/en/advertise`, title: "Advertise on Sham AI", description: "Sitewide banner, tool, contest and Khatma sponsorships, and escrow Telegram channel ads. Fixed prices, pay with crypto or Telegram Stars.", locale: "en" },
};

const PACKAGES_EN = [
  { icon: "🖼", title: "Sitewide Banner", desc: "Image, short video, or code banner at the top of every page.", price: "7d $15 · 15d $25 · 30d $40", href: "#order" },
  { icon: "🧰", title: "Free Tool Sponsorship", desc: "Exclusive sponsor line above high-traffic daily utilities (Zakat, QR, VAT, Image Optimizer…).", price: "From $15 / week", href: "/sponsor" },
  { icon: "🏷", title: "White-Label Branded Tool", desc: "Your own branded QR or BMI calculator on a permanent link for one year.", price: "$10 / year", href: "/brand" },
  { icon: "📢", title: "Escrow Telegram Channel Ads", desc: "Pick vetted Arabic Telegram channels; funds stay in escrow until the post is verified live.", price: "From $5 / post", href: "/channels" },
  { icon: "🌙", title: "Group Khatma Sponsorship", desc: "Exclusive sponsor line in group Quran-completion updates and memorial pages.", price: "$30 / 10 days", href: "/khatma#sponsor" },
  { icon: "🏆", title: "Group Contest Sponsorship", desc: "Your brand and prize across every quiz round and weekly leaderboard.", price: "$15 / week + prize", href: "/contests#sponsor" },
  { icon: "📣", title: "Watch & Earn Campaigns", desc: "Reach real Telegram users who visit your channel or link for a reward.", price: "From $0.003 / task", href: "/watch-and-earn" },
];

export default function AdvertiseEnPage() {
  return (
    <main className="mx-auto max-w-4xl px-4 py-8">
      <h1 className="text-2xl font-extrabold">Advertise on Sham AI</h1>
      <p className="mt-2 text-sm leading-7 text-slate-600">
        Promote across every page, free utility, and Telegram channel. Fixed banner pricing: 7 days $15, 15 days $25, 30 days $40. After payment, your order goes straight to Telegram for one-click approval.
      </p>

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
      <p className="mt-3 text-sm"><a href="/en/advertise/banner" className="font-bold text-amber-700 underline">Banner pricing, details and FAQ</a></p>
      <div id="order" className="mt-6"><AdvertiseForm locale="en" /></div>
    </main>
  );
}
