// Ads & tasks platform bot (@Sham_test0_bot) and its Mini App — bug round 2026-12-25.
import fs from "fs";
import path from "path";

const queries: string[] = [];
jest.mock("@/lib/prisma", () => ({
  prisma: {
    $executeRawUnsafe: jest.fn(async () => 0),
    $executeRaw: jest.fn(async () => 0),
    $queryRaw: jest.fn(async (strings: TemplateStringsArray) => { queries.push(strings.join("?")); return [{ code: "CHX-1" }]; }),
  },
}));

import { dealsForAdvertiser } from "@/lib/channels/exchange";
import { TX_DEBIT_TYPES, TX_LABEL } from "@/app/bot-app/[botId]/strings";

const SRC = path.join(__dirname, "..", "..");
const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf8");

describe("exchange «my ad orders» list", () => {
  it("keeps asset purchases (ASSET_SALE) out of the ads tab", async () => {
    expect(await dealsForAdvertiser("123")).toEqual(["CHX-1"]);
    const q = queries.find((x) => x.includes("advertiser_tg_id"))!;
    expect(q).toMatch(/kind IN \('AD', 'BADGE'\)/);
  });
});

describe("wallet history labels", () => {
  it("names every ledger type a wallet can show", () => {
    for (const k of ["PENALTY", "CREATOR_EARNING_PENDING", "PLATFORM_PROFIT", "OWNER_WITHDRAWAL"]) {
      expect(TX_LABEL[k][0]).toBeTruthy();
      expect(TX_LABEL[k][1]).toBeTruthy();
    }
    expect(TX_DEBIT_TYPES).toEqual(expect.arrayContaining(["WITHDRAWAL", "AD_PAYMENT", "OWNER_WITHDRAWAL"]));
  });
  it("signs from the amount and prints its absolute value (no +$-0.05)", () => {
    const app = read("app/bot-app/[botId]/BotMiniApp.tsx");
    expect(app).toMatch(/const minus = x\.amount < 0 \|\| TX_DEBIT_TYPES\.includes\(x\.type\)/);
    expect(app).toMatch(/Math\.abs\(x\.amount\)/);
  });
});

describe("watch & earn visit tasks", () => {
  const app = read("app/bot-app/[botId]/BotMiniApp.tsx");
  it("Verify is enabled once opened (the server answers wait/open-first)", () => {
    expect(app).toContain("disabled={st.busy || (left != null && left > 0) || (c.timer > 0 && !st.opened)}");
  });
  it("re-opening an opened task reuses its link instead of minting a new click", () => {
    expect(app).toMatch(/if \(known\?\.opened && known\.url\) \{ open\(known\.url\); return; \}/);
  });
  it("re-syncs on Telegram's activated event", () => {
    expect(app).toMatch(/onEvent\?\.\("activated"/);
    expect(app).toMatch(/offEvent\?\.\("activated"/);
  });
});

describe("chat Verify on visit-timer ads", () => {
  it("no longer asks for a bio code or a YouTube link", () => {
    const logic = read("lib/adBotLogic.ts");
    const start = logic.indexOf('if (action === "wcv")');
    const block = logic.slice(start, logic.indexOf("payoutTask(", start));
    expect(block).not.toContain("socialNeedCode");
    expect(block).not.toContain("youtubeNeedLinkAlert");
    expect(block).toContain("carouselNotDoneAlert");
  });
});

describe("supervisor keyboard and private bot", () => {
  const logic = read("lib/adBotLogic.ts");
  it("owner menu carries the exchange button", () => {
    const owner = logic.slice(logic.indexOf("function ownerMainMenu"), logic.indexOf("function ownerPanelMenu"));
    expect(owner).toContain(".text(EXCHANGE_BUTTON).row()");
  });
  it("chat paths that used to drop «لوحة المشرف» use menuFor", () => {
    for (const key of ["langSet", "adCancelled", "withdrawSent", "watchNoAds", "carouselDone", "adLaunched"]) {
      const at = logic.indexOf(`t(newLang, "${key}")`) >= 0 ? logic.indexOf(`t(newLang, "${key}")`) : logic.indexOf(`t(lang, "${key}"`);
      expect(at).toBeGreaterThan(0);
      expect(logic.slice(at, logic.indexOf("\n", logic.indexOf("reply_markup", at)))).toContain("menuFor(");
    }
  });
  it("answers button presses from non-admins on a private bot", () => {
    expect(logic).toMatch(/if \(update\.callback_query\?\.id\) await bot\.api\.answerCallbackQuery\(update\.callback_query\.id, \{ text: "🔒/);
  });
});

describe("Mini App screens", () => {
  it("My ads (top-up/refund) is not a full-screen ad section", () => {
    expect(read("app/bot-app/[botId]/ui.tsx")).toContain('useSectionAd(stack[stack.length - 1]?.name || "home", ["earn", "contests", "khatma", "referrals", "stats"])');
  });
  it("saved recipient ✕ is not nested inside the row button", () => {
    const remit = read("app/bot-app/[botId]/Remit.tsx");
    expect(remit).not.toMatch(/onClick=\{\(\) => onSend\(r\.address[^\n]*\n\s*right=\{<Btn/);
  });
  it("only the buyer sees «أكمل الدفع», and Back closes an open sale", () => {
    const ex = read("app/bot-app/[botId]/Exchange.tsx");
    expect(ex).toContain('sale.status === "PENDING_PAYMENT" && sale.buyerTelegramId === data.identity?.telegramId');
    expect(ex).toContain('useInnerBack(!!sale && tab === "deals"');
  });
  it("crypto return page shows a paid state for asset purchases", () => {
    const page = read("app/channels/deal/[code]/page.tsx");
    expect(page).toContain("تم استلام الدفع، تابع الصفقة في البوت");
    expect(page).not.toMatch(/!d \|\| d\.kind === "ASSET_SALE"/);
  });
});
