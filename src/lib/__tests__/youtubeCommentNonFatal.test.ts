/** @jest-environment node */

// A YouTube video upload is the publishing outcome. Writing the optional
// top-level comment is best-effort and must never turn an accepted upload into
// a failed publish (or trigger a second upload).
jest.mock("@/lib/siteUrl", () => ({
  rewriteLegacyLinks: (value: string) => value,
}));
jest.mock("@/lib/channelPublisher", () => ({
  channelBotToken: jest.fn(),
  isSafeForChannel: jest.fn(() => true),
}));
jest.mock("@/lib/publicChannelPolicy", () => ({
  ensureArabicOpening: (value: string) => value,
  isEnglishOnlyPublicText: jest.fn(() => true),
}));
jest.mock("@/lib/coinsChannel", () => ({
  posterToken: jest.fn(),
}));
jest.mock("@/lib/youtubePublish", () => ({
  uploadVideo: jest.fn(),
  youtubeReady: jest.fn(),
  commentWithLink: jest.fn(),
}));

import { NextRequest } from "next/server";
import { GET } from "@/app/api/cron/promo-publish/route";
import { commentWithLink, uploadVideo, youtubeReady } from "@/lib/youtubePublish";

const upload = jest.mocked(uploadVideo);
const ready = jest.mocked(youtubeReady);
const comment = jest.mocked(commentWithLink);
const originalFetch = global.fetch;
const originalCronSecret = process.env.CRON_SECRET;

function youtubeRequest() {
  const url = new URL("https://site.test/api/cron/promo-publish");
  url.searchParams.set("tag", "promo-ep-27");
  url.searchParams.set("asset", "sham-ai-ep-27.mp4");
  url.searchParams.set("to", "youtube");
  url.searchParams.set("caption", "A professional Sham AI tool demonstration");
  url.searchParams.set("title", "Sham AI — professional tool demonstration");
  url.searchParams.set("link", "https://ttbik-gate.jonsnowx1r.workers.dev/free-tools");
  return new NextRequest(url, {
    headers: { authorization: "Bearer test-only-cron-secret" },
  });
}

async function publish() {
  const response = await GET(youtubeRequest());
  return { response, body: await response.json() as Record<string, unknown> };
}

beforeEach(() => {
  process.env.CRON_SECRET = "test-only-cron-secret";
  ready.mockResolvedValue(true);
  upload.mockResolvedValue({ ok: true, id: "youtube-video-123" });
  comment.mockResolvedValue({ ok: true });
  global.fetch = jest.fn(async () =>
    new Response(new Uint8Array([1, 2, 3]), { status: 200 }),
  ) as unknown as typeof fetch;
});

afterEach(() => {
  global.fetch = originalFetch;
  if (originalCronSecret === undefined) delete process.env.CRON_SECRET;
  else process.env.CRON_SECRET = originalCronSecret;
  jest.clearAllMocks();
});

describe("YouTube publishing treats comments as best-effort", () => {
  test("a permission error writing the optional comment does not fail the uploaded video", async () => {
    comment.mockResolvedValue({
      ok: false,
      reason: "youtube-comment-403: insufficientPermissions",
    });

    const { response, body } = await publish();

    expect(response.status).toBe(200);
    expect(body).toMatchObject({
      ok: true,
      to: "youtube",
      id: "youtube-video-123",
      comment: "youtube-comment-403: insufficientPermissions",
    });
    expect(upload).toHaveBeenCalledTimes(1);
    expect(comment).toHaveBeenCalledWith(
      "youtube-video-123",
      expect.stringContaining("https://ttbik-gate.jonsnowx1r.workers.dev/free-tools"),
    );
    expect(upload.mock.invocationCallOrder[0]).toBeLessThan(
      comment.mock.invocationCallOrder[0],
    );
  });

  test("an unexpected comment exception does not fail or retry the upload", async () => {
    comment.mockRejectedValue(new Error("comment endpoint unavailable"));

    const { response, body } = await publish();

    expect(response.status).toBe(200);
    expect(body.ok).toBe(true);
    expect(body.id).toBe("youtube-video-123");
    expect(String(body.comment)).toContain("comment endpoint unavailable");
    expect(upload).toHaveBeenCalledTimes(1);
    expect(comment).toHaveBeenCalledTimes(1);
  });

  test("a successful comment is reported separately from upload success", async () => {
    comment.mockResolvedValue({ ok: true });

    const { response, body } = await publish();

    expect(response.status).toBe(200);
    expect(body).toMatchObject({
      ok: true,
      id: "youtube-video-123",
      comment: "posted",
    });
    expect(upload).toHaveBeenCalledTimes(1);
  });

  test("a failed video upload remains a failure and does not attempt a comment", async () => {
    upload.mockResolvedValue({
      ok: false,
      reason: "youtube-upload-403: upload denied",
    });

    const { response, body } = await publish();

    expect(response.status).toBe(200);
    expect(body).toMatchObject({
      ok: false,
      reason: "youtube-upload-403: upload denied",
    });
    expect(comment).not.toHaveBeenCalled();
  });

  test("a general-content video (content-* tag) carries tags, category and the AI disclosure, and gets no comment without a link", async () => {
    const url = new URL("https://site.test/api/cron/promo-publish");
    url.searchParams.set("tag", "content-20261224-1200");
    url.searchParams.set("asset", "content-20261224-1200.mp4");
    url.searchParams.set("to", "youtube");
    url.searchParams.set("caption", "Science in 60 seconds ✦ لماذا السماء زرقاء؟");
    url.searchParams.set("title", "لماذا السماء زرقاء؟");
    url.searchParams.set("lang", "ar");
    url.searchParams.set("tags", "علوم,السماء,science");
    url.searchParams.set("category", "27");
    url.searchParams.set("synthetic", "1");
    const response = await GET(new NextRequest(url, { headers: { authorization: "Bearer test-only-cron-secret" } }));
    const body = await response.json() as Record<string, unknown>;
    expect(body).toMatchObject({ ok: true, id: "youtube-video-123", comment: "none" });
    expect(upload).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ tags: ["علوم", "السماء", "science"], category: "27", synthetic: true, lang: "ar" }));
    expect(comment).not.toHaveBeenCalled();
  });

  test("a long video (shorts=0) gets no #Shorts in its title or description", async () => {
    const url = new URL("https://site.test/api/cron/promo-publish");
    url.searchParams.set("tag", "content-20261225-1500");
    url.searchParams.set("asset", "content-20261225-1500.mp4");
    url.searchParams.set("to", "youtube");
    url.searchParams.set("caption", "A minute of history ✦ قصة الكتابة");
    url.searchParams.set("title", "قصة الكتابة من البداية");
    url.searchParams.set("shorts", "0");
    const response = await GET(new NextRequest(url, { headers: { authorization: "Bearer test-only-cron-secret" } }));
    expect((await response.json() as Record<string, unknown>).ok).toBe(true);
    const meta = upload.mock.calls[0][1];
    expect(meta.title).toBe("قصة الكتابة من البداية");
    expect(meta.description).not.toContain("#Shorts");
  });
});
