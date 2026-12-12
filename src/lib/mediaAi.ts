/** Media bot AI tasks (the bot is Python and calls /api/media-ai): the system prompts and the input cleaning live here, next to the other AI bridge users. Pure. */
export type MediaAiTask = "summary";

/** AI summaries per person and day: a few for everybody, more for premium members (the premium nudge when a free user reaches the limit is the bot's). */
export const MEDIA_AI_DAILY_FREE = 3;
export const MEDIA_AI_DAILY_PREMIUM = 30;

export const MEDIA_SUMMARY_SYSTEM =
  "أنت تلخّص نص ترجمة فيديو. اكتب ملخصًا بالعربية من 4 إلى 6 نقاط قصيرة، كل نقطة في سطر يبدأ بالرمز •، وبعدها جملة أخيرة واحدة تبدأ بـ «الخلاصة:». " +
  "اعتمد على النص فقط ولا تضف معلومات أو أسماء أو أرقامًا غير موجودة فيه. إن كان النص بالإنجليزية فلخّصه بالعربية. لا مقدمة ولا اعتذار.";

export function cleanTranscript(raw: unknown, max = 4000): string {
  return String(raw ?? "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, max);
}

export function isMediaAiTask(x: unknown): x is MediaAiTask {
  return x === "summary";
}
