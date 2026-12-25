import type { Metadata } from "next";
import { dealByCode } from "@/lib/channels/exchange";
import { PayButtons } from "@/components/channels/ExchangeClient";
import { REMIT_BOT_USERNAME } from "@/config/navigation";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "طلب إعلان في قناة", robots: { index: false } };

const STATUS: Record<string, string> = {
  PENDING_PAYMENT: "بانتظار الدفع", PAID: "مدفوع ومحفوظ لدى المنصة. بانتظار نشر صاحب القناة.", POSTED: "نُشر، قيد التحقق.",
  VERIFIED: "تحققنا من النشر ✅", RELEASED: "مكتمل ✅", REFUNDED: "أُعيد المبلغ", CANCELLED: "ملغى",
};

export default async function DealPage({ params }: { params: Promise<{ code: string }> }) {
  const code = decodeURIComponent((await params).code).toUpperCase();
  const d = await dealByCode(code).catch(() => null);
  if (!d) return <main className="mx-auto max-w-xl px-4 py-8"><h1 className="text-xl font-extrabold">الطلب غير موجود</h1></main>;
  if (d.kind === "ASSET_SALE") {
    // Crypto checkout for a Telegram asset purchase returns here; the deal itself is followed in the platform bot's asset market.
    const waiting = d.status === "PENDING_PAYMENT";
    return (
      <main className="mx-auto max-w-xl px-4 py-8">
        <h1 className="text-xl font-extrabold">{waiting ? "⏳ بانتظار تأكيد الدفع" : "✅ تم استلام الدفع، تابع الصفقة في البوت"}</h1>
        <p className="mt-2 text-sm">شراء أصل {d.channel} · <span dir="ltr" className="font-mono">{d.code}</span></p>
        <p className="mt-3 text-sm leading-6 text-slate-600">{waiting
          ? "قد يستغرق تأكيد الدفعة بضع دقائق. تابع حالة الصفقة من «سوق الأصول» داخل البوت."
          : "المبلغ محفوظ لدى المنصة ولا يُصرف للبائع قبل التحقق من نقل الملكية. تابع خطوات التسليم من «سوق الأصول» داخل البوت."}</p>
        <a className="mt-4 inline-block rounded-xl bg-sky-600 px-4 py-2 text-sm font-bold text-white" href={`https://t.me/${REMIT_BOT_USERNAME}`}>فتح البوت</a>
        <p className="mt-4 text-xs leading-6 text-slate-500">للتواصل راسل الأدمن مع الكود {d.code}.</p>
      </main>
    );
  }
  return (
    <main className="mx-auto max-w-xl px-4 py-8">
      <p className="text-xs text-slate-500">احفظ هذه الصفحة لمتابعة طلبك</p>
      <h1 className="text-xl font-extrabold">{d.kind === "BADGE" ? `☑️ توثيق @${d.channel}` : `إعلان في @${d.channel}`} · {d.code}</h1>
      <p className="mt-2 text-sm">الحالة: <b>{STATUS[d.status] || d.status}</b></p>
      {d.post_link && <p className="mt-1 text-sm">المنشور: <a dir="ltr" className="text-sky-700 underline" href={d.post_link}>{d.post_link}</a></p>}
      {d.ad_text && <p className="mt-3 whitespace-pre-wrap rounded-xl bg-slate-50 p-3 text-sm">{d.ad_text}</p>}
      <div className="mt-4"><PayButtons code={d.code} price={d.price} done={d.status !== "PENDING_PAYMENT"} /></div>
      <p className="mt-4 text-xs leading-6 text-slate-500">الضمان: المبلغ لا يُحوَّل لصاحب القناة إلا بعد التحقق من وجود منشورك. إن لم يُنشر خلال 72 ساعة من الدفع يُعاد إليك. للتواصل راسل الأدمن مع الكود {d.code}.</p>
    </main>
  );
}
