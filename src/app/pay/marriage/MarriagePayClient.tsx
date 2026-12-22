"use client";

/**
 * The former NOWPayments page remains as an explanatory landing page for old links.
 * New digital-feature invoices are disabled; in-Telegram purchases are funded with Stars.
 */
export default function MarriagePayClient({ justPaid }: { uid: string; justPaid: boolean }) {
  return (
    <main dir="rtl" className="mx-auto flex min-h-screen max-w-lg items-center bg-slate-950 px-5 py-12 text-white">
      <section className="w-full rounded-3xl border border-white/10 bg-white/5 p-6 text-center shadow-2xl">
        <div className="text-4xl">⭐</div>
        <h1 className="mt-3 text-xl font-bold">شحن رصيد بوت التعارف والزواج</h1>
        {justPaid ? (
          <p className="mt-3 text-sm leading-7 text-white/70">وصلت من رابط دفع سابق. إذا كانت الفاتورة قد صدرت قبل إيقاف هذا المسار، فسيعالج إشعار الدفع السابق تلقائياً. لا تنشئ دفعة جديدة من هذه الصفحة.</p>
        ) : (
          <p className="mt-3 text-sm leading-7 text-white/70">شراء الميزات الرقمية داخل بوت تيليجرام والتطبيق المصغّر يتم عبر نجوم تيليجرام فقط. ارجع إلى محادثة البوت وافتح «💰 رصيدي وإيداع» لاختيار باقة Stars.</p>
        )}
        <p className="mt-4 text-xs text-white/45">100 نجمة = $1 من الرصيد الداخلي. لا توجد هنا عملية دفع جديدة.</p>
        <a href="https://t.me/Saragptbot" className="mt-5 inline-flex rounded-2xl bg-gradient-to-l from-pink-600 to-orange-200 px-5 py-3 font-bold text-slate-950">العودة إلى بوت التعارف</a>
      </section>
    </main>
  );
}
