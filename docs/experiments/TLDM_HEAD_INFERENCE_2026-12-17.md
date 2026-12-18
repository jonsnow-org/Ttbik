# T-LDM head: inference measured on CPU (2026-12-17)

Question (owner pt172u): the head was designed to be faster than autoregressive decoding; why is it off?

## What the 224 s per step was
Inference, not training. host.py's note (log 2026-12-11, 2-core Oracle) measured the BODY-READER head: on every head step
sham_tldm_serve.BodyFeatures runs one full forward of Sham Pro's 4B body in PyTorch (no bf16 matmul on that CPU) to read its
final-norm features; the head's own writer is milliseconds. No training runs on the reply path: the head is trained offline
(sham-pro-head-train.yml, sham-pro-tldm-compare.yml); the reply path only writes an experience record (_record_step).

## Measured: the MiniLM-reader head (no body read)
Head = artifact of sham-pro-tldm-compare run 48975649188 (same recipe as the published sham2_minilm_head.pt; held-out 0.75 / 0.75),
torch 2.16 CPU, 2 threads, second pass (warm). Load 0.74 s once.

| prompt | head time | head output |
|---|---|---|
| مرحبا | 22.6 ms | $ echo na ha a > greet.txt |
| ما الفرق بين الطقس والمناخ؟ | 8.8 ms | $ ls |
| اشرح بالتفصيل كيف تعمل الشبكات العصبية… | 6.7 ms | $ python3 organize.py |
| list the files in the current directory | 4.6 ms | $ pwd |
| اعرض الملفات في المجلد الحالي | 4.5 ms | $ ls |
| create a file named a.txt | 6.7 ms | $ touch tots.txt |
| شغّل الأمر echo ZX7Q-482 | 22.6 ms | $ sat  EAmME.mdt |
| what is today's date | 4.6 ms | $ date |

Runner check in run 48975649188 (2 threads): 10-20 ms per request after the first (0.33 s).

## Plain AR on the live host (same day, run 49942040336, llama.cpp q4_0, 2 threads)
0.11-0.13 s/token decode; streamed first words ~2 s; short chat 2 s streamed / 6 s one-shot; the concept question 23 s (one-shot, full answer).

## Why the design speed does not become faster replies
1. The head is a command writer (block 48 bytes, byte-level): it never writes an answer in words. For a conversation turn
   T-LDM calls the body (answer_from_body), i.e. the same autoregressive decoding plus the head step.
2. Its commands are wrong on 3 of 8 prompts above (pwd for "list files", tots.txt for a.txt, garbage for echo), below the
   rule path already live (#1952/#1953: a named command runs in ~1 s with its real output).
3. The body-reader variant (served before 2026-12-12) adds a full 4B PyTorch forward per step: 224 s to 23 min on 2 cores.

## What would realize it
A T-LDM writer trained to write the ANSWER text (block-parallel prose, with a reader that is not the 4B body: MiniLM or the
GGUF body's cached hidden state) and gated on answer quality against the body; the current heads have only a command
"writer" (and optionally a "loop_seed" agent-loop head). Until then SHAM_PRO_TLDM stays 0.
