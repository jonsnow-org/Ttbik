jest.mock("@/lib/prisma", () => ({ prisma: { $executeRawUnsafe: jest.fn(async () => 0), $queryRawUnsafe: jest.fn(async () => []) } }));
jest.mock("@/lib/aiAssist", () => ({ aiAssist: jest.fn() }));
jest.mock("@/lib/knowledge", () => {
  const real = jest.requireActual("@/lib/knowledge");
  return { ...real, searchKnowledge: jest.fn(), addDoc: jest.fn(), listDocs: jest.fn(async () => []), deleteDoc: jest.fn() };
});
import { aiAssist } from "@/lib/aiAssist";
import { addDoc, listDocs, searchKnowledge, deleteDoc, rankChunks } from "@/lib/knowledge";
import { prisma } from "@/lib/prisma";
import { addressesBot, buildFaqInput, FAQ_SYSTEM, handleFaqBotUpdate, isFaqTemplate, isTextFile, stripMention } from "@/lib/faqBotLogic";

const row: any = { id: "bot1", ownerId: "100", token: "123:abc", template: "FAQ_BOT" };
const KB = [{ id: 1, title: "الأسعار", body: "سعر الإعلان 7 أيام بـ 15 دولارًا و30 يومًا بـ 40 دولارًا." }, { id: 2, title: "الدفع", body: "الدفع بنجوم تيليجرام أو USDT." }];

function mkBot() {
  const sent: any[] = [];
  const bot: any = { api: { sendMessage: jest.fn(async (chat: number, text: string, opts: any) => { sent.push({ chat, text, opts }); }), getMe: jest.fn(async () => ({ username: "my_faq_bot" })), sendChatAction: jest.fn(), getFile: jest.fn() } };
  return { bot, sent };
}
const priv = (from: number, text: string, extra: any = {}) => ({ message: { message_id: 7, from: { id: from, first_name: "علي", username: "ali" }, chat: { id: from, type: "private" }, text, ...extra } });
const group = (from: number, text: string, extra: any = {}) => ({ message: { message_id: 9, from: { id: from, first_name: "علي" }, chat: { id: -500, type: "supergroup" }, text, ...extra } });
const asKnowledge = (q: string) => ({ hits: rankChunks(q, KB, 4), total: KB.length });

beforeEach(() => {
  jest.clearAllMocks();
  (searchKnowledge as jest.Mock).mockImplementation(async (_s: string, q: string) => asKnowledge(q));
  (prisma.$queryRawUnsafe as jest.Mock).mockResolvedValue([]);
});

describe("pure helpers", () => {
  it("template id and text files", () => {
    expect(isFaqTemplate("FAQ_BOT")).toBe(true);
    expect(isFaqTemplate("HUB_APP_BOT")).toBe(false);
    expect(isTextFile("a.md", 100)).toBe(true);
    expect(isTextFile("a.PDF", 100)).toBe(false);
    expect(isTextFile("a.txt", 600_000)).toBe(false);
  });
  it("a group message must mention the bot or reply to it; private always counts", () => {
    expect(addressesBot({ chat: { type: "private" }, text: "x" }, "b")).toBe(true);
    expect(addressesBot({ chat: { type: "group" }, text: "مرحبا @My_Faq_Bot كم السعر" }, "my_faq_bot")).toBe(true);
    expect(addressesBot({ chat: { type: "group" }, text: "كم السعر" }, "my_faq_bot")).toBe(false);
    expect(addressesBot({ chat: { type: "group" }, text: "ok", reply_to_message: { from: { is_bot: true, username: "my_faq_bot" } } }, "my_faq_bot")).toBe(true);
    expect(addressesBot({ chat: { type: "group" }, text: "ok", reply_to_message: { from: { is_bot: true, username: "other_bot" } } }, "my_faq_bot")).toBe(false);
    expect(stripMention("@my_faq_bot كم السعر؟", "my_faq_bot")).toBe("كم السعر؟");
  });
  it("the prompt keeps the answer inside the passages", () => {
    const input = buildFaqInput("كم السعر؟", rankChunks("سعر الإعلان", KB, 2));
    expect(input).toMatch(/^المعرفة:\n\[1\]/);
    expect(input).toContain("سؤال المستخدم: كم السعر؟");
    expect(FAQ_SYSTEM).toMatch(/فقط من «المعرفة»/);
    expect(FAQ_SYSTEM).toMatch(/لا تخترع/);
  });
});

describe("handleFaqBotUpdate: members", () => {
  it("answers from the matching passages through the bridge (project faq) and logs it", async () => {
    (aiAssist as jest.Mock).mockResolvedValue({ ok: true, text: "سعر الإعلان لـ 7 أيام هو 15 دولارًا.", engine: "groq", ms: 12 });
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(555, "كم سعر الإعلان لمدة 7 أيام؟"));
    expect(sent.at(-1).text).toBe("سعر الإعلان لـ 7 أيام هو 15 دولارًا.");
    const call = (aiAssist as jest.Mock).mock.calls[0][0];
    expect(call.project).toBe("faq");
    expect(call.input).toContain("15 دولارًا");
    expect(call.userKey).toBe("faq:bot1:555");
    expect((prisma.$executeRawUnsafe as jest.Mock).mock.calls.some((c) => /INSERT INTO faq_log/.test(String(c[0])) && c[4] === true)).toBe(true);
  });
  it("without any engine it still shows the best passage", async () => {
    (aiAssist as jest.Mock).mockResolvedValue({ ok: false, reason: "no_engine", error: "x" });
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(555, "كم سعر الإعلان لمدة 7 أيام؟"));
    expect(sent.at(-1).text).toMatch(/أقرب ما وجدته/);
    expect(sent.at(-1).text).toContain("15 دولارًا");
  });
  it("an unrelated question: honest answer, logged as unanswered, owner told, the model is NOT asked", async () => {
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(555, "ما لون السماء في الصباح؟"));
    expect(aiAssist).not.toHaveBeenCalled();
    expect(sent[0].chat).toBe(555);
    expect(sent[0].text).toMatch(/لا أملك جوابًا موثوقًا/);
    const toOwner = sent.find((m) => m.chat === 100);
    expect(toOwner?.text).toContain("ما لون السماء");
    expect(toOwner?.text).toContain("@ali");
    expect((prisma.$executeRawUnsafe as jest.Mock).mock.calls.some((c) => /INSERT INTO faq_log/.test(String(c[0])) && c[4] === false)).toBe(true);
  });
  it("an empty knowledge base says the bot is not ready", async () => {
    (searchKnowledge as jest.Mock).mockResolvedValue({ hits: [], total: 0 });
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(555, "كم السعر؟"));
    expect(sent[0].text).toMatch(/لم يُجهَّز/);
  });
  it("in a group it ignores messages that do not address the bot and replies to ones that do", async () => {
    (aiAssist as jest.Mock).mockResolvedValue({ ok: true, text: "جواب", engine: "groq", ms: 1 });
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, group(555, "كم سعر الإعلان لمدة 7 أيام؟"));
    expect(sent).toHaveLength(0);
    await handleFaqBotUpdate(bot, row, group(555, "@my_faq_bot كم سعر الإعلان لمدة 7 أيام؟"));
    expect(sent).toHaveLength(1);
    expect(sent[0].opts.reply_parameters).toEqual({ message_id: 9 });
    expect((searchKnowledge as jest.Mock).mock.calls[0][1]).toBe("كم سعر الإعلان لمدة 7 أيام؟");
  });
});

describe("handleFaqBotUpdate: owner", () => {
  it("only the owner can teach: a member's «add» text is a question, not knowledge", async () => {
    const { bot } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(555, "➕ إضافة معرفة"));
    expect(addDoc).not.toHaveBeenCalled();
  });
  it("add mode stores the next text as a document of this bot's scope", async () => {
    (addDoc as jest.Mock).mockResolvedValue({ ok: true, chunks: 2 });
    (prisma.$queryRawUnsafe as jest.Mock).mockResolvedValue([{ state: { mode: "add" } }]);
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(100, "قائمة الأسعار\nالإعلان 7 أيام بـ 15 دولارًا"));
    expect((addDoc as jest.Mock).mock.calls[0][0]).toBe("bot:bot1");
    expect((addDoc as jest.Mock).mock.calls[0][2]).toBe("قائمة الأسعار");
    expect(sent.at(-1).text).toMatch(/تعلّم البوت \(2 مقطعًا\)/);
  });
  it("lists and deletes by number, inside this bot's scope only", async () => {
    (listDocs as jest.Mock).mockResolvedValue([{ doc: "text:1", title: "الأسعار", chunks: 2 }, { doc: "file:faq.md", title: "faq.md", chunks: 5 }]);
    const { bot, sent } = mkBot();
    await handleFaqBotUpdate(bot, row, priv(100, "📚 معرفتي"));
    expect(sent.at(-1).text).toContain("2. faq.md (5 مقطعًا)");
    await handleFaqBotUpdate(bot, row, priv(100, "حذف 2"));
    expect(deleteDoc).toHaveBeenCalledWith("bot:bot1", "file:faq.md");
    await handleFaqBotUpdate(bot, row, priv(100, "حذف 9"));
    expect(sent.at(-1).text).toMatch(/لا يوجد مستند/);
  });
  it("a text file from the owner is downloaded with the bot token and stored; other files are refused", async () => {
    (addDoc as jest.Mock).mockResolvedValue({ ok: true, chunks: 3 });
    const f: any = jest.fn(async () => ({ ok: true, status: 200, arrayBuffer: async () => Buffer.from("الأسعار: 15 دولارًا للإعلان.", "utf8") }));
    (global as any).fetch = f;
    const { bot, sent } = mkBot();
    bot.api.getFile.mockResolvedValue({ file_path: "docs/a.txt" });
    await handleFaqBotUpdate(bot, row, priv(100, "", { text: undefined, document: { file_id: "F", file_name: "faq.txt", file_size: 1000 } }));
    expect(f.mock.calls[0][0]).toBe("https://api.telegram.org/file/bot123:abc/docs/a.txt");
    expect((addDoc as jest.Mock).mock.calls[0][1]).toBe("file:faq.txt");
    expect(sent.at(-1).text).toMatch(/أُضيف «faq.txt» \(3 مقطعًا\)/);
    await handleFaqBotUpdate(bot, row, priv(100, "", { text: undefined, document: { file_id: "G", file_name: "x.pdf", file_size: 1000 } }));
    expect(sent.at(-1).text).toMatch(/ملفًا نصيًا/);
  });
});

describe("wiring", () => {
  const { readFileSync } = require("node:fs");
  const read = (p: string) => readFileSync(require.resolve(p), "utf8");
  it("the template is registered in the webhook, the deploy route (owner password) and the form", () => {
    expect(read("../../app/api/telegram/[botId]/route.ts")).toMatch(/isFaqTemplate\(botRow\.template\)[\s\S]{0,120}handleFaqBotUpdate/);
    expect(read("../../app/api/bots/deploy/route.ts")).toMatch(/"FAQ_BOT",\n\] as const/);
    const form = read("../../app/bots/BotsDeployForm.tsx");
    expect(form).toMatch(/option value="FAQ_BOT"/);
    expect(form).toMatch(/template === "FAQ_BOT"/);
  });
});
