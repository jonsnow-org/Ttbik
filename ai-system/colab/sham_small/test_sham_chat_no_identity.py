"""A caller that writes as someone else opens its first turn with NO_IDENTITY: the Sham Pro identity and its reminder are then not added (the Telegram Business secretary)."""
import sham_studio_chat as chat


def test_marker_skips_the_identity_and_is_stripped(monkeypatch):
    monkeypatch.setattr(chat, "identity_system_message", lambda: {"role": "system", "content": "أنت شام برو، مساعد"})
    msgs = [{"role": "user", "content": chat.NO_IDENTITY + "\nwrite as the owner"}, {"role": "assistant", "content": "ok"}, {"role": "user", "content": "hi"}]
    out = chat._with_identity(msgs)
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert out[0]["content"] == "write as the owner"


def test_without_the_marker_the_identity_still_leads(monkeypatch):
    monkeypatch.setattr(chat, "identity_system_message", lambda: {"role": "system", "content": "أنت شام برو، مساعد"})
    out = chat._with_identity([{"role": "user", "content": "hello"}])
    assert out[0]["role"] == "system" and "شام برو" in out[0]["content"]
