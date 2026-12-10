// Owner t144u: Qalam is connected like the other models: the normal chat (Telegram bot and the Mini App's send), with its own chat list, not a separate test page.
import { appOp } from "@/lib/coderApp";
import { bindingFor } from "@/lib/miniAppBinding";
import { navTabs } from "@/app/coder-app/_nova/NovaApp";
import { fakeBot, fakeDb } from "./coderFakes";

const OWNER = 4242;
const botRow = { id: "bot1", token: "T", webhookSecret: "whs", isActive: true, template: "NOVA_BOT" } as any;
beforeEach(() => {
  process.env.SUPER_ADMIN_TELEGRAM_ID = String(OWNER);
  process.env.CODER_TOKEN_KEY = "test-key";
  process.env.CRON_SECRET = "cron-secret";
});

describe("Qalam uses the normal Mini App chat", () => {
  it("the binding is the ordinary one: chat list on, no separate page, no schedules; the nav keeps the Chats tab", () => {
    const b = bindingFor("qalam");
    expect(b).toMatchObject({ model: "qalam", chatsModel: "qalam", threadPage: false, schedules: false });
    expect(navTabs({ computer: true } as never)).toContain("chats");
  });

  it("the Mini App's send (the normal chat's op) is not refused for Qalam, and the chat list op accepts model=qalam", async () => {
    const db = fakeDb();
    const { bot } = fakeBot();
    const ctx = { db, bot, botRow };
    await appOp({ chatId: OWNER, tier: "owner" }, "settings", { model: "qalam" }, ctx);
    const chats = await appOp({ chatId: OWNER, tier: "owner" }, "chats", { model: "qalam" }, ctx).catch((e) => ({ error: String(e.message) }));
    expect((chats as any).error).toBeUndefined();
    expect((chats as any).model).toBe("qalam");
  });
});
