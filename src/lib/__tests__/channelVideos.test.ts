/** @jest-environment node */
import { channelVideos, videoProjects, VIDEO_RULE, CHANNEL_FEED_URL } from "@/lib/channelVideos";
import { strategistPrompt } from "@/lib/promoStrategy";

const NOW = Date.parse("2026-12-24T18:00:00Z");
const feed = {
  videos: [
    { tag: "content-20261224-1200", date: "2026-12-24T12:05:00+00:00", title: "لماذا السماء زرقاء؟", category: "علوم", youtube: "https://youtube.com/shorts/abcDEF12345" },
    { tag: "content-20261201-0600", date: "2026-12-01T06:05:00+00:00", title: "كيف تعمل البوصلة", youtube: "https://youtube.com/shorts/zzzYYY12345" },
    { tag: "content-20261130-0600", date: "2026-11-30T06:05:00+00:00", title: "رابط غريب", youtube: "https://evil.example/x" },
  ],
};

describe("channel videos for the promo supervisor", () => {
  test("reads the public feed, keeps only real YouTube Shorts links, marks fresh videos", async () => {
    const fetcher = jest.fn(async () => new Response(JSON.stringify(feed), { status: 200 })) as unknown as typeof fetch;
    const rows = await channelVideos(NOW, fetcher);
    expect((fetcher as unknown as jest.Mock).mock.calls[0][0]).toBe(CHANNEL_FEED_URL);
    expect(rows.map((r) => r.youtube)).toEqual(["https://youtube.com/shorts/abcDEF12345", "https://youtube.com/shorts/zzzYYY12345"]);
    const projects = videoProjects(rows, NOW);
    expect(projects[0].title.startsWith("🎬 فيديو جديد")).toBe(true);
    expect(projects[0].pitch).toContain("[FRESH]");
    expect(projects[1].pitch).not.toContain("[FRESH]");
    expect(new Set(projects.map((p) => p.id)).size).toBe(2);
    expect(projects.every((p) => p.id <= -500 && p.enabled)).toBe(true);
  });

  test("the strategist is told that fresh channel videos come first", () => {
    const { system } = strategistPrompt(videoProjects(feed.videos.slice(0, 1), NOW), { chatId: "1", title: "مجموعة", type: "supergroup" } as never, []);
    expect(system).toContain(VIDEO_RULE);
  });
});
