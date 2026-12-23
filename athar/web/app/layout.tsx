import "./globals.css";
import type { Metadata, Viewport } from "next";
import Script from "next/script";
import Providers from "./providers";
import Nav from "@/components/Nav";
import { META_BASE, SITE_URL } from "@/lib/config";

const DESC = "One token for every day of the calendar (1950–2049) on TON. It remembers everyone who owned it and matures the longer it is held. | رمز لكل يوم في التقويم. يحفظ ذاكرة كل من امتلكه. من شام AI.";
export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL || "http://localhost:3100"),
  title: { default: "Athar · أثر", template: "%s · Athar" },
  description: DESC,
  openGraph: { type: "website", siteName: "Athar · أثر", title: "Athar · أثر: one token for every day", description: DESC, images: [{ url: `${META_BASE}/img/collection.png`, width: 800, height: 800, alt: "Athar" }] },
  twitter: { card: "summary", title: "Athar · أثر: one token for every day", description: DESC, images: [`${META_BASE}/img/collection.png`] },
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, maximumScale: 1, themeColor: "#070b18" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ar" dir="rtl">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <Script src="/telegram-web-app.js" strategy="beforeInteractive" />   {/* our own copy (see public/telegram-web-app.js): no wait for telegram.org */}
        {/* 2026-12-23: the Google Fonts stylesheet used to be a normal <link rel="stylesheet">, which blocks the first paint until the font host answers.
            On a network where fonts.googleapis.com hangs the Mini App stayed on Telegram's loading squares (measured: first paint 20 s with the host hanging,
            0.8 s without). It is now added after the page is interactive; until then the system Arabic font is used (display=swap). */}
        <Script id="athar-font" strategy="afterInteractive">{`(function(){var l=document.createElement("link");l.rel="stylesheet";l.href="https://fonts.googleapis.com/css2?family=Tajawal:wght@400;500;700;800&display=swap";document.head.appendChild(l);})();`}</Script>
      </head>
      <body>
        <Providers>
          <div className="wrap">{children}</div>
          <Nav />
        </Providers>
      </body>
    </html>
  );
}
