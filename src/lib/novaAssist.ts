// The AI assistant step of the bots («✨ مساعد الذكاء» and «improve my text»). Until 2026-12-12 this called the old Nova FastAPI backend, which is paused
// (NOVA_LEGACY_BACKEND_PAUSED), so the buttons were hidden in every bot. It now goes through the one bridge src/lib/aiAssist.ts (Groq first, Sham Pro as the
// backup, switches in the models Mini App). The file name and the three exports are kept so the bots only had to say which project they belong to.
import { aiAssist, aiAvailableSync } from "@/lib/aiAssist";
import type { AiProject } from "@/lib/aiSupply";

export type { AiProject };
export const AI_ASK_LABEL = "✨ مساعد الذكاء";
/** the label the bots showed before: still accepted, so an old keyboard on a user's screen keeps working */
export const AI_ASK_LABEL_OLD = "✨ اسأل نوفا (ذكاء اصطناعي)";
export const isAskLabel = (text: string): boolean => text === AI_ASK_LABEL || text === AI_ASK_LABEL_OLD;

const ASK_SYSTEM: Record<AiProject, string> = {
  match: "أنت مساعد لطيف داخل بوت تعارف وزواج عربي. ساعد المستخدم بإجابات قصيرة وعملية: كتابة نبذة جذابة عن نفسه، أسئلة للتعارف، أول رسالة مهذبة، نصائح للحوار. لا تطلب بيانات شخصية ولا تذكر أرقامًا أو أسماء حقيقية.",
  ads: "أنت مساعد إعلانات وتسويق داخل منصة عربية. ساعد المستخدم بنصوص إعلانية قصيرة جذابة وواضحة، وبأفكار للاستهداف والعرض، بلغته نفسها وبلا وعود بأرباح مضمونة.",
  media: "أنت مساعد داخل بوت وسائط عربي. لخّص وصف الفيديو أو اقترح عنوانًا ووسومًا بالعربية بإيجاز.",
  tools: "أنت مساعد داخل أدوات موقع شام AI المجانية. أجب بإيجاز ووضوح بالعربية وبما يخدم الأداة المطلوبة فقط.",
  faq: "أنت مساعد خدمة عملاء داخل بوت معرفة. أجب بإيجاز ووضوح بلغة المستخدم، دون اختراع معلومات.",
  hub: "أنت مساعد داخل بوتات صنّاع المحتوى. أجب بإيجاز ووضوح بلغة المستخدم، دون اختراع معلومات.",
  store: "أنت مساعد بيع وشراء وفرص عمل داخل بوت عربي. ساعد بصياغة إعلان واضح (عنوان، وصف، سعر مقترح) أو رسالة تفاوض مهذبة، بلا اختراع تفاصيل غير معطاة.",
};

export function novaAssistConfigured(project: AiProject = "ads"): boolean {
  return aiAvailableSync(project);
}

export async function askNovaAssist(telegramId: string, message: string, project: AiProject = "ads"): Promise<{ ok: boolean; text?: string; error?: string }> {
  const r = await aiAssist({ project, system: ASK_SYSTEM[project], input: message, maxTokens: 600, userKey: String(telegramId) });
  return r.ok ? { ok: true, text: r.text } : { ok: false, error: r.error };
}

export async function improveListingText(telegramId: string, kind: string, draft: string, project: AiProject = "ads"): Promise<{ ok: boolean; text?: string; error?: string }> {
  const system =
    `حسّن نص ${kind} الذي يعطيك إياه المستخدم ليكون أكثر احترافية ووضوحًا وجاذبية، بنفس اللغة التي كُتب بها، ` +
    `دون اختراع تفاصيل أو أرقام غير موجودة في النص الأصلي، وبدون أي مقدمة أو تعليق منك: أعد النص المحسّن فقط.`;
  const r = await aiAssist({ project, system, input: draft, maxTokens: 500, userKey: String(telegramId) });
  return r.ok ? { ok: true, text: r.text } : { ok: false, error: r.error };
}
