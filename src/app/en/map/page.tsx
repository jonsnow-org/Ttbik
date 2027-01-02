import type { Metadata } from "next";
import PageMap from "@/components/PageMap";
import { SITE_URL } from "@/lib/siteUrl";

export const metadata: Metadata = {
  title: "Site map",
  description: "Every Sham AI page, tool and service in one place.",
  alternates: { canonical: `${SITE_URL}/en/map`, languages: { ar: `${SITE_URL}/map`, en: `${SITE_URL}/en/map` } },
};

export default function EnMapPage() {
  return <PageMap lang="en" />;
}
