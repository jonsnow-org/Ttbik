import base64
import io
import unittest

import media_quality as Q


class ShowOwn(unittest.TestCase):
    def test_a_blank_picture_of_its_own_is_shown_with_one_line_and_an_unreadable_one_is_not(self):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (0, 0, 0)).save(buf, "PNG")
        made = {"type": "image", "b64": base64.b64encode(buf.getvalue()).decode()}
        self.assertEqual(Q.gate_reply(made)["type"], "error")                       # the gate for everyone else is unchanged
        out = Q.show_own(made)
        self.assertEqual((out["type"], out["own_output"], out["b64"]), ("image", True, made["b64"]))
        self.assertIn("ناتجي كما هو", out["text"])
        self.assertEqual(Q.show_own({"type": "image", "b64": base64.b64encode(b"not a picture").decode()})["type"], "error")
        self.assertEqual(Q.show_own({"type": "text", "text": "x"}), {"type": "text", "text": "x"})


if __name__ == "__main__":
    unittest.main()
