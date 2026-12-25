// Bots round 2026-12-25: the FAQ bot's owner keeps «🛠 وضع المالك» on every reply in member view; FAQ bots are let through the router's
// group filter (they promise to answer when mentioned); the points hub links /create on the site instead of a bare bot command.
jest.mock("@/lib/prisma", () => ({ prisma: { $executeRawUnsafe: jest.fn(async () => 0), $queryRawUnsafe: jest.fn(async () => []) } }));
jest.mock("@/lib/aiAssist", () => ({ aiAssist: jest.fn(async () => ({ ok: true, text: "جواب", engine: "groq", ms: 1 })) }));
jest.mock("@/lib/knowledge", () => {
  const real = jest.requireActual("@/lib/knowledge");
  const KB = [{ id: 1, title: "الأسعار", body: "سعر الإعلان 7 أيام بـ 15 دولارًا و30 يومًا بـ 40 دولارًا." }];
  return { ...real, searchKnowledge: jest.fn(async (_s: string, q: string) => ({ hits: real.rankChunks(q, KB, 4), total: KB.length })), listDocs: jest.fn(async () => []) };
});
import fs from "fs";
import path from "path";
import { prisma } from "@/lib/prisma";
import { handleFaqBotUpdate } from "@/lib/faqBotLogic";

const row: any = { id: "bot1", ownerId: "100", token: "123:abc", template: "FAQ_BOT" };
const priv = (from: number, text: string) => ({ message: { message_id: 7, from: { id: from, first_name: "علي" }, chat: { id: from, type: "private" }, text } });
const keyboard = (opts: any) => (opts.reply_markup?.keyboard || []).flat().map((b: any) => (typeof b === "string" ? b : b.text));
function mkBot() {
  const sent: any[] = [];
  const bot: any = { api: { sendMessage: jest.fn(async (chat: number, text: string, opts: any) => { sent.push({ chat, text, opts }); }), getMe: jest.fn(async () => ({ username: "my_faq_bot" })) } };
  return { bot, sent };
}

describe("FAQ bot: the owner in member view", () => {
  it("keeps «🛠 وضع المالك» next to «ℹ️ كيف أسأل؟» on answers, /start and help", async () => {
    (prisma.$queryRawUnsafe as jest.Mock).mockResolvedValue([{ state: { asMember: true } }]);
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(100, "كم سعر الإعلان لمدة 7 أيام؟"));
    await handleFaqBotUpdate(bot, row, priv(100, "/start"));
    await handleFaqBotUpdate(bot, row, priv(100, "ℹ️ كيف أسأل؟"));
    expect(sent).toHaveLength(3);
    for (const m of sent) expect(keyboard(m.opts)).toEqual(["ℹ️ كيف أسأل؟", "🛠 وضع المالك"]);
    expect(sent[1].text).not.toMatch(/أضف معرفتك/);   // member view: the member's welcome
  });
  it("a member never sees the owner switch", async () => {
    (prisma.$queryRawUnsafe as jest.Mock).mockResolvedValue([]);
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(555, "كم سعر الإعلان لمدة 7 أيام؟"));
    expect(keyboard(sent[0].opts)).toEqual(["ℹ️ كيف أسأل؟"]);
  });
});

describe("router and hub (source checks)", () => {
  const rd = (p: string) => fs.readFileSync(path.join(__dirname, p), "utf8");
  it("the non-private filter lets FAQ bots through", () => {
    expect(rd("../../app/api/telegram/[botId]/route.ts")).toMatch(/chatType !== "private" && !isFaqTemplate\(botRow\.template\)\) \{\s*return NextResponse\.json\(\{ status: "ignored", reason: "non-private chat" \}\)/);
  });
  it("the points hub intro links the site's /create page", () => {
    const src = rd("../hubBotLogic.ts");
    expect(src).not.toContain('" + "/create"');
    expect(src).toMatch(/get HUB_POINTS_BOT\(\) \{ return [^\n]*site\(\) \+ "\/create"/);
  });
});
