import unittest

import sham_pro_donor_search as D

BODY = {"model_type": "qwen3", "hidden_size": 2048, "num_hidden_layers": 28, "num_attention_heads": 16, "num_key_value_heads": 8, "intermediate_size": 6144, "head_dim": 128}


def hub(rows):
    return lambda mt, scan: [r for r in rows if mt == "qwen3"][:scan]


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.cfgs = {"a/instruct": dict(BODY), "b/math-ft": dict(BODY), "c/bigger": {**BODY, "hidden_size": 2560}, "d/gptq": dict(BODY), "e/nc-license": dict(BODY), "f/gguf-copy": dict(BODY), "g/unreadable": None}
        self.rows = [
            {"id": "a/instruct", "downloads": 900, "license": "apache-2.0", "tags": []},
            {"id": "b/math-ft", "downloads": 50, "license": "mit", "tags": []},
            {"id": "c/bigger", "downloads": 5000, "license": "apache-2.0", "tags": []},
            {"id": "d/gptq", "downloads": 800, "license": "apache-2.0", "tags": ["gptq"]},
            {"id": "e/nc-license", "downloads": 700, "license": "cc-by-nc-4.0", "tags": []},
            {"id": "f/gguf-copy", "downloads": 600, "license": "apache-2.0", "tags": []},
            {"id": "g/unreadable", "downloads": 100, "license": "apache-2.0", "tags": []},
        ]

    def run_search(self, **kw):
        return D.discover(BODY, hub(self.rows), lambda i: self.cfgs[i], **kw)

    def test_keeps_only_open_same_shape_unconverted_models_most_downloaded_first(self):
        self.assertEqual(self.run_search(), ["a/instruct", "b/math-ft"])

    def test_limit_and_exclude(self):
        self.assertEqual(self.run_search(limit=1), ["a/instruct"])
        self.assertEqual(self.run_search(exclude=["A/Instruct"]), ["b/math-ft"])

    def test_one_unreadable_candidate_does_not_end_the_search(self):
        def cfg(i):
            if i == "a/instruct":
                raise RuntimeError("hub error")
            return self.cfgs[i]
        self.assertEqual(D.discover(BODY, hub(self.rows), cfg), ["b/math-ft"])

    def test_no_model_type_no_search(self):
        self.assertEqual(D.discover({}, hub(self.rows), lambda i: None), [])

    def test_already_tried_donors_are_read_from_the_published_status(self):
        st = {"history": [{"source": "donor:/tmp/hf/hub/models--Qwen--Qwen3-1.7B-Base/snapshots/ea98"}, {"source": "text"}, {"source": None}]}
        self.assertEqual(D.done_from_status(st), ["Qwen/Qwen3-1.7B-Base"])
        self.assertEqual(D.done_from_status(None), [])


if __name__ == "__main__":
    unittest.main()
