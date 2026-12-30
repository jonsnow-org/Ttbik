import {
  getActivePartnerExchanges,
  PARTNER_EXCHANGE_WIDGETS,
  type PartnerExchangeWidget,
  safeHttpUrl,
  selectXaddadAds,
  withXaddadRef,
} from "@/config/partner-exchange";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

describe("partner-exchange config", () => {
  it("enables the xaddad exchange by default and can switch it off", () => {
    expect(PARTNER_EXCHANGE_WIDGETS.map((w) => w.id)).toEqual(["xaddad"]);
    expect(getActivePartnerExchanges("ar").map((w) => w.id)).toEqual(["xaddad"]);
    expect(getActivePartnerExchanges("en").map((w) => w.id)).toEqual(["xaddad"]);
    const off = PARTNER_EXCHANGE_WIDGETS.map((w) => ({ ...w, enabled: false }));
    expect(getActivePartnerExchanges("ar", off)).toEqual([]);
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

describe("xaddad feed sanitization", () => {
  const feed = {
    a: {
      status: "active",
      url: "https://partner.example/page",
      banner: "https://cdn.example/banner.png",
      name: "شريك",
    },
    b: {
      status: "pending",
      url: "https://pending.example/",
      banner: "https://cdn.example/p.png",
      name: "pending",
    },
    c: {
      status: "active",
      url: "javascript:alert(1)",
      banner: "https://cdn.example/x.png",
      name: "xss",
    },
    d: {
      status: "active",
      url: "data:text/html,hi",
      name: "data",
    },
    e: {
      status: "active",
      url: "https://ttbik-gate.jonsnowx1r.workers.dev/",
      banner: "https://ttbik-gate.jonsnowx1r.workers.dev/promo/banners/sham-allinone-ar-468x60.png",
      name: "ours",
    },
    f: {
      status: "active",
      url: "https://query.example/path?utm_source=x",
      banner: "javascript:alert(1)",
      name: "<img src=x onerror=alert(1)>",
    },
    g: {
      status: "active",
      url: "not a url",
      name: "bad",
    },
  };

  it("rejects javascript:, data: and invalid URLs", () => {
    expect(safeHttpUrl("javascript:alert(1)")).toBeNull();
    expect(safeHttpUrl("data:text/html,<script>alert(1)</script>")).toBeNull();
    expect(safeHttpUrl("not a url")).toBeNull();
    expect(safeHttpUrl("/relative")).toBeNull();
    expect(safeHttpUrl("https://ok.example/a")?.hostname).toBe("ok.example");
  });

  it("keeps only active partners and excludes our own host", () => {
    const ads = selectXaddadAds(feed);
    expect(ads.map((ad) => ad.href)).toEqual([
      "https://partner.example/page?ref=xaddad",
      "https://query.example/path?utm_source=x&ref=xaddad",
    ]);
    expect(ads.some((ad) => ad.href.includes("ttbik-gate.jonsnowx1r.workers.dev"))).toBe(false);
    expect(ads.some((ad) => ad.href.includes("pending.example"))).toBe(false);
  });

  it("drops unsafe banner URLs and keeps the partner name as plain text", () => {
    const ads = selectXaddadAds(feed);
    const query = ads.find((ad) => ad.href.startsWith("https://query.example/"));
    expect(query?.banner).toBeNull();
    expect(query?.name).toBe("<img src=x onerror=alert(1)>");
    expect(ads[0]?.banner).toBe("https://cdn.example/banner.png");
  });

  it("appends ref=xaddad with ? or &", () => {
    expect(withXaddadRef(new URL("https://a.example/"))).toBe("https://a.example/?ref=xaddad");
    expect(withXaddadRef(new URL("https://a.example/?q=1"))).toBe("https://a.example/?q=1&ref=xaddad");
  });

  it("returns no ads when the feed is unreachable or malformed", () => {
    expect(selectXaddadAds(null)).toEqual([]);
    expect(selectXaddadAds("nope")).toEqual([]);
    expect(selectXaddadAds(undefined)).toEqual([]);
  });

  it("renders markers without innerHTML or dangerouslySetInnerHTML", () => {
    const files = [
      "src/components/XaddadExchange.tsx",
      "src/components/PartnerExchangeSlot.tsx",
      "src/config/partner-exchange.ts",
    ];
    const roots = [
      join(__dirname, "..", "..", ".."),
      join(__dirname, "..", "..", "..", ".."),
      process.cwd(),
      join(process.cwd(), ".."),
    ];
    const readRepoFile = (file: string) => {
      const found = roots.map((root) => join(root, file)).find((candidate) => existsSync(candidate));
      if (!found) throw new Error(`missing ${file}`);
      return readFileSync(found, "utf8");
    };
    for (const file of files) {
      const src = readRepoFile(file);
      expect(src).not.toMatch(/dangerouslySetInnerHTML/);
      expect(src).not.toMatch(/innerHTML/);
    }
    const client = readRepoFile("src/components/XaddadExchange.tsx");
    expect(client).toContain('id="x-banner-box"');
    expect(client).toContain('id="x-banner-inner"');
    expect(client).toContain("https://www.xaddad.net");
    expect(client).toContain("عبر منصة عدّاد | تبادل إعلاني مجاني");
  });
});
