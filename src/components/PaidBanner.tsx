"use client";

import { useEffect, useState } from "react";

type One = {
  code?: string;
  bannerUrl?: string;
  targetUrl?: string;
  altText?: string;
  kind?: string;
};
type Active = One & { active: boolean; ads?: One[] };

export default function PaidBanner({ lang = "ar" }: { lang?: "ar" | "en" }) {
  const adWord = lang === "en" ? "Advertisement" : "إعلان";
  const [ad, setAd] = useState<Active>({ active: false });

  useEffect(() => {
    fetch("/api/ads/active")
      .then((r) => r.json())
      .then((d: Active) => {
        const list = d.active && d.ads && d.ads.length ? d.ads : null;
        setAd(
          list
            ? { active: true, ...list[Math.floor(Math.random() * list.length)] }
            : d
        );
      })
      .catch(() => setAd({ active: false }));
  }, []);

  useEffect(() => {
    if (!ad.active || !ad.code) return;
    if ((navigator as Navigator & { webdriver?: boolean }).webdriver) return;
    fetch("/api/ads/view", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ c: ad.code }),
      keepalive: true,
    }).catch(() => {});
  }, [ad.active, ad.code]);

  if (!ad.active || !ad.targetUrl) return null;
  const href = ad.code
    ? `/api/ads/go?c=${encodeURIComponent(ad.code)}`
    : ad.targetUrl;

  if (ad.kind === "code" && ad.bannerUrl) {
    return (
      <div className="relative z-20 mx-auto my-2 h-[250px] w-full max-w-3xl overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <iframe
          title={adWord}
          sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
          srcDoc={ad.bannerUrl}
          className="h-[250px] w-full border-0"
        />
      </div>
    );
  }

  if (ad.kind === "video" && ad.bannerUrl) {
    return (
      <a
        href={href}
        target="_blank"
        rel="sponsored noopener"
        aria-label={ad.altText || adWord}
        className="relative z-20 mx-auto my-2 block h-52 w-full max-w-3xl overflow-hidden rounded-xl bg-slate-900 shadow-sm"
      >
        <video
          src={ad.bannerUrl}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-40 blur-xl"
          autoPlay
          muted
          loop
          playsInline
        />
        <video
          src={ad.bannerUrl}
          className="relative z-10 h-full w-full object-contain"
          autoPlay
          muted
          loop
          playsInline
        />
      </a>
    );
  }

  if (!ad.bannerUrl) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="sponsored noopener"
      aria-label={ad.altText || adWord}
      className="relative z-20 mx-auto my-2 block h-44 w-full max-w-3xl overflow-hidden rounded-xl bg-slate-100 shadow-sm"
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={ad.bannerUrl}
        alt=""
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-30 blur-xl"
      />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={ad.bannerUrl}
        alt={ad.altText || adWord}
        className="relative z-10 h-full w-full object-contain"
      />
    </a>
  );
}
