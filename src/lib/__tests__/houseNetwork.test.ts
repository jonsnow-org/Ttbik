import { networkPromos, pickPromo } from "@/lib/houseNetwork";
import { withPromoRow } from "@/lib/botCrossPromo";
import { arrivalSource } from "@/lib/netArrivals";

describe("house network", () => {
  it("never shows the surface itself and rotates", () => {
    const ids = new Set<string>();
    for (let i = 0; i < 40; i++) {
      const p = pickPromo({ self: ["media", "athar"], seed: i });
      expect(p).not.toBeNull();
      expect(["media", "athar"]).not.toContain(p!.id);
      ids.add(p!.id);
    }
    expect(ids.size).toBeGreaterThan(5);
  });
  it("puts the preferred project in every other slot", () => {
    const got = [0, 1, 2, 3].map((seed) => pickPromo({ self: "ads", prefer: ["palmyra", "zenobia"], seed })!.id);
    expect(got[0]).toBe("palmyra");
    expect(got[2]).toBe("zenobia");
    expect(["palmyra", "zenobia"]).not.toContain(got[1]);
    expect(got).not.toContain("ads");
  });
  it("coins carry their not-financial-advice line; links are absolute https", () => {
    for (const lang of ["ar", "en"] as const) {
      for (const p of networkPromos(lang)) {
        expect(p.url).toMatch(/^https:\/\//);
        if (p.id === "palmyra" || p.id === "zenobia") expect(p.sub).toMatch(/نصيحة مالية|financial advice/);
      }
    }
    expect(networkPromos("ar").map((p) => p.id)).not.toEqual(expect.arrayContaining(["nova", "sham-pro", "coder"]));
  });
});

describe("bot cross-promotion", () => {
  const text = "أهلاً بك في البوت، اختر من القائمة ما تريد فعله الآن من الأقسام المتاحة لك هنا.";
  it("adds one link row to a long menu message in a private chat, once per 8 hours", () => {
    const seen = new Map<string, number>();
    const now = 1_800_000_000_000;
    const out = withPromoRow("MARRIAGE_BOT", 12345, text, { inline_keyboard: [[{ text: "ابدأ", callback_data: "x" }]] }, now, seen);
    expect(out?.inline_keyboard).toHaveLength(2);
    const btn = out!.inline_keyboard![1][0];
    expect(btn.url).toMatch(/^https:\/\//);
    expect(btn.url).not.toContain("Saragptbot\u0000");
    expect(withPromoRow("MARRIAGE_BOT", 12345, text, undefined, now + 60_000, seen)).toBeNull();
    expect(withPromoRow("MARRIAGE_BOT", 12345, text, undefined, now + 9 * 3_600_000, seen)).not.toBeNull();
  });
  it("never touches money steps, reply keyboards, groups, short messages or other templates", () => {
    const seen = new Map<string, number>();
    expect(withPromoRow("AD_BOT", 1, text + " ادفع الآن", undefined, 0, seen)).toBeNull();
    expect(withPromoRow("AD_BOT", 2, text, { keyboard: [[{ text: "a" }]] }, 0, seen)).toBeNull();
    expect(withPromoRow("AD_BOT", -1001, text, undefined, 0, seen)).toBeNull();
    expect(withPromoRow("AD_BOT", 3, "تم", undefined, 0, seen)).toBeNull();
    expect(withPromoRow("AD_BOT", 4, text, { inline_keyboard: [[{ text: "💰 محفظتي", callback_data: "w" }]] }, 0, seen)).toBeNull();
    expect(withPromoRow("NOVA_BOT", 5, text, undefined, 0, seen)).toBeNull();
    expect(withPromoRow("ATHAR_BOT", 6, text, undefined, 0, seen)).toBeNull();
  });
  it("the bot never promotes itself", () => {
    for (let chat = 1; chat < 60; chat++) {
      const out = withPromoRow("AD_BOT", chat, text, undefined, 0, new Map());
      expect(out!.inline_keyboard![0][0].url).not.toContain("Sham_test0_bot");
    }
  });
});

describe("coins: measured, and kept out of sensitive surfaces", () => {
  it.each(["match", "medical", "confession"])("no coin promo inside %s", (self) => {
    for (let seed = 0; seed < 40; seed++) expect(["palmyra", "zenobia"]).not.toContain(pickPromo({ self, prefer: ["palmyra"], seed })!.id);
  });
  it("a coin link names the project that sent the person", () => {
    const p = pickPromo({ self: "ads", prefer: ["palmyra"], seed: 0 })!;
    expect(p.url).toBe("https://t.me/PalmyraLaunchBot?start=n_ads");
    expect(arrivalSource("n_ads")).toBe("ads");
    expect(arrivalSource("ref_12345")).toBeNull();
    expect(arrivalSource("n_Ads<script>")).toBeNull();
  });
});
