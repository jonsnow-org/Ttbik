import self_learn as S


def _hits(q):
    return [S.SearchHit(title="دمشق", body="دمشق هي عاصمة الجمهورية العربية السورية وأقدم مدينة مأهولة في العالم.", href="https://example.org/a")]


def test_a_search_in_a_chat_is_recorded_and_published_as_training_text(tmp_path, monkeypatch):
    monkeypatch.setenv("SHAM_SELF_LEARN_DIR", str(tmp_path))
    monkeypatch.setenv("SHAM_SELF_LEARN_BATCH", "1")
    monkeypatch.setenv("SHAM_SELF_LEARN", "1")
    sent = []
    S.note_search("ما هي عاصمة سوريا", search=_hits, publisher=lambda d: sent.append(sorted(p.name for p in d.rglob("*.txt"))) or "ok").join(timeout=30)
    assert sent and sent[0] and sent[0][0].startswith("selflearn_")


def test_the_training_line_reads_that_corpus_name():
    import sham_inputs as I

    assert f"sham-crawl-{S.NAME}-corpus".startswith(I.CRAWL_PREFIX) and S.NAME == "selflearn"
