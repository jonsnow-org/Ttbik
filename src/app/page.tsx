import Link from "next/link";
import AdSlot from "@/components/AdSlot";
import { FREE_TOOLS } from "@/lib/freeTools";
import { SERVICE_LINKS } from "@/config/navigation";

// Full literal class strings so Tailwind's scanner generates them.
const TOOL_GRADIENTS = [
  "from-emerald-500 to-teal-700",
  "from-sky-500 to-blue-700",
  "from-amber-500 to-orange-700",
  "from-rose-500 to-pink-700",
  "from-violet-500 to-purple-700",
  "from-cyan-500 to-sky-700",
  "from-fuchsia-500 to-purple-700",
  "from-lime-600 to-green-700",
];
import BotCards from "@/components/BotCards";
import TodayStrip from "@/components/TodayStrip";
import SectionBackdrop from "@/components/SectionBackdrop";
import { latestEvent } from "@/lib/eventsIndex";
import { latestNewsItem } from "@/lib/newsItems";
import { daysUntil, nextRamadan } from "@/lib/ramadan";

export const revalidate = 30;

const ATHAR_APP_URL = (process.env.NEXT_PUBLIC_ATHAR_URL || "https://athar-meta.jonsnowx1r.workers.dev").replace(/\/$/, "");
const ATHAR_BOT_URL = (process.env.NEXT_PUBLIC_ATHAR_BOT_URL || "https://t.me/AtharDaysBot").trim();

// what visitors actually open most (page_views, the 60 days to 2027-01-01): shown on the first screen
const POPULAR = [
  { href: "/prayer-times", label: "🕌 مواقيت الصلاة" },
  { href: "/free-tools/zakat-calculator", label: "💰 حاسبة الزكاة" },
  { href: "/free-tools/pregnancy-calculator", label: "🤰 حاسبة الحمل" },
  { href: "/free-tools/cv-generator", label: "📄 سيرة ذاتية" },
  { href: "/free-tools/writing-assistant", label: "✍️ مساعد الكتابة" },
  { href: "/free-tools/life-counter", label: "⏳ عدّاد العمر" },
];

export default async function HomePage() {
  const news = latestNewsItem();
  const event = latestEvent();
  // the season's pages on the first screen in the two months before Ramadan and during it
  const ramadan = nextRamadan();
  const toRamadan = ramadan.days.length ? daysUntil(ramadan.days[0]) : 999;

  return (
    <div>
      <section className="relative overflow-hidden bg-hero-glow bg-white">
        <SectionBackdrop />
        <div className="mx-auto grid max-w-6xl items-center gap-8 px-4 pb-10 pt-8 sm:pb-14 sm:pt-12 md:grid-cols-2">
          <div className="text-center md:text-right">
            <span className="inline-block rounded-full border border-brand-200 bg-brand-50 px-4 py-1.5 text-xs font-bold text-brand-700">
              أدوات تعمل فعلياً — وليست ملفات للتحميل
            </span>
            <h1 className="mt-5 text-3xl font-extrabold leading-tight text-slate-900 sm:text-5xl">
              أدوات عربية مجانية تعمل فوراً
            </h1>
            <p className="mt-4 text-base text-slate-600 sm:text-lg">
              احسب، حوّل، وصمّم مباشرة من المتصفح، بلا تسجيل ولا تحميل — وتصفّح بوتاتنا الجاهزة أدناه.
            </p>
            {toRamadan <= 60 && (
              <Link href="/ramadan" className="mt-5 block rounded-2xl bg-gradient-to-l from-indigo-700 to-violet-700 px-4 py-3 text-sm font-bold text-white shadow-md">
                🌙 {toRamadan > 0 ? `بقي ${toRamadan} يوماً على رمضان ${ramadan.hijriYear}` : `رمضان ${ramadan.hijriYear} مبارك`} — إمساكية مدينتك ←
              </Link>
            )}
            <nav aria-label="الأكثر استخداماً" className="mt-5 grid grid-cols-2 gap-2 sm:grid-cols-3">
              {POPULAR.map((t) => (
                <Link key={t.href} href={t.href} className="rounded-2xl bg-white px-3 py-3 text-sm font-bold text-slate-800 shadow-sm ring-1 ring-brand-200 transition hover:-translate-y-0.5 hover:shadow-md">
                  {t.label}
                </Link>
              ))}
            </nav>
            <div className="mt-5 flex flex-wrap items-center justify-center gap-3 md:justify-start">
              <Link href="/tools" className="rounded-full bg-emerald-600 px-5 py-2.5 text-sm font-bold text-white hover:bg-emerald-700">
                ابدأ بالأدوات المجانية
              </Link>
              <Link href="/bots" className="rounded-full border border-indigo-200 bg-indigo-50 px-5 py-2.5 text-sm font-bold text-indigo-700">
                🤖 منشئ البوتات
              </Link>
              <Link href="/news" className="rounded-full border border-sky-200 bg-sky-50 px-5 py-2.5 text-sm font-bold text-sky-800 hover:bg-sky-100">
                📰 الأخبار
              </Link>
            </div>
          </div>
          <div className="relative mx-auto hidden w-full max-w-md md:block">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/img/phone-apps.jpg" alt="هاتف يعرض تطبيقات التواصل وتليجرام" width={1000} height={667} className="h-64 w-full rounded-3xl object-cover shadow-2xl ring-1 ring-slate-200 sm:h-80" />
          </div>
        </div>
      </section>

      <TodayStrip
        latestEvent={event && { slug: event.slug, title: event.title }}
        latestNews={news && { slug: news.slug, title: news.title }}
      />

      <section id="free-tools" className="mx-auto max-w-6xl scroll-mt-24 px-4 py-8">
        <div>
          <h2 className="text-xl font-extrabold text-slate-900 sm:text-2xl">🎁 أدوات مجانية بالكامل</h2>
          <p className="mt-1 text-sm text-slate-600">بلا تسجيل، بلا حدود استخدام — أو <Link href="/tools" className="font-bold text-emerald-700">افتح الاستوديو</Link> للبحث والتصنيف.</p>
        </div>
        <div className="mt-5 grid grid-cols-2 gap-4 lg:grid-cols-3">
          {FREE_TOOLS.map((tool, index) => (
            <Link
              key={tool.href}
              href={tool.href}
              className={`flex flex-col rounded-2xl bg-gradient-to-br ${TOOL_GRADIENTS[index % TOOL_GRADIENTS.length]} p-4 text-white shadow-md transition hover:-translate-y-1 hover:shadow-xl sm:p-5`}
            >
              <h3 className="text-base font-extrabold leading-snug sm:text-lg">{tool.title}</h3>
              <p className="mt-2 text-xs leading-relaxed text-white/85 sm:text-sm">{tool.desc}</p>
            </Link>
          ))}
        </div>
        {/* Literium is our own product (not a paid ad): say what it is; utm lets its analytics count visitors we send */}
        <a
          href="https://literium.ai.studio/?utm_source=sham&utm_medium=home"
          target="_blank"
          rel="noopener noreferrer"
          className="mt-6 flex items-center justify-between gap-4 overflow-hidden rounded-2xl border border-brand-200 bg-gradient-to-l from-brand-50 to-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md"
        >
          <div>
            <span className="inline-block rounded-full bg-brand-100 px-2.5 py-0.5 text-[11px] font-bold text-brand-700">من مشاريعنا</span>
            <h3 className="mt-2 text-lg font-bold text-slate-900">✍️ ليتيريوم — اكتب واقرأ المقالات</h3>
            <p className="mt-1 text-sm text-slate-600">منصة عربية للمقالات والتغريدات، مع مساعد كتابة بالذكاء الاصطناعي.</p>
          </div>
          <span className="shrink-0 rounded-full bg-brand-600 px-4 py-2 text-sm font-bold text-white">افتحها ←</span>
        </a>
      </section>

      <section id="services" className="mx-auto max-w-6xl scroll-mt-24 px-4 py-8">
        <h2 className="text-xl font-extrabold text-slate-900 sm:text-2xl">🧭 خدمات وأرباح</h2>
        <p className="mt-1 text-sm text-slate-600">حوالات، إعلانات القنوات، ختمات ومسابقات الجروبات، ومتاجر البائعين.</p>
        <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
          {SERVICE_LINKS.map((s) => (
            <Link key={s.href} href={s.href} className="rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200 transition hover:-translate-y-0.5 hover:shadow-md">
              <h3 className="text-sm font-extrabold leading-snug text-slate-900 sm:text-base">{s.label}</h3>
              <p className="mt-1 text-xs leading-5 text-slate-600">{s.desc}</p>
            </Link>
          ))}
        </div>
      </section>

      <div className="mx-auto max-w-6xl px-4 py-2">
        <AdSlot position="in-content" label="بين الأقسام" />
      </div>

      <section className="mx-auto max-w-6xl px-4 py-8">
        <div>
          <h2 className="text-xl font-extrabold text-slate-900 sm:text-2xl">🤖 جرّب بوتاتنا الآن على تليجرام</h2>
          <p className="mt-1 text-sm text-slate-600">بوتات حقيقية تعمل الآن — افتحها وجرّبها مباشرة.</p>
        </div>
        <BotCards />
      </section>

      <section className="mx-auto max-w-6xl px-4 pb-2">
        <div className="relative rounded-2xl bg-gradient-to-l from-sky-700 to-indigo-900 p-5 pb-12 text-white shadow-lg">
          <span className="rounded-full bg-sky-300/25 px-2.5 py-0.5 text-[11px] font-bold text-sky-100">مدونة · أخبار · أحداث · مقالات</span>
          <h2 className="mt-2 text-lg font-extrabold sm:text-xl">مركز المدونة والأخبار</h2>
          <p className="mt-1 text-xs text-white/80 sm:text-sm">أخبار عاجلة، أحداث يومية، ومقالات — الأقسام في مكان واحد.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href="/news" className="rounded-full bg-white px-4 py-2 text-sm font-extrabold text-slate-900">📰 الأخبار</Link>
            <Link href="/events" className="rounded-full border border-white/50 bg-white/10 px-4 py-2 text-sm font-bold text-white hover:bg-white/20">🗓️ الأحداث</Link>
            <Link href="/articles" className="rounded-full border border-white/50 bg-white/10 px-4 py-2 text-sm font-bold text-white hover:bg-white/20">✍️ المقالات</Link>
            <Link href="/digest" className="rounded-full border border-white/50 bg-white/10 px-4 py-2 text-sm font-bold text-white hover:bg-white/20">☀️ ملخص اليوم</Link>
          </div>
          <Link href="/en" className="absolute bottom-3 left-3 rounded-full bg-white px-2.5 py-1 text-[11px] font-extrabold text-slate-900">EN</Link>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-8">
        <h2 className="text-xl font-extrabold text-slate-900 sm:text-2xl">لماذا شام AI؟</h2>
        <div className="mt-5 grid gap-4 sm:grid-cols-3">
          {[
            { img: "/img/community.jpg", alt: "أصدقاء يعملون معاً", t: "مجاني وبلا تسجيل", d: "أدوات حسابية وتصميمية تعمل فوراً داخل المتصفح، بدون حساب وبدون حدود استخدام." },
            { img: "/img/analytics.jpg", alt: "لوحة إحصائيات", t: "عربية وسريعة على الجوال", d: "واجهات عربية بالكامل تعمل بسلاسة على أي هاتف، مع نتائج فورية ومشاركة بضغطة واحدة." },
            { img: "/img/payment.jpg", alt: "دفع إلكتروني", t: "دفع موحّد وواضح", d: "عملات رقمية أو نجوم تليجرام بخطوات واحدة في كل البوتات، ويُضاف الرصيد تلقائياً." },
          ].map((f) => (
            <div key={f.t} className="overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-slate-200">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={f.img} alt={f.alt} loading="lazy" width={900} height={600} className="h-40 w-full object-cover" />
              <div className="p-4">
                <h3 className="font-extrabold text-slate-900">{f.t}</h3>
                <p className="mt-1 text-sm leading-6 text-slate-600">{f.d}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 pb-8">
        <div className="flex flex-col gap-4 rounded-2xl bg-gradient-to-l from-amber-600 to-slate-900 p-5 text-white shadow-lg sm:flex-row sm:items-center sm:justify-between">
          <div>
            <span className="rounded-full bg-amber-300/25 px-2.5 py-0.5 text-[11px] font-bold text-amber-100">رموز · شبكة TON · Gram</span>
            <h2 className="mt-2 text-lg font-extrabold sm:text-xl">🕰 أثر: رمز واحد لكل يوم في التقويم</h2>
            <p className="mt-1 text-xs text-white/80 sm:text-sm">يوم ميلادك أو زواجك أو يوم تحبه، رمز حيّ يومض ويدور وينضج كلما طال بقاؤه عندك.</p>
          </div>
          <div className="flex shrink-0 flex-wrap gap-2">
            <a href={ATHAR_APP_URL} className="rounded-full bg-white px-4 py-2 text-sm font-extrabold text-slate-900">افتح أثر ←</a>
            {ATHAR_BOT_URL && <a href={ATHAR_BOT_URL} className="rounded-full border border-white/60 px-4 py-2 text-sm font-bold text-white">بوت تيليجرام</a>}
            <Link href="/bot/athar" className="rounded-full border border-white/60 px-4 py-2 text-sm font-bold text-white">ما هو أثر؟</Link>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 pb-8">
        <div className="rounded-2xl bg-gradient-to-l from-violet-700 to-slate-900 p-5 text-white shadow-lg">
          <span className="rounded-full bg-violet-300/25 px-2.5 py-0.5 text-[11px] font-bold text-violet-100">عملات · شبكة TON</span>
          <h2 className="mt-2 text-lg font-extrabold sm:text-xl">🪙 أنشئ عملتك الرقمية، أو انضم إلى قافلة زنوبيا</h2>
          <p className="mt-1 text-xs text-white/80 sm:text-sm">منصة تدمر لانش تطلق عملتك على شبكة TON بلا برمجة وبرسوم ظاهرة قبل التأكيد، وعملة زنوبيا (ZNB) تحمل اسم ملكة تدمر. ليست نصيحة مالية.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href="/bot/palmyra-launch" className="rounded-full bg-white px-4 py-2 text-sm font-extrabold text-slate-900">🚀 منصة تدمر لانش</Link>
            <Link href="/bot/zenobia" className="rounded-full border border-white/60 px-4 py-2 text-sm font-bold text-white">👑 عملة زنوبيا وجواز طريق الحرير</Link>
          </div>
        </div>
      </section>
    </div>
  );
}
