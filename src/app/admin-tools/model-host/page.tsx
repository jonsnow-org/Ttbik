import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { isOwnerServer } from "@/lib/isOwner";
import ModelHostPanel from "./ModelHostPanel";

export const metadata: Metadata = { title: "استضافة النماذج على Oracle | أدوات الأدمن", robots: { index: false, follow: false } };

export default async function ModelHostPage() {
  if (!await isOwnerServer()) redirect("/admin/login?next=/admin-tools/model-host");
  return (
    <div className="mx-auto max-w-2xl px-4 py-12">
      <h1 className="text-2xl font-extrabold text-slate-900 sm:text-3xl">استضافة النماذج على Oracle</h1>
      <p className="mt-2 text-slate-600">اضغط الزر، انسخ الأمر، والصقه في «Run command» على جهاز Oracle. الكود يعمل مرة واحدة خلال 20 دقيقة ولا شيء تتذكره.</p>
      <ModelHostPanel />
    </div>
  );
}
