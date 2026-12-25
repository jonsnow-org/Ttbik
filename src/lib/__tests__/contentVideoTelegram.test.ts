/** @jest-environment node */

// The general channel's videos (content-* tags, 2026-12-25): Arabic only (no English opening line forced on them), a second
// button to one of our own tools or bots under the YouTube one, and 16:9 dimensions for the long videos.
jest.mock("@/lib/siteUrl", () => ({
  rewriteLegacyLinks: (value: string) => value,
}));
jest.mock("@/lib/channelPublisher", () => ({
  channelBotToken: jest.fn(async () => "test-token"),
  isSafeForChannel: jest.fn(() => true),
}));
jest.mock("@/lib/publicChannelPolicy", () => ({
  ensureEnglishFirst: jest.fn((value: string) => `Sham AI ✦\n\n${value}`),
  isEnglishOnlyPublicText: jest.fn(() => true),
}));
jest.mock("@/lib/coinsChannel", () => ({ posterToken: jest.fn() }));
jest.mock("@/lib/youtubePublish", () => ({ uploadVideo: jest.fn(), youtubeReady: jest.fn(), commentWithLink: jest.fn() }));

import { NextRequest } from "next/server";
import { GET } from "@/app/api/cron/promo-publish/route";

const originalFetch = global.fetch;
let sent: FormData | null = null;

function request(tag: string, extra: Record<string, string> = {}) {
  const url = new URL("https://site.test/api/cron/promo-publish");
  const params: Record<string, string> = {
    tag, asset: `${tag}.mp4`, to: "general", caption: "⚡ لماذا نحلم؟",
    link: "https://youtube.com/shorts/abc", button: "▶️ شاهده واشترك على يوتيوب", ...extra,
  };
  for (const [k, v] of Object.entries(params)) url.searchParams.set(k, v);
  return new NextRequest(url, { headers: { authorization: "Bearer test-only-cron-secret" } });
}

beforeEach(() => {
  process.env.CRON_SECRET = "test-only-cron-secret";
  sent = null;
  global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input).includes("api.telegram.org")) {
      sent = init?.body as FormData;
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    }
    return new Response(new Uint8Array([1, 2, 3]), { status: 200 });
  }) as typeof fetch;
});

afterAll(() => {
  global.fetch = originalFetch;
});

describe("general-content videos on Telegram", () => {
  it("keeps the Arabic caption as written and adds our tool's button between YouTube and share", async () => {
    const r = await GET(request("content-20261225-0816", { link2: "https://example.org/free-tools/qr-generator", button2: "🧰 جرّب مولّد رمز QR" }));
    expect((await r.json()).ok).toBe(true);
    expect(sent?.get("caption")).toBe("⚡ لماذا نحلم؟");
    const rows = JSON.parse(String(sent?.get("reply_markup"))).inline_keyboard;
    expect(rows).toHaveLength(3);
    expect(rows[1][0]).toEqual({ text: "🧰 جرّب مولّد رمز QR", url: "https://example.org/free-tools/qr-generator" });
    expect(sent?.get("width")).toBe("1080");
  });

  it("sends a long video as 16:9 and ignores a second link that is not https", async () => {
    await GET(request("content-20261225-1530", { wide: "1", link2: "http://example.org/x", button2: "x" }));
    expect(sent?.get("width")).toBe("1920");
    expect(sent?.get("height")).toBe("1080");
    expect(JSON.parse(String(sent?.get("reply_markup"))).inline_keyboard).toHaveLength(2);
  });

  it("still puts the English line first on the project promos", async () => {
    await GET(request("promo-ep-30"));
    expect(String(sent?.get("caption"))).toMatch(/^Sham AI ✦/);
  });
});
