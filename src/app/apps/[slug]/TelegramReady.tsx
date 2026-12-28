"use client";

import Script from "next/script";

/** Opened as a Telegram Mini App: drop Telegram's loading placeholder and use the full height. */
export default function TelegramReady() {
  return (
    <Script
      src="https://telegram.org/js/telegram-web-app.js"
      strategy="afterInteractive"
      onReady={() => {
        const tg = (window as unknown as { Telegram?: { WebApp?: { ready?: () => void; expand?: () => void } } }).Telegram?.WebApp;
        tg?.ready?.();
        tg?.expand?.();
      }}
    />
  );
}
