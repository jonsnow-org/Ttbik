const db: any = {
  $executeRawUnsafe: jest.fn(async () => 0),
  $executeRaw: jest.fn(async () => 1),
  $queryRaw: jest.fn(async () => []),
  bot: { findFirst: jest.fn(async () => ({ id: "contest-bot", token: "test-token" })) },
};
jest.mock("@/lib/prisma", () => ({ prisma: db }));
jest.mock("@/lib/khatma/khatma", () => ({ ensureKhatmaTables: jest.fn(async () => {}) }));
jest.mock("@/lib/contests/contests", () => ({ ensureContestTables: jest.fn(async () => {}) }));
import { chooseGift, MIN_POINTS, pickWinners, prizeFor, settleDueSponsors, retryPendingPrizes } from "@/lib/contests/prizes";
import { parseRefCommand } from "@/lib/remit/refLinks";
import { autoApprove, remitRuleViolation, secretOk, validateApplication } from "@/lib/remit/listings";
import { botParam, isRemitRequest, PROVIDERS, providerLink, remitAppUrl } from "@/lib/remit/remit";
import { changenowLinkId, pickWidget } from "@/lib/remit/widgets";

const at = (m: number) => new Date(Date.UTC(2026, 10, 10, 0, m));

describe("automatic contest prizes", () => {
  it("picks the top 3 eligible players, ties to the earlier one", () => {
    const w = pickWinners([
      { user_id: "a", name: "A", points: 50, rounds: 3, first_at: at(5) },
      { user_id: "b", name: "B", points: 50, rounds: 2, first_at: at(1) },
      { user_id: "c", name: "C", points: 90, rounds: 1, first_at: at(0) }, // one round only
      { user_id: "d", name: "D", points: MIN_POINTS - 1, rounds: 4, first_at: at(0) }, // too few points
      { user_id: "e", name: null, points: 30, rounds: 2, first_at: at(9) },
      { user_id: "f", name: "F", points: 25, rounds: 2, first_at: at(9) },
    ]);
    expect(w.map((x) => x.user_id)).toEqual(["b", "a", "e"]);
    expect(w[2].name).toBe("لاعب");
  });
  it("casts the day interval to int in settlement expiry and pending-prize retry SQL", async () => {
    db.$executeRaw.mockClear();
    db.$queryRaw.mockClear();

    const settled = await settleDueSponsors();
    expect(settled).toEqual({ settled: 0, prizes: 0 });
    const expirySql = db.$executeRaw.mock.calls
      .map((call: any[]) => Array.isArray(call[0]) ? call[0].join("?") : String(call[0]))
      .find((sql: string) => sql.includes("UPDATE contest_prizes SET status = 'EXPIRED'"));
    expect(expirySql).toMatch(/make_interval\(days => \?::int\)/);

    expect(await retryPendingPrizes()).toBe(0);
    const retrySql = db.$queryRaw.mock.calls
      .map((call: any[]) => Array.isArray(call[0]) ? call[0].join("?") : String(call[0]))
      .find((sql: string) => sql.includes("FROM contest_prizes p JOIN khatma_sponsors"));
    expect(retrySql).toMatch(/make_interval\(days => \?::int\)/);
  });
  it("maps ranks to prizes per mode", () => {
    expect(prizeFor("TG", 1)).toBe("PREMIUM3");
    expect(prizeFor("TG", 2)).toBe("GIFT");
    expect(prizeFor("VOUCHER", 1)).toBe("VOUCHER");
  });
  it("chooses the best affordable gift and skips sold-out limited ones", () => {
    const g = chooseGift([{ id: "x", star_count: 15 }, { id: "y", star_count: 50 }, { id: "z", star_count: 100 }, { id: "l", star_count: 45, total_count: 10, remaining_count: 0 }]);
    expect(g).toEqual({ id: "y", star_count: 50 });
    expect(chooseGift([{ id: "z", star_count: 100 }])).toBeNull();
  });
});

describe("remittance listings and referral links", () => {
  it("parses the owner's /ref command", () => {
    expect(parseRefCommand("/ref")).toEqual({ kind: "list" });
    expect(parseRefCommand("/ref changenow https://changenow.io/?link_id=abc")).toEqual({ kind: "set", key: "CHANGENOW", url: "https://changenow.io/?link_id=abc" });
    expect(parseRefCommand("/ref CHANGENOW off")).toEqual({ kind: "clear", key: "CHANGENOW" });
    expect(parseRefCommand("/ref NOPE https://x.y")?.kind).toBe("error");
    expect(parseRefCommand("/ref CHANGENOW javascript:alert(1)")?.kind).toBe("error");
    expect(parseRefCommand("hello")).toBeNull();
    expect(parseRefCommand("/referral")).toBeNull();
  });
  it("prefers the saved link over env and the official site", () => {
    const p = PROVIDERS.find((x) => x.key === "CHANGENOW")!;
    expect(providerLink(p, {}, {})).toEqual({ href: p.url, sponsored: false });
    expect(providerLink(p, { REMIT_REF_CHANGENOW: "https://env.example/r" }, { CHANGENOW: "https://saved.example/r" }).href).toBe("https://saved.example/r");
  });
  it("has unique keys and https official links only", () => {
    expect(new Set(PROVIDERS.map((p) => p.key)).size).toBe(PROVIDERS.length);
    for (const p of PROVIDERS) expect(p.url.startsWith("https://")).toBe(true);
    expect(PROVIDERS.map((p) => p.key)).toEqual(["CHANGENOW", "FIXEDFLOAT", "EXOLIX", "STEALTHEX"]);
  });
  it("turns the owner's ChangeNOW link into the partner widget, and hides it without one", () => {
    expect(changenowLinkId("https://changenow.io/?link_id=123040aec1d261")).toBe("123040aec1d261");
    expect(changenowLinkId("https://changenow.io/exchange?from=btc&to=eth&link_id=79406750004bb8")).toBe("79406750004bb8");
    expect(changenowLinkId("123040aec1d261")).toBe("123040aec1d261");
    expect(changenowLinkId("https://evil.example/?link_id=123040aec1d261")).toBeNull();
    expect(changenowLinkId("https://changenow.io/")).toBeNull();
    expect(pickWidget({}, {})).toBeNull();
    const w = pickWidget({ CHANGENOW: "https://changenow.io/?link_id=123040aec1d261" }, {})!;
    expect(w.provider).toBe("CHANGENOW");
    const u = new URL(w.src);
    expect(u.origin + u.pathname).toBe("https://changenow.io/embeds/exchange-widget/v2/widget.html");
    expect(u.searchParams.get("link_id")).toBe("123040aec1d261");
    expect(u.searchParams.get("to")).toBe("usdttrc20");
    expect(pickWidget({ STEALTHEX_WIDGET: "abc123def" }, {})!.src).toBe("https://stealthex.io/widget/abc123def/");
    expect(pickWidget({ CHANGENOW: "https://changenow.io/?link_id=123040aec1d261", STEALTHEX_WIDGET: "abc123def" }, {})!.provider).toBe("CHANGENOW");
  });
  it("accepts a bare partner id in /ref", () => {
    expect(parseRefCommand("/ref CHANGENOW 123040aec1d261")).toEqual({ kind: "set", key: "CHANGENOW", url: "https://changenow.io/?link_id=123040aec1d261" });
    expect(parseRefCommand("/ref STEALTHEX abc123def")).toEqual({ kind: "set", key: "STEALTHEX_WIDGET", url: "abc123def" });
    expect(parseRefCommand("/ref STEALTHEX_WIDGET off")).toEqual({ kind: "clear", key: "STEALTHEX_WIDGET" });
  });
  it("tags the bot that opened the remittance section", () => {
    expect(remitAppUrl("https://x.dev/", "cm123abc")).toBe("https://x.dev/remit?bot=cm123abc&src=tg");
    expect(isRemitRequest("💸 حوالات USDT")).toBe(true);
    expect(isRemitRequest("/remit")).toBe(true);
    expect(botParam("cm123abc")).toBe("cm123abc");
    expect(botParam("<script>")).toBeNull();
  });
  it("validates an application and requires the licence + consent", () => {
    const base = { name: "شام للصرافة", country: "سوريا", license: "مصرف سوريا المركزي", contact: "@cham_exchange", agree: true };
    expect(validateApplication(base).ok).toBe(true);
    expect(validateApplication({ ...base, license: "" }).ok).toBe(false);
    expect(validateApplication({ ...base, agree: false }).ok).toBe(false);
    expect(validateApplication({ ...base, url: "http://x.com" }).ok).toBe(false);
    const v = validateApplication({ ...base, contact: "cham_exchange", plan: "FEATURED" });
    expect(v.ok && v.v.contact).toBe("@cham_exchange");
    expect(v.ok && v.v.plan).toBe("FEATURED");
  });
  it("approves automatically unless the owner turns it off (2026-12-15), applies plain rules, and checks the private key", () => {
    expect(autoApprove({})).toBe(true);
    expect(autoApprove({ REMIT_AUTO_APPROVE: "0" })).toBe(false);
    expect(remitRuleViolation({ name: "Cham Exchange", license: "MSB 123", corridors: "DE→SY", url: "https://cham.example" })).toBeNull();
    expect(remitRuleViolation({ name: "Cham", license: "x", corridors: "double your usdt now", url: "" })).toBeTruthy();
    expect(remitRuleViolation({ name: "Cham", license: "x", corridors: "", url: "http://cham.example" })).toBeTruthy();
    expect(secretOk({ secret: "abc" }, "abc")).toBe(true);
    expect(secretOk({ secret: "abc" }, "abd")).toBe(false);
    expect(secretOk(null, "abc")).toBe(false);
  });
});
