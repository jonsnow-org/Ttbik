"use client";
import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { siteZones, isAutomatedBrowser } from "@/lib/monetagGate";

// Loads the site's Monetag zones (In-Page Push card and Vignette between pages, lib/monetagGate.ts) after the page is
// interactive, on public pages only.
//
// Once per document, not once per route (found 2026-12-27): the site moves between pages with next/link, and this used to
// remove both tags and add them again on every such move. Removing a <script> does not unload Monetag's code, so the
// Vignette stayed armed when a visitor moved on to a payment or private page by a link, and every move re-ran the tag
// (a "prerequest" in Monetag's stats) without a new ad request. Now the tags go in once; a move to an excluded page after
// they loaded reloads that page, so it opens with no ad code at all.
let loadedInThisDocument = false;

export default function MonetagInPagePush() {
  const pathname = usePathname() || "/";
  useEffect(() => {
    const zones = siteZones(window.location.hostname, pathname);
    if (!zones) {
      if (loadedInThisDocument) window.location.replace(window.location.href);   // money/private page: start clean
      return;
    }
    if (loadedInThisDocument || isAutomatedBrowser(navigator)) return;   // no ad code for our own checks, headless browsers or crawlers
    loadedInThisDocument = true;
    for (const zone of [zones.inPagePush, zones.vignette]) {
      if (document.querySelector(`script[data-zone="${zone}"]`)) continue;
      const s = document.createElement("script");
      s.dataset.zone = zone;
      s.dataset.cfasync = "false";
      s.src = "https://nap5k.com/tag.min.js";
      s.async = true;
      (document.body || document.documentElement).appendChild(s);
    }
  }, [pathname]);
  return null;
}
