// Nova engine pause (NOT the legacy Render backend flag in novaPause.ts: that one only concerns the old FastAPI service).
/** Owner order 2026-12-07: Nova (the coder engine) is paused until further notice; Sham Pro, Sham and Qalam carry the work. NOTHING is deleted: the Studios, the heads, the code and the chats stay as
 *  they are, and Nova comes back with one setting, NOVA_ENGINE_ON=1 (Vercel env), or by flipping this default. While paused the coder reports itself as off (coderEnabled()), so the model list
 *  hides it and a chat that still has Nova selected gets the notice below instead of a cut or missing answer. */
export const novaEnginePaused = (): boolean => process.env.NODE_ENV !== "test" && (process.env.NOVA_ENGINE_ON || "").trim() !== "1";

export const NOVA_ENGINE_PAUSED_TEXT = "⏸️ نوفا متوقفة مؤقتًا حتى إشعار آخر. اختر «شام برو» من قائمة النماذج (/models) ليتابع معك، وهو يستخدم الحاسوب أيضًا.";
