"""Read-only smoke test of the live site and its Mini Apps in a real headless browser.

Opens every page of the sitemap (plus the Mini App entry pages), and reports per page: the HTTP status, uncaught page errors,
console errors, and same-site requests that failed or answered 4xx/5xx. It clicks nothing, submits nothing and sends no message.
Usage: python3 pages_smoke.py <base url> [max pages] [path filter regex]
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from collections import Counter
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "https://ttbik.vercel.app").rstrip("/")
MAX = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else 400
FILTER = re.compile(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None
MINI_APPS = ["/mini-app", "/coder-app", "/fadaa", "/bashar", "/remit"]   # /match-app/<bot> and /apps/<slug> need an id
# third-party noise that says nothing about our pages (ads, analytics, Telegram's own script outside Telegram)
NOISE = re.compile(r"monetag|libtl|gtag|googletagmanager|google-analytics|doubleclick|vercel-insights|_vercel/(insights|speed)|telegram-web-app|favicon", re.I)


def sitemap_paths() -> list[str]:
    seen: list[str] = []
    todo = [BASE + "/sitemap.xml"]
    while todo and len(seen) < 5000:
        url = todo.pop(0)
        try:
            xml = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sham-pages-smoke"}), timeout=40).read().decode("utf-8", "ignore")
        except Exception as e:  # noqa: BLE001
            print(f"SITEMAP {url} failed: {e}")
            continue
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml):
            if loc.endswith(".xml"):
                todo.append(loc)
            else:
                p = urlparse(loc).path or "/"
                if p not in seen:
                    seen.append(p)
    return seen


def seo_report(report: list[dict]) -> None:
    """Search basics per page that is meant to be indexed: title, description, canonical, Arabic/English alternates, one h1, image alt text."""
    pages = [r for r in report if r.get("seo") and r["status"] and r["status"] < 400 and not r["seo"].get("noindex") and r["path"] not in MINI_APPS]
    titles = Counter(r["seo"]["title"] for r in pages)
    descs = Counter(r["seo"]["desc"] for r in pages if r["seo"]["desc"])
    checks = {
        "no description": [r["path"] for r in pages if not r["seo"]["desc"]],
        "short description (<70)": [r["path"] for r in pages if r["seo"]["desc"] and len(r["seo"]["desc"]) < 70],
        "duplicate title": [r["path"] for r in pages if titles[r["seo"]["title"]] > 1],
        "duplicate description": [r["path"] for r in pages if r["seo"]["desc"] and descs[r["seo"]["desc"]] > 1],
        "no canonical": [r["path"] for r in pages if not r["seo"]["canonical"]],
        "canonical points elsewhere": [r["path"] for r in pages if r["seo"]["canonical"] and urlparse(r["seo"]["canonical"]).path.rstrip("/") != r["path"].rstrip("/")],
        "no ar/en alternate": [r["path"] for r in pages if not r["seo"]["hreflang"]],
        "h1 count not 1": [f'{r["path"]} ({r["seo"]["h1"]})' for r in pages if r["seo"]["h1"] != 1],
        "images without alt": [f'{r["path"]} ({r["seo"]["imgsNoAlt"]})' for r in pages if r["seo"]["imgsNoAlt"]],
        "lang attribute wrong": [f'{r["path"]} ({r["seo"]["lang"]})' for r in pages if (r["path"].startswith("/en") and not r["seo"]["lang"].startswith("en")) or (not r["path"].startswith("/en") and not r["seo"]["lang"].startswith("ar"))],
    }
    print(f"\nSEO {len(pages)} indexable pages")
    for k, v in checks.items():
        print(f"  {k}: {len(v)}" + (f"  e.g. {', '.join(v[:8])}" if v else ""))


def main() -> int:
    paths = MINI_APPS + [p for p in sitemap_paths() if p not in MINI_APPS]
    if FILTER:
        paths = [p for p in paths if FILTER.search(p)]
    paths = paths[:MAX]
    print(f"checking {len(paths)} pages on {BASE}")
    host = urlparse(BASE).hostname
    report = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(locale="ar", user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36 sham-pages-smoke")
        for path in paths:
            page = ctx.new_page()
            errs: list[str] = []
            cons: list[str] = []
            bad: list[str] = []
            page.on("pageerror", lambda e: errs.append(str(e)[:300]))
            page.on("console", lambda m: cons.append(m.text[:300]) if m.type == "error" and not NOISE.search(m.text) else None)
            # a prefetch that the next navigation cancels (Next.js ?_rsc=) is not a failure
            page.on("requestfailed", lambda r: bad.append(f"FAILED {r.url[:160]} {r.failure}") if urlparse(r.url).hostname == host and not NOISE.search(r.url) and not ("_rsc=" in r.url and "ABORTED" in str(r.failure)) else None)
            # same-site 4xx/5xx always; another site's 4xx/5xx too (a broken image or file the page shows), its address shortened
            page.on("response", lambda r: bad.append(f"{r.status} {r.url[:160] if urlparse(r.url).hostname == host else (urlparse(r.url).hostname or '') + ' (other site)'}") if r.status >= 400 and not NOISE.search(r.url) else None)
            status = 0
            seo = {}
            try:
                resp = page.goto(BASE + path, wait_until="load", timeout=45000)
                status = resp.status if resp else 0
                page.wait_for_timeout(2500)
                seo = page.evaluate("""() => ({
                  title: document.title || "",
                  desc: (document.querySelector('meta[name="description"]') || {}).content || "",
                  canonical: (document.querySelector('link[rel="canonical"]') || {}).href || "",
                  hreflang: [...document.querySelectorAll('link[rel="alternate"][hreflang]')].map(l => l.hreflang),
                  h1: document.querySelectorAll('h1').length,
                  lang: document.documentElement.lang || "",
                  noindex: /noindex/i.test((document.querySelector('meta[name="robots"]') || {}).content || ""),
                  imgsNoAlt: [...document.images].filter(i => !i.hasAttribute('alt')).length,
                })""")
            except Exception as e:  # noqa: BLE001
                errs.append(f"navigation: {str(e)[:200]}")
            page.close()
            ok = status and status < 400 and not errs and not cons and not bad
            report.append({"path": path, "status": status, "pageErrors": errs, "consoleErrors": cons, "badRequests": bad, "seo": seo})
            if not ok:
                print(f"PAGE {path} HTTP {status} | errors={len(errs)} console={len(cons)} bad={len(bad)}")
                for x in (errs + cons + bad)[:6]:
                    print(f"    - {x}")
        browser.close()
    broken = [r for r in report if not r["status"] or r["status"] >= 400 or r["pageErrors"] or r["consoleErrors"] or r["badRequests"]]
    print(f"\nSUMMARY {len(report)} pages, {len(broken)} with a problem")
    kinds = Counter()
    for r in broken:
        for x in r["pageErrors"] + r["consoleErrors"]:
            kinds[re.sub(r"\d+", "N", x)[:120]] += 1
        for x in r["badRequests"]:
            kinds[re.sub(r"https?://[^/]+", "", re.sub(r"\d{3,}", "N", x))[:120]] += 1
    for k, n in kinds.most_common(25):
        print(f"  {n:>4}  {k}")
    seo_report(report)
    json.dump(report, open("pages-smoke.json", "w"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
