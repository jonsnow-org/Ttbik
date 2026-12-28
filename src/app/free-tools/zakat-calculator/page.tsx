import type { Metadata } from "next";
import { toolMeta } from "@/lib/toolMeta";
import ZakatCalculator from "./ZakatCalculator";
import AdSlot from "@/components/AdSlot";
import ToolSeoSection from "@/components/ToolSeoSection";

export const metadata: Metadata = toolMeta("zakat-calculator", {
  title: "حاسبة الزكاة الذكية | أدوات مجانية | شام AI",
  description:
    "احسب زكاة المال والذهب والفضة والأسهم وعروض التجارة فوراً — نصاب قابل للتعديل، 2.5%. أداة عربية مجانية بلا تسجيل.",
});

function ZakatCalculatorPageBody() {
  return (
    <div className="mx-auto max-w-xl px-4 pt-4 pb-8">
      <span className="inline-block rounded-full bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-700">
        🎁 أداة مجانية بالكامل
      </span>
      <h1 className="mt-3 text-2xl font-extrabold text-slate-900">
        حاسبة الزكاة الذكية
      </h1>
      <p className="mt-2 text-slate-600">
        أدخل النقد والذهب (بعياره) والفضة والأسهم وعروض التجارة والديون — تحصل
        فوراً على ما إذا بلغ النصاب ومبلغ الزكاة 2.5%. مناسبة لرمضان ونهاية السنة
        الهجرية والحج.
      </p>
      <div className="mt-6">
        <ZakatCalculator />
      </div>
      <div className="mt-8">
        <AdSlot position="in-content" label="أسفل حاسبة الزكاة" />
      </div>
    </div>
  );
}

export default function ZakatCalculatorPage() {
  return (
    <>
      <ZakatCalculatorPageBody />
      <ToolSeoSection slug="zakat-calculator" />
    </>
  );
}
