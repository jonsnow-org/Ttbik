import { templateText } from "@/lib/promoSupervisor";
import { videoProjects } from "@/lib/channelVideos";

describe("what the built-in promo template posts", () => {
  const now = Date.parse("2026-12-29T12:00:00Z");
  const [video] = videoProjects([{ tag: "v-12345678", title: "لماذا نحلم؟", youtube: "https://youtu.be/abc", category: "حقائق علمية", date: "2026-12-29T10:00:00Z" } as never], now);

  it("never posts the model's brief of a video", () => {
    for (let seed = 0; seed < 24; seed++) {
      const text = templateText(video, new Set(), seed);
      expect(text).toContain("https://youtu.be/abc");
      expect(text).toContain("لماذا نحلم؟");
      for (const internal of ["FRESH", "يناسب أي مجموعة", "وندعو الناس", "؟؟"]) expect(text).not.toContain(internal);
    }
  });

  it("keeps a registered project's own words", () => {
    expect(templateText({ id: 1, title: "فضاء", link: "https://t.me/spacearabicbot", pitch: "بوت فضاء عربي.", enabled: true }, new Set(), 0)).toContain("بوت فضاء عربي.");
  });
});
