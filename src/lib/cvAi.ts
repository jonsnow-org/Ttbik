/** CV generator: «✨ حسّن الملخص». The model sees the member's own summary (and the job title) only; it may rewrite, never add experience. Pure helpers. */
export const CV_SUMMARY_SYSTEM =
  "أنت خبير سير ذاتية. أعد صياغة الملخص المهني الذي يعطيك إياه المستخدم في جملتين إلى ثلاث جمل مهنية واضحة ومركّزة، بنفس لغته. " +
  "اعتمد على كلماته نفسها: لا تضف خبرات أو سنوات أو شهادات أو شركات أو مهارات أو أرقامًا غير مذكورة، ولا مبالغة. أعد النص المحسّن فقط بلا مقدمة.";

export function cvSummaryInput(summary: unknown, jobTitle: unknown): string {
  const clean = (x: unknown, n: number) => String(x ?? "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, n);
  const s = clean(summary, 600);
  const j = clean(jobTitle, 80);
  return j ? `المسمى الوظيفي: ${j}\nالملخص: ${s}` : `الملخص: ${s}`;
}
