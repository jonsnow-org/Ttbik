import SponsorForm from "@/components/SponsorForm";

import type { Metadata } from "next";

export const metadata: Metadata = { title: "رعاية أدوات شام AI المجانية", description: "ارعَ أداة مجانية من أدوات شام AI وتظهر أمام مستخدميها، بخطوات واضحة وأسعار معلنة." };

export default async function SponsorPage({ searchParams }: { searchParams: Promise<{ tool?: string; lang?: string }> }) {
  const { tool, lang } = await searchParams;
  const en = lang === "en";
  return (
    <main className="mx-auto max-w-xl px-4 py-10" lang={en ? "en" : "ar"} dir={en ? "ltr" : "rtl"}>
      <h1 className="mb-2 text-2xl font-extrabold">{en ? "Sponsor a free tool" : "رعاية أداة"}</h1>
      <p className="mb-4 text-sm text-slate-600">{en ? "One line above the tool, on its Arabic and English pages. No visitor tracking. Pay with USDT (TRC20), other crypto or Telegram Stars; the line goes live after a quick review." : "سطر واحد أعلى الأداة في صفحتيها العربية والإنجليزية. بلا جمع أرقام. ادفع USDT ‏(TRC20) أو عملات أخرى أو نجوم تيليجرام، وبعد مراجعة سريعة يظهر السطر."}</p>
      <SponsorForm initial={tool || ""} en={en} />
    </main>
  );
}
