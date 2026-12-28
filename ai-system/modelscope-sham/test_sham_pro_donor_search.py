import unittest

import sham_pro_donor_search as D

BODY = {"model_type": "qwen3", "hidden_size": 2048, "num_hidden_layers": 28, "num_attention_heads": 16, "num_key_value_heads": 8, "intermediate_size": 6144, "head_dim": 128}


def hub(rows):
    return lambda family, scan: [r for r in rows][:scan]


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

    def test_a_reranker_or_embedding_model_is_no_donor(self):
        cfgs = {**self.cfgs, "q/Model-Reranker-4B": dict(BODY), "q/Model-Embedding-4B": dict(BODY), "q/scorer": dict(BODY)}
        rows = [{"id": "q/Model-Reranker-4B", "downloads": 9000, "license": "apache-2.0", "tags": []}, {"id": "q/Model-Embedding-4B", "downloads": 8000, "license": "apache-2.0", "tags": []},
                {"id": "q/scorer", "downloads": 7000, "license": "apache-2.0", "tags": ["text-ranking"]}] + self.rows
        self.assertEqual(D.discover(BODY, hub(rows), lambda i: cfgs[i]), ["a/instruct", "b/math-ft"])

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
        self.assertEqual(D.done_from_status({**st, "donors_tried": ["Qwen/Qwen3-4B"]}), ["Qwen/Qwen3-4B", "Qwen/Qwen3-1.7B-Base"])

    def test_a_vision_or_speech_model_of_the_family_is_found_through_its_nested_backbone(self):
        vl = {"model_type": "qwen3_vl", "text_config": {"model_type": "qwen3_vl_text", **{k: BODY[k] for k in BODY if k != "model_type"}}}
        tts = {"model_type": "qwen3_tts", "talker_config": {"model_type": "qwen3_tts_talker", **{k: BODY[k] for k in BODY if k != "model_type"}, "code_predictor_config": {"hidden_size": 1024}}}
        wrong = {"model_type": "qwen3_vl", "text_config": {"hidden_size": 2560, "num_hidden_layers": 36}}
        rows = [{"id": "q/vl", "downloads": 10, "license": "apache-2.0", "kind": "vision"}, {"id": "q/tts", "downloads": 9, "license": "apache-2.0", "kind": "speech-out"},
                {"id": "q/vl-big", "downloads": 8, "license": "apache-2.0", "kind": "vision"}]
        cfgs = {"q/vl": vl, "q/tts": tts, "q/vl-big": wrong}
        self.assertEqual(D.discover(BODY, hub(rows), lambda i: cfgs[i]), ["q/vl", "q/tts"])

    def test_the_most_downloaded_text_models_do_not_crowd_out_other_kinds(self):
        rows = [{"id": f"t/{i}", "downloads": 1000 - i, "license": "mit", "kind": "text"} for i in range(5)] + [{"id": "v/1", "downloads": 1, "license": "mit", "kind": "vision"}]
        cfg = lambda i: dict(BODY)
        self.assertEqual(D.discover(BODY, hub(rows), cfg, limit=3, per_kind=2), ["t/0", "t/1", "v/1"])


if __name__ == "__main__":
    unittest.main()
