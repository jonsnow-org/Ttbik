import Link from "next/link";
import { PAGE_GROUPS } from "@/config/pageDirectory";

/** The list of every public page in one language; each row also links to its twin in the other language when there is one. */
export default function PageMap({ lang }: { lang: "ar" | "en" }) {
  const other = lang === "ar" ? "en" : "ar";
  return (
    <main className="mx-auto max-w-5xl px-4 py-8" dir={lang === "ar" ? "rtl" : "ltr"} lang={lang}>
      <h1 className="text-2xl font-extrabold text-slate-900">{lang === "ar" ? "دليل الموقع" : "Site map"}</h1>
      <p className="mt-2 text-sm text-slate-600">
        {lang === "ar" ? "كل صفحات شام AI في مكان واحد." : "Every Sham AI page in one place."}{" "}
        <Link href={lang === "ar" ? "/en/map" : "/map"} hrefLang={other} className="font-bold text-brand-700">{lang === "ar" ? "English" : "العربية"}</Link>
      </p>
      {PAGE_GROUPS.map((g) => {
        const rows = g.pages.filter((p) => p[lang]);
        if (!rows.length) return null;
        return (
          <section key={g.id} className="mt-8">
            <h2 className="text-lg font-extrabold text-slate-900">{g[lang]}</h2>
            <ul className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {rows.map((p) => (
                <li key={p[lang]!.href} className="flex items-center justify-between gap-2 rounded-xl bg-white px-3 py-2 text-sm ring-1 ring-slate-200">
                  <Link href={p[lang]!.href} className="font-bold text-slate-800 hover:text-brand-700">{p[lang]!.label}</Link>
                  {p[other] && p[other]!.href !== p[lang]!.href && (
                    <Link href={p[other]!.href} hrefLang={other} className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-bold text-slate-600">{other === "en" ? "EN" : "عربي"}</Link>
                  )}
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </main>
  );
}
