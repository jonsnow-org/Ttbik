"""Teacher pool -> plain text documents for a GATED candidate (owner's order 2026-12-08: run sham-distill, then pass what it collects through our merge gauge).

The pool (Kaggle dataset distill-teacher-records) holds records {prompt, target, metadata{verification_status, reviewed, teachers...}}. Nothing here trains and nothing here is merged:
it only writes text files that .github/workflows/sham-teacher-gate.yml trains a CANDIDATE on (Sham frozen except a small stage-B step) and then scores on the same held-out gate the guarded merge uses.

  --rule owner      the bridge's rule (sham_sil_bridge.teacher_pairs): reviewed is true AND verification_status is passed / owner_accepted
  --rule verified   verification_status is passed / owner_accepted, reviewed or not (the verifier already agreed; used to MEASURE before the owner has reviewed anything)
A record whose prompt is in the frozen yardstick is never written. Prints the counts so a log shows how much of the pool each rule keeps.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

STATUSES = {"passed", "owner_accepted"}


def accepted(r: dict, rule: str) -> bool:
    if not (isinstance(r.get("prompt"), str) and isinstance(r.get("target"), str) and r["prompt"].strip() and r["target"].strip()):
        return False
    md = r.get("metadata") or {}
    if md.get("verification_status") not in STATUSES:
        return False
    return md.get("reviewed") is True if rule == "owner" else True


def convert(src: Path, out: Path, rule: str, frozen: set[str] | None = None) -> dict:
    frozen = frozen or set()
    out.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    total = kept = dup = held = 0
    texts: list[str] = []
    for f in sorted(src.rglob("*.jsonl")):
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict):
                continue
            total += 1
            if not accepted(r, rule):
                continue
            key = " ".join(r["prompt"].split())
            if key in frozen:
                held += 1
                continue
            if key in seen:
                dup += 1
                continue
            seen.add(key)
            texts.append(f"{r['prompt'].strip()}\n{r['target'].strip()}\n")
            kept += 1
    for i in range(0, len(texts), 50):
        (out / f"pool_{i // 50:04d}.txt").write_text("\n".join(texts[i:i + 50]), encoding="utf-8")
    return {"rule": rule, "records": total, "written": kept, "duplicates": dup, "held_out_prompts": held}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rule", choices=["owner", "verified"], default="owner")
    a = ap.parse_args(argv)
    r = convert(Path(a.src), Path(a.out), a.rule)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r["written"] else 2


if __name__ == "__main__":
    sys.exit(main())
