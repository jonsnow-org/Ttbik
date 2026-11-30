/**
 * The Mailer for outreach (src/lib/outreach.ts): the owner's own Gmail, through the Gmail connector linked in the app, with the send permission (gmail.send).
 * No password is held anywhere: the connector keeps the owner's token encrypted. A message is sent only from an APPROVED plan (sendPlan refuses otherwise).
 */
import type { Mailer } from "@/lib/outreach";
import { connectorToken } from "@/lib/coderConnectors";

const b64url = (b: Buffer): string => b.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const encHeader = (s: string): string => (/^[\x20-\x7e]*$/.test(s) ? s : `=?UTF-8?B?${Buffer.from(s, "utf8").toString("base64")}?=`);

/** One plain-text RFC 822 message, UTF-8, with the headers a bulk-capable sender must carry (List-Unsubscribe). */
export function buildMime(from: string, to: string, subject: string, body: string, headers: Record<string, string> = {}): string {
  const clean = (v: string) => v.replace(/[\r\n]+/g, " ").trim();
  const lines = [
    `From: ${clean(from)}`,
    `To: ${clean(to)}`,
    `Subject: ${encHeader(clean(subject))}`,
    "MIME-Version: 1.0",
    "Content-Type: text/plain; charset=UTF-8",
    "Content-Transfer-Encoding: base64",
    ...Object.entries(headers).map(([k, v]) => `${clean(k)}: ${clean(v)}`),
    "",
    Buffer.from(body, "utf8").toString("base64").replace(/(.{76})/g, "$1\r\n"),
  ];
  return lines.join("\r\n");
}

/** `from` = the owner's address (the connector's own label). A missing send permission is reported as such so the owner can re-link Gmail. */
export function gmailMailer(chatId: number | string, from: string, f: typeof fetch = globalThis.fetch): Mailer {
  return async (to, subject, body, headers) => {
    const t = await connectorToken(chatId, "gmail", undefined, f).catch(() => null);
    if (!t) return { ok: false, error: "Gmail is not connected" };
    const raw = b64url(Buffer.from(buildMime(from, to, subject, body, headers), "utf8"));
    const r = await f("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {
      method: "POST",
      headers: { Authorization: `Bearer ${t.access}`, "Content-Type": "application/json" },
      body: JSON.stringify({ raw }),
      signal: AbortSignal.timeout(20000),
    }).catch((e) => ({ status: 0, ok: false, text: async () => String((e as Error)?.message || e) }) as unknown as Response);
    if (r.ok) return { ok: true };
    const text = await r.text().catch(() => "");
    if (r.status === 403 && /insufficient|scope|permission/i.test(text)) return { ok: false, error: "Gmail has no send permission: link Gmail again in the app to allow sending" };
    return { ok: false, bounced: r.status === 400 && /invalid|recipient|address/i.test(text), error: `HTTP ${r.status}: ${text.slice(0, 120)}` };
  };
}
