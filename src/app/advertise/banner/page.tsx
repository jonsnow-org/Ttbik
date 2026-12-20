import type { Metadata } from "next";
import BannerLanding from "@/components/advertise/BannerLanding";
import { SITE_URL } from "@/lib/siteUrl";

const title = "إعلان بنر على موقع شام AI: الأسعار وطرق الدفع";
const description = "احجز بنر صورة أو فيديو أو كود يظهر أعلى كل صفحات شام AI: 7 أيام بـ15$، 15 يومًا بـ25$، 30 يومًا بـ40$. دفع بـUSDT أو عملات رقمية أو نجوم تيليجرام، ومراجعة آلية سريعة وتقرير بالمشاهدات والنقرات.";
export const metadata: Metadata = {
  title,
  description,
  alternates: { canonical: `${SITE_URL}/advertise/banner`, languages: { ar: `${SITE_URL}/advertise/banner`, en: `${SITE_URL}/en/advertise/banner` } },
  openGraph: { type: "website", url: `${SITE_URL}/advertise/banner`, title, description, locale: "ar" },
  twitter: { card: "summary", title, description },
};
export default function Page() { return <BannerLanding locale="ar" />; }
