// The ads & earn bots' (AD_BOT) own Mini App (src/app/bot-app/[botId]): the chat buttons that open one of its sections.
// Inline web_app buttons (not reply-keyboard web_app buttons): only those carry the signed initData the app's API needs.
export const APP_BUTTON = "📱 التطبيق";
export const APP_INTRO = "📱 تطبيق البوت: الإعلانات والربح والمحفظة والحوالات وبورصة القنوات في مكان واحد داخل تيليجرام. اضغط الزر:";
// The channels & groups exchange is a main-menu button in both bots (owner 2026-12-25: it was hidden). The older label keeps
// working on keyboards already on screen.
export const EXCHANGE_BUTTON = "🏪 بيع وشراء القنوات والجروبات";
const EXCHANGE_BUTTON_OLD = "📣 بورصة القنوات";
export const EXCHANGE_INTRO =
  "🏪 بيع وشراء القنوات والجروبات\n\n" +
  "• اعرض قناتك أو جروبك للبيع، أو اشترِ قناة جاهزة: لا يُصرف المبلغ للبائع قبل التحقق من نقل الملكية.\n" +
  "• اشترِ إعلاناً في قناة بأرقام مشاهدة مفحوصة، أو بِع إعلانات قناتك: المبلغ محفوظ لدى المنصة حتى التحقق من النشر.\n" +
  "• افحص أي قناة مجاناً وشاهد ترتيب القنوات العربية حسب المشاهدات الحقيقية.\n\nاضغط الزر:";

export function isExchangeRequest(text: string | null | undefined): boolean {
  const t = String(text || "").trim();
  return t === EXCHANGE_BUTTON || t === EXCHANGE_BUTTON_OLD || /^\/exchange(@\w+)?$/i.test(t);
}

/** `/start pay_<TRC20 address>`: a recipient's «send me» link. Returns the address, or null for any other payload. Pure. */
export function remitPayPayload(payload: string | null | undefined): string | null {
  const m = /^pay_(T[1-9A-HJ-NP-Za-km-z]{33})$/.exec(String(payload || "").trim());
  return m ? m[1] : null;
}

/** The sections the app can be opened on (`?s=`). */
export const APP_SECTIONS = ["home", "earn", "create", "ads", "wallet", "referrals", "remit", "exchange", "khatma", "contests", "store", "shops", "shop", "myshop", "orders", "work", "tenders", "account"] as const;
export type AppSection = (typeof APP_SECTIONS)[number];
export function appSection(v: unknown): AppSection {
  const s = String(Array.isArray(v) ? v[0] : v ?? "");
  return (APP_SECTIONS as readonly string[]).includes(s) ? (s as AppSection) : "home";
}

// Channel owners bring their own audience, so they are the ones offered a coin of their own (owner, 2027-01-02). The platform fee is ours.
export const CREATOR_COIN_BUTTON = "🪙 أطلق عملة لجمهورك";
export const creatorCoinUrl = (from: "channels" | "exchange") => `https://t.me/PalmyraLaunchBot?start=n_${from}`;
export const CREATOR_COIN_PITCH =
  "صاحب قناة أو مجتمع؟ أطلق عملة لجمهورك على تدمر لانش بلا برمجة، وتختار رسوم المنشئ (0 إلى 2%) من كل تداول لها. " +
  "إنشاؤها يكلف نحو 1 TON، والعقود تجريبية وغير مدققة، ولا وعد بربح.";
