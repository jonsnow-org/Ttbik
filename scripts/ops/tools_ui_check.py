"""Read-only UI check of the live site in headless Chromium (site round 2026-12-24).

1. Empty gaps: on every page, the outermost visible blocks taller than 40 px that hold nothing a visitor can see (no text, picture, control or
   background picture), and blank space under the last content. Ad containers (Monetag, the site's own banner slots) are listed apart: they
   are kept even when empty.
2. Free tools: on each tool page it types sample values into the empty fields and presses the page's own buttons (never links, share, pay or
   send buttons), then reports whether new text appeared and any page error. AI tools and the URL shortener are not pressed (they call a
   model / write a short link): their APIs are checked by the caller instead.
Usage: python3 tools_ui_check.py <base> [path filter regex] [max]
"""
from __future__ import annotations

import json, re, sys, urllib.request
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
FILTER = re.compile(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else None
MAX = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else 400
NO_PRESS = re.compile(r"writing-assistant|text-analyzer|business-name|sentiment|ai-writer|text-summarizer|url-shortener|talking-photo|cv-summary")
SKIP_BTN = re.compile(r"share|مشاركة|شارك|whatsapp|واتساب|telegram|تليجرام|pay|ادفع|دفع|buy|شراء|send|أرسل|ارسل|subscribe|اشترك|login|دخول|copy|نسخ|print|طباعة|download|تنزيل|تحميل|حذف|delete|remove|✕", re.I)

GAPS_JS = r"""
() => {
  const vis = (el) => { const s = getComputedStyle(el); const r = el.getBoundingClientRect(); return s.display !== 'none' && s.visibility !== 'hidden' && +s.opacity > 0.05 && r.width > 0 && r.height > 0; };
  const content = 'img,svg,canvas,iframe,video,picture,input,textarea,select,button,object,embed';
  const isAd = (el) => { let e = el; for (let i = 0; e && i < 6; i++, e = e.parentElement) { const t = ((e.id || '') + ' ' + (typeof e.className === 'string' ? e.className : '') + ' ' + (e.getAttribute('data-ad') || '')).toLowerCase(); if (/monetag|adslot|ad-slot|house-ad|data-zone|sponsor|banner|إعلان/.test(t) || e.hasAttribute('data-zone')) return true; } return false; };
  const empty = (el) => {
    if ((el.innerText || '').trim()) return false;
    if (el.querySelector(content)) return false;
    for (const e of [el, ...el.querySelectorAll('*')].slice(0, 400)) { const b = getComputedStyle(e).backgroundImage; if (b && b !== 'none' && !/gradient/.test(b)) return false; }
    return true;
  };
  const out = [];
  const all = document.body.querySelectorAll('main *, body > div *, footer *, section, aside');
  const seen = new Set();
  for (const el of all) {
    if (!vis(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.height < 40 || r.width < 120) continue;
    if (!empty(el)) continue;
    let p = el.parentElement, inner = false;
    while (p) { if (seen.has(p)) { inner = true; break; } p = p.parentElement; }
    if (inner) continue;
    seen.add(el);
    const cls = (typeof el.className === 'string' ? el.className : '').slice(0, 120);
    out.push({ tag: el.tagName.toLowerCase(), h: Math.round(r.height), w: Math.round(r.width), y: Math.round(r.top + scrollY), cls, id: el.id || '', ad: isAd(el) });
  }
  // blank space under the last thing a visitor can see
  let bottom = 0;
  for (const el of document.body.querySelectorAll('*')) { if (!vis(el)) continue; const r = el.getBoundingClientRect(); if (((el.innerText || '').trim() && el.children.length === 0) || el.matches(content)) bottom = Math.max(bottom, r.bottom + scrollY); }
  return { gaps: out.slice(0, 25), docH: document.documentElement.scrollHeight, lastContent: Math.round(bottom) };
}
"""

SAMPLE = {"number": "1250", "tel": "963912345678", "email": "test@example.com", "url": "https://example.com", "date": "2025-03-15", "time": "10:30"}


def paths() -> list[str]:
    xml = urllib.request.urlopen(urllib.request.Request(BASE + "/sitemap.xml", headers={"User-Agent": "sham-ui-check"}), timeout=40).read().decode("utf-8", "ignore")
    out = []
    for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml):
        p = urlparse(loc).path or "/"
        if p not in out:
            out.append(p)
    for extra in ["/", "/en", "/tools", "/free-tools", "/en/free-tools"]:
        if extra not in out:
            out.insert(0, extra)
    return out


def press_tool(page) -> dict:
    before = page.evaluate("() => document.querySelector('main') ? document.querySelector('main').innerText : document.body.innerText")
    filled = 0
    for inp in page.query_selector_all("main input, main textarea"):
        try:
            if not inp.is_visible() or not inp.is_enabled():
                continue
            t = (inp.get_attribute("type") or "text").lower()
            if t in ("checkbox", "radio", "file", "hidden", "submit", "button", "color", "range"):
                continue
            if (inp.input_value() or "").strip():
                continue
            v = SAMPLE.get(t) or ("1250" if (inp.get_attribute("inputmode") in ("decimal", "numeric")) else "سام 2025")
            inp.fill(v)
            filled += 1
        except Exception:  # noqa: BLE001
            pass
    pressed = []
    for b in page.query_selector_all("main button"):
        try:
            txt = (b.inner_text() or "").strip()
            if not b.is_visible() or not b.is_enabled() or SKIP_BTN.search(txt) or len(pressed) >= 6:
                continue
            b.click(timeout=3000)
            pressed.append(txt[:24])
            page.wait_for_timeout(500)
        except Exception:  # noqa: BLE001
            pass
    page.wait_for_timeout(1200)
    after = page.evaluate("() => document.querySelector('main') ? document.querySelector('main').innerText : document.body.innerText")
    return {"filled": filled, "pressed": pressed, "changed": after != before, "nan": bool(re.search(r"\bNaN\b|undefined|Infinity|\[object Object\]", after))}


def main() -> int:
    ps = paths()
    if FILTER:
        ps = [p for p in ps if FILTER.search(p)]
    ps = ps[:MAX]
    print(f"checking {len(ps)} pages on {BASE}")
    rows = []
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        for lang, path_ok in (("ar", lambda p: not p.startswith("/en")), ("en", lambda p: p.startswith("/en"))):
            ctx = br.new_context(locale=lang, viewport={"width": 390, "height": 844}, user_agent="Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Mobile Safari/537.36 sham-ui-check")
            for path in [p for p in ps if path_ok(p)]:
                page = ctx.new_page()
                errs = []
                page.on("pageerror", lambda e: errs.append(str(e)[:160]))
                try:
                    r = page.goto(BASE + path, wait_until="networkidle", timeout=45000)
                    st = r.status if r else 0
                except Exception as e:  # noqa: BLE001
                    st = 0
                    errs.append(f"goto: {str(e)[:100]}")
                page.wait_for_timeout(1500)
                try:
                    g = page.evaluate(GAPS_JS)
                except Exception as e:  # noqa: BLE001
                    g = {"gaps": [], "docH": 0, "lastContent": 0, "err": str(e)[:80]}
                tool = None
                if "/free-tools/" in path and not NO_PRESS.search(path) and st and st < 400:
                    try:
                        tool = press_tool(page)
                    except Exception as e:  # noqa: BLE001
                        tool = {"err": str(e)[:100]}
                rows.append({"path": path, "status": st, "errors": errs[:4], "gaps": g.get("gaps", []), "tail": g.get("docH", 0) - g.get("lastContent", 0), "tool": tool})
                page.close()
            ctx.close()
        br.close()
    for r in rows:
        gap = [x for x in r["gaps"] if not x["ad"]]
        adgap = [x for x in r["gaps"] if x["ad"]]
        flag = r["errors"] or gap or r["tail"] > 160 or (r["tool"] and (not r["tool"].get("changed") or r["tool"].get("nan")))
        if flag:
            print(f"PAGE {r['path']} status={r['status']} tail={r['tail']}px errors={r['errors']}")
            for x in gap[:6]:
                print(f"   GAP {x['h']}x{x['w']} at y={x['y']} <{x['tag']} id='{x['id']}' class='{x['cls']}'>")
            if adgap:
                print(f"   (empty ad containers kept: {len(adgap)})")
            if r["tool"]:
                print(f"   TOOL {r['tool']}")
    print("summary:", {"pages": len(rows), "with_gaps": sum(1 for r in rows if any(not x['ad'] for x in r['gaps'])), "tail_over_160": sum(1 for r in rows if r['tail'] > 160),
                       "errors": sum(1 for r in rows if r['errors']), "tools_pressed": sum(1 for r in rows if r['tool']), "tools_no_change": [r['path'] for r in rows if r['tool'] and not r['tool'].get('changed')],
                       "tools_nan": [r['path'] for r in rows if r['tool'] and r['tool'].get('nan')]})
    json.dump(rows, open("tools-ui-check.json", "w"), ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
