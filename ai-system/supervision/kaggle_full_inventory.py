#!/usr/bin/env python3
"""EVERYTHING in the owner's Kaggle account (owner 2026-11-29: «bring me all of it so we know what we have, and delete what is not needed»).

Read-only. Lists every notebook (kernel), every dataset and every model of the account with size, last update and (for notebooks) the last run's status, then cross-references each slug with
the repository (workflows, notebooks, scripts, docs) so each item is classified:
  USED      the slug appears in the repo code or workflows (an input, an output or a notebook the restarter cycles)
  DOCS      it appears only in docs
  ORPHAN    it appears nowhere in the repo
The result is printed as a table and saved as kaggle_inventory.json / kaggle_inventory.md (workflow artifact). Nothing is changed on Kaggle.
"""
import csv
import io
import json
import os
import re
import subprocess
import sys
import time

USER = os.environ.get("KAGGLE_USERNAME", "jonsnowjonsnow")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def kaggle(*args, retries=4):
    for k in range(retries):
        r = subprocess.run(["kaggle", *args], capture_output=True, text=True)
        out = (r.stdout or "") + (r.stderr or "")
        if r.returncode == 0:
            return r.stdout
        if "429" in out or "Too Many" in out:
            time.sleep(20 * (k + 1))
            continue
        if "403" in out or "404" in out or "No " in out[:40]:
            return ""
        print("  kaggle", " ".join(args[:3]), "->", out.strip()[:160], flush=True)
        return ""
    return ""


def pages(kind, extra):
    rows, page = [], 1
    while page <= 30:
        out = kaggle(kind, "list", "--mine", "--page", str(page), "--page-size", "100", "-v", *extra)
        got = list(csv.DictReader(io.StringIO(out))) if out.strip() else []
        if not got:
            break
        rows += got
        if len(got) < 100:
            break
        page += 1
        time.sleep(3)
    return rows


def repo_text():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    code, docs = [], []
    for f in files:
        if f.endswith((".png", ".jpg", ".pt", ".gz", ".zip", ".ico", ".woff", ".woff2")) or f.startswith(("athar/", "node_modules/")):
            continue
        try:
            t = open(os.path.join(ROOT, f), encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        (docs if f.startswith("docs/") or f.endswith(".md") else code).append(t)
    return "\n".join(code), "\n".join(docs)


def classify(slug, code, docs):
    name = slug.split("/")[-1]
    if name in code:
        return "USED"
    if name in docs:
        return "DOCS"
    return "ORPHAN"


def main():
    code, docs = repo_text()
    out = {"user": USER, "kernels": [], "datasets": [], "models": []}
    for r in pages("kernels", []):
        ref = r.get("ref") or r.get("slug") or ""
        out["kernels"].append({"ref": ref, "title": r.get("title"), "last_run": r.get("lastRunTime") or r.get("lastRun"), "total_votes": r.get("totalVotes"), "class": classify(ref, code, docs)})
    for r in pages("datasets", []):
        ref = r.get("ref") or ""
        out["datasets"].append({"ref": ref, "title": r.get("title"), "size": r.get("size"), "last_updated": r.get("lastUpdated"), "downloads": r.get("downloadCount"), "class": classify(ref, code, docs)})
    mo = kaggle("models", "list", "--owner", USER, "-v") or ""
    for r in (csv.DictReader(io.StringIO(mo)) if mo.strip() else []):
        ref = r.get("ref") or r.get("slug") or ""
        out["models"].append({"ref": ref, "title": r.get("title"), "class": classify(ref, code, docs)})
    # the last run status of each notebook (one cheap call each, paced)
    for k in out["kernels"]:
        st = kaggle("kernels", "status", k["ref"])
        m = re.search(r'status "([^"]+)"', st or "")
        k["status"] = m.group(1) if m else (st or "").strip()[:60]
        time.sleep(1.2)
    json.dump(out, open("kaggle_inventory.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    lines = []
    for kind in ("kernels", "datasets", "models"):
        rows = out[kind]
        c = {x: sum(1 for r in rows if r["class"] == x) for x in ("USED", "DOCS", "ORPHAN")}
        lines.append(f"\n## {kind}: {len(rows)} (used {c['USED']}, docs-only {c['DOCS']}, orphan {c['ORPHAN']})")
        for r in sorted(rows, key=lambda r: (r["class"], r["ref"])):
            extra = " | ".join(str(r.get(k)) for k in ("status", "size", "last_updated", "last_run") if r.get(k))
            lines.append(f"{r['class']:7} {r['ref']}  {extra}")
    md = "\n".join(lines)
    open("kaggle_inventory.md", "w", encoding="utf-8").write(md)
    print(md)


if __name__ == "__main__":
    sys.exit(main())
