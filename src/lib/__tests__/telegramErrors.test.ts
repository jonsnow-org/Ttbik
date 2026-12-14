import fs from "fs";
import { isUserUnreachableError } from "@/lib/telegramErrors";

describe("isUserUnreachableError", () => {
  it("recognises the blocked-by-user error exactly as the owner saw it", () => {
    const e: any = new Error("Call to 'sendMessage' failed! (403: Forbidden: bot was blocked by the user)");
    e.error_code = 403; e.description = "Forbidden: bot was blocked by the user";
    expect(isUserUnreachableError(e)).toBe(true);
    expect(isUserUnreachableError(new Error("Call to 'sendMessage' failed! (403: Forbidden: bot was blocked by the user)"))).toBe(true);
  });
  it("recognises a deactivated account", () => {
    expect(isUserUnreachableError(new Error("Call to 'sendMessage' failed! (403: Forbidden: user is deactivated)"))).toBe(true);
  });
  it("does not hide real problems", () => {
    expect(isUserUnreachableError(new Error("Call to 'sendMessage' failed! (400: Bad Request: message is too long)"))).toBe(false);
    expect(isUserUnreachableError(new Error("Call to 'sendMessage' failed! (429: Too Many Requests: retry after 5)"))).toBe(false);
    expect(isUserUnreachableError(Object.assign(new Error("db down"), { code: "P2021" }))).toBe(false);
    expect(isUserUnreachableError(null)).toBe(false);
    expect(isUserUnreachableError(new Error("Call to 'sendMessage' failed! (403: Forbidden: bot is not a member of the channel chat)"))).toBe(false);
  });
  it("the webhook skips the owner alert and the error log for such errors", () => {
    const src = fs.readFileSync(require.resolve("../../app/api/telegram/[botId]/route.ts"), "utf8");
    const guard = src.indexOf("isUserUnreachableError(error)");
    expect(guard).toBeGreaterThan(0);
    expect(guard).toBeLessThan(src.indexOf("void reportError(`bot:"));
  });
});
