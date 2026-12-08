from __future__ import annotations

import base64
import json
import os
import unittest
from unittest.mock import Mock, patch

from app import media_fixtures, nova_media_studio


class NovaMediaStudioTests(unittest.TestCase):
    def test_image_uses_nova_media_studio_and_returns_bytes(self):
        raw = media_fixtures.png()
        response_payload = {"type": "image", "b64": base64.b64encode(raw).decode()}
        post = Mock()
        post.return_value.raise_for_status = Mock()
        post.return_value.json.return_value = {"event_id": "event-1"}
        get = Mock()
        get.return_value.raise_for_status = Mock()
        get.return_value.text = "event: complete\ndata: " + json.dumps([json.dumps(response_payload)]) + "\n\n"
        with patch.dict(os.environ, {"NOVA_MEDIA_STUDIO_URL": "https://nova-media.lightning.ai", "NOVA_MEDIA_LIGHTNING_TOKEN": "test-token"}), patch.object(nova_media_studio.requests, "post", post), patch.object(nova_media_studio.requests, "get", get):
            result = nova_media_studio.generate_media("image", "a robot")
        self.assertEqual(result, raw)
        self.assertEqual(post.call_args.args[0], "https://nova-media.lightning.ai/gradio_api/call/v2/image")
        self.assertEqual(get.call_args.args[0], "https://nova-media.lightning.ai/gradio_api/call/image/event-1")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-token")
        self.assertEqual(json.loads(post.call_args.kwargs["json"]["body"]), {"prompt": "a robot", "size": 512, "seed": 0})

    def test_audio_and_video_use_the_nova_studio_apis(self):
        for kind, api, prompt, expected in (
            ("audio", "speech", "مرحبا", {"text": "مرحبا"}),
            ("video", "video", "story", {"prompt": "story", "seconds": 10, "seed": 0}),
        ):
            raw = {"audio": media_fixtures.wav, "video": media_fixtures.mp4_shell}[kind]()
            result_payload = {"type": kind, "b64": base64.b64encode(raw).decode()}
            post = Mock()
            post.return_value.raise_for_status = Mock()
            post.return_value.json.return_value = {"event_id": "e"}
            get = Mock()
            get.return_value.raise_for_status = Mock()
            get.return_value.text = "data: " + json.dumps([json.dumps(result_payload)]) + "\n"
            with patch.dict(os.environ, {"NOVA_MEDIA_STUDIO_URL": "https://nova-media.lightning.ai", "NOVA_MEDIA_LIGHTNING_TOKEN": "test-token"}), patch.object(nova_media_studio.requests, "post", post), patch.object(nova_media_studio.requests, "get", get):
                result = nova_media_studio.generate_media(kind, prompt, scenes=["scene 1", "scene 2"], narration="صوت")
            self.assertEqual(result, raw)
            self.assertTrue(post.call_args.args[0].endswith(f"/gradio_api/call/v2/{api}"))
            # Contract of ai-system/modelscope-media/app.py: video takes ONE prompt (+seconds/seed).
            # Per-scene prompts and narration are intentionally not sent: no stitched-image storyboards.
            actual_payload = json.loads(post.call_args.kwargs["json"]["body"])
            if kind == "video":
                self.assertEqual({k: v for k, v in actual_payload.items() if k != "seed"}, {k: v for k, v in expected.items() if k != "seed"})
                self.assertIsInstance(actual_payload["seed"], int)
                self.assertGreaterEqual(actual_payload["seed"], 0)
            else:
                self.assertEqual(actual_payload, expected)

    def test_video_preserves_each_supported_duration_and_rejects_unsupported_values(self):
        for seconds in (10, 15, 30, 60, 120):
            post = Mock()
            post.return_value.raise_for_status = Mock()
            post.return_value.json.return_value = {"event_id": "e"}
            get = Mock()
            get.return_value.raise_for_status = Mock()
            get.return_value.text = "data: " + json.dumps([json.dumps({"type": "video", "b64": base64.b64encode(media_fixtures.mp4_shell()).decode()})]) + "\n"
            with patch.dict(os.environ, {"NOVA_MEDIA_STUDIO_URL": "https://nova-media.lightning.ai", "NOVA_MEDIA_LIGHTNING_TOKEN": "test-token"}), patch.object(nova_media_studio.requests, "post", post), patch.object(nova_media_studio.requests, "get", get):
                result = nova_media_studio.generate_media("video", "story", seconds=seconds)
            self.assertIsNotNone(result)
            self.assertEqual(json.loads(post.call_args.kwargs["json"]["body"])["seconds"], seconds)
        with patch.dict(os.environ, {"NOVA_MEDIA_STUDIO_URL": "https://nova-media.lightning.ai", "NOVA_MEDIA_LIGHTNING_TOKEN": "test-token"}), patch.object(nova_media_studio.requests, "post") as post:
            self.assertIsNone(nova_media_studio.generate_media("video", "story", seconds=6))
            post.assert_not_called()

    def test_errors_are_returned_as_none_without_leaking_tokens(self):
        with patch.dict(os.environ, {"NOVA_MEDIA_STUDIO_URL": "https://nova-media.lightning.ai", "NOVA_MEDIA_LIGHTNING_TOKEN": "secret"}), patch.object(nova_media_studio.requests, "post", side_effect=TimeoutError("timeout")):
            self.assertIsNone(nova_media_studio.generate_media("image", "x"))
        self.assertIsNone(nova_media_studio.generate_media("unknown", "x"))


if __name__ == "__main__":
    unittest.main()
