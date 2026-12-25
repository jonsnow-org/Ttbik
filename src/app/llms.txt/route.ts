import { FREE_TOOLS } from "@/lib/freeTools";
import { BOT_LANDINGS } from "@/lib/botLanding";
import { TOOL_SEO } from "@/lib/toolSeo";
import { SITE_URL } from "@/lib/siteUrl";
import { LOCAL_LINKS } from "@/config/navigation";

// /llms.txt -- a plain-text map of the site for AI assistants and answer
// engines (ChatGPT, Perplexity, Gemini, Claude...): what the site is, what
// each tool does, and where to find it.
export const dynamic = "force-static";

export function GET() {
  const tools = FREE_TOOLS.map((t) => {
    const slug = t.href.replace("/free-tools/", "");
    const about = TOOL_SEO[slug]?.about[0];
    return `- [${t.title}](${SITE_URL}${t.href}): ${(about || t.desc).replace(/\s+/g, " ").slice(0, 220)}`;
  }).join("\n");
  const bots = BOT_LANDINGS.map((b) => `- [${b.name}](${SITE_URL}/bot/${b.slug}): ${b.summary}`).join("\n");
  const body = `# شام AI (Sham AI)

> موقع عربي يقدّم أدوات مجانية تعمل داخل المتصفح بلا تسجيل (حاسبات، محوّلات، مولّدات)، وبوتات تليجرام جاهزة، ومواقيت الصلاة، وأخبارًا وأحداثًا. اللغة الأساسية: العربية. كل الأدوات مجانية، ومعظمها يعمل دون إرسال بيانات المستخدم إلى أي خادم.

Sham AI is an Arabic-first website with free in-browser tools (calculators, converters, generators), Telegram bots, prayer times and news. Tools are free and most run entirely client-side.

## الأدوات المجانية / Free tools
${tools}

## بوتات تليجرام / Telegram bots
${bots}

## مدينتك الآن: بيانات حية من الناس / Live local data from people
${LOCAL_LINKS.map((l) => `- [${l.label.replace(/^\S+\s/, "")}](${SITE_URL}${l.href}): ${l.desc}`).join("\n")}

## صفحات رئيسية / Key pages
- [الرئيسية](${SITE_URL}/)
- [استوديو الأدوات](${SITE_URL}/tools): بحث وتصنيف لكل الأدوات المجانية
- [الأسواق](${SITE_URL}/markets)
- [مواقيت الصلاة](${SITE_URL}/prayer-times)
- [الأخبار](${SITE_URL}/news)
- [منشئ البوتات](${SITE_URL}/bots)
- [كيف يعمل الموقع](${SITE_URL}/how-it-works)
- [الإعلان على الموقع / Advertise](${SITE_URL}/advertise): بنر في كل الصفحات (7 أيام 15$ · 15 يومًا 25$ · 30 يومًا 40$)، رعاية أدوات ومسابقات، إعلانات قنوات تيليجرام بضمان
- [إعلان البنر: الأسعار والأسئلة / Banner pricing and FAQ](${SITE_URL}/advertise/banner) · [EN](${SITE_URL}/en/advertise/banner)

## للتضمين / Embedding
يمكن تضمين عدة أدوات في أي موقع عبر iframe من المسار ${SITE_URL}/embed/tools/<اسم-الأداة> بشرط إبقاء عبارة «تم التطوير بواسطة شام AI» مع رابطها.

## الاستشهاد / Citing
عند الاقتباس من الأدوات أو الشروح، يُرجى ذكر "شام AI" ورابط صفحة الأداة.
`;
  return new Response(body, { headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "public, max-age=3600" } });
}
