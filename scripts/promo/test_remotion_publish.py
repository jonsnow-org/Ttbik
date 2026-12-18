import unittest

from remotion_publish import button_label, has_earnings_claim, public_caption, youtube_description


class RemotionPublishTests(unittest.TestCase):
    def base(self, **overrides):
        value = {
            "channel": "general",
            "lang": "ar",
            "title": "أداة جديدة",
            "hook": "أداة نافعة",
            "caption": "أداة جديدة من شام AI",
            "script": "هذه أداة مجانية.",
            "site": "https://example.com",
            "path": "/tool",
        }
        value.update(overrides)
        return value

    def test_general_channel_opens_with_a_specific_english_line_and_keeps_arabic_copy(self):
        caption = public_caption(self.base())
        self.assertTrue(caption.startswith("Free tool · Sham AI\n\n"))
        self.assertNotIn("Sham AI update", caption)
        self.assertIn("أداة جديدة", caption)
        # the link goes in the button under the video, not as a raw address
        self.assertNotIn("https://", caption)
        self.assertIn("#شام_AI", caption)

    def test_general_caption_uses_bullets_and_drops_the_pasted_english_translation(self):
        episode = self.base(
            caption="نص عربي واضح.\nAn English translation of the same text.\nhttps://example.com/tool",
            bullets=["فائدة أولى", "فائدة ثانية"],
            note="تنبيه قصير",
            kicker="Prayer times · Sham AI",
        )
        caption = public_caption(episode)
        self.assertTrue(caption.startswith("Prayer times · Sham AI"))
        self.assertIn("✔️ فائدة أولى", caption)
        self.assertIn("ℹ️ تنبيه قصير", caption)
        self.assertNotIn("An English translation", caption)
        old = public_caption(self.base(caption="نص عربي واضح.\nAn English translation of the same text.\nhttps://example.com/tool"))
        self.assertIn("نص عربي واضح.", old)
        self.assertNotIn("An English translation", old)
        self.assertNotIn("https://", old)

    def test_link_fallback_and_youtube_description_carry_the_page(self):
        self.assertIn("👉 https://example.com/tool", public_caption(self.base(), with_link=True))
        description = youtube_description(self.base(bullets=["فائدة"]))
        self.assertIn("https://example.com/tool", description)
        self.assertIn("✔️ فائدة", description)
        self.assertEqual(button_label(self.base(button="🕌 افتح المواقيت")), "🕌 افتح المواقيت")

    def test_coins_channel_requires_english_caption_and_narration(self):
        episode = self.base(
            channel="coins",
            lang="en",
            title="A Palmyra keepsake",
            hook="A keepsake from Palmyra",
            caption="A keepsake only; no promise of any return.",
            script="This is a keepsake, not an investment.",
        )
        self.assertEqual(
            public_caption(episode),
            episode["caption"] + "\n\nhttps://example.com/tool",
        )

    def test_coins_channel_rejects_arabic_in_any_public_field(self):
        episode = self.base(
            channel="coins",
            lang="en",
            title="Palmyra",
            hook="A keepsake",
            caption="A keepsake only.",
            script="تذكار من تدمر.",
        )
        with self.assertRaisesRegex(ValueError, "English-only"):
            public_caption(episode)

    def test_coins_channel_requires_english_language(self):
        episode = self.base(channel="coins", lang="ar", title="Palmyra", hook="A keepsake", caption="A keepsake.", script="Keepsake only.")
        with self.assertRaisesRegex(ValueError, "lang=en"):
            public_caption(episode)

    def test_both_languages_block_profit_promises_but_allow_disclaimers(self):
        self.assertTrue(has_earnings_claim("Guaranteed returns every week"))
        self.assertTrue(has_earnings_claim("Get paid to watch ads"))
        self.assertTrue(has_earnings_claim("Earn from viewing videos"))
        self.assertTrue(has_earnings_claim("اكسب من مشاهدة الإعلانات"))
        self.assertFalse(has_earnings_claim("A keepsake only; no promise of any return."))
        self.assertFalse(has_earnings_claim("The points are ranks and titles only, not profit."))

    def test_allows_only_the_two_existing_telegram_destinations(self):
        with self.assertRaisesRegex(ValueError, "Only the existing"):
            public_caption(self.base(channel="other-channel"))



    def test_json_workbench_episode_caption_avoids_channel_secret_filter(self):
        import json
        from pathlib import Path

        catalog_path = Path(__file__).resolve().parents[2] / "promo/remotion/episodes.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        episode = {"site": catalog["site"], **next(item for item in catalog["episodes"] if int(item["id"]) == 25)}
        caption = public_caption(episode)
        self.assertNotIn("secret", caption.lower())
        self.assertNotIn("password", caption.lower())
        self.assertTrue(caption.startswith("Free tool · Sham AI"))
        self.assertIn("/free-tools/json-workbench", public_caption(episode, with_link=True))

if __name__ == "__main__":
    unittest.main()
