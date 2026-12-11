import { hasMarkdown, installShamTelegramFormat } from "@/lib/shamTelegramFormat";

function fakeBot(reply: (method: string, payload: any) => any) {
  const calls: Array<{ method: string; payload: any }> = [];
  const t: any[] = [];
  const api = { config: { use: (fn: any) => t.push(fn) } };
  const prev = async (method: string, payload: any) => { calls.push({ method, payload }); return reply(method, payload); };
  const call = (method: string, payload: any) => t.reduceRight((next: any, fn: any) => (m: string, p: any, s: any) => fn(next, m, p, s), prev)(method, payload, undefined);
  return { bot: { api } as any, calls, call, transformers: t };
}

describe("Sham's Markdown in Telegram (owner's screenshot 2026-12-11: «أنا **أمي**» showed the stars)", () => {
  test("bold goes as Telegram HTML, never as literal stars", async () => {
    const f = fakeBot(() => ({ ok: true, result: { message_id: 7 } }));
    installShamTelegramFormat(f.bot);
    await f.call("sendMessage", { chat_id: 1, text: "أنا **شام برو**، مساعد." });
    expect(f.calls[0].payload.parse_mode).toBe("HTML");
    expect(f.calls[0].payload.text).toBe("أنا <b>شام برو</b>، مساعد.");
  });

  test("a live edit is converted too; an unfinished pair never shows stars", async () => {
    const f = fakeBot(() => ({ ok: true, result: true }));
    installShamTelegramFormat(f.bot);
    await f.call("editMessageText", { chat_id: 1, message_id: 7, text: "أنا **شام" });
    expect(f.calls[0].payload.text).not.toContain("**");
  });

  test("refused markup goes again as the same words without marks", async () => {
    const f = fakeBot((_m, p) => (p.parse_mode ? { ok: false, error_code: 400, description: "Bad Request: can't parse entities" } : { ok: true, result: {} }));
    installShamTelegramFormat(f.bot);
    await f.call("sendMessage", { chat_id: 1, text: "**مرحبا** بك" });
    expect(f.calls).toHaveLength(2);
    expect(f.calls[1].payload.parse_mode).toBeUndefined();
    expect(f.calls[1].payload.text).toBe("مرحبا بك");
  });

  test("plain text, own parse_mode and other methods pass unchanged; installed once", async () => {
    const f = fakeBot(() => ({ ok: true, result: {} }));
    installShamTelegramFormat(f.bot);
    installShamTelegramFormat(f.bot);
    expect(f.transformers).toHaveLength(1);
    await f.call("sendMessage", { chat_id: 1, text: "مرحبا 2*3=6" });
    await f.call("sendMessage", { chat_id: 1, text: "<b>x</b> **y**", parse_mode: "HTML" });
    await f.call("sendChatAction", { chat_id: 1, action: "typing" });
    expect(f.calls.map((c) => c.payload)).toEqual([
      { chat_id: 1, text: "مرحبا 2*3=6" },
      { chat_id: 1, text: "<b>x</b> **y**", parse_mode: "HTML" },
      { chat_id: 1, action: "typing" },
    ]);
    expect(hasMarkdown("## عنوان")).toBe(true);
  });
});
