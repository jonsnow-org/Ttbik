#!/usr/bin/env python3
"""A slice of the text the project's crawlers collected (the account's `sham-crawl-*corpus` datasets) appended to <out>/reading.txt, for Qalam's training round
(owner 2027-01-01: Qalam learns from whatever is stored or crawled). Raw web text only: no weights, tokenizer or lessons of another model. One dataset per call, picked
at random, so the rounds rotate through them. The round's own quality filters judge every document. Never fails the round."""
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_BYTES = 4_000_000


def names() -> list[str]:
    r = subprocess.run(["kaggle", "datasets", "list", "-m", "-s", "sham-crawl", "--csv"], capture_output=True, text=True, timeout=300)
    refs = [line.split(",", 1)[0] for line in r.stdout.splitlines()[1:]]
    return sorted(x for x in refs if "/" in x and x.split("/", 1)[1].startswith("sham-crawl-") and x.endswith("corpus"))


def pieces(doc: str, size: int = 2000) -> list[str]:
    """One document, or, when it is very long, its parts cut at line ends: a corpus that does not separate documents with a blank line arrived as ONE document (01-01)."""
    out, part = [], ""
    for line in doc.splitlines():
        if part and len(part) + len(line) > size:
            out.append(part)
            part = ""
        part = f"{part}\n{line}" if part else line[:size * 2]
    out.append(part)
    return [p.strip() for p in out if p.strip()]


def slice_of(root: Path, limit: int = MAX_BYTES, seed=None) -> list[str]:
    """Whole documents (blank line between them) from the text files under `root`, random files first, up to `limit` bytes."""
    files = sorted(root.rglob("*.txt"))
    random.Random(seed).shuffle(files)
    docs, used = [], 0
    for f in files:
        with f.open(encoding="utf-8", errors="ignore") as fh:
            for doc in fh.read(limit - used).split("\n\n"):
                docs += pieces(doc)
        used = sum(len(d.encode("utf-8")) for d in docs)
        if used >= limit - 200:
            break
    return docs


def main(out: Path) -> None:
    try:
        have = names()
        if not have:
            print("crawl text: no corpus listed")
            return
        ref = random.choice(have)
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["kaggle", "datasets", "download", "-d", ref, "-p", td, "--unzip", "-q"], check=True, timeout=1200)
            docs = slice_of(Path(td))
        if docs:
            out.mkdir(parents=True, exist_ok=True)
            with (out / "reading.txt").open("a", encoding="utf-8") as f:
                f.write("\n\n" + "\n\n".join(docs))
        print(f"crawl text: {len(docs)} documents from {ref.split('/', 1)[1]}")
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"crawl text: not fetched ({type(exc).__name__})")


if __name__ == "__main__":
    if not shutil.which("kaggle"):
        print("crawl text: no kaggle tool")
    else:
        main(Path(sys.argv[1]))
