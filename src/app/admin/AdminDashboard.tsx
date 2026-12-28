"use client";

import Link from "next/link";

// The owner's site console: only what is still used. Money is not here: it is controlled from «🏦 الخزينة» in the platform bot (@Admen10bot).
const NAV_GROUPS = [
  {
    title: "الإدارة والأدوات",
    description: "منشئ البوتات وأدوات المالك",
    links: [
      { href: "/admin-tools", icon: "🛠️", title: "أدوات الأدمن", detail: "أدوات المالك والمنشئات الخاصة" },
      { href: "/bots", icon: "🤖", title: "منشئ البوتات", detail: "إنشاء وإدارة البوتات" },
      { href: "/admin/platform", icon: "🖥️", title: "البوتات المُنشأة", detail: "حالة البوتات المنشأة ومتابعتها" },
    ],
  },
  {
    title: "الإعلانات",
    description: "مراجعة الإعلانات والحملات",
    links: [
      { href: "/admin/promo", icon: "📣", title: "الترويج والإعلانات", detail: "مراجعة الإعلانات والحملات (المال في «الخزينة» ببوت المنصة)" },
    ],
  },
  {
    title: "المراقبة والتحليل",
    description: "متابعة القرارات والأداء",
    links: [
      { href: "/admin/auto-decisions", icon: "⚙️", title: "القرارات الآلية", detail: "سجل قرارات البوتات وأسبابها" },
      { href: "/admin/analytics", icon: "📊", title: "إحصائيات الزوار", detail: "الزيارات ومؤشرات الاستخدام" },
    ],
  },
] as const;

export default function AdminDashboard() {
  return (
    <main dir="rtl" className="min-h-screen bg-slate-50 px-3 py-5 sm:px-5 sm:py-8">
      <div className="mx-auto max-w-7xl space-y-6">
        <header className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
          <p className="text-xs font-bold tracking-wide text-sky-700">SHAM AI · OWNER CONSOLE</p>
          <h1 className="mt-2 text-2xl font-extrabold text-slate-950 sm:text-3xl">لوحة التحكم</h1>
          <p className="mt-2 text-sm text-slate-600">كل المال والمدفوعات من «🏦 الخزينة» داخل بوت المنصة @Admen10bot.</p>
        </header>

        <section aria-label="أقسام لوحة التحكم" className="grid gap-4 xl:grid-cols-3">
          {NAV_GROUPS.map((group) => (
            <div key={group.title} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
              <div className="mb-4 border-b border-slate-100 pb-3">
                <h2 className="text-base font-extrabold text-slate-900">{group.title}</h2>
                <p className="mt-1 text-xs text-slate-500">{group.description}</p>
              </div>
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-1">
                {group.links.map((link) => (
                  <Link key={link.href} href={link.href} className="group flex min-h-24 items-start gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 transition hover:border-sky-300 hover:bg-sky-50">
                    <span aria-hidden="true" className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-xl shadow-sm">{link.icon}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block font-bold text-slate-900 group-hover:text-sky-800">{link.title}</span>
                      <span className="mt-1 block text-xs leading-5 text-slate-500">{link.detail}</span>
                    </span>
                  </Link>
                ))}
              </div>
            </div>
          ))}
        </section>
      </div>
    </main>
  );
}
