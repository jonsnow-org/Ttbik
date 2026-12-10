# Sham Pro donor eval v2 (2026-12-10)

Eval: `scripts/transplant/body_eval_v2.py` (#1790), 80 fixed, auto-scored items: 40 Arabic (15 MSA Q&A, 10 instruction following, 5 summarization, 10 reasoning), 20 tool calls in Sham Pro's real format (tool block from shamTools.ts, `<tool_call>{json}</tool_call>`, tool+args checked, 2 no-tool cases), 10 English, 10 code run against asserts. Arabic fluency per answer: Arabic-script ratio >= 0.7, no other script, no repeated phrase.
Hardware: GitHub ARM runner, llama.cpp built for Neoverse N1 (Oracle A1 feature set), `-t 2`, greedy, Q4_K_M (Gemma-4: Google's official QAT Q4_0 GGUF; converting the full checkpoint ran the runner out of memory). Runs 48603545693, 48613156093, 48617072716. Nothing published, served body unchanged.

| Candidate | Total /80 | Arabic /40 (QA/inst/sum/reason) | Fluent /40 | Tools /20 (valid JSON) | EN /10 | Code /10 | Median s Arabic / tool | tg tok/s (2 thr) | Peak RAM MiB | In Sham's class | Licence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Qwen3-1.7B (served, baseline) | 42 | 16 (5/4/2/5) | 39 | 10 (20) | 7 | 9 | 1.4 / 2.5 | 17.8 | 1777 | yes (qwen3) | Apache-2.0 |
| **Qwen3-4B-Instruct-2507** | **67** | 33 (12/9/3/9) | 39 | 15 (20) | 9 | 10 | 2.9 / 5.1 | 8.2 | 3386 | **yes (qwen3)** | Apache-2.0 |
| Gemma-4-E4B (QAT Q4_0, 4916 MiB file) | 73 | 38 (15/10/3/10) | 40 | 15 (20) | 10 | 10 | 2.3 / 14.6 | n/m | 5802 | no (PLE/AltUp, MatFormer) | Apache-2.0 |
| Qwen3.5-4B | 68 | 31 (13/9/0/9) | 38 | 19 (20) | 9 | 9 | 4.6 / 25.1 | 6.5 | 3523 | no (Gated DeltaNet hybrid) | Apache-2.0 |
| Gemma-4-E2B (QAT Q4_0) | 59 | 34 (14/9/2/9) | 40 | 8 (15) | 10 | 7 | 0.9 / 5.7 | n/m | 3753 | no | Apache-2.0 |
| Granite-4.0-micro | 57 | 28 (10/8/2/8) | 40 | 9 (17) | 10 | 10 | 3.5 / 4.6 | 10.9 | 2637 | near (granite) | Apache-2.0 |
| LFM2-2.6B | 52 | 32 (14/10/1/7) | 40 | 1 (2) | 9 | 10 | 3.5 / 18.7 | 13.6 | 1779 | no (short-conv hybrid) | LFM Open License v1.0 |
| Phi-4-mini | 49 | 21 (9/5/0/7) | 39 | 10 (20) | 8 | 10 | 2.4 / 5.2 | 7.8 | 3527 | near (fused qkv) | MIT |
| Falcon-H1-3B | 49 | 24 (8/7/1/8) | 39 | 9 (15) | 7 | 9 | 3.8 / 29.3 | 10.3 | 2302 | no (Mamba2 hybrid) | Falcon LLM licence |
| SmolLM3-3B | 47 | 27 (12/8/0/7) | 39 | 2 (20) | 9 | 9 | 2.2 / 7.7 | 10.6 | 2460 | near (NoPE layers) | Apache-2.0 |
| Llama-3.2-3B-Instruct | 47 | 24 (8/6/4/6) | 40 | 4 (20) | 9 | 10 | 1.7 / 3.2 | 10.1 | 2819 | yes (llama) | Llama 3.2 Community |
| Qwen3.5-2B | 47 | 20 (7/8/0/5) | 39 | 10 (18) | 7 | 10 | 2.0 / 10.2 | 13.7 | 1867 | no (DeltaNet hybrid) | Apache-2.0 |

gpt-oss-20b: not measured. Its MXFP4 GGUF is about 12 GB, more than the 4-6 GB budget and the whole Oracle VM's 12 GB.
n/m: the bench step only measures converted files, so there is no llama-bench figure for the prebuilt Gemma files. Their latency is in the median column.

## Recommendation

**Qwen3-4B-Instruct-2507** beats the served Qwen3-1.7B by a clear margin: 67 vs 42 of 80 (Arabic 33 vs 16, MSA QA 12 vs 5, tools 15 vs 10, code 10 vs 9). It fits: 3386 MiB peak vs 1777. The cost is speed: about 2x slower (8.2 vs 17.8 tok/s, median Arabic answer 2.9 s vs 1.4 s, tool step 5.1 s vs 2.5 s).
- Porting: same qwen3 architecture as today's body, so the weights load into Sham's class unchanged. This is already built and published as `sham-pro-body-4b-q4` (q4_k_m 2402 MiB, matches PyTorch). Remaining work: retrain the T-LDM head and the lineage/self-evolution gates on the new hidden size (2560 vs 2048) before serving, and check that Oracle has the RAM headroom (+1.6 GB).
- Gemma-4-E4B scores higher (73) but is not recommended. Its peak is 5.8 GB, at the top of the budget. Its tool step is 3x slower (14.6 s) and no better on tools (15/20). Its architecture (PLE/AltUp) is outside Sham's class, so porting means new layers plus a new GGUF exporter.
- Qwen3.5-4B (68) has the best tools (19/20), but it is 5x slower on tool steps and is a DeltaNet hybrid outside the class.

## Live on Oracle, 2026-12-10 (Istanbul 23:30–00:05) — 4B Q4_0 + prompt prefix reuse, then + Qwen3-0.6B draft (#1795)
Self-test per token with cache: 0.69 s (Q4_0) -> 0.43 s (Q4_0 + draft k=4); 64-token prefill 7.0 s -> 2.5 s. RAM free after load: 5134 of 11927 MB.
Path probe end-to-end (s, Space queue + prefill included) Q4_0 / +draft (warm second run): chat 10/9, stream 4/5, agent 9/14, T-LDM 8/8, image 91/89, audio 26/28.
Target (Arabic median ≤1.5 s, tool ≤3 s) not reached end-to-end: the probe time is dominated by the prompt read, not by token generation. Next: trim the system/tool prompt.

## Live after #1797 (2026-12-11 00:15 Istanbul): start-up tuning on the Oracle box
Real Arabic prompt, greedy: 2 threads 0.15 s/token (~6.5 tok/s), 3 threads 1.44, 4 threads 2.12 (oversubscribed 2-OCPU VM); draft 0.26 vs 0.16 without -> draft off by itself.
The earlier 0.43-0.69 s "one token" self-test figure was not decode speed (random ids through the draft path). Prefill 138 tokens 5.8 s cold; next turns reuse 152 of 153 tokens (0.04 s).
Path probe (s): chat 5, stream 3, agent 10, T-LDM 6, image 89, audio 28. RAM free 3755 of 11927 MB with mlock.
