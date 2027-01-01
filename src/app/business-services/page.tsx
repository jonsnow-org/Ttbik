import type { Metadata } from "next";
import Link from "next/link";
import AdSlot from "@/components/AdSlot";
import { SITE_URL } from "@/lib/siteUrl";
import { BUSINESS_REMOTE_CATEGORIES } from "@/lib/jobs/core";
import BusinessServicesTrackedLink from "@/components/BusinessServicesTrackedLink";

export const revalidate = 300;

export const metadata: Metadata = {
  title: "خدمات الأعمال والمشاريع",
  description: "اطلب إدارة متجرك، تنظيف بيانات شركتك، البحث عن موردين في تركيا، تنسيق الشحنات، الترجمة التجارية أو تدريباً عملياً. قارن عروض مقدمي الخدمات عبر بوت فرص العمل والمتجر.",
  alternates: { canonical: `${SITE_URL}/business-services` },
  openGraph: {
    title: "خدمات الأعمال والمشاريع | شام AI",
    description: "منصة موحدة لطلبات خدمات الأعمال، العروض المهنية، والخدمات التي يجري تجهيز شركائها.",
    url: `${SITE_URL}/business-services`,
    type: "website",
  },
};

const JOBS_BOT = "https://t.me/Saragptbotbot";

const liveServices = [
  {
    title: "إدارة متاجر واتساب وإنستغرام",
    category: BUSINESS_REMOTE_CATEGORIES[0],
    icon: "🛍️",
    desc: "اطلب إعداد كتالوج المنتجات، كتابة الأوصاف، تنظيم الرسائل والطلبات، وخطة متابعة يومية أو شهرية. اتفق مع مقدم الخدمة على نطاق التنفيذ قبل البدء.",
    tools: [{ href: "/free-tools/whatsapp-link", label: "مولّد رابط واتساب" }, { href: "/free-tools/store-net-profit", label: "حاسبة صافي ربح المتجر" }],
  },
  {
    title: "تنظيف بيانات الشركات وأتمتة الأعمال",
    category: BUSINESS_REMOTE_CATEGORIES[1],
    icon: "🧹",
    desc: "رتّب ملفات Excel وCSV، وحّد سجلات العملاء والمنتجات، وابنِ تقارير أو إجراءات آلية قابلة للمراجعة. لا ترفع بيانات سرية أو شخصية قبل الاتفاق على طريقة معالجة آمنة.",
    tools: [{ href: "/free-tools/json-workbench", label: "منسّق البيانات" }, { href: "/free-tools/invoice-generator", label: "مولّد الفواتير" }],
  },
  {
    title: "البحث عن موردين في تركيا",
    category: BUSINESS_REMOTE_CATEGORIES[2],
    icon: "🇹🇷",
    desc: "اطلب بحثاً قطاعياً عن موردين ومقارنة عروض الأسعار والحد الأدنى للطلب وشروط الشحن. لا يُمنح وصف «مورد موثوق» أو «مفحوص» إلا بعد تحقق مستقل موثق.",
    tools: [{ href: "/free-tools/profit-margin", label: "حاسبة هامش الربح" }],
  },
  {
    title: "تنسيق شحنات الاستيراد",
    category: BUSINESS_REMOTE_CATEGORIES[3],
    icon: "🚚",
    desc: "اطلب عروضاً لتنسيق الشحنة ومتابعة مراحلها مع المورد والناقل. تبقى تكاليف الجمارك والرسوم ومواعيد الوصول تقديرية إلى أن يؤكدها مزوّد الشحن المختص.",
    tools: [{ href: "/free-tools/vat-calculator", label: "حاسبة ضريبة القيمة المضافة" }],
  },
  {
    title: "الترجمة التجارية عربي–تركي",
    category: BUSINESS_REMOTE_CATEGORIES[4],
    icon: "🌐",
    desc: "اطلب ترجمة ومراجعة لغوية للعروض والفواتير والمراسلات والعقود التجارية. لا تُقدّم هذه الخدمة رأياً قانونياً ولا تصديقاً رسمياً أو توثيقاً لدى كاتب العدل؛ يلزم مترجم محلف أو مختص مخوّل عند اشتراط ذلك.",
    tools: [{ href: "/free-tools/writing-assistant", label: "مساعد الكتابة" }],
  },
  {
    title: "تدريب مهارات ومشاريع تطبيقية",
    category: BUSINESS_REMOTE_CATEGORIES[5],
    icon: "🎓",
    desc: "اطلب مدرباً لمهارة عملية مع واجبات ومشروع تطبيقي ومراجعة بشرية. لا تُعرض شهادة على أنها معتمدة لدى جهة توظيف ما لم تكن تلك الجهة قد اعترفت بها فعلاً.",
    tools: [{ href: "https://literium.ai.studio", label: "افتح Literium" }],
  },
  {
    title: "الصيانة المنزلية والخدمات المهنية",
    category: "سباك · كهربائي · نجار · ميكانيكي سيارات · فني تكييف",
    icon: "🛠️",
    desc: "المهن الأساسية موجودة بالفعل في سوق المهنيين. اختر مدينتك واكتب تفاصيل المشكلة لتصلك عروض من المختصين المتاحين. تحقق من هوية الفني ونطاق العمل والضمان معه قبل الاتفاق.",
    tools: [],
  },
];

const partnerServices = [
  {
    title: "فحص السيارات المستعملة قبل الشراء",
    icon: "🚗",
    desc: "نجهّز شبكة مراكز فحص مستقلة ونموذج تقرير موحّد بالصور والعداد والأعطال. لا نحجز فحصاً ولا نصدر تقريراً قبل التحقق من أهلية مركز الفحص ومؤهلاته.",
    note: "بانتظار مراكز فحص مؤهلة",
  },
  {
    title: "نظام تشغيل عيادات الأسنان والتجميل",
    icon: "🏥",
    desc: "منتج SaaS للمواعيد والتذكير والفواتير وإدارة العمل اليومي. لا تُجمع أو تُرفع أي بيانات مرضى في النسخة الحالية؛ نبدأ بتجربة تشغيلية لا تتضمن سجلات صحية.",
    note: "تصميم وتجربة أولية — لا توجد ملفات مرضى",
  },
  {
    title: "تجهيز ملفات الإقامة والمعاملات",
    icon: "🗂️",
    desc: "يمكننا إعداد قوائم تحقق عامة ومساعدة لغوية غير قانونية. يتقدم صاحب الطلب بنفسه عبر القنوات الحكومية الرسمية؛ لا نطلب جوازات أو وثائق هوية ولا نعد بقبول الطلب.",
    note: "معلومات عامة فقط",
    href: "https://e-ikamet.goc.gov.tr/",
    linkLabel: "بوابة الإقامة الرسمية",
  },
  {
    title: "فحص المعدات والماكينات المستعملة",
    icon: "🏭",
    desc: "نحتاج فنيين ومراكز فحص مستقلين لتوثيق الحالة والتشغيل والملحقات والملكية قبل إنشاء سوق «معدات مفحوصة». لا يُعرض أي جهاز على أنه مفحوص حالياً.",
    note: "بانتظار شركاء فحص",
  },
];

const deferredServices = [
  {
    title: "الجمعيات والصناديق الجماعية",
    icon: "🤝",
    desc: "الفكرة مؤجلة لحين مراجعة المتطلبات القانونية. لا يستقبل شام AI أو البوتات أموال المشاركين ولا تدير دورات السداد أو السحب. أي نموذج لاحق سيكون للتوثيق والتذكير فقط بعد الموافقات اللازمة.",
    note: "مؤجلة — لا تدفقات مالية",
  },
  {
    title: "التحقق والضمان الميداني",
    icon: "🧾",
    desc: "الضمان لا يكون مجرد شارة في صفحة. نحتاج عقوداً ونطاق مسؤولية وشكاوى وآلية تحقق مستقلة ومقدمي خدمة فعليين قبل أن نبيع «خدمة مضمونة» أو «مورد موثوق».",
    note: "حوكمة وثقة قبل الإطلاق",
  },
];

function SectionHeading({ eyebrow, title, desc }: { eyebrow: string; title: string; desc: string }) {
  return (
    <div className="mb-5">
      <p className="text-xs font-extrabold tracking-wide text-emerald-700">{eyebrow}</p>
      <h2 className="mt-1 text-xl font-extrabold text-slate-900 sm:text-2xl">{title}</h2>
      <p className="mt-2 max-w-3xl text-sm leading-7 text-slate-600">{desc}</p>
    </div>
  );
}

export default function BusinessServicesPage() {
  return (
    <main dir="rtl" lang="ar" className="mx-auto max-w-6xl px-4 py-8 sm:py-12">
      <section className="overflow-hidden rounded-3xl bg-gradient-to-l from-slate-950 via-slate-900 to-emerald-950 p-6 text-white shadow-xl sm:p-10">
        <span className="inline-flex rounded-full border border-emerald-300/30 bg-emerald-300/10 px-3 py-1 text-xs font-bold text-emerald-200">
          مركز خدمات الأعمال في شام AI
        </span>
        <h1 className="mt-4 max-w-3xl text-3xl font-black leading-tight sm:text-4xl">
          لا تبحث عن أداة فقط. اطلب إنجاز العمل من مختص.
        </h1>
        <p className="mt-4 max-w-3xl text-sm leading-8 text-slate-200 sm:text-base">
          اجمع احتياجك في طلب واحد، واستقبل عروضاً من أصحاب التخصصات عبر بوت فرص العمل والمتجر.
          نعرض حالة كل خدمة بوضوح: متاح لطلب العروض، أو قيد تجهيز الشركاء، أو مؤجل لحين استكمال المتطلبات.
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <BusinessServicesTrackedLink href={JOBS_BOT} target="_blank" rel="noopener noreferrer" eventName="business_service_request" className="rounded-xl bg-emerald-400 px-5 py-3 text-sm font-extrabold text-slate-950 hover:bg-emerald-300">
            افتح بوت فرص العمل واطلب خدمة
          </BusinessServicesTrackedLink>
          <BusinessServicesTrackedLink href="/shop" eventName="business_services_shop" className="rounded-xl border border-white/25 bg-white/10 px-5 py-3 text-sm font-bold text-white hover:bg-white/15">
            تصفّح متاجر البائعين
          </BusinessServicesTrackedLink>
        </div>
        <p className="mt-4 text-[11px] leading-6 text-slate-300">
          طريقة الطلب: افتح تطبيق فرص العمل داخل البوت، انتقل إلى «اطلب وهم يتنافسون»، اضغط «طلب جديد»، اختر «خدمة (يصل للمهنيين)»، ثم حدّد التخصص واكتب التفاصيل واختر مدة استقبال العروض. الميزانية اختيارية؛ بعد النشر قارن العروض السرية واختر الأنسب.
        </p>
      </section>

      <section className="mt-6 rounded-2xl border border-sky-200 bg-sky-50 p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="max-w-3xl">
            <h2 className="text-lg font-extrabold text-slate-900">هل تقدم إحدى هذه الخدمات؟ انضم كمقدم خدمة</h2>
            <p className="mt-2 text-sm leading-7 text-slate-700">
              أنشئ ملفاً مهنياً في بوت فرص العمل والمتجر، واختر تخصصك ووصف خبرتك ووسيلة التواصل. ستظهر طلبات التخصص المطابقة لك عندما تُنشر؛ ولا نضمن وجود طلبات أو عميل في كل وقت.
            </p>
            <p className="mt-2 text-xs leading-6 text-slate-600">
              خطوات التسجيل: افتح البوت ← «ملفي الشخصي» ← «تعديل الملف الشخصي» ← اختر «مهني مقدّم خدمة» ← حدّد تخصصك واحفظ الملف.
            </p>
          </div>
          <BusinessServicesTrackedLink href={JOBS_BOT} target="_blank" rel="noopener noreferrer" eventName="business_services_provider" className="inline-flex shrink-0 justify-center rounded-xl bg-sky-700 px-5 py-3 text-sm font-extrabold text-white hover:bg-sky-800">
            سجّل ملفك المهني
          </BusinessServicesTrackedLink>
        </div>
      </section>

      <section className="mt-10">
        <SectionHeading
          eyebrow="متاح الآن عبر طلبات العروض"
          title="خدمات يمكنك طلب عروض أسعار لها"
          desc="هذه التخصصات مضافة إلى قائمة مقدمي الخدمات وطلبات المنافسة الحالية. توفر عروض فعلية يعتمد على وجود مقدمي خدمة نشطين؛ إدراج التخصص لا يعني أننا فحصنا كل مقدم أو نضمن نتيجة العمل."
        />
        <div className="grid gap-4 md:grid-cols-2">
          {liveServices.map((service) => (
            <article key={service.title} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="text-2xl" aria-hidden="true">{service.icon}</span>
                  <h3 className="mt-2 text-base font-extrabold text-slate-900">{service.title}</h3>
                </div>
                <span className="shrink-0 rounded-full bg-emerald-50 px-2.5 py-1 text-[10px] font-bold text-emerald-800">يمكنك نشر طلب</span>
              </div>
              <p className="mt-3 text-sm leading-7 text-slate-600">{service.desc}</p>
              <p className="mt-2 text-xs font-semibold text-slate-500">التخصص: {service.category}</p>
              {service.tools.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-2">
                  {service.tools.map((tool) => (
                    <Link key={tool.href} href={tool.href} className="rounded-lg bg-slate-50 px-2.5 py-1.5 text-[11px] font-bold text-slate-700 hover:bg-slate-100">
                      {tool.label}
                    </Link>
                  ))}
                </div>
              )}
            </article>
          ))}
        </div>
        <div className="mt-5 rounded-2xl border border-emerald-200 bg-emerald-50 p-4">
          <p className="text-sm font-extrabold text-emerald-950">كيف تتم الصفقة؟</p>
          <p className="mt-1 text-xs leading-6 text-emerald-900">
            يرسل المختص عرضه دون الاطلاع على أسعار المنافسين، وتقارن العروض ثم تختار. بعد اختيار العرض يُتاح التواصل بين الطرفين؛ طلبات الخدمات لا تحوّل أموالاً ولا تحتفظ بها المنصة.
          </p>
          <BusinessServicesTrackedLink href={JOBS_BOT} target="_blank" rel="noopener noreferrer" eventName="business_service_request" className="mt-3 inline-flex rounded-lg bg-emerald-700 px-4 py-2 text-xs font-extrabold text-white">
            ابدأ طلبك في البوت
          </BusinessServicesTrackedLink>
        </div>
      </section>

      <section className="mt-8 rounded-2xl border border-amber-200 bg-amber-50 p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="max-w-3xl">
            <h2 className="text-lg font-extrabold text-slate-900">تريد الوصول إلى زوار شام AI؟ احجز مساحة بنر إعلانية</h2>
            <p className="mt-2 text-sm leading-7 text-slate-700">
              يظهر البنر في صفحات الموقع. اختر 7 أيام بـ15$، أو 15 يوماً بـ25$، أو 30 يوماً بـ40$، وراجع تصميم الإعلان وشروط النشر وطرق الدفع قبل تأكيد الطلب.
            </p>
          </div>
          <BusinessServicesTrackedLink href="/advertise/banner" eventName="business_services_banner" className="inline-flex shrink-0 justify-center rounded-xl bg-amber-700 px-5 py-3 text-sm font-extrabold text-white hover:bg-amber-800">
            أسعار البنرات والحجز
          </BusinessServicesTrackedLink>
        </div>
      </section>

      <div className="my-8">
        <AdSlot position="in-content" label="إعلان خدمات الأعمال" />
      </div>

      <section className="mt-10">
        <SectionHeading
          eyebrow="إطلاق مشروط بشريك مؤهل"
          title="خدمات نجهّز لها شبكة التحقق أولاً"
          desc="لن ننشر زر شراء أو شارة «موثوق» قبل وجود شريك يمكن التحقق من هويته ومؤهلاته وإثبات عمله."
        />
        <div className="grid gap-4 md:grid-cols-2">
          {partnerServices.map((service) => (
            <article key={service.title} className="rounded-2xl border border-amber-200 bg-amber-50/60 p-5">
              <span className="text-2xl" aria-hidden="true">{service.icon}</span>
              <h3 className="mt-2 text-base font-extrabold text-slate-900">{service.title}</h3>
              <p className="mt-2 text-sm leading-7 text-slate-600">{service.desc}</p>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <span className="rounded-full bg-amber-100 px-2.5 py-1 text-[10px] font-bold text-amber-900">{service.note}</span>
                {"href" in service && service.href && (
                  <a href={service.href} target="_blank" rel="noopener noreferrer" className="text-xs font-bold text-sky-800 underline">
                    {service.linkLabel}
                  </a>
                )}
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="mt-10">
        <SectionHeading
          eyebrow="لا إطلاق مالي قبل المراجعة"
          title="أفكار محفوظة لمرحلة لاحقة"
          desc="نبقيها ضمن خارطة المنتج، لكن لا نطلقها كخدمات مدفوعة أو نلمّح إلى ضمان أو حفظ أموال قبل اجتياز المراجعة القانونية والتشغيلية."
        />
        <div className="grid gap-4 md:grid-cols-2">
          {deferredServices.map((service) => (
            <article key={service.title} className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
              <span className="text-2xl" aria-hidden="true">{service.icon}</span>
              <h3 className="mt-2 text-base font-extrabold text-slate-900">{service.title}</h3>
              <p className="mt-2 text-sm leading-7 text-slate-600">{service.desc}</p>
              <span className="mt-3 inline-block rounded-full bg-slate-200 px-2.5 py-1 text-[10px] font-bold text-slate-700">{service.note}</span>
            </article>
          ))}
        </div>
      </section>

      <section className="mt-10 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-lg font-extrabold text-slate-900">ابدأ بالأدوات المجانية ثم وسّع عملك</h2>
        <p className="mt-2 text-sm leading-7 text-slate-600">
          شام AI يوفر أدوات تساعد أصحاب الأعمال قبل شراء الخدمة: حساب الربحية، إعداد الفواتير، وروابط واتساب. أما كتابة المحتوى والتعلّم والتحضير الأولي فيمكن أن يستفيد من Literium، مع مراجعة بشرية لأي تسليم مهني حساس.
        </p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Link href="/free-tools/store-net-profit" className="rounded-xl bg-slate-900 px-4 py-2.5 text-xs font-bold text-white">حاسبة ربح المتجر</Link>
          <Link href="/free-tools/invoice-generator" className="rounded-xl border border-slate-300 px-4 py-2.5 text-xs font-bold text-slate-700">إنشاء فاتورة</Link>
          <Link href="/free-tools/whatsapp-link" className="rounded-xl border border-slate-300 px-4 py-2.5 text-xs font-bold text-slate-700">رابط واتساب للطلب</Link>
          <a href="https://literium.ai.studio" target="_blank" rel="noopener noreferrer" className="rounded-xl border border-slate-300 px-4 py-2.5 text-xs font-bold text-slate-700">افتح Literium</a>
        </div>
      </section>

      <p className="mt-8 text-[11px] leading-6 text-slate-500">
        شام AI وسيط لاكتشاف مقدمي الخدمات ومقارنة العروض في مسار طلب الخدمات الحالي. لا يعني ظهور تخصص أن مقدم الخدمة حاصل على اعتماد أو أن العمل مضمون. اتفق على السعر والنطاق والموعد والضمان المكتوب مباشرة قبل التنفيذ.
      </p>
    </main>
  );
}
