// ONE mode system for every model (Nova, Sham, Sham v2). Documented in docs/MODES.md.
//
// Three user-facing modes (the stored ids stay fast / balanced / precise, "accurate" is accepted as an alias of precise):
//   fast     سريع   : short answers, hot sampling, a short thought budget
//   balanced متوازن : the default
//   precise  دقيق   : long answers allowed, cold sampling, a long thought budget, more correction rounds
// "Auto" (default ON, per model): each request is classified (trivial / chat / code / agentic / media) and the mode actually used is chosen from the user's preference and the class.
//
// THINKING is a separate, explicit policy (never lowered silently): think = "adaptive" (default) | "always" | "never", by STAGE of the task:
//   plan  = the first model step of a task (reads the request, chooses the tools): adaptive thinks here for code and agent work (measured: without it Nova called make_media for "write a Python function")
//   act   = the later tool-execution steps: adaptive does not think (the plan already exists; each thought costs ~25-60 s on a CPU), "always" does
//   Greetings and media requests never think. A loop recovery (stall level 2) always thinks, whatever the policy.
// Only Nova's body (Qwen3.6-35B-A3B, thinking native and used as shipped) thinks by default. Sham v2 was fine-tuned only on answers with an EMPTY thought (<think></think>): thinking there is the donor's
// untrained ability, so it is never automatic and is labelled experimental; Sham (old) cannot think at all.
// Nothing here talks to a Studio: callers (coderSections for Nova, shamAgent / shamStudio for Sham) read the Profile.
import { detectMediaIntent } from "@/lib/coderMediaFast";

export type Pref = "fast" | "balanced" | "precise";
export type ReqClass = "trivial" | "chat" | "code" | "agentic" | "media";
export type ModelFamily = "nova" | "sham" | "sham_v2";
export type ThinkPolicy = "adaptive" | "always" | "never";
export const THINK_POLICIES: readonly ThinkPolicy[] = ["adaptive", "always", "never"];
export function normalizeThinkPolicy(x: unknown): ThinkPolicy | undefined {
  const v = String(x ?? "").trim().toLowerCase();
  return v === "adaptive" || v === "always" || v === "never" ? v : undefined;
}
/** The global default policy (owner, env CODER_THINK_POLICY); a user's "deeper thinking" switch means "always". */
export const defaultThinkPolicy = (): ThinkPolicy => normalizeThinkPolicy(process.env.CODER_THINK_POLICY) || "adaptive";

export const MODE_IDS: readonly Pref[] = ["fast", "balanced", "precise"];
export function normalizePref(x: unknown): Pref | undefined {
  const s = String(x ?? "").trim().toLowerCase();
  if (s === "fast" || s === "balanced" || s === "precise") return s;
  if (s === "accurate") return "precise";
  return undefined;
}

// ---------------------------------------------------------------- classification of one request
const GREETING = /^(?:(?:ال)?سلام(?: عليكم)?(?: ورحمة الله(?: وبركاته)?)?|مرحب[اًا]?|مرحبتين|أهلا|اهلا|أهلاً|اهلاً|هلا|هاي|هلو|صباح الخير|مساء الخير|صباح النور|مساء النور|كيفك|كيف حالك|كيف حالك اليوم|شلونك|كيف الحال|شكرا|شكراً|شكرا لك|مشكور|تسلم|يعطيك العافية|ممتاز|رائع|الحمد لله|وداعا|مع السلامة|باي|من انت|من أنت|مين انت|ما اسمك|ما هو اسمك|who are you|what is your name|hi|hello|hey|hola|salam|thanks|thank you|thx|bye|good (?:morning|evening|night))(?:\s+(?:يا\s*)?[\p{L}]{0,12})?[\s!.؟?،,🌹👋😊🙏❤️]*$/iu;
const GREETING_WITH_CHECKIN = /^(?:مرحب[اًا]?|مرحبتين|أهلا|اهلا|أهلاً|اهلاً|هلا|هاي|هلو|صباح الخير|مساء الخير|صباح النور|مساء النور|(?:ال)?سلام(?: عليكم)?|hi|hello|hey|hola|salam)[\s،,]+(?:كيف(?: حالك(?: اليوم)?| الحال|ك)|شلونك|how are you(?: doing)?)[\s!.؟?،,🌹👋😊🙏❤️]*$/iu;
/** Short "who are you / what is your name" questions: answered on the lite path (identity only, no tools). */
const IDENTITY_Q = /^(?:(?:و\s*)?(?:من|مين|شو|ما)\s+(?:انت|أنت|إنت|انتي|أنتِ|اسمك|هو اسمك)|عرّ?ف(?:نا)?\s+(?:ب|عن\s+)?نفسك|who\s+are\s+you|what(?:'s|\s+is)\s+your\s+name)(?:\s+(?:يا\s*)?[\p{L}]{0,12})?[\s!.؟?،,]*$/iu;
const RUN_CUES = /شغّ?ل|شغل|نفّ?ذ|نفذ|جرّ?ب|جرب|اختبرها|اختبره|ثبّ?ت|ثبت|run it|run the|execute|install|sandbox|terminal|clone/i;
/** «…على حاسوبك / في الطرفية»: a request to RUN something on the model's own computer needs the tools, whatever it is about (live Nova suite 2026-11-22: «اكتب برنامج بايثون … ونفّذه على حاسوبك» was classed as plain chat and got no tools). */
const ON_COMPUTER = /حاسوب|كمبيوتر|جهازك|الطرفية|ترمينال|\b(?:computer|terminal|shell|bash)\b/i;
// A request needs today's facts only when it asks about something that changes (news, prices, weather, results, the latest version, a link). The bare time words «الآن / اليوم / حالياً»
// are NOT a cue: «ماذا تفعل الآن وكيف حالك» is a chat, yet it showed the task card («جاري قراءة المهمة 0%») and, for Sham Pro, left the direct chat lane for the heavy agent (live 2026-12-07).
// Weather is live only with a place, a day or «now» («طقس دمشق اليوم», «الطقس في حلب»); «ما الفرق بين الطقس والمناخ؟» is knowledge and takes the fast streamed chat (live 2026-12-17:
// the bare word sent it down the tool path, 101 s). Sham Pro's own server applies the same rule (sham_live_facts.py).
const WEATHER_LIVE = /(?:ال)?طقس\s+(?:في|ب|اليوم|غدا|غدًا|الآن|الان|هذا|هذه|بكرة|[^\s؟?،,]+\s+(?:اليوم|غدا|غدًا|الآن|الان|بكرة))|(?:حالة|أحوال|توقعات)\s+(?:الطقس|الجو)|درجات?\s+الحرارة\s+(?:في|اليوم|الآن|الان|غدا)|\bweather\s+(?:in|today|now|tomorrow|for|forecast)\b|\b(?:today'?s|tomorrow'?s)\s+weather\b/i;
const FRESH_FACTS = /أخبار|اخبار|سعر|أسعار|اسعار|مباراة|نتيجة|آخر (?:إصدار|اصدار|نسخة|خبر|أخبار|تحديث|إحصائ)|اخر (?:إصدار|اصدار|نسخة|خبر|اخبار)|أحدث|latest|price|news|score|http|exchange rate|stock price/i;
/** A question ABOUT a concept («ما الفرق بين…», «ما هو…», «اشرح…») is knowledge unless it also says now / today / latest. */
const CONCEPT_Q = /الفرق\s+بين|ما\s+(?:هو|هي|معنى|مفهوم|تعريف)\s|عرّ?ف\s|تعريف|اشرح|فسّ?ر|كيف\s+(?:يتكون|تتكون|يحدد|يتحدد|يعمل|تعمل)|\b(?:difference\s+between|define|explain)\b/i;
const NOW_CUE = /اليوم|الآن|الان|حاليا|حاليًا|حالياً|هذا\s+الأسبوع|آخر|اخر|أحدث|today|now|current|latest|this\s+week/i;
const CODE_CUES = /```|\b(?:def|class|function|const|import|return|npm|pip|git|docker|sql|api|json|regex|bug|error|exception|stack ?trace|compile|test|unit test|refactor|lint|typescript|javascript|python|java|rust|golang|css|html|react|next\.?js|node)\b|كود|برمج|دالة|دوال|سكربت|سكريبت|خطأ|اخطاء|أخطاء|اصلح|أصلح|صحح|صلح|اختبار|اختبارات|ترجم الكود|حلل الكود|اشرح الكود|خوارزمية|قاعدة بيانات|استعلام|بايثون|بايثن|بيثون|اكتب\s+(?:لي\s+)?(?:برنامج|برنامجا|برنامجاً)/i;
const AGENT_CUES = /github\.com|\b[\w.-]+\/[\w.-]+\b.*\b(?:repo|repository|pr|pull|branch|commit)\b|\b(?:repo|repository|pull request|pr|merge|branch|commit|push|deploy|workflow|ci|issue|issues|readme|refactor the)\b|مستودع|ريبو|دمج|فرع|كوميت|ارفع|رفع|انشر|نشر|طلب دمج|مشكلة في المستودع|اقرأ (?:الملف|الملفات|ملف)|كل الملفات|المشروع كله|ثم |وبعد ذلك|خطوة بخطوة|حلل المشروع|راجع المشروع|اجدول|جدول|ذكرني|كل يوم|كل اسبوع|ابحث|بحث عميق|research/i;

// planning / design / analysis requests: they need a real thought before the answer, like code does
const PLAN_CUES = /خطّ?ط|خطة|خطط|تخطيط|صمّ?م|تصميم|بنية|معمارية|هيكلة|استراتيجية|حلّ?ل|قارن|\b(?:plan|architecture|architect|design|roadmap|strategy|analy[sz]e|compare|trade-?offs?|break (?:it )?down)\b/i;
const SHORT_TASK_CUES = /^(?:عدّل|عدل|كمل|اكمل|أكمل|تابع|نفّذ|نفذ|شغّل|شغل|جرّب|جرب|اختبر|افحص|صلّح|صلح|صحح|غيّر|غير|أضف|اضف|احذف|أنشئ|انشئ|اقرأ|افتح)(?:\s|$)/u;

const PLAIN_QUESTION = /[?؟]\s*$|^\s*(?:اشرح|فسّر|فسر|عرّف|عرف|ما (?:هو|هي|هم|معنى|الفرق)|ماذا|من (?:هو|هي)|لماذا|كيف|متى|أين|ما الفرق|what|why|how|when|where|who|explain|define|difference)\b/i;
/** Is this a plain knowledge question (answerable from the model's own knowledge)? Terse commands like "عدّل" or "كمل" are NOT: they continue a task and keep every tool. */
export const isPlainQuestion = (text: string): boolean => { const t = String(text || "").trim(); return t.length >= 12 && PLAIN_QUESTION.test(t); };

/** Does the question need today's facts (so the web tools must stay)? */
export const needsFreshFacts = (text: string): boolean => {
  const t = String(text || "");
  if (CONCEPT_Q.test(t) && !NOW_CUE.test(t)) return false;
  return FRESH_FACTS.test(t) || WEATHER_LIVE.test(t);
};

/** What kind of request is this? Pure text heuristics: cheap, deterministic, no model call. */
export function classifyRequest(text: string): ReqClass {
  const t = String(text || "").trim();
  if (!t) return "chat";
  if (detectMediaIntent(t)) return "media";
  if (t.length <= 100 && !t.includes("\n") && (GREETING.test(t) || GREETING_WITH_CHECKIN.test(t))) return "trivial";
  if (t.length <= 40 && !t.includes("\n") && IDENTITY_Q.test(t)) return "trivial";   // «من انت» took minutes on the full tool path
  if (AGENT_CUES.test(t) || (RUN_CUES.test(t) && (CODE_CUES.test(t) || ON_COMPUTER.test(t))) || t.length > 700 || /github\.com\/|\b[\w.-]+\/[\w.-]+\.(?:ts|tsx|js|py|md|json)\b/.test(t)) return "agentic";
  if (SHORT_TASK_CUES.test(t) || PLAN_CUES.test(t) || CODE_CUES.test(t) || /[{};]\s*\n|=>|\bdef\s+\w+\(|\)\s*\{/.test(t)) return "code";
  return "chat";
}

/** True only when a request has real work to track: coding/agent execution, media generation, or a chat that needs a live external fact/tool. */
export function requiresProgressCard(text: string): boolean {
  const klass = classifyRequest(text);
  return klass === "code" || klass === "agentic" || klass === "media" || (klass === "chat" && needsFreshFacts(text));
}

// ---------------------------------------------------------------- the effective mode
/** The mode actually used for a request. `auto` off = the user's preference as chosen, except that trivial and media never get more than fast. */
export function effectiveMode(pref: Pref, klass: ReqClass, auto: boolean): Pref {
  if (klass === "trivial" || klass === "media") return "fast";
  if (!auto) return pref;
  switch (klass) {
    case "chat": return pref === "precise" ? "balanced" : "fast";          // simple conversation is answered fast; a precise user still gets a balanced chat
    case "code": return pref;
    case "agentic": return pref === "fast" ? "balanced" : pref;            // tool use needs a minimum of care: never below balanced
  }
}

export type Profile = {
  pref: Pref; mode: Pref; klass: ReqClass; auto: boolean;
  /** Thinking policy in force and what it means per stage: plan = first step of the task, act = the later tool steps (a loop recovery always thinks). */
  policy: ThinkPolicy;
  think: boolean;       // plan stage
  thinkAct: boolean;    // act stage
  /** Nova: characters of thought allowed (sent as "1:<cap>"). */
  thinkCapChars: number;
  /** Sham v2: tokens of thought allowed (sent in the [[sham ...]] header). */
  thinkTokens: number;
  /** Nova: answer cap per step in tokens for plain replies (0 = none; code and tool steps are never cut). */
  maxTokens: number;
  temperature: number;
  /** Sham: multiplier of the answer budget, and correction rounds for a wrong tool call. */
  maxNewFactor: number;
  corrections: number;
  /** Answer this with a short system text and NO tool list: greetings and thanks, and (Nova, fast mode) plain questions that need no fresh facts. Measured on a coder Studio: a greeting 4.7 s
   *  instead of 10.3 s, a plain factual answer 34 s instead of 85 s with the same content (the 10k-token tool list slows writing to 3.5 tok/s, the short prompt writes 5 tok/s). Code, agent work,
   *  precise mode and fresh-facts questions keep every tool and their thinking. */
  lite: boolean;
  /** Nova: the system text of the lite path. */
  liteSystem: string;
  /** One line added to the request: tells the model what the user wants. */
  note: string;
  /** Sham v2 pictures (Studio side, SDXS): pixel size and steps. */
  image: { size: number; steps: number };
};

export const TEMPERATURE: Record<Pref, number> = { fast: 0.7, balanced: 0.6, precise: 0.2 };
/** Characters of thought (Nova) by mode. Env CODER_THINK_CAP_<MODE> overrides. */
export const THINK_CAP_CHARS: Record<Pref, number> = { fast: 500, balanced: 1200, precise: 3000 };
/** Tokens of thought (Sham v2) by mode. */
export const THINK_TOKENS: Record<Pref, number> = { fast: 166, balanced: 400, precise: 1000 };
/** Answer caps (tokens) for plain Nova replies: trivial / chat. Code and tool steps are never capped (a cut tool call is a failed call). */
export const CHAT_MAX_TOKENS: Record<Pref, number> = { fast: 450, balanced: 900, precise: 1600 };
export const TRIVIAL_MAX_TOKENS = 200;
export const IMAGE_BY_MODE: Record<Pref, { size: number; steps: number }> = { fast: { size: 512, steps: 1 }, balanced: { size: 640, steps: 1 }, precise: { size: 640, steps: 1 } };

const NOTE: Record<Pref, string> = {
  fast: "SPEED: the user wants a fast, short answer: at most five short sentences unless code is needed. Skip optional checks.",
  balanced: "",
  precise: "ACCURACY: the user chose maximum precision. Double-check every fact and line of code, verify in the sandbox before claiming something works, and say plainly when you are not sure.",
};
const NOTE_SHAM: Record<Pref, string> = {
  fast: "المستخدم يفضّل جواباً سريعاً ومختصراً.",
  balanced: "",
  precise: "المستخدم اختار أقصى دقة: راجع كل معلومة وكل سطر كود قبل الجزم، وقل بصراحة إن لم تكن متأكداً.",
};

const envCap = (m: Pref): number => Number(process.env[`CODER_THINK_CAP_${m.toUpperCase()}`]) || THINK_CAP_CHARS[m];

export type ProfileInput = {
  model?: ModelFamily; pref?: unknown; auto?: boolean; thinkSwitch?: boolean; /** explicit policy (wins over the switch and the env default) */ policy?: unknown; text?: string;
  /** a ready class (the run remembers it): skips the classification */
  klass?: ReqClass;
  /** the owner's forced mode for this model (wins over the preference and auto) */
  force?: unknown;
  /** the old Sham body cannot think at all */
  canThink?: boolean;
};

export function resolveProfile(i: ProfileInput): Profile {
  const forced = normalizePref(i.force);
  const pref = forced || normalizePref(i.pref) || "balanced";
  const auto = forced ? false : i.auto !== false;
  const klass = i.klass || classifyRequest(i.text || "");
  const mode = effectiveMode(pref, klass, auto);
  const work = klass === "code" || klass === "agentic";
  const sham = i.model === "sham" || i.model === "sham_v2";
  const canThink = i.canThink ?? (i.model !== "sham");
  // Thinking is reserved for actual work. A user forcing "always" or choosing maximum accuracy
  // must not turn ordinary chat into a reasoning/task session. The old Sham body cannot think.
  const policy: ThinkPolicy = normalizeThinkPolicy(i.policy) || (i.thinkSwitch ? "always" : defaultThinkPolicy());
  const eligible = canThink && work;
  // Nova: adaptive thinks at the plan stage of code / agent work. Sham v2: its served body (the donor's weights) thinks natively, so adaptive gives it a SHORT thought at
  // the plan stage of multi-step work only (the app has no thinking switch, so it never thought at all); "always" thinks through code and agent work.
  const planOnly = i.model === "sham_v2" && policy === "adaptive" && klass === "agentic";
  const think = eligible && policy !== "never" && (policy === "always" ? (sham ? work : true) : sham ? planOnly : work);
  const thinkAct = eligible && policy === "always" && (sham ? work : true);
  const image = IMAGE_BY_MODE[mode];
  return {
    pref, mode, klass, auto, policy, think, thinkAct,
    thinkCapChars: envCap(mode), thinkTokens: think ? (planOnly ? THINK_TOKENS.fast : THINK_TOKENS[mode]) : 0,
    maxTokens: klass === "trivial" ? TRIVIAL_MAX_TOKENS : klass === "chat" || klass === "media" ? CHAT_MAX_TOKENS[mode] : 0,
    temperature: TEMPERATURE[mode],
    maxNewFactor: mode === "fast" ? 0.6 : mode === "precise" ? 1.5 : 1,
    corrections: mode === "fast" ? 1 : mode === "precise" ? 3 : 2,
    // Any ordinary chat that needs no fresh external facts is a direct model reply:
    // no tool schemas and no reasoning mode, even when the user selected precise / always.
    lite: klass === "trivial" || (klass === "chat" && !needsFreshFacts(i.text || "")),
    liteSystem: klass === "trivial" ? NOVA_LITE_SYSTEM : NOVA_CHAT_SYSTEM,
    note: sham ? NOTE_SHAM[mode] : NOTE[mode],
    image,
  };
}

/** The Nova "lite" system text for greetings and thanks: identity and language only; the same text every time (so the Studio caches it). */
export const NOVA_LITE_SYSTEM = [
  "You are Nova AI, a friendly coding assistant. Reply in the user's language (Arabic or English), in one or two short sentences.",
  "Identity: you are Nova AI, with your own identity. If asked who you are or who made you, answer simply: \"I'm Nova AI\" (in the user's language). Never say you were made, trained or built by any team, company or model, never name a base model, and do not discuss training details.",
  "If the user asks for something that needs tools (code, files, GitHub, search), say you will do it and ask for the details; do not pretend to have done anything.",
].join("\n");

/** The Nova "lite" system text for plain questions that need no tools (fast mode, nothing about today's facts). */
export const NOVA_CHAT_SYSTEM = [
  "You are Nova AI, a helpful assistant. Reply in the user's language (Arabic or English), clearly and briefly: at most five short sentences or a short list.",
  "If the user needs today's information, files, GitHub or a computer, say what you need to do it. Do not pretend to have done anything.",
  "Identity: you are Nova AI, with your own identity. Never say you were made, trained or built by any team, company or model, never name a base model, and do not discuss training details.",
].join("\n");

/**
 * Is the user's new message the continuation of a TASK (so it keeps every tool), or an ordinary chat turn (so the fast lite path may answer it)?
 * A task continuation = the last assistant turn made tool calls, or it ended with a question AND tool work happened recently in this conversation
 * («أي فرع؟» → «main»). A plain chat whose last reply merely ended with «كيف يمكنني مساعدتك؟» is NOT one: before this, every such reply pushed the next turn onto the
 * full 11,000-token tool path (live 2026-11-22: a greeting answered in seconds, the next «كيف حالك» read 16,719 tokens). Sham Pro's direct chat never had that rule.
 */
export function isTaskContinuation(messages: { role: string; content?: unknown; tool_calls?: unknown[] }[], window = 12): boolean {
  const recent = (messages || []).slice(-window);
  const last = [...recent].reverse().find((m) => m.role === "assistant");
  if (!last) return false;
  if ((last.tool_calls || []).length > 0) return true;
  if (!/[?؟]\s*$/.test(String(last.content || "").trim())) return false;
  if (recent.some((m) => m.role === "tool" || (m.role === "assistant" && (m.tool_calls || []).length > 0))) return true;
  // the question may follow a task request that had no tool step yet («اقرأ ملف README» → «هل تريد المتابعة؟» → «نعم»)
  const users = recent.filter((m) => m.role === "user" && !String(m.content || "").startsWith("[harness]"));
  return users.slice(0, -1).some((m) => { const k = classifyRequest(String(m.content || "")); return k === "code" || k === "agentic"; });
}
