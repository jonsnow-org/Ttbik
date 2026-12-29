"""The tool loop decodes through the copy the server attached and never builds one inside a reply."""
import unittest
from unittest import mock

import torch

import sham_computer
import sham_gguf


class LoopCopyTest(unittest.TestCase):
    def test_an_attached_copy_is_used_and_none_is_built(self):
        class Body:
            layers = []
            token_embedding = torch.nn.Embedding(8, 4)

        body, slot, seen = Body(), object(), []

        def tokens(model, ids, limit, **kw):
            seen.append(model)
            return iter(())

        with mock.patch.dict(sham_gguf._FAST, {(id(body), "prebuilt"): slot}), mock.patch.object(sham_gguf, "fast_model", side_effect=AssertionError("built")):
            sham_computer.chat_generate_with_computer(body, [1, 2, 3], 4, tokenizer=None, computer=None, token_iter=tokens)
        self.assertIs(seen[0], slot)


if __name__ == "__main__":
    unittest.main()
