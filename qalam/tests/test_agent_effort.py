"""Effort follows difficulty: a failed call is not repeated, and three failures in a row end the task."""
from qalam import agent, tools
from qalam.config import small_config


def _run(calls, results):
    cfg = small_config()
    sp = cfg.special_id
    wrote = [[sp("TOOL_BEGIN"), tools.tool_id(cfg, "computer_run")] + list(c.encode()) + [sp("TOOL_END")] for c in calls]
    ran = []

    def execute(kind, body):
        ran.append(body)
        return results[min(len(ran), len(results)) - 1]

    steps, _ = agent.run_agent(cfg, lambda s, n: wrote.pop(0) if wrote else list(b"done"), lambda ids: bytes(i for i in ids if i < 256).decode(), lambda t: list(t.encode())[:20], [sp("USER")],
                               execute, lambda k, b: True, max_steps=4, loaded={tools.REGISTRY["computer_run"].group})
    return steps, ran


def test_the_same_failed_call_is_not_run_again_and_three_failures_end_it():
    steps, ran = _run(['{"command": "a"}', '{"command": "a"}', '{"command": "b"}', '{"command": "c"}'], [(False, "no"), (False, "no")])
    assert len(ran) == 2 and [s.kind for s in steps][1] == "refused" and steps[-1].kind == "stopped"


def test_a_failure_earns_one_more_step():
    steps, ran = _run(['{"command": "a"}', '{"command": "b"}', '{"command": "c"}', '{"command": "d"}'], [(False, "no"), (True, "ok")])
    assert len(ran) == 4 and steps[-1].kind == "answer"


def test_delegation_episodes_carry_what_the_child_really_returned():
    from qalam import toolcorpus

    eps = [e for e in toolcorpus.verified_episodes(small_config(), lambda t: list(t.encode())[:60], per_scenario=2, seed=3) if e["tool"] == "delegate"]
    assert len(eps) == 4 and all("compute" in e["args"]["task"] for e in eps)          # per scenario: one sub-agent, and two at the same time
    assert sum(1 for e in eps if e["args"].get("also")) == 2
