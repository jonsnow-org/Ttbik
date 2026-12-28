import { sendBotShare } from "@/lib/botShare";

describe("share the bot button", () => {
  it("sends the bot link with a Telegram share sheet button", async () => {
    const sendMessage = jest.fn(async () => ({}));
    const bot = { api: { getMe: async () => ({ username: "demo_bot" }), sendMessage } } as any;
    await sendBotShare(bot, 5, "جرّبه:");
    const [chat, text, extra] = sendMessage.mock.calls[0] as any;
    expect(chat).toBe(5);
    expect(text).toContain("https://t.me/demo_bot");
    expect(extra.reply_markup.inline_keyboard[0][0].url).toContain("https://t.me/share/url?url=https%3A%2F%2Ft.me%2Fdemo_bot");
  });
});
