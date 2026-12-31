"""The tool gap fill (owner 2026-12-09): Qalam has every tool Nova and Sham Pro have and the common assistant ones, and no existing tool id moved."""
import re
from pathlib import Path

from qalam import tools

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ADDED = ["current_time", "conversation_search", "skill_list", "self_review", "skill_save", "skill_delete", "notebook_read", "notebook_edit", "file_diff", "chart_create", "notify_user", "outreach", "skill_history", "skill_restore", "promo", "computer_handoff"]


def test_the_new_tools_are_appended_and_no_existing_id_moved():
    before = (HERE / "tool_order_before_gap_fill.txt").read_text(encoding="utf-8").split()
    assert tools.ORDER[:len(before)] == before                       # append only: ids already in use never change
    assert tools.ORDER[len(before):] == ADDED
    assert len(tools.ORDER) <= 256 and len(set(tools.ORDER)) == len(tools.ORDER)


def test_every_added_tool_validates_with_its_required_arguments_and_refuses_without():
    samples = {"current_time": {}, "conversation_search": {"query": "ما قلته أمس"}, "skill_list": {}, "self_review": {}, "skill_save": {"name": "add_two", "code": "def f(x):\n    return x + 2\n", "tests": "assert f(1) == 3"},
               "skill_delete": {"name": "n"}, "notebook_read": {"path": "a.ipynb"}, "notebook_edit": {"path": "a.ipynb", "ops": []}, "file_diff": {"path": "a", "other": "b"},
               "chart_create": {"path": "d.csv", "kind": "bar", "out": "c.png"}, "notify_user": {"text": "تم"}, "outreach": {"action": "prepare"},
               "skill_history": {"name": "n"}, "skill_restore": {"name": "n", "version": 1}, "promo": {"action": "status"}, "computer_handoff": {"kind": "signin", "reason": "ادخل"}}
    groups = {tools.REGISTRY[n].group for n in ADDED}
    for name, args in samples.items():
        assert tools.validate(name, args, loaded=groups).ok, name
    for name, args in samples.items():
        if args:
            assert not tools.validate(name, {}, loaded=groups).ok, name        # a required argument missing is refused


def test_the_clock_and_the_self_development_tools_really_run(tmp_path):
    from qalam.executors import Runtime, run_tool
    rt = Runtime(tmp_path)
    ok, text = run_tool(rt, "current_time", {"tz": "Europe/Istanbul"})
    assert ok and "UTC" in text
    assert not run_tool(rt, "current_time", {"tz": "Mars/Base"})[0]
    assert run_tool(rt, "skill_list", {})[1] == "no skills saved yet"
    ok, msg = run_tool(rt, "skill_save", {"name": "add_two", "code": "def f(x):\n    return x + 2\n", "tests": "assert f(1) == 3", "description": "adds two"})
    assert ok and "active" in msg
    assert "add_two" in run_tool(rt, "skill_list", {})[1]
    assert not run_tool(rt, "skill_save", {"name": "bad_one", "code": "def f(x):\n    return x\n", "tests": "assert f(1) == 3"})[0]      # a skill whose tests fail is never activated
    assert '"skills": 1' in run_tool(rt, "self_review", {})[1]
    assert run_tool(rt, "skill_delete", {"name": "add_two"})[0] and run_tool(rt, "skill_list", {})[1] == "no skills saved yet"


def test_a_skill_keeps_its_versions_and_an_earlier_one_can_be_made_active_again(tmp_path):
    from qalam.executors import Runtime, run_tool
    rt = Runtime(root=tmp_path)
    assert run_tool(rt, "skill_save", {"name": "add_two", "code": "def f(x):\n    return x + 2\n", "tests": "assert f(1) == 3", "description": "first"})[0]
    assert run_tool(rt, "skill_save", {"name": "add_two", "code": "def f(x):\n    return x + 3\n", "tests": "assert f(1) == 4", "description": "second"})[0]
    ok, text = run_tool(rt, "skill_history", {"name": "add_two"})
    assert ok and "v1: first" in text and "v2 (active): second" in text
    assert run_tool(rt, "skill_restore", {"name": "add_two", "version": 1}) == (True, "add_two v1 active again")
    assert "v1 (active)" in run_tool(rt, "skill_history", {"name": "add_two"})[1] and "v2: second" in run_tool(rt, "skill_history", {"name": "add_two"})[1]
    assert not run_tool(rt, "skill_restore", {"name": "add_two", "version": 9})[0]       # a version that does not exist is refused
    assert not run_tool(rt, "skill_history", {"name": "nope_x"})[0]


def test_the_risk_of_each_new_tool_matches_what_it_does():
    r = lambda n: tools.REGISTRY[n].risk   # noqa: E731
    assert r("skill_delete") == "destructive" and r("outreach") == "external" and r("promo") == "external"
    assert r("skill_save") == "write" and r("notify_user") == "write" and r("skill_history") == "read" and r("skill_restore") == "write"
    assert r("current_time") == "read" and r("conversation_search") == "read"


def test_nothing_nova_or_sham_pro_have_is_missing_here_except_the_media_alias():
    names = set()
    for rel in ("src/lib/shamExec.ts", "src/lib/coderAgent.ts"):
        p = REPO / rel
        if p.exists():
            names |= set(re.findall(r'tool\("([a-z_0-9]+)"', p.read_text(encoding="utf-8")))
    if not names:                                                       # the sources are not in this checkout (a Qalam-only checkout): nothing to compare
        return
    alias = {"make_media": "generate_image", "generate_media": "generate_image", "github_ci": "github_ci_status", "github_prs": "github_list_prs"}   # Qalam spells these differently (own names, more precise)
    missing = [n for n in sorted(names) if n not in tools.REGISTRY and alias.get(n) not in tools.REGISTRY]
    assert missing == [], missing
