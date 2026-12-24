import type { Metadata } from "next";
import { toolMeta } from "@/lib/toolMeta";
import AdSlot from "@/components/AdSlot";
import BehaviorAnalytics from "./BehaviorAnalytics";
import ToolSeoSection from "@/components/ToolSeoSection";

export const metadata: Metadata = toolMeta("behavior-analytics", {
  title: "محلل سلوك الأحداث (CSV/JSON) مجاناً | شام AI",
  description:
    "الصق سجلات أحداث CSV أو JSON واحصل على ملخص سلوك المستخدمين فوراً في المتصفح — بلا تسجيل.",
});

function BehaviorAnalyticsPageBody() {
  return (
    <div className="mx-auto max-w-xl px-4 pt-4 pb-8" dir="rtl" lang="ar">
      <span className="inline-block rounded-full bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-700">
        🎁 أداة مجانية بالكامل
      </span>
      <h1 className="mt-3 text-2xl font-extrabold text-slate-900">محلل سلوك الأحداث</h1>
      <p className="mt-2 text-slate-600">
        الصق JSON أو CSV لأحداث (وقت، حدث، مستخدم) واحصل على ملخص فوري داخل المتصفح — مناسب لتجّار التطبيقات والمتاجر.
      </p>
      <div className="mt-6">
        <BehaviorAnalytics />
      </div>
      <div className="mt-8">
        <AdSlot position="in-content" label="أسفل محلل السلوك" />
      </div>
    </div>
  );
}

export default function BehaviorAnalyticsPage() {
  return (
    <>
      <BehaviorAnalyticsPageBody />
      <ToolSeoSection slug="behavior-analytics" />
    </>
  );
}
