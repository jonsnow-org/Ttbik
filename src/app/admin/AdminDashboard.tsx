"use client";

import Link from "next/link";
import { useEffect, useState, useCallback } from "react";
import type { Order } from "@/types";

const NAV_GROUPS = [
  {
    title: "الإدارة والأدوات",
    description: "إدارة منشئي البوتات والأدوات والربط",
    links: [
      { href: "/admin-tools", icon: "🛠️", title: "أدوات الأدمن", detail: "أدوات المالك والمنشئات الخاصة" },
      { href: "/bots", icon: "🤖", title: "منشئ البوتات", detail: "إنشاء وإدارة البوتات" },
      { href: "/admin/nova", icon: "✨", title: "لوحة Nova AI", detail: "مراقبة Nova واشتراكاتها" },
      { href: "/admin/telegram-grok", icon: "🔗", title: "ربط تيليجرام", detail: "إعداد ربط تيليجرام لجروك" },
    ],
  },
  {
    title: "الإعلانات والإيرادات",
    description: "طابور الإعلانات والتحصيل والعمولات",
    links: [
      { href: "/admin/promo", icon: "📣", title: "الترويج والإعلانات", detail: "حالة الحملات ودفتر التحصيل" },
      { href: "/admin/revenue", icon: "💵", title: "الإيرادات", detail: "الإيرادات المسجلة ومصادرها" },
    ],
  },
  {
    title: "المراقبة والتحليل",
    description: "متابعة القرارات والأداء والتشغيل",
    links: [
      { href: "/admin/auto-decisions", icon: "⚙️", title: "القرارات الآلية", detail: "سجل قرارات البوتات وأسبابها" },
      { href: "/admin/analytics", icon: "📊", title: "إحصائيات الزوار", detail: "الزيارات ومؤشرات الاستخدام" },
      { href: "/admin/platform", icon: "🖥️", title: "البوتات المُنشأة", detail: "حالة البوتات المنشأة ومتابعتها" },
    ],
  },
] as const;

export default function AdminDashboard() {
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await fetch("/api/admin/orders", { cache: "no-store" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "تعذّر تحميل طلبات الإدارة.");
      setOrders(Array.isArray(data.orders) ? data.orders : []);
      setLoadError("");
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "تعذّر الاتصال بخدمة الطلبات.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const interval = setInterval(() => void load(), 8000);
    return () => clearInterval(interval);
  }, [load]);

  async function decide(id: string, action: "approve" | "reject") {
    setBusyId(id);
    setActionMessage("");
    try {
      const res = await fetch(\`/api/admin/orders/${id}/decision\`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "تعذّر حفظ قرار الطلب.");
      setActionMessage(action === "approve" ? "تم اعتماد الطلب." : "تم رفض الطلب.");
      await load();
    } catch (error) {
      setActionMessage(error instanceof Error ? error.message : "تعذّر تنفيذ القرار.");
    } finally {
      setBusyId(null);
    }
  }

  const pending = orders.filter((o) => o.status === "pending");
  const others = orders.filter((o) => o.status !== "pending");

  return (
    <main dir="rtl" className="min-h-screen bg-slate-50 px-3 py-5 sm:px-5 sm:py-8">
      <div className="mx-auto max-w-7xl space-y-6">
        <header className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <p className="text-xs font-bold tracking-wide text-sky-700">SHAM AI · OWNER CONSOLE</p>
              <h1 className="mt-2 text-2xl font-extrabold text-slate-950 sm:text-3xl">لوحة التحكم</h1>
              <p className="mt-2 text-sm text-slate-600">
                وصول منظم إلى إدارة البوتات والإعلانات والإيرادات والمراقبة.
              </p>
            </div>
            <div className="min-w-36 rounded-2xl bg-slate-950 px-5 py-4 text-white">
              <p className="text-xs text-slate-300">طلبات الخدمات بانتظار القرار</p>
              <p className="mt-1 text-3xl font-extrabold tabular-nums">
                {loadError && orders.length === 0 ? "—" : pending.length}
              </p>
              {loading && <p className="mt-1 text-xs text-slate-300">جارٍ التحميل...</p>}
            </div>
          </div>
          <p className="mt-5 rounded-xl bg-sky-50 px-4 py-3 text-sm text-sky-900">
            إدارة البوتات (البث والإعلانات الإجبارية والإحصائيات والسحوبات) متاحة من أمر <code className="font-mono">/admin</code> داخل بوت تيليجرام نفسه.
          </p>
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
                  <Link
                    key={link.href}
                    href={link.href}
                    className="group flex min-h-24 items-start gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 transition hover:border-sky-300 hover:bg-sky-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-sky-600"
                  >
                    <span aria-hidden="true" className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-xl shadow-sm">
                      {link.icon}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block font-bold text-slate-900 group-hover:text-sky-800">{link.title}</span>
                      <span className="mt-1 block text-xs leading-5 text-slate-500">{link.detail}</span>
                    </span>
                    <span aria-hidden="true" className="pt-1 text-slate-400 transition group-hover:-translate-x-1 group-hover:text-sky-700">←</span>
                  </Link>
                ))}
              </div>
            </div>
          ))}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-lg font-extrabold text-slate-900">طلبات الخدمات</h2>
              <p className="mt-1 text-xs text-slate-500">تحديث تلقائي كل 8 ثوانٍ · آخر 100 طلب</p>
            </div>
            <span className="rounded-full bg-amber-50 px-3 py-1 text-xs font-bold text-amber-800">
              {pending.length} قيد الانتظار
            </span>
          </div>

          {loadError && (
            <div role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              تعذّر تحديث الطلبات: {loadError}
              {orders.length > 0 && <span className="block mt-1 text-xs">نعرض آخر بيانات ناجحة حتى لا نظهر الطابور فارغاً بسبب عطل مؤقت.</span>}
            </div>
          )}
          {actionMessage && <p role="status" className="mt-3 rounded-xl bg-slate-100 px-4 py-2 text-sm text-slate-700">{actionMessage}</p>}

          {loading && orders.length === 0 ? (
            <p className="py-8 text-center text-sm text-slate-500">جارٍ تحميل الطلبات...</p>
          ) : pending.length === 0 && !loadError ? (
            <p className="py-8 text-center text-sm text-slate-500">لا توجد طلبات بانتظار القرار حالياً.</p>
          ) : pending.length > 0 ? (
            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              {pending.map((o) => (
                <article key={o.id} className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="font-mono text-xs text-slate-500">{o.order_code}</p>
                      <h3 className="mt-1 font-bold text-slate-950">{o.services?.name_ar || "طلب خدمة"}</h3>
                    </div>
                    <p className="text-lg font-extrabold tabular-nums text-sky-800">${Number(o.amount_usd || 0).toFixed(2)}</p>
                  </div>
                  <div className="mt-3 grid gap-2 text-sm text-slate-600 sm:grid-cols-2">
                    <p>العميل: {o.customer_name}</p>
                    <p className="break-all">التواصل: {o.customer_contact}</p>
                    <p>
                      طريقة الدفع: {o.payment_method === "bank" ? "تحويل بنكي" : o.payment_method === "crypto_auto" ? "NOWPayments" : "USDT يدوي"}
                    </p>
                    <p className="break-all">مرجع التحويل: {o.transfer_reference}</p>
                  </div>
                  <div className="mt-4 flex flex-wrap gap-2">
                    <button
                      disabled={busyId === o.id}
                      onClick={() => decide(o.id, "approve")}
                      className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-bold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {busyId === o.id ? "جارٍ الحفظ..." : "اعتماد الطلب"}
                    </button>
                    <button
                      disabled={busyId === o.id}
                      onClick={() => decide(o.id, "reject")}
                      className="rounded-xl border border-red-200 bg-white px-4 py-2 text-sm font-bold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      رفض الطلب
                    </button>
                  </div>
                </article>
              ))}
            </div>
          ) : null}

          {others.length > 0 && (
            <div className="mt-6 border-t border-slate-100 pt-5">
              <h3 className="mb-3 font-bold text-slate-700">الطلبات السابقة</h3>
              <div className="space-y-2">
                {others.map((o) => (
                  <div key={o.id} className="grid gap-1 rounded-xl border border-slate-200 px-3 py-3 text-sm sm:grid-cols-[1fr_1.2fr_auto] sm:items-center">
                    <span className="font-mono text-xs text-slate-500">{o.order_code}</span>
                    <span className="font-medium">{o.services?.name_ar || "طلب خدمة"}</span>
                    <span className={o.status === "approved" ? "font-bold text-emerald-700" : "font-bold text-slate-500"}>
                      {o.status === "approved" ? "تم الاعتماد" : "مرفوض"}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
