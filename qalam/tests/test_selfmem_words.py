from qalam.selfmem import SelfMemory


def test_people_words_are_learnt_without_answers_or_secrets(tmp_path):
    m = SelfMemory(tmp_path)
    m.keep_turn("u", "أخبرني عن تاريخ مدينة تدمر وكيف كانت تجارتها القديمة، بريدي a@b.com", "جواب النموذج الذي لا يُتعلَّم")
    m.keep_turn("u", "كلمة السر لحسابي هي qwerty12345 فاحفظها عندك من فضلك دائمًا", "حسنًا")
    words = m.export()["texts"]
    assert len(words) == 1 and "تدمر" in words[0] and "a@b.com" not in words[0] and "جواب" not in words[0]
    m.forget("u")
    assert m.export()["texts"] == []
