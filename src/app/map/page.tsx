import type { Metadata } from "next";
import PageMap from "@/components/PageMap";
import { SITE_URL } from "@/lib/siteUrl";

export const metadata: Metadata = {
  title: "دليل الموقع",
  description: "كل صفحات وأدوات وخدمات شام AI في مكان واحد.",
  alternates: { canonical: `${SITE_URL}/map`, languages: { ar: `${SITE_URL}/map`, en: `${SITE_URL}/en/map` } },
};

export default function MapPage() {
  return <PageMap lang="ar" />;
}
