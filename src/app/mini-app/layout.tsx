import type { Metadata, Viewport } from "next";
import Script from "next/script";
import "./mini-app.css";

// Telegram Mini App shell: client-rendered, no public content for search engines.
export const metadata: Metadata = { robots: { index: false, follow: false } };

export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

export default function MiniAppLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <Script src="https://telegram.org/js/telegram-web-app.js" strategy="beforeInteractive" />
      {children}
    </>
  );
}
