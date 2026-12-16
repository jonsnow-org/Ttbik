import { NextRequest, NextResponse } from "next/server";
import { runToolAi } from "@/lib/toolAi";

// Consolidates 4 of the old paid catalog's dead-on-arrival AI services
// (smart-translator, social-caption-generator, blog-writer,
// product-description-writer — see docs/AGENT_BUS.md for why they were
// retired: none of them ever had a working /tools/[tool] page behind
// them, tool_route pointed nowhere) into one free, genuinely working tool.
const hits = new Map<string, { count: number; resetAt: number }>();
const LIMIT = 10;
const WINDOW_MS = 10 * 60 * 1000;

function rateLimited(ip: string): boolean {
  const now = Date.now();
  const entry = hits.get(ip);
  if (!entry || now > entry.resetAt) {
    hits.set(ip, { count: 1, resetAt: now + WINDOW_MS });
    return false;
  }
  entry.count += 1;
  return entry.count > LIMIT;
}

// English page (/en/free-tools/ai-writer, speed round 2026-12-16): same modes, answers in English.
const EN_MODES: Record<string, { system: string; maxTokens: number }> = {
  caption: { system: "You are a social media marketer. From the product or topic given, write 3 ready-to-post captions for Instagram and TikTok in different tones (fun, professional, direct sales), each at most 4 lines with fitting emoji. Number them and separate them with a blank line. Plain text, no Markdown. Write the whole answer in English, even when the input or the platform notes are in Arabic.", maxTokens: 400 },
  blog: { system: "You are a professional content writer. From the keyword or topic given, write a full blog post draft in English: a catchy title, a short introduction, then 3-4 sections with subheadings. Plain text, no Markdown symbols. It is a starting draft, not a final article. Write the whole answer in English, even when the input or the platform notes are in Arabic.", maxTokens: 700 },
  "product-desc": { system: "You write product descriptions for online stores. From the product name and details given, write one persuasive paragraph (3-5 lines) in English that leads with the main benefit to the customer, ready for Shopify or Amazon. Plain text. Write the whole answer in English, even when the input or the platform notes are in Arabic.", maxTokens: 300 },
  translate: { system: "You are a professional translator. Translate the given text accurately: Arabic into English, any other language into Arabic. Keep the structure (paragraphs, numbers, lists) and formal terms. Return only the translation.", maxTokens: 600 },
};

const MODES: Record<string, { system: string; maxTokens: number }> = {
  caption: {
    system:
      "أنت خبير تسويق سوشيال ميديا. بناءً على وصف المنتج/الموضوع المُعطى، اكتب 3 منشورات جاهزة لإنستغرام وتيك توك بأساليب مختلفة (مرح، احترافي، تسويقي مباشر)، كل واحد بحد أقصى 4 أسطر مع إيموجي مناسبة. افصل بين المنشورات بخط فارغ ورقم.",
    maxTokens: 400,
  },
  blog: {
    system:
      "أنت كاتب محتوى محترف. بناءً على الكلمة المفتاحية أو الموضوع المُعطى، اكتب مسودة مقال متكاملة بالعربية: عنوان جذاب، مقدمة قصيرة، ثم 3-4 فقرات رئيسية بعناوين فرعية. هذه نقطة انطلاق للكتابة، وليست مقالاً نهائياً جاهزاً للنشر دون مراجعة.",
    maxTokens: 700,
  },
  "product-desc": {
    system:
      "أنت كاتب أوصاف منتجات لمتجر إلكتروني. بناءً على اسم المنتج وتفاصيله المُعطاة، اكتب وصف منتج مقنعاً وقصيراً بالعربية (فقرة واحدة 3-5 أسطر) يبرز أهم فائدة للعميل، مناسب للنشر مباشرة على Shopify/Salla.",
    maxTokens: 300,
  },
  translate: {
    system:
      "أنت مترجم محترف للمستندات التجارية. تُعطى نصاً بالعربية أو الإنجليزية — ترجمه بدقة إلى اللغة الأخرى (إن كان عربياً ترجمه للإنجليزية، وإن كان إنجليزياً ترجمه للعربية)، محافظاً على بنية النص (فقرات، أرقام، بنود) والمصطلحات الرسمية. أعد الترجمة فقط دون أي شرح إضافي.",
    maxTokens: 600,
  },
};

export async function POST(req: NextRequest) {
  const ip = req.headers.get("x-forwarded-for") ?? "unknown";
  if (rateLimited(ip)) {
    return NextResponse.json({ error: "لقد تجاوزت الحد المسموح مؤقتاً، حاول بعد قليل" }, { status: 429 });
  }

  const { mode, input, lang } = await req.json().catch(() => ({}));
  const config = typeof mode === "string" ? (lang === "en" ? EN_MODES : MODES)[mode] : undefined;
  if (!config) {
    return NextResponse.json({ error: "نوع غير صالح" }, { status: 400 });
  }
  if (typeof input !== "string" || !input.trim()) {
    return NextResponse.json({ error: "طلب غير صالح" }, { status: 400 });
  }

  return runToolAi(ip, config.system, input.slice(0, 1500), config.maxTokens, lang === "en" ? "Could not write the text now, please try again later." : "تعذّر توليد النص الآن، حاول لاحقاً");
}
