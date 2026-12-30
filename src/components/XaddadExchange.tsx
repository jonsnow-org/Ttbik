"use client";

import { useEffect, useState } from "react";
import {
  selectXaddadAds,
  XADDAD_SITES_URL,
  type XaddadAd,
} from "@/config/partner-exchange";

/**
 * XSS-safe renderer for the منصة عدّاد banner exchange.
 * Remote fields are only used as validated href/src attributes or React text
 * nodes. Remote markup is never injected.
 * The marker ids and the credit link stay in the server-rendered HTML so the
 * network can verify the placement.
 */
export default function XaddadExchange() {
  const [ad, setAd] = useState<XaddadAd | null>(null);
  const [imgFailed, setImgFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 8000);
    fetch(XADDAD_SITES_URL, {
      signal: controller.signal,
      credentials: "omit",
      referrerPolicy: "no-referrer",
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: unknown) => {
        const ads = selectXaddadAds(data);
        if (ads.length === 0) return;
        setAd(ads[Math.floor(Math.random() * ads.length)] ?? null);
      })
      .catch(() => {
        /* Network or feed failure: keep the credit link, show no partner. */
      })
      .finally(() => window.clearTimeout(timer));
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, []);

  const showImage = Boolean(ad?.banner) && !imgFailed;

  return (
    <div
      id="x-banner-box"
      className="mx-auto w-full max-w-[728px] overflow-hidden rounded-lg border border-amber-300 bg-slate-900"
      style={{ maxHeight: 120 }}
    >
      <div
        id="x-banner-inner"
        className="flex items-center justify-center overflow-hidden"
        style={{ minHeight: 64, maxHeight: 90 }}
      >
        {ad ? (
          <a
            href={ad.href}
            target="_blank"
            rel="nofollow noopener noreferrer"
            className="block w-full text-center no-underline"
          >
            {showImage && ad.banner ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={ad.banner}
                alt={ad.name}
                loading="lazy"
                referrerPolicy="no-referrer"
                onError={() => setImgFailed(true)}
                className="mx-auto block w-full object-contain"
                style={{ maxHeight: 90 }}
              />
            ) : (
              <span className="block px-3 py-4 text-sm font-bold text-amber-300">
                {ad.name || "شريك إعلاني"}
              </span>
            )}
          </a>
        ) : null}
      </div>
      <div className="border-t border-slate-700 py-1 text-center">
        <a
          href="https://www.xaddad.net"
          target="_blank"
          rel="noopener noreferrer"
          className="text-[10px] text-amber-300 no-underline"
        >
          عبر منصة عدّاد | تبادل إعلاني مجاني
        </a>
      </div>
    </div>
  );
}
