/**
 * AI helpers of the dating Mini App (owner's order 2026-12-12, project "match"): the bio writer and the first-message helper.
 * Pure prompt builders and parsers; the route calls the bridge (src/lib/aiAssist.ts), so the Mini App switch, the engine order and the allowance apply.
 * Only the PUBLIC card fields of the other person are ever used (age, country, city, job, education, marital status): never their bio text, name, photo or contact.
 */
export const BIO_SYSTEM =
  "أنت تحرّر نبذة تعريفية شخصية لموقع تعارف بغرض الزواج. أعد كتابة النبذة التي يعطيك إياها المستخدم لتكون دافئة وصادقة وواضحة وجذابة في 2 إلى 4 جمل، بنفس لغته. " +
  "لا تخترع صفات أو وظائف أو أرقامًا غير موجودة في النص، ولا تذكر أرقام هواتف أو حسابات تواصل أو روابط. أعد النبذة المحسّنة فقط بلا مقدمة.";

export const OPENER_SYSTEM =
  "أنت تساعد شخصًا على بدء محادثة محترمة ولطيفة في تطبيق تعارف للزواج. اكتب ثلاث رسائل افتتاحية مختلفة، كل واحدة في سطر مستقل وبحد أقصى 140 حرفًا. " +
  "راعِ جنس المرسل والمستقبل في الصياغة العربية. استفد فقط من المعلومات العامة المعطاة، دون ادّعاء معرفة أشياء أخرى. لا تطلب رقمًا ولا لقاءً ولا صورة، ولا مديحًا مبالغًا فيه، ولا أسئلة شخصية جدًا. " +
  "اجعل كل رسالة تنتهي بسؤال بسيط يسهّل الرد. لا ترقيم ولا مقدمة ولا شرح: ثلاثة أسطر فقط.";

export type PublicFacts = { age?: number | null; country?: string | null; city?: string | null; job?: string | null; education?: string | null; maritalStatus?: string | null };
const g = (x?: string | null): string => (x === "FEMALE" ? "أنثى" : "ذكر");

/** The model's input: sender/receiver gender and the receiver's public facts. Pure. */
export function buildOpenerInput(senderGender: string | null | undefined, targetGender: string | null | undefined, f: PublicFacts): string {
  const facts = [
    f.age ? `العمر: ${f.age}` : "", f.country ? `الدولة: ${f.country}` : "", f.city ? `المدينة: ${f.city}` : "",
    f.job ? `العمل: ${f.job}` : "", f.education ? `التعليم: ${f.education}` : "", f.maritalStatus ? `الحالة الاجتماعية: ${f.maritalStatus}` : "",
  ].filter(Boolean);
  return `المرسل: ${g(senderGender)}\nالمستقبل: ${g(targetGender)}\nمعلومات عامة عن المستقبل:\n${facts.length ? facts.join("\n") : "لا توجد تفاصيل"}`;
}

/** Up to three opening lines from the model's raw text, cleaned of numbering and markup. Pure. */
export function parseOpeners(raw: string): string[] {
  const out: string[] = [];
  for (const line of String(raw || "").split(/\r?\n/)) {
    const t = line.replace(/^[\s\-–•*\d.)(]+/, "").replace(/[*_`#]/g, "").replace(/^["«“]|["»”]$/g, "").replace(/\s+/g, " ").trim();
    if (t.length < 6) continue;
    // never pass a phone number, a link or an account handle through
    if (/\d{6,}|https?:\/\/|www\.|@\w{3,}/i.test(t)) continue;
    out.push(t.slice(0, 160));
    if (out.length === 3) break;
  }
  return out;
}

export function cleanBio(raw: unknown): string {
  return String(raw ?? "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, 600);
}
