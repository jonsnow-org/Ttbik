"""Sham 1 searches for its own donors; the search keeps only what can be taken apart into it."""

def test_the_search_keeps_only_what_can_be_taken_apart_into_this_model():
    from sham_donor_search import discover
    def row(mid, down, licence="apache-2.0", total=200_000_000, **extra):
        return {"id": mid, "downloads": down, "tags": ["license:" + licence], "safetensors": {"total": total}, **extra}
    rows = [row("a/closed", 99, licence="other"), row("b/huge", 98, total=9_000_000_000), row("c/wide-heads", 97), row("d/other-arch", 96), row("e/gguf-copy-GGUF", 95), row("f/gated", 94, gated="manual"),
            row("g/mlp-only", 93), row("h/fits", 10), row("h/second-of-h", 9), row("i/tried", 50)]
    base = {"model_type": "llama", "hidden_size": 576, "num_attention_heads": 9, "num_key_value_heads": 3, "intermediate_size": 1536, "num_hidden_layers": 30}
    cfgs = {"c/wide-heads": {**base, "head_dim": 128}, "d/other-arch": {**base, "model_type": "gpt2"}, "g/mlp-only": {**base, "num_key_value_heads": 9}}
    found = discover(64, 3, exclude=["i/tried"], limit=3, list_models=lambda q, n: rows, get_config=lambda m: cfgs.get(m, base))
    assert [(f["id"], f["fit"]) for f in found] == [("h/fits", "full"), ("g/mlp-only", "mlp")], found


def test_the_coordinator_queues_what_the_search_found_and_names_no_donor():
    import sham_self_update_auto as a
    assert all(d["kind"] == "line" for d in a.DEFAULT_QUEUE)
    state = {"queue": [{"id": "own", "kind": "line"}], "donors_tried": ["x/old"]}
    seen = {}

    def fake(head_dim, group, exclude, limit):
        seen.update(shape=(head_dim, group), exclude=exclude)
        return [{"id": "x/new", "fit": "full", "downloads": 1}]
    a.add_found_donors(state, fake)
    assert [q["id"] for q in state["queue"]] == ["x/new", "own"] and state["searched"] and seen == {"shape": (64, 3), "exclude": ["x/old"]}
    empty = {"queue": []}
    a.add_found_donors(empty, lambda *_a, **_k: [])
    assert not empty.get("searched")
