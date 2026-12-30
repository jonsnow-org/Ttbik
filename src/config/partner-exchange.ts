export type PartnerExchangeWidget =
  | {
      id: string;
      network: string;
      kind: "image-link";
      href: string;
      imgSrc: string;
      alt: string;
      width: number;
      height: number;
      lang?: "ar" | "en" | "all";
      enabled: boolean;
    }
  | {
      id: string;
      network: string;
      kind: "iframe";
      src: string;
      title: string;
      width: number;
      height: number;
      lang?: "ar" | "en" | "all";
      enabled: boolean;
    };

/**
 * Isolated configuration for free partner banner-exchange networks rendered
 * strictly in the site footer (completely separate from PaidBanner and AdSlot).
 * Keep empty until a verified exchange network widget is enrolled; when empty,
 * PartnerExchangeSlot renders nothing (zero visual clutter).
 */
export const PARTNER_EXCHANGE_WIDGETS: PartnerExchangeWidget[] = [];

export function getActivePartnerExchanges(
  lang: "ar" | "en",
  widgets: readonly PartnerExchangeWidget[] = PARTNER_EXCHANGE_WIDGETS
): PartnerExchangeWidget[] {
  return widgets.filter(
    (w) => w.enabled && (!w.lang || w.lang === "all" || w.lang === lang)
  );
}
