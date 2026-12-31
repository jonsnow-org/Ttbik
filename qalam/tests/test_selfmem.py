import base64
import importlib.util
from pathlib import Path

from qalam import selfmem

spec = importlib.util.spec_from_file_location("qalam_server_mem", Path(__file__).parents[1] / "serve" / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
PHOTO = base64.b64encode(b"a picture").decode()


def test_the_model_reads_the_lesson_command_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "STATE", tmp_path)
    engine = server.Engine()
    stranger = engine.chat("/علّم قطة بيضاء", 8, 0.0, 1.0, None, image=PHOTO)
    assert "للمالك" in stranger["reply"] and engine.memory.export()["lessons"] == []
    mine = engine.chat("/علّم قلم قطة بيضاء", 8, 0.0, 1.0, None, image=PHOTO, owner=True)
    assert "حفظت" in mine["reply"]
    assert engine.memory.export()["lessons"] == [{"kind": "image", "b64": PHOTO, "caption": "قطة بيضاء"}]
    assert selfmem.lesson_of("ما هذا؟") is None and engine.model is None      # nothing was loaded to take a lesson


def test_what_it_reads_on_the_public_web_and_how_its_tasks_went_stay_with_it(tmp_path):
    mem = selfmem.SelfMemory(tmp_path)
    page = "دمشق مدينة قديمة " * 30 + " owner@example.com https://x.example/secret"
    assert mem.keep_reading("fetch_page", page)
    assert not mem.keep_reading("fetch_page", page) and not mem.keep_reading("github_read_file", page)
    assert "example" not in mem.export()["texts"][0]
    mem.keep_task("7", "اقرأ ملف الإعدادات وأصلحه", ["computer_read", "computer_run"], ["computer_run"], True)
    line = mem.lesson_line("7", "اقرأ ملف الإعدادات")
    assert line.startswith(selfmem.LESSON_PREFIX) and "computer_read" in line and "وفشلت computer_run" in line
    assert mem.lesson_line("8", "اقرأ ملف الإعدادات") == "" == mem.lesson_line("7", "ما عاصمة اليابان")


def test_a_recording_is_heard_only_when_hearing_is_on(monkeypatch):
    import pytest
    from qalam.config import small_config
    monkeypatch.delenv("QALAM_HEARING", raising=False)
    with pytest.raises(ValueError, match="does not hear"):
        server.Engine().hear(small_config(), PHOTO)


def test_its_own_hands_only_where_the_owner_turned_them_on(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "STATE", tmp_path)
    engine = server.Engine()
    monkeypatch.delenv("QALAM_OWN_HANDS", raising=False)
    assert engine._workspace("7", True) is None
    monkeypatch.setenv("QALAM_OWN_HANDS", "1")
    assert engine._workspace("7", False) is None
    own = engine._workspace("7", True)
    assert own.parent == tmp_path / "hands" and own != engine._workspace("8", True)
    from qalam import tools
    assert server.OWN_HANDS <= set(tools.REGISTRY) and "github_write_file" not in server.OWN_HANDS


def test_it_keeps_each_users_conversation_and_forgets_it_on_request(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "STATE", tmp_path)
    engine = server.Engine()
    engine.memory.keep_turn("7", "اسمي سامر", "أهلا سامر")
    engine.memory.keep_turn("8", "اسمي ليلى", "أهلا ليلى")
    notes = engine._user_dir("users", "7")
    notes.mkdir(parents=True)
    assert engine.memory.history("7") == [{"q": "اسمي سامر", "a": "أهلا سامر"}]
    assert engine.forget("7")["forgotten"] == 1 and not notes.exists()
    assert engine.memory.history("7") == [] and engine.memory.history("8")


def test_it_searches_the_web_itself(tmp_path):
    from qalam import executors
    page = '<a class="result__a" href="//x/l/?uddg=https%3A%2F%2Fexample.org%2Fa">عنوان</a><a class="result__snippet" href="#">مقتطف <b>مفيد</b></a>'
    rt = executors.Runtime(root=tmp_path, transport=lambda url, *a, **k: (200, {}, page.encode(), url))
    ok, text = executors.run_tool(rt, "web_search", {"query": "دمشق"}, {"web"})
    assert ok and "https://example.org/a" in text and "مقتطف مفيد" in text


def test_a_user_can_see_what_is_kept_about_them(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "STATE", tmp_path)
    engine = server.Engine()
    engine.memory.keep_turn("7", "اسمي سامر", "أهلا")
    notes = engine._user_dir("users", "7") / ".qalam"
    notes.mkdir(parents=True)
    (notes / "notes.jsonl").write_text('{"id": "n1", "text": "يحب الشاي", "tags": []}\n', encoding="utf-8")
    assert engine.remembers("7") == {"ok": True, "turns": 1, "tasks": 0, "notes": ["يحب الشاي"]}
    assert engine.remembers("8")["turns"] == 0
