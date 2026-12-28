import { publicSiteUrl } from "./siteUrl";

// A result a visitor copies or shares from a free tool ends with one line that names the site and links back to the tool,
// on the site's public address (owner 2026-12-24: "رابط الموقع في نتائج الأدوات"). Only summaries of results get it:
// text the visitor made to use elsewhere as is (a rewritten paragraph, a decorated name, a short link, JSON) stays untouched.
/** This tool's page on the public site address (the gate, never the old Vercel host), or "" outside the browser. */
export function toolLink(): string {
  if (typeof window === "undefined") return "";
  return `${publicSiteUrl()}${window.location.pathname}`;
}

export function creditLine(lang: "ar" | "en" = "ar"): string {
  const url = toolLink();
  return lang === "en" ? `Free tool by Sham AI: ${url}` : `أداة مجانية من شام AI: ${url}`;
}

/** The text with the site's line added once at the end. */
export function withSiteLink(text: string, lang: "ar" | "en" = "ar"): string {
  const url = toolLink();
  if (!url || text.includes(url)) return text;
  return `${text.trimEnd()}\n\n${creditLine(lang)}`;
}
