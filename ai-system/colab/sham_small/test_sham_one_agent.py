import json

import sham_one_agent as A
from sham_tools_data import build_tool_example


def enc(text):
    return [1000 + ord(c) % 500 for c in text]


def call(name, args):
    return f'<tool_call>{{"name": "{name}", "arguments": {json.dumps(args, ensure_ascii=False)}}}</tool_call>'


def test_run_time_reads_exactly_what_training_showed():
    steps = [{"name": "computer_run", "arguments": {"command": "ls"}, "result": "a.txt"}]
    offered = ["computer_run", "computer_read"]
    trained, _ = build_tool_example(enc, "ما في المجلد؟", [("computer_run", {"command": "ls"}, "a.txt")], "فيه a.txt", offered=offered)
    served = A.prompt_ids(enc, "ما في المجلد؟", steps, offered)
    assert trained[:len(served)] == served and len(served) < len(trained)


def test_a_call_a_final_answer_and_a_tool_that_does_not_exist():
    assert A.read_move(call("computer_run", {"command": "ls"}), A.CORE_TOOLS) == {"type": "call", "name": "computer_run", "arguments": {"command": "ls"}}
    assert A.read_move("النتيجة 4", A.CORE_TOOLS) == {"type": "final", "text": "النتيجة 4"}
    assert A.read_move(call("rm_everything", {}), A.CORE_TOOLS)["type"] == "invalid"
    assert A.read_move('<tool_call>{"name": "computer_run", "arguments": {"command": "ls"', A.CORE_TOOLS)["type"] == "call"     # a small certain repair


def test_the_failed_call_is_not_run_again_and_another_way_is_taken():
    failed = [{"name": "computer_run", "arguments": {"command": "x"}, "result": "error: not found"}]
    wrote = iter([call("computer_run", {"command": "x"}), call("computer_run", {"command": "y"})])
    temps = []
    move = A.step(lambda ids, t: temps.append(t) or next(wrote), enc, "نفّذ", failed)
    assert move["arguments"] == {"command": "y"} and temps[1] > temps[0]
    assert A.step(lambda ids, t: "<tool_call>هراء", enc, "نفّذ", [])["type"] == "stuck"


def test_after_the_last_move_it_answers_in_words():
    steps = [{"name": "computer_run", "arguments": {"command": str(i)}, "result": "ok"} for i in range(A.MAX_STEPS)]
    wrote = iter([call("computer_run", {"command": "z"}), "انتهيت"])
    assert A.step(lambda ids, t: next(wrote), enc, "نفّذ", steps) == {"type": "final", "text": "انتهيت"}


def test_its_sub_agents_answer_each_part_at_once_and_one_failure_keeps_the_rest():
    def child(ids):
        if len(ids) % 2:
            return "جواب"
        return "آخر"

    out = A.delegate({"tasks": [{"title": "بنية", "task": "افحص البنية"}, {"helper": "ci_doctor", "arg": "acme/app"}]}, child, enc)
    assert out.startswith("[بنية]") and "[ci_doctor]" in out

    def broken(ids):
        raise RuntimeError("busy")

    assert "error: RuntimeError" in A.delegate({"tasks": [{"task": "x"}]}, broken, enc)
    assert A.delegate({"tasks": []}, child, enc).startswith("error:")


def test_a_failure_earns_more_moves_and_three_in_a_row_end_the_task():
    from sham_one_agent import effort
    ok, bad = {"name": "a", "result": "fine"}, {"name": "a", "result": "error: no"}
    assert effort([ok]) == (16, 3, False)
    assert effort([bad, ok]) == (24, 5, False)
    assert effort([ok, bad, bad, bad])[2]
