import os
import tempfile
import unittest
from pathlib import Path

import torch

import sham_upscaler as U


class UpscalerTest(unittest.TestCase):
    def test_none_published_changes_nothing_and_a_published_one_doubles_the_pixels(self):
        x = torch.rand(2, 3, 16, 24) * 2 - 1
        os.environ.pop("SHAM_UPSCALER", None)
        self.assertIs(U.enlarge(x), x)
        with tempfile.TemporaryDirectory() as td:
            net = U.Upscaler(width=8, blocks=1)
            torch.save({"model": net.state_dict(), "args": net.args, "step": 0}, Path(td) / U.FILE)
            os.environ["SHAM_UPSCALER"] = str(Path(td) / U.FILE)
            try:
                self.assertEqual(U.enlarge(x).shape, (2, 3, 32, 48))
            finally:
                os.environ.pop("SHAM_UPSCALER", None)
        self.assertEqual(U.image_bytes(x[0])[:4], b"\x89PNG")

    def test_it_trains_and_publishes_only_when_better(self):
        from image_tokenizer import ImageTokenizer, ImageTokenizerConfig
        tok = ImageTokenizer(ImageTokenizerConfig(image_size=64)).eval()
        pictures = [torch.randint(0, 255, (3, 72, 80), dtype=torch.uint8) for _ in range(10)]
        with tempfile.TemporaryDirectory() as td:
            out = U.train(tok, pictures, 1.0, Path(td), side=64, max_steps=2, batch=2)
            self.assertEqual(out["step"], 2)
            self.assertEqual(out["published"], (Path(td) / U.FILE).exists())
            self.assertTrue(not out["published"] or out["after"] > out["enlarged"])


if __name__ == "__main__":
    unittest.main()
