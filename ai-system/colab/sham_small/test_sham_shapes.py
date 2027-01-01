import unittest

import torch

from sham_shapes import shape_of


class ShapesTest(unittest.TestCase):
    def test_the_request_names_the_shape_and_silence_means_square(self):
        self.assertEqual(shape_of("ارسم قطة", 16), (16, 16))
        self.assertEqual(shape_of("ارسم صورة أفقية للبحر", 16), (16, 24))
        self.assertEqual(shape_of("a tall portrait of a tree", 16), (24, 16))
        self.assertEqual(shape_of("صورة صغيرة", 16), (8, 8))

    def test_one_tokenizer_decodes_every_shape_and_motion_moves_it(self):
        from image_tokenizer import ImageTokenizer, ImageTokenizerConfig
        from motion_tokenizer import MotionTokenizer, MotionTokenizerConfig

        eye = ImageTokenizer(ImageTokenizerConfig(image_size=64, base_channels=8)).eval() if "base_channels" in ImageTokenizerConfig.__dataclass_fields__ \
            else ImageTokenizer(ImageTokenizerConfig(image_size=64)).eval()
        px = eye.cfg.downsample_factor
        with torch.no_grad():
            frame = eye.decode(torch.zeros(1, 4, 6, dtype=torch.long))
            self.assertEqual(frame.shape[-2:], (4 * px, 6 * px))
            mover = MotionTokenizer(MotionTokenizerConfig()).eval()
            moved = mover.decode_frame(frame, torch.zeros(1, mover.cfg.vectors_per_frame, dtype=torch.long))
        self.assertEqual(moved.shape, frame.shape)


if __name__ == "__main__":
    unittest.main()
