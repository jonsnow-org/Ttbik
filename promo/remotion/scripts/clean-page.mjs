// Recording-only clean-up shared by the promo recorder and the tool cards: hides ads, price tickers, sponsored banners,
// fixed bottom bars and pop-ups, and marks how far the camera may scroll (window.__recStop: the first "more tools / embed / FAQ / share" heading).
// Pass it to browserContext.addInitScript(): it runs in every page before the page's own scripts and keeps running, because ads arrive late.
export const cleanPage = () => {
  const STOP_HEADINGS = /(ضمّن هذه الأداة|ضمن هذه الأداة|ضع مواقيت|أدوات مجانية أخرى|أدوات مكملة|استكشف أيضاً|استكشف أيضا|أسئلة شائعة|شارك الصفحة|عن اختصار|More free tools|Embed this tool|Frequently asked)/;
  const css = `
    iframe, ins, [rel~="sponsored"], a[href$="/advertise"], a[href*="/advertise?"], [aria-label*="شريط أسعار"],
    [id*="adsterra" i], [class*="adsterra" i], [data-ad], [data-ads] { display: none !important; }
    html { scroll-behavior: auto !important; }
    *::-webkit-scrollbar { display: none !important; }
  `;
  const hide = (el) => { if (el && el.style && el !== document.body && el.tagName !== "MAIN") el.style.setProperty("display", "none", "important"); };
  const clean = () => {
    if (!document.head || !document.body) return;
    if (!document.getElementById("__rec_css")) {
      const s = document.createElement("style"); s.id = "__rec_css"; s.textContent = css; document.head.appendChild(s);
    }
    // The ticker block under the header (advertise strip + gold/currency prices) and paid banners.
    document.querySelectorAll('a[href$="/advertise"], a[href$="/markets"][aria-label], a[href$="/en/markets"][aria-label]').forEach((a) => {
      const box = a.closest("div.relative") || a.parentElement;
      if (box && !box.querySelector("main, h1, form, input")) hide(box); else hide(a);
    });
    // Ad slots: the "Advertisement · إعلان" label and its slot.
    document.querySelectorAll("p, span").forEach((el) => {
      if (el.children.length === 0 && /^\s*(Advertisement\s*·\s*إعلان|إعلان\s*·\s*Advertisement)\s*$/.test(el.textContent || "")) {
        hide(el.parentElement && el.parentElement.parentElement ? el.parentElement.parentElement : el.parentElement);
      }
    });
    // Every fixed bar at the bottom (sticky ad, "open in the bot" bar, cookie notices) and every full-screen pop-up.
    for (const el of document.body.querySelectorAll("*")) {
      const cs = getComputedStyle(el);
      if (cs.position !== "fixed") continue;
      const r = el.getBoundingClientRect();
      if (r.height <= 0) continue;
      const bottomBar = r.bottom >= window.innerHeight - 2 && r.top > window.innerHeight * 0.5;
      const overlay = r.width >= window.innerWidth * 0.9 && r.height >= window.innerHeight * 0.8;
      if (bottomBar || overlay) hide(el);
    }
    // The furthest the camera may go: the first "more tools / embed / FAQ / share / explore" heading, whatever tag the page uses for it.
    let stop = 0;
    for (const h of document.querySelectorAll("h1, h2, h3, h4, h5, summary, p, div, span, strong, b, a")) {
      if (h.childElementCount > 3) continue;
      const text = (h.textContent || "").trim();
      if (!text || text.length > 60 || !STOP_HEADINGS.test(text)) continue;
      const r = h.getBoundingClientRect();
      if (r.height <= 0) continue;
      const y = r.top + window.scrollY;
      if (y > 200 && (!stop || y < stop)) stop = y;
    }
    window.__recStop = stop;
  };
  document.addEventListener("DOMContentLoaded", clean);
  setInterval(clean, 400);
};
