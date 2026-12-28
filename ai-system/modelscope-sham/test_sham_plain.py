from sham_plain import plain_turns


def test_only_a_marked_first_turn_is_plain():
    assert plain_turns([{"role": "user", "content": "[[no-identity]]\nrules"}, {"role": "user", "content": "hi"}])
    assert not plain_turns([{"role": "user", "content": "مرحبا"}])
    assert not plain_turns([])
    assert not plain_turns([{"role": "user"}])
