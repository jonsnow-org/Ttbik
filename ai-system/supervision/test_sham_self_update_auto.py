import sham_self_update_auto as A

LOG = """
  layer  2 mlp  alpha 0.02 : diff -0.00003 (SE 0.00000, sigma 0.0001, band 0.00000) -> BETTER
  layer  2 mlp  alpha 0.05 : diff -0.00030 (SE 0.00001, sigma 0.0003, band 0.00003) -> BETTER
  layer  2 attn alpha 0.05 : diff +0.00010 (SE 0.00001, sigma 0.0002, band 0.00003) -> WORSE
  layer  9 mlp  alpha 0.05 : diff -0.00008 (SE 0.00001, sigma 0.0003, band 0.00003) -> BETTER
  layer 10 attn alpha 0.02 : diff -0.00200 (SE 0.00001, sigma 0.0003, band 0.00003) -> BETTER
"""


def test_parse_uses_zero_based_layers():
    t = A.parse_tests(LOG)
    assert len(t) == 5 and t[0]["layer"] == 1 and t[-1]["layer"] == 9 and t[-1]["family"] == "attn"


def test_select_needs_min_gain_and_best_alpha():
    sel = A.select(A.parse_tests(LOG))
    assert [(s["layer"], s["family"], s["alpha"]) for s in sel] == [(9, "attn", "0.02"), (1, "mlp", "0.05")]


def test_survivors_need_same_component_better_again():
    sel = A.select(A.parse_tests(LOG))
    again = A.parse_tests("  layer  2 mlp  alpha 0.05 : diff -0.00020 (SE 0.00001, sigma 0.0003, band 0.00003) -> BETTER\n  layer 10 attn alpha 0.02 : diff +0.00020 (SE 0.00001, sigma 0.0003, band 0.00003) -> WORSE")
    assert [(s["layer"], s["family"]) for s in A.survivors(sel, again)] == [(1, "mlp")]
    assert A.compose_spec(A.survivors(sel, again)) == "1:mlp:0.05"


def test_compose_outcome():
    ok = A.compose_outcome("COMPOSE verdict on windows never used for selection: BETTER (diff -0.00319, SE 0.00041)\nlive line updated: x/y")
    assert ok == {"verdict": "BETTER", "diff": -0.00319, "applied": True, "moved": False, "rolled_back": False}
    g = A.compose_outcome("COMPOSE verdict on windows never used for selection: GUARD-FAILED (a guard set got worse)\nCOMPOSE verdict on windows never used for selection: BETTER (diff -0.001, SE 0.0004)")
    assert g["verdict"] == "GUARD-FAILED" and not g["applied"]
    rb = A.compose_outcome("live line updated: x\nROLLED BACK automatically: y")
    assert not rb["applied"] and rb["rolled_back"]
    assert not A.compose_outcome("COMPOSE verdict on windows never used for selection: WORSE (diff +0.001, SE 0.0004)")["applied"]


def test_studio_sync_is_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("MODELSCOPE_DEPLOY_ENABLED", raising=False)
    assert not A.studio_sync_enabled()
    monkeypatch.setenv("MODELSCOPE_DEPLOY_ENABLED", "0")
    assert not A.studio_sync_enabled()
    monkeypatch.setenv("MODELSCOPE_DEPLOY_ENABLED", "1")
    assert A.studio_sync_enabled()


def test_next_step_wait_retry_fail():
    done = {"status": "completed", "conclusion": "success"}
    assert A.next_step({}, []) == "advance"
    assert A.next_step({}, [done, {"status": "in_progress", "conclusion": None}]) == "wait"
    assert A.next_step({}, [done, {"status": "completed", "conclusion": "failure"}]) == "retry"
    assert A.next_step({"retried": True}, [{"status": "completed", "conclusion": "failure"}]) == "fail"


def test_inputs_line_and_hf_and_chunks():
    assert A.layer_chunks() == ["0,1,2,3,4,5,6", "7,8,9,10,11,12,13", "14,15,16,17,18,19,20"]
    a = A.trial_inputs({"id": "sham-chat-checkpoint", "kind": "line"}, "0", "0.02", 0, 512, "t")
    assert a["donor_dataset"] == "sham-chat-checkpoint" and a["donors"] == "none" and "apply_live" not in a
    b = A.trial_inputs({"id": "Qwen/Qwen3-0.6B", "kind": "hf"}, "0", "0.02", 1536, 512, "t", "0:mlp:0.02", True)
    assert b["repair_steps"] == A.HF_REPAIR_STEPS and a["repair_steps"] == "0"                  # outside pieces are repaired before they are measured
    assert b["donors"] == "Qwen/Qwen3-0.6B" and b["apply_live"] == "1" and b["compose"] == "0:mlp:0.02" and b["frozen"] == "0"
