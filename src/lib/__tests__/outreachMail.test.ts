import { buildMime, gmailMailer } from "@/lib/outreachMail";
import * as connectors from "@/lib/coderConnectors";

describe("outreach mail through the owner's Gmail connector", () => {
  it("builds a UTF-8 message with the sender, recipient, an encoded subject and the stop header, with no header injection", () => {
    const m = buildMime("owner@x.com", "a@y.com\\r\\nBcc: z@y.com", "أدوات مجانية", "مرحبا", { "List-Unsubscribe": "<mailto:stop@x.com>" });
    expect(m).toContain("From: owner@x.com");
    expect(m).toContain("Subject: =?UTF-8?B?");
    expect(m).toContain("List-Unsubscribe: <mailto:stop@x.com>");
    expect(m).not.toMatch(/^Bcc:/m);
    expect(m.split("\\r\\n\\r\\n")[1]).toBe(Buffer.from("مرحبا", "utf8").toString("base64"));
  });
  it("sends through Gmail's send endpoint with the owner's token and reports success", async () => {
    jest.spyOn(connectors, "connectorToken").mockResolvedValue({ access: "tok" });
    const calls: Array<{ url: string; init: any }> = [];
    const f = (async (url: string, init: any) => { calls.push({ url, init }); return { ok: true, status: 200, text: async () => "{}" }; }) as unknown as typeof fetch;
    const r = await gmailMailer(5, "owner@x.com", f)("a@y.com", "s", "b", {});
    expect(r).toEqual({ ok: true });
    expect(calls[0].url).toBe("https://gmail.googleapis.com/gmail/v1/users/me/messages/send");
    expect(calls[0].init.headers.Authorization).toBe("Bearer tok");
    expect(JSON.parse(calls[0].init.body).raw).toMatch(/^[A-Za-z0-9_-]+$/);
  });
  it("says plainly when the send permission is missing, and when Gmail is not linked", async () => {
    const spy = jest.spyOn(connectors, "connectorToken").mockResolvedValue({ access: "tok" });
    const denied = (async () => ({ ok: false, status: 403, text: async () => "Request had insufficient authentication scopes" })) as unknown as typeof fetch;
    expect((await gmailMailer(5, "o@x.com", denied)("a@y.com", "s", "b", {})).error).toMatch(/send permission/);
    spy.mockResolvedValue(null);
    expect((await gmailMailer(5, "o@x.com", denied)("a@y.com", "s", "b", {})).error).toMatch(/not connected/);
  });
});
