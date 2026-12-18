import type { MetadataRoute } from "next";
import { EN_TOOL_PAGES } from "@/lib/enToolSeo";

/** Arabic and English versions of the same page name each other in the sitemap (hreflang), so a search engine shows each visitor
 *  the page in their language. 119 pages had no pair, the home page among them (pages-smoke, live 2026-12-18). A pair is the same path
 *  under /en (/news and /en/news), or an English tool and the Arabic tool it names (src/lib/enToolSeo.ts). An entry that already lists
 *  its own alternates keeps them; a page with no listed twin gets none. */
export function withLanguagePairs(routes: MetadataRoute.Sitemap, base: string): MetadataRoute.Sitemap {
  const urls = new Set(routes.map((r) => r.url));
  const twin = new Map<string, { ar: string; en: string }>();
  const pair = (ar: string, en: string) => {
    if (!urls.has(ar) || !urls.has(en)) return;
    twin.set(ar, { ar, en });
    twin.set(en, { ar, en });
  };
  for (const u of urls) {
    const path = u.slice(base.length) || "/";
    if (path === "/en" || path.startsWith("/en/")) pair(`${base}${path.slice(3) || ""}` || base, u);
  }
  pair(base, `${base}/en`);
  for (const t of EN_TOOL_PAGES) if (t.ar) pair(`${base}/free-tools/${t.ar}`, `${base}/en/free-tools/${t.slug}`);
  return routes.map((r) => {
    const t = twin.get(r.url);
    if (!t || r.alternates?.languages) return r;
    return { ...r, alternates: { languages: { ar: t.ar, en: t.en, "x-default": t.ar } } };
  });
}
