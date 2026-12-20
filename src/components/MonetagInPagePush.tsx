"use client";
import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { siteZones, isAutomatedBrowser } from "@/lib/monetagGate";

// Loads the site's Monetag zones (In-Page Push card and Vignette between pages, lib/monetagGate.ts) after the page is
// interactive, once per page view, on public pages only.
export default function MonetagInPagePush() {
  const pathname = usePathname() || "/";
  useEffect(() => {
    const zones = siteZones(window.location.hostname, pathname);
    if (!zones || isAutomatedBrowser(navigator)) return;   // no ad code for our own checks, headless browsers or crawlers
    const tags = [zones.inPagePush, zones.vignette].map((zone) => {
      const s = document.createElement("script");
      s.dataset.zone = zone;
      s.dataset.cfasync = "false";
      s.src = "https://nap5k.com/tag.min.js";
      s.async = true;
      (document.body || document.documentElement).appendChild(s);
      return s;
    });
    return () => { tags.forEach((s) => s.remove()); };
  }, [pathname]);
  return null;
}
