# Box cleanup archive (2026-12-10)

Small scripts, results and notes saved from old folders on the agent box before those folders were deleted
(owner approval t143u: free space, but inspect first and save what is useful for Sham Pro).
Nothing here is a weight file. Large public weights (Qwen, SD/AnimateDiff, MiniLM) and duplicate copies were deleted.

## evo_live/ (self-evolution live tests, lineage "nova-9b-live" and "sham-v2-live")
- `run_live*.py`, `serve_live.py`, `head_live.py`, `head_measure.py`: harnesses that call `nova_evolve` / `sham_pro_evolve`
  (repo: `ai-system/modelscope-sham/sham_pro_evolve.py`).
- `root_*/ledger.jsonl|state.json|status.json|versions.jsonl`: per-round decisions.
  - Qwen2.5-0.5B + donor Qwen2.5-0.5B-Instruct: promoted v1, final mean_diff -0.0299 (BETTER), all guards passed.
    root_chat3: no-change ("gain is not on what Nova lacked", gap slice not BETTER). root_donor: no-change.
  - `sp_root/` = Sham Pro (Qwen3-1.7B) with donor Qwen3-1.7B-Base: candidate BETTER, final mean_diff -0.00682 (se 0.00089),
    guards arabic/code/english/terminal all passed, `gate_passed_not_applied: true` (not promoted).
  - Serving: root_chat published a Q4_K_M serving copy (85.5 tok/s smoke); root_chat2/4 did not
    ("compressed copy worse than full weights by +inf").
- `corpus/`, `corpus2/`: the frozen measuring slices (scan/confirm/final/audit/gap_pool + guards). Rebuildable with
  `scripts/evolve/build_corpus.py`; kept because they fix the exact windows of these runs.
- `head.out`: T-LDM writer head (4.59M params) trained 600 steps on Qwen2.5-0.5B features, loss 5.54 -> 0.0069.
  The head file itself (`/workspace/evo_live/head.pt`, 18 MB) stays on the box, not committed.

## nova9b_local/ (retired Nova 9B speed tests, llama.cpp b11757, CPU)
- `bench.jsonl`: Qwen3.5-9B decode: draft Qwen3.5-0.8B prose 2.37 / code 3.77 tok/s; Q3_K_M 2.56; ngram-mod 2.36; IQ3_XXS 2.17.
- `res_*.jsonl`: multi-turn prefix cache: nova template cached 977 of 1200 prompt tokens at turn 5 vs stock 948; ~4.2-4.5 gen tok/s.
- `eval9b.txt`: Qwen3.5-9B-Q4_K_M tools 5/6, code 6/6, first token 2.2 s, ~7 tok/s.

## spec_bench/
- Speculative decoding on Qwen3.5-9B: base ~2.4 tok/s; draft08 crashed; d08n2 1.95-3.22 (unstable); ngram-mod/simple ~2.4.
  Consistent with the repo finding that speculative decoding did not reach the 2.5x bar.

## coderbench/
- `reval/`: AtCoder easy/medium coding eval via llama-server. Thinking off: 6 pass / 6 budget_exhausted / 1 no_code of 13.
  Thinking on: 0 pass (5 budget_exhausted, 1 no_code) at 3900-4300 completion tokens.
- `tooltest.json`: tool-call test request (github_read_file).

## q4probe/
- Scripts comparing Qwen3-1.7B BF16 vs Q8_0 vs Q4_K_M vs re-quantized Q8->Q4 (`rq-Q4_K_M`) on logits agreement and tok/s.
  No saved output; the GGUFs are public Qwen3-1.7B conversions.

## spd/
- T-LDM writer arms, 3 seeds: held-out (HO / HO2) same-effect accuracy.
  donor (MiniLM-L12 head): 0.917/0.857, 0.667/0.786, 0.75/0.786. donor_slots: 0.917/0.571, 0.917/0.643, 0.917/0.5.
  66M reword: 0.5/0.571, 0.25/0.214, 0.583/0.357. small slots/names/syn variants: HO 0.33-0.58.
  => the donor head generalises best; matches `docs/experiments/tldm_heldout_gate_2026-11-18.json` (chosen arm donor).

## kaggle_check/
- Oct 16 status of the Sham Kaggle notebooks and checkpoint datasets (published: sham-chat-checkpoint,
  sham-chat-arabic-sft-checkpoint, sham-merged-checkpoint). Local Oct-16 copies of those checkpoints were deleted.
- `github_dispatch_token.txt` was NOT copied (credential).

## work/, audit/
- Old supervisor notes (Oct 28 - Nov 11) and the Oct 27 read-only audit report. Historical; Nova-era.
- `work/scripts/lean_run.py` was dropped from this archive: the safety scan rejects its `os.system` call.
