/**
 * Public changelog for the Telegram channel (src/lib/channelPublisher.ts).
 *
 * Add an entry here whenever something ships that USERS will care about —
 * a new bot feature, a new tool, a fix they'd notice. The channel publisher
 * posts each entry once, automatically, at its next run.
 *
 * NEVER add here (this file is published word for word to a public channel):
 * - anything owner-only: admin panels, activation codes, creator passwords,
 *   moderation/report handling, stats, broadcast tools, env vars, SQL;
 * - infrastructure details: hosting, servers, outages, costs, secrets;
 * - Nova AI, or "Sham" on its own (the site brand "Sham AI" / "شام AI" is fine since the 2026-10-03 rename).
 * Write it the way a user would read it: what they can now do, and where.
 */
export type ChangelogEntry = {
  id: string; // stable, never reused
  date: string; // YYYY-MM-DD
  title: string;
  body: string; // 1–4 short lines, user-facing only
  url: string; // where the user goes to try it
};

export const CHANNEL_CHANGELOG: ChangelogEntry[] = [
  {
    id: "2027-01-01-banner-inventory",
    date: "2027-01-01",
    title: "📣 احجز بنر إعلاني على شام AI",
    body:
      "اختر مدة الإعلان: 7 أيام بـ15$، أو 15 يوماً بـ25$، أو 30 يوماً بـ40$.\\n" +
      "راجع التصميم وشروط النشر وطرق الدفع قبل تأكيد الحجز، وتابع المشاهدات والنقرات من تقرير الحملة. لا نضمن عدداً معيناً من النتائج.",
    url: "https://ttbik-gate.jonsnowx1r.workers.dev/advertise/banner",
  },
  {
    id: "2027-01-01-business-services",
    date: "2027-01-01",
    title: "🏢 مركز خدمات الأعمال في شام AI",
    body:
      "انشر طلباً لإدارة متجر، أو تنظيف بيانات شركة، أو البحث عن موردين في تركيا، أو تنسيق شحنة، أو ترجمة تجارية، أو تدريب عملي.\\n" +
      "قارن العروض السرية واختر المناسب؛ توفر مقدم خدمة نشط يختلف حسب التخصص.",
    url: "https://ttbik-gate.jonsnowx1r.workers.dev/business-services",
  },
  {
    id: "2026-09-24-guess-word",
    date: "2026-09-24",
    title: "🎯 لعبة جديدة: خمّن الكلمة",
    body: "كلمة عربية جديدة كل يوم وست محاولات لتخمينها، مع ألوان تدلّك على الحروف الصحيحة. شارك نتيجتك مع أصدقائك!",
    url: "https://ttbik-gate.jonsnowx1r.workers.dev/guess-word",
  },
  {
    id: "2026-09-25-blood-bank",
    date: "2026-09-25",
    title: "🩸 «نبض» — بنك دم فوري في البوت الطبي",
    body:
      "تحتاج دماً لمريض؟ انشر طلباً فيصل فوراً لكل متبرع بفصيلة متوافقة قريب منك.\n" +
      "تستطيع التبرع؟ سجّل فصيلتك لتصلك النداءات القريبة فقط، وأنقذ حياة بضغطة.",
    url: "https://t.me/Adsbyeadsbot",
  },
  {
    id: "2026-09-25-tenders",
    date: "2026-09-25",
    title: "🏷 «اطلب وهم يتنافسون» في بوت فرص العمل والمتجر",
    body:
      "اكتب ما تحتاجه مرة واحدة — سبّاك، مصمم، أو منتج معيّن — فتصلك عروض أسعار من المختصين في منطقتك.\n" +
      "العروض سرية فيقدّم كلٌّ أفضل سعر، وأنت تقارن وتختار.",
    url: "https://t.me/Saragptbotbot",
  },
  {
    id: "2026-09-25-confessions",
    date: "2026-09-25",
    title: "🎭 بوت الاعترافات المجهولة",
    body:
      "صندوقك الخاص لتصلك رسائل واعترافات مجهولة من أصدقائك.\n" +
      "ردّ عليها، تفاعل بـ ❤️ 😂 🔥، وتابع المحادثة دون أن تنكشف هوية أحد.",
    url: "https://t.me/ie3terafatbot",
  },
  {
    id: "2026-09-30-life-counter",
    date: "2026-09-30",
    title: "⏱️ أداة جديدة: عدّاد عمرك الحيّ",
    body:
      "اكتب تاريخ ميلادك وشاهد عمرك يعدّ بالثواني لحظة بلحظة، مع نبضات قلبك وبرجك وموعد عيد ميلادك القادم.\n" +
      "ثم شارك بطاقتك مع أصدقائك!",
    url: "https://ttbik-gate.jonsnowx1r.workers.dev/free-tools/life-counter",
  },
  {
    id: "2026-10-19-talking-photo",
    date: "2026-10-19",
    title: "🗣️ أداة جديدة: اجعل أي صورة تتكلم",
    body:
      "ارفع صورة شخصية أو رسماً، ثم أضف صوتك أو ملفاً صوتياً، فتتحرك الشفاه والرأس مع الصوت، ويمكنك تغيير الصوت (أنثى، طفلة، روبوت…).\n" +
      "كل شيء داخل متصفحك دون رفع ملفاتك، وتنزّل فيديو قصيراً. استعمل صوراً تملكها أو بإذن أصحابها.",
    url: "https://ttbik-gate.jonsnowx1r.workers.dev/free-tools/talking-photo",
  },
  {
    id: "2026-11-20-tools-studio",
    date: "2026-11-20",
    title: "استوديو الأدوات المجانية",
    body:
      "كل الأدوات المجانية صارت في صفحة واحدة: ابحث بالاسم أو اختر تصنيفاً بين الحساب والتواريخ والصور والكتابة والتجارة والألعاب.\n" +
      "آخر أربع أدوات فتحتها تبقى محفوظة في متصفحك.",
    url: "https://ttbik-gate.jonsnowx1r.workers.dev/tools",
  },

];
