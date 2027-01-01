import threading

from qalam import executors, tools


def test_one_call_runs_its_sub_agents_at_the_same_time(tmp_path):
    rt = executors.Runtime(root=tmp_path)
    together = threading.Barrier(3, timeout=10)          # passes only if all three children are running at once

    def child(task, narrower, budget):
        together.wait()
        if task == "ب":
            raise RuntimeError("x")
        return f"تم {task}"

    rt.delegate = child
    ok, out = executors.run_tool(rt, "delegate", {"task": "أ", "also": ["ب", "ج", "زائدة"]}, {tools.CORE_GROUP})
    assert ok and "تم أ" in out and "تم ج" in out and "error: RuntimeError" in out and "زائدة" not in out
