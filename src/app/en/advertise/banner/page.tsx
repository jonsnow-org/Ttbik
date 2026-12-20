import type { Metadata } from "next";
import BannerLanding from "@/components/advertise/BannerLanding";
import { SITE_URL } from "@/lib/siteUrl";

const title = "Banner advertising on Sham AI: pricing and payment";
const description = "Book an image, video or code banner at the top of every Sham AI page: 7 days $15, 15 days $25, 30 days $40. Pay with USDT, other crypto or Telegram Stars; automatic review and a views and clicks report.";
export const metadata: Metadata = {
  title,
  description,
  alternates: { canonical: `${SITE_URL}/en/advertise/banner`, languages: { ar: `${SITE_URL}/advertise/banner`, en: `${SITE_URL}/en/advertise/banner` } },
  openGraph: { type: "website", url: `${SITE_URL}/en/advertise/banner`, title, description, locale: "en" },
  twitter: { card: "summary", title, description },
};
export default function Page() { return <BannerLanding locale="en" />; }
