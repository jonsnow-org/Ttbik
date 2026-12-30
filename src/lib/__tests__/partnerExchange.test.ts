import {
  getActivePartnerExchanges,
  PARTNER_EXCHANGE_WIDGETS,
  type PartnerExchangeWidget,
} from "@/config/partner-exchange";

describe("partner-exchange config", () => {
  it("defaults to empty so the footer slot renders no empty clutter", () => {
    expect(PARTNER_EXCHANGE_WIDGETS).toEqual([]);
    expect(getActivePartnerExchanges("ar")).toEqual([]);
    expect(getActivePartnerExchanges("en")).toEqual([]);
  });

  it("filters widgets by enabled flag and language", () => {
    const sample: PartnerExchangeWidget[] = [
      {
        id: "ar-only",
        network: "xaddad",
        kind: "image-link",
        href: "https://example.com/ar",
        imgSrc: "https://example.com/ar.png",
        alt: "AR partner",
        width: 468,
        height: 60,
        lang: "ar",
        enabled: true,
      },
      {
        id: "en-only",
        network: "tilde",
        kind: "image-link",
        href: "https://example.com/en",
        imgSrc: "https://example.com/en.png",
        alt: "EN partner",
        width: 468,
        height: 60,
        lang: "en",
        enabled: true,
      },
      {
        id: "global-on",
        network: "showyoursite",
        kind: "iframe",
        src: "https://example.com/embed",
        title: "Global exchange",
        width: 468,
        height: 60,
        lang: "all",
        enabled: true,
      },
      {
        id: "disabled-one",
        network: "paused",
        kind: "image-link",
        href: "https://example.com/off",
        imgSrc: "https://example.com/off.png",
        alt: "Off",
        width: 468,
        height: 60,
        enabled: false,
      },
    ];

    expect(getActivePartnerExchanges("ar", sample).map((w) => w.id)).toEqual([
      "ar-only",
      "global-on",
    ]);
    expect(getActivePartnerExchanges("en", sample).map((w) => w.id)).toEqual([
      "en-only",
      "global-on",
    ]);
  });
});
