import { readFileSync } from "node:fs";
import { BIO_SYSTEM, OPENER_SYSTEM, buildOpenerInput, cleanBio, parseOpeners } from "@/lib/matchAi";

describe("matchAi.parseOpeners", () => {
  it("returns up to three clean lines without numbering or quotes", () => {
    const raw = "1. مرحبًا، لاحظت أنك تعملين في التصميم، ما أكثر ما تحبينه فيه؟\n- «أهلًا بك، كيف كان يومك؟»\n• سعدت بالتعرف عليك، ما هوايتك المفضلة؟\n4. سطر رابع زائد يجب ألا يظهر أبدًا في النتيجة";
    const o = parseOpeners(raw);
    expect(o).toHaveLength(3);
    expect(o[1]).toBe("أهلًا بك، كيف كان يومك؟");
  });
  it("drops lines that carry a phone number, a link or an account handle", () => {
    const o = parseOpeners("كلميني على 0555123456 الآن\nزوري https://x.example الآن\nراسليني @someone_acc لو أحببت\nمرحبًا، كيف حالك اليوم؟");
    expect(o).toEqual(["مرحبًا، كيف حالك اليوم؟"]);
  });
  it("empty or junk gives nothing", () => {
    expect(parseOpeners("")).toEqual([]);
    expect(parseOpeners("a\n--\n")).toEqual([]);
  });
});

describe("matchAi prompts and input", () => {
  it("the opener input carries genders and only the public facts", () => {
    const input = buildOpenerInput("MALE", "FEMALE", { age: 27, country: "سوريا", city: "إسطنبول", job: "مصممة", education: null, maritalStatus: "عزباء" });
    expect(input).toContain("المرسل: ذكر");
    expect(input).toContain("المستقبل: أنثى");
    expect(input).toContain("العمل: مصممة");
    expect(input).not.toContain("التعليم");
    expect(buildOpenerInput("FEMALE", "MALE", {})).toContain("لا توجد تفاصيل");
  });
  it("the prompts forbid contacts, meetings and invented details", () => {
    expect(OPENER_SYSTEM).toMatch(/لا تطلب رقمًا ولا لقاءً/);
    expect(OPENER_SYSTEM).toMatch(/المعلومات العامة/);
    expect(BIO_SYSTEM).toMatch(/لا تخترع/);
    expect(BIO_SYSTEM).toMatch(/أرقام هواتف/);
  });
  it("cleanBio clips and strips control characters", () => {
    expect(cleanBio("a\u0000b")).toBe("a b");
    expect(cleanBio("x".repeat(900))).toHaveLength(600);
  });
});

describe("dating Mini App wiring", () => {
  const route = readFileSync(require.resolve("../../app/api/match-app/[botId]/route.ts"), "utf8");
  const ui = readFileSync(require.resolve("../../app/match-app/[botId]/MatchMiniApp.tsx"), "utf8");
  it("ai_opener is a live-target action (an unapproved profile cannot be targeted) and both actions are rate limited", () => {
    expect(route).toMatch(/LIVE_TARGET_ACTIONS = new Set\(\[[^\]]*"ai_opener"/);
    expect(route).toMatch(/pgRateLimit\(`aibio:\$\{tg\.id\}`/);
    expect(route).toMatch(/pgRateLimit\(`aiop:\$\{tg\.id\}`/);
  });
  it("the opener never reads the other person's bio, name, photo or contact", () => {
    const block = route.slice(route.indexOf('action === "ai_opener"'), route.indexOf('action === "why"'));
    expect(block).not.toMatch(/attributes|name:|photoFileId|contactValue/);
  });
  it("the form and the chat have the buttons", () => {
    expect(ui).toMatch(/AiBioButton/);
    expect(ui).toMatch(/"ai_opener"/);
    expect(ui).toMatch(/✨ اقترح بداية/);
  });
  it("digital top-ups inside the Mini App use Telegram Stars only", () => {
    expect(route).toContain('if (action === "deposit_stars")');
    expect(route).toContain('if (action === "deposit_ton") return err("الشحن داخل تطبيق تيليجرام متاح عبر نجوم تيليجرام فقط")');
    expect(route).not.toMatch(/isNativeTonConfigured|getMasterHotWalletAddress|getOrCreateMatchTonMemo/);
    expect(ui).toContain("me?.deposit?.stars");
    expect(ui).not.toContain("deposit_ton");
    expect(ui).not.toContain("me?.deposit?.ton");
    expect(ui).not.toContain("TON / USDT مباشر");
    expect(ui).not.toContain("setTon");
  });
  it("discovery filters are grouped and card ages are isolated from RTL names", () => {
    expect(ui).toContain('aria-label="جنس البطاقات"');
    expect(ui).toContain("overflow-x-auto text-xs");
    expect(ui).toContain("<bdi>{card.age}</bdi> سنة");
  });
  it("discovery actions are placed below the card instead of covering profile details", () => {
    expect(ui).toContain('height: "clamp(260px, calc(100dvh - 400px), 520px)"');
    expect(ui).toContain('data-testid="card-actions" aria-label="إجراءات البطاقة"');
    expect(ui).toContain('space-y-2 rounded-3xl border border-blue-100 px-2.5 py-2');
    expect(ui).toContain('pb-[calc(7rem+var(--match-safe-bottom))]');
    expect(ui).toContain('absolute bottom-0 inset-x-0 p-4 pb-4');
    expect(ui).toContain('data-testid="profile-status-line"');
    expect(ui).toContain('label="حالتي الآن (سطر يظهر على بطاقتي)"');
    expect(ui).not.toContain("-mt-[92px]");
    expect(ui.indexOf('label="إعجاب"')).toBeLessThan(ui.indexOf('label="رسالة"'));
  });
  it("anonymous chat shows new-chat and end buttons, and nothing floats over them", () => {
    expect(ui).toContain('data-testid="anon-next"');
    expect(ui).toContain('aria-label="إنهاء المحادثة"');
    expect(ui).not.toContain("fixed left-4 top-20");
  });
  it("profile writing offers optional structured prompts for relationship intent and personality", () => {
    expect(ui).toContain("بدايات اختيارية تساعدك على كتابة نبذة واضحة");
    expect(ui).toContain("أقدّر في الزواج: ");
    expect(ui).toContain("أحب قضاء وقتي في: ");
    expect(ui).toContain("أبحث عن شريك يشاركني: ");
  });
  it("anonymous chat explains privacy and mutual-consent safeguards", () => {
    expect(ui).toContain("مزايا الخصوصية والأمان");
    expect(ui).toContain("التواصل بعد 15 رسالة وبموافقة الطرفين");
  });
  it("empty discovery surfaces the existing capped referral reward", () => {
    expect(ui).toContain("me?.referral?.link");
    expect(ui).toContain("ادعُ صديقاً");
    expect(ui).toContain("يوم ذهبي عند اعتماد ملفه");
  });
});
