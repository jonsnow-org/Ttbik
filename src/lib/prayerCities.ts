export type PrayerMethodId = "umm_al_qura" | "egyptian" | "mwl" | "karachi";

export type PrayerCity = {
  slug: string;
  nameAr: string;
  countryAr: string;
  lat: number;
  lng: number;
  tz: string;
  method: PrayerMethodId;
  methodLabel: string;
  note: string;
};

/** زوايا توافق طرق adhan الشائعة (بدون حزمة جديدة في هذا الدفع لتفادي كسر القفل). */
export const METHOD_ANGLES: Record<PrayerMethodId, { fajr: number; isha: number; maghribMin: number }> = {
  umm_al_qura: { fajr: 18.5, isha: 0, maghribMin: 90 },
  egyptian: { fajr: 19.5, isha: 17.5, maghribMin: 0 },
  mwl: { fajr: 18, isha: 17, maghribMin: 0 },
  karachi: { fajr: 18, isha: 18, maghribMin: 0 },
};

export const PRAYER_CITIES: PrayerCity[] = [
  { slug: "riyadh", nameAr: "الرياض", countryAr: "السعودية", lat: 24.7136, lng: 46.6753, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "عاصمة نجد. الحساب على توقيت الرياض وطريقة أم القرى (العشاء بعد المغرب بـ90 دقيقة)." },
  { slug: "jeddah", nameAr: "جدة", countryAr: "السعودية", lat: 21.4858, lng: 39.1925, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "على البحر الأحمر، أقرب من مكة. الشروق يتقدم دقائق قليلة عن الرياض بسبب خط الطول." },
  { slug: "makkah", nameAr: "مكة المكرمة", countryAr: "السعودية", lat: 21.3891, lng: 39.8579, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "اتجاه القبلة من هنا قريب من الصفر. المصدر المرجعي لطريقة أم القرى." },
  { slug: "madinah", nameAr: "المدينة المنورة", countryAr: "السعودية", lat: 24.5247, lng: 39.5692, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "شمال مكة على نفس خط الطول تقريباً؛ الفجر يتأخر قليلاً عن مكة في الشتاء." },
  { slug: "dammam", nameAr: "الدمام", countryAr: "السعودية", lat: 26.4207, lng: 50.0888, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "شرق المملكة على الخليج. الغروب بعد الرياض بعدة دقائق." },
  { slug: "taif", nameAr: "الطائف", countryAr: "السعودية", lat: 21.2703, lng: 40.4158, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "شرق مكة على ارتفاع أعلى. الحساب فلكي على مستوى البحر؛ الارتفاع قد يؤثر على الشفق عملياً." },
  { slug: "abha", nameAr: "أبها", countryAr: "السعودية", lat: 18.2164, lng: 42.5053, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "عسير. خط عرض أجنبي من الرياض فالنهار أقرب إلى الاعتدال على مدار السنة." },
  { slug: "tabuk", nameAr: "تبوك", countryAr: "السعودية", lat: 28.3838, lng: 36.555, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "شمال غرب المملكة. النهار الصيفي أطول من الرياض بسبب خط العرض." },
  { slug: "hail", nameAr: "حائل", countryAr: "السعودية", lat: 27.5114, lng: 41.6907, tz: "Asia/Riyadh", method: "umm_al_qura", methodLabel: "أم القرى", note: "شمال نجد. نفس طريقة أم القرى وتوقيت الرياض." },
  { slug: "cairo", nameAr: "القاهرة", countryAr: "مصر", lat: 30.0444, lng: 31.2357, tz: "Africa/Cairo", method: "egyptian", methodLabel: "الهيئة المصرية", note: "حساب الهيئة المصرية العامة للمساحة: فجر 19.5° وعشاء 17.5°. التوقيت أفريقيا/القاهرة." },
  { slug: "alexandria", nameAr: "الإسكندرية", countryAr: "مصر", lat: 31.2001, lng: 29.9187, tz: "Africa/Cairo", method: "egyptian", methodLabel: "الهيئة المصرية", note: "على المتوسط، شمال غرب القاهرة؛ الفجر أبكر من الصعيد في الصيف." },
  { slug: "giza", nameAr: "الجيزة", countryAr: "مصر", lat: 30.0131, lng: 31.2089, tz: "Africa/Cairo", method: "egyptian", methodLabel: "الهيئة المصرية", note: "ملاصقة للقاهرة غرب النيل. الأوقات تختلف عن القاهرة بثوانٍ لا دقائق." },
  { slug: "aswan", nameAr: "أسوان", countryAr: "مصر", lat: 24.0889, lng: 32.8998, tz: "Africa/Cairo", method: "egyptian", methodLabel: "الهيئة المصرية", note: "جنوب مصر. النهار أقرب إلى الاعتدال من القاهرة." },
  { slug: "luxor", nameAr: "الأقصر", countryAr: "مصر", lat: 25.6872, lng: 32.6396, tz: "Africa/Cairo", method: "egyptian", methodLabel: "الهيئة المصرية", note: "الصعيد. نفس طريقة الهيئة المصرية وتوقيت القاهرة." },
  { slug: "dubai", nameAr: "دبي", countryAr: "الإمارات", lat: 25.2048, lng: 55.2708, tz: "Asia/Dubai", method: "umm_al_qura", methodLabel: "أم القرى (شائع محلياً)", note: "توقيت الإمارات UTC+4. لا تعتمد الدولة طريقة واحدة ملزمة؛ نعتمد أم القرى ونوضح ذلك." },
  { slug: "abu-dhabi", nameAr: "أبوظبي", countryAr: "الإمارات", lat: 24.4539, lng: 54.3773, tz: "Asia/Dubai", method: "umm_al_qura", methodLabel: "أم القرى (شائع محلياً)", note: "غرب دبي قليلاً؛ الغروب يسبق دبي بدقيقة إلى ثلاث." },
  { slug: "sharjah", nameAr: "الشارقة", countryAr: "الإمارات", lat: 25.3463, lng: 55.4209, tz: "Asia/Dubai", method: "umm_al_qura", methodLabel: "أم القرى (شائع محلياً)", note: "شمال شرق دبي. الأوقات قريبة من دبي مع فرق دقائق." },
  { slug: "ajman", nameAr: "عجمان", countryAr: "الإمارات", lat: 25.4052, lng: 55.5136, tz: "Asia/Dubai", method: "umm_al_qura", methodLabel: "أم القرى (شائع محلياً)", note: "ملاصقة للشارقة. نفس الطريقة والتوقيت." },
  { slug: "doha", nameAr: "الدوحة", countryAr: "قطر", lat: 25.2854, lng: 51.531, tz: "Asia/Qatar", method: "umm_al_qura", methodLabel: "أم القرى", note: "توقيت قطر. الطريقة الأقرب المعتمدة في المساجد الكبرى أم القرى." },
  { slug: "kuwait", nameAr: "الكويت", countryAr: "الكويت", lat: 29.3759, lng: 47.9774, tz: "Asia/Kuwait", method: "umm_al_qura", methodLabel: "أم القرى", note: "شمال الخليج. النهار الصيفي أطول من الرياض بسبب خط العرض." },
  { slug: "manama", nameAr: "المنامة", countryAr: "البحرين", lat: 26.2285, lng: 50.586, tz: "Asia/Bahrain", method: "umm_al_qura", methodLabel: "أم القرى", note: "جزيرة قريبة من الدمام؛ الأوقات شبه متطابقة مع الخبر." },
  { slug: "muscat", nameAr: "مسقط", countryAr: "عُمان", lat: 23.588, lng: 58.3829, tz: "Asia/Muscat", method: "mwl", methodLabel: "رابطة العالم الإسلامي", note: "شرق الجزيرة. رابطة العالم الإسلامي (فجر 18° عشاء 17°) شائعة في عُمان." },
  { slug: "amman", nameAr: "عمّان", countryAr: "الأردن", lat: 31.9454, lng: 35.9284, tz: "Asia/Amman", method: "egyptian", methodLabel: "الهيئة المصرية", note: "بلاد الشام. نعتمد الهيئة المصرية كما في بلاد الشام حسب O11." },
  { slug: "irbid", nameAr: "إربد", countryAr: "الأردن", lat: 32.5556, lng: 35.85, tz: "Asia/Amman", method: "egyptian", methodLabel: "الهيئة المصرية", note: "شمال عمّان. نفس الطريقة والتوقيت." },
  { slug: "zarqa", nameAr: "الزرقاء", countryAr: "الأردن", lat: 32.0836, lng: 36.1, tz: "Asia/Amman", method: "egyptian", methodLabel: "الهيئة المصرية", note: "شرق عمّان. الأوقات قريبة مع فرق دقائق." },
  { slug: "damascus", nameAr: "دمشق", countryAr: "سوريا", lat: 33.5138, lng: 36.2765, tz: "Asia/Damascus", method: "egyptian", methodLabel: "الهيئة المصرية", note: "سوريا ضمن نطاق الهيئة المصرية في توجيه O11." },
  { slug: "aleppo", nameAr: "حلب", countryAr: "سوريا", lat: 36.2021, lng: 37.1343, tz: "Asia/Damascus", method: "egyptian", methodLabel: "الهيئة المصرية", note: "شمال سوريا. النهار الصيفي أطول من دمشق قليلاً بسبب خط العرض." },
  { slug: "homs", nameAr: "حمص", countryAr: "سوريا", lat: 34.7324, lng: 36.7137, tz: "Asia/Damascus", method: "egyptian", methodLabel: "الهيئة المصرية", note: "وسط سوريا شمال دمشق. نفس الطريقة والتوقيت مع فرق دقائق." },
  { slug: "hama", nameAr: "حماة", countryAr: "سوريا", lat: 35.1318, lng: 36.7578, tz: "Asia/Damascus", method: "egyptian", methodLabel: "الهيئة المصرية", note: "على العاصي شمال حمص. الأوقات قريبة من حمص." },
  { slug: "latakia", nameAr: "اللاذقية", countryAr: "سوريا", lat: 35.5317, lng: 35.7901, tz: "Asia/Damascus", method: "egyptian", methodLabel: "الهيئة المصرية", note: "على الساحل غرب حماة؛ الغروب بعد الداخل بدقائق." },
  { slug: "idlib", nameAr: "إدلب", countryAr: "سوريا", lat: 35.9306, lng: 36.6339, tz: "Asia/Damascus", method: "egyptian", methodLabel: "الهيئة المصرية", note: "شمال غرب سوريا قرب حلب. نفس الطريقة والتوقيت." },
  { slug: "deir-ez-zor", nameAr: "دير الزور", countryAr: "سوريا", lat: 35.3359, lng: 40.1408, tz: "Asia/Damascus", method: "egyptian", methodLabel: "الهيئة المصرية", note: "شرق سوريا على الفرات؛ الفجر والمغرب يسبقان دمشق بنحو ربع ساعة." },
  { slug: "beirut", nameAr: "بيروت", countryAr: "لبنان", lat: 33.8938, lng: 35.5018, tz: "Asia/Beirut", method: "egyptian", methodLabel: "الهيئة المصرية", note: "ساحل المتوسط. الغروب بعد دمشق بدقائق بسبب الغرب." },
  { slug: "baghdad", nameAr: "بغداد", countryAr: "العراق", lat: 33.3152, lng: 44.3661, tz: "Asia/Baghdad", method: "karachi", methodLabel: "جامعة العلوم الإسلامية كراتشي", note: "طريقة كراتشي (18°/18°) شائعة في العراق. التوقيت بغداد." },
  { slug: "mosul", nameAr: "الموصل", countryAr: "العراق", lat: 36.3489, lng: 43.157, tz: "Asia/Baghdad", method: "karachi", methodLabel: "جامعة العلوم الإسلامية كراتشي", note: "شمال العراق. النهار الصيفي أطول من بغداد." },
  { slug: "sanaa", nameAr: "صنعاء", countryAr: "اليمن", lat: 15.3694, lng: 44.191, tz: "Asia/Aden", method: "umm_al_qura", methodLabel: "أم القرى", note: "ارتفاع المدينة يؤثر عملياً على الشفق؛ الحساب فلكي بمستوى البحر." },
  { slug: "aden", nameAr: "عدن", countryAr: "اليمن", lat: 12.7855, lng: 45.0187, tz: "Asia/Aden", method: "umm_al_qura", methodLabel: "أم القرى", note: "جنوب اليمن على البحر. النهار أقرب إلى الاعتدال من صنعاء." },
  { slug: "tunis", nameAr: "تونس", countryAr: "تونس", lat: 36.8065, lng: 10.1815, tz: "Africa/Tunis", method: "mwl", methodLabel: "رابطة العالم الإسلامي", note: "المغرب العربي. رابطة العالم الإسلامي مناسبة لخطوط العرض الأعلى." },
  { slug: "algiers", nameAr: "الجزائر", countryAr: "الجزائر", lat: 36.7538, lng: 3.0588, tz: "Africa/Algiers", method: "mwl", methodLabel: "رابطة العالم الإسلامي", note: "غرب تونس. الغروب بعد تونس بوضوح بسبب خط الطول." },
  { slug: "rabat", nameAr: "الرباط", countryAr: "المغرب", lat: 34.0209, lng: -6.8416, tz: "Africa/Casablanca", method: "mwl", methodLabel: "رابطة العالم الإسلامي", note: "المغرب يعتمد توقيتاً صيفياً متغيراً أحياناً؛ نعرض Africa/Casablanca كما في IANA." },
  { slug: "casablanca", nameAr: "الدار البيضاء", countryAr: "المغرب", lat: 33.5731, lng: -7.5898, tz: "Africa/Casablanca", method: "mwl", methodLabel: "رابطة العالم الإسلامي", note: "على الأطلسي جنوب الرباط قليلاً؛ الأوقات قريبة مع فرق دقائق." },
  { slug: "fes", nameAr: "فاس", countryAr: "المغرب", lat: 34.0181, lng: -5.0078, tz: "Africa/Casablanca", method: "mwl", methodLabel: "رابطة العالم الإسلامي", note: "شرق الرباط داخلياً. نفس الطريقة والتوقيت." },
  { slug: "khartoum", nameAr: "الخرطوم", countryAr: "السودان", lat: 15.5007, lng: 32.5599, tz: "Africa/Khartoum", method: "egyptian", methodLabel: "الهيئة المصرية", note: "قرب مدار السرطان. النهار شبه ثابت على مدار السنة مقارنة بالشام." },
  { slug: "tripoli", nameAr: "طرابلس", countryAr: "ليبيا", lat: 32.8872, lng: 13.1913, tz: "Africa/Tripoli", method: "mwl", methodLabel: "رابطة العالم الإسلامي", note: "عاصمة ليبيا غرب بنغازي؛ الغروب بعد بنغازي بنحو نصف ساعة." },
  { slug: "benghazi", nameAr: "بنغازي", countryAr: "ليبيا", lat: 32.1167, lng: 20.0667, tz: "Africa/Tripoli", method: "mwl", methodLabel: "رابطة العالم الإسلامي", note: "شرق ليبيا. التوقيت Africa/Tripoli كما في IANA. لا نعرض أوقاتاً مقدّرة." },
];

export function getPrayerCity(slug: string): PrayerCity | undefined {
  return PRAYER_CITIES.find((c) => c.slug === slug);
}
