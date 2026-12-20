#!/usr/bin/env bash
# Picks where this job reads Hugging Face datasets from, with no token (owner 2026-12-19: the Hugging Face account is banned, reading stays anonymous
# and slow; nothing is copied elsewhere). If huggingface.co already answers 429 to an anonymous listing, the job reads through the public mirror
# hf-mirror.com instead (its own rate limit), when the mirror answers. Writes HF_ENDPOINT to $GITHUB_ENV only when it switches; prints the choice.
set -u
probe() { curl -s -o /dev/null -m 20 -w '%{http_code}' "$1/api/datasets/openai/gsm8k/tree/main" 2>/dev/null || echo 000; }
main=$(probe https://huggingface.co)
if [ "$main" = 200 ]; then echo "hf endpoint: huggingface.co ($main)"; exit 0; fi
mirror=$(probe https://hf-mirror.com)
if [ "$mirror" = 200 ]; then
  echo "hf endpoint: hf-mirror.com (huggingface.co answered $main)"
  [ -n "${GITHUB_ENV:-}" ] && echo "HF_ENDPOINT=https://hf-mirror.com" >> "$GITHUB_ENV"
else
  echo "hf endpoint: huggingface.co (answered $main; the mirror answered $mirror): reads stay slow"
fi
exit 0
