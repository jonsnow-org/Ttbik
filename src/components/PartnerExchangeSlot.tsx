import { getActivePartnerExchanges } from "@/config/partner-exchange";
import XaddadExchange from "@/components/XaddadExchange";

export default function PartnerExchangeSlot({ lang = "ar" }: { lang?: "ar" | "en" }) {
  const widgets = getActivePartnerExchanges(lang);
  if (widgets.length === 0) return null;

  const heading = lang === "en" ? "Partner Exchange" : "شركاء وتبادل إعلاني";

  return (
    <aside
      aria-label={heading}
      data-slot="partner-exchange"
      className="mt-6 border-t border-slate-100 pt-5"
    >
      <p className="mb-3 text-center text-[11px] font-semibold tracking-wide text-slate-400">
        {heading}
      </p>
      <div className="flex flex-wrap items-center justify-center gap-3">
        {widgets.map((w) =>
          w.kind === "xaddad" ? (
            <XaddadExchange key={w.id} />
          ) : w.kind === "image-link" ? (
            <a
              key={w.id}
              href={w.href}
              target="_blank"
              rel="noopener noreferrer nofollow"
              className="inline-block overflow-hidden rounded-md border border-slate-200 bg-slate-50 transition hover:opacity-90"
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={w.imgSrc}
                alt={w.alt}
                width={w.width}
                height={w.height}
                loading="lazy"
                className="block max-w-full h-auto"
              />
            </a>
          ) : (
            <iframe
              key={w.id}
              src={w.src}
              title={w.title}
              width={w.width}
              height={w.height}
              loading="lazy"
              referrerPolicy="no-referrer"
              sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
              className="max-w-full rounded-md border border-slate-200 bg-slate-50"
            />
          )
        )}
      </div>
    </aside>
  );
}
