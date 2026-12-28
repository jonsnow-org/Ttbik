# ---- the workflow puts two lines above this body:  CFG = {...}  and  BUNDLE = "<base64 tar.gz of the model's own *_self_train.py, *_evolve.py and its corpus/>"
"""Kaggle kernel body: runs ONE model's self-evolution coordinator (nova_evolve / sham_pro_evolve) for a bounded time, then ends. Nothing here knows the other model. No secret is used or printed.
Outputs (small, in /kaggle/working/state): status.json (what the owner panel reads), ledger.jsonl, state.json, versions.jsonl. Weights stay in /tmp (a promoted version is NOT published without a publish target:
CFG["dry_run"] runs the whole gate and records "passed, not applied")."""
import base64, io, json, os, shutil, subprocess, sys, tarfile, time, traceback

T0 = time.time()
MODEL = CFG["model"]                                             # noqa: F821
OUT = "/kaggle/working/state"
ROOT = "/tmp/evolve"
os.makedirs(OUT, exist_ok=True)
os.environ.update(HF_HOME="/tmp/hf", TOKENIZERS_PARALLELISM="false")


def say(*a):
    print(f"[{time.time() - T0:7.0f}s]", *a, flush=True)


TRIED: list = []      # donors earlier runs measured; published again with this run's, so no run repeats one


def mirror():
    for f in ("status.json", "ledger.jsonl", "state.json", "versions.jsonl", "live.json"):
        p = os.path.join(ROOT, f)
        if os.path.exists(p):
            shutil.copy(p, os.path.join(OUT, f))


def fail(stage, e):
    say("FAILED at", stage, repr(e)[:400])
    traceback.print_exc()
    json.dump({"model": MODEL, "lineage": CFG["lineage"], "version": 0, "generated_at": time.time(), "rounds": 1, "promoted": 0, "rolled_back": 0, "no_change": 0,
               "last_round": {"at": time.time(), "source": CFG["donors"][0] if CFG["donors"] else None, "decision": "error", "reason": f"kernel stopped at {stage}: {repr(e)[:160]}", "promoted": False,
                              "mean_diff": None, "se": None, "verdict": None, "guards_ok": None, "novelty": None, "serving_published": None},
               "last_promotion_at": None, "history": [], "in_flight": False, "reading_pending": 0, "donors_done": 0, "donors_queued": len(CFG["donors"])},
              open(os.path.join(OUT, "status.json"), "w"))
    sys.exit(0)


try:
    say("pip: transformers / accelerate")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "transformers", "accelerate", "safetensors", "huggingface_hub"], check=True)
    import torch
    say("torch", torch.__version__, "gpus", torch.cuda.device_count(), [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())])
    os.makedirs("/tmp/bundle", exist_ok=True)
    tarfile.open(fileobj=io.BytesIO(base64.b64decode(BUNDLE)), mode="r:gz").extractall("/tmp/bundle")   # noqa: F821
    sys.path.insert(0, "/tmp/bundle")
    mod, S = __import__(f"{MODEL}_evolve"), __import__(f"{MODEL}_self_train")
    from huggingface_hub import snapshot_download
    pat = ["*.safetensors", "*.json", "*.txt", "tokenizer*", "merges.txt", "vocab.json"]
    seed = snapshot_download(CFG["seed"], allow_patterns=pat)
    say("seed", CFG["seed"], "downloaded")
    if CFG.get("search_donors") and MODEL == "sham_pro":              # Sham Pro looks for its own donors: same architecture and layer shapes as its body, open licence (sham_pro_donor_search.py)
        import sham_pro_donor_search as DS
        tried = DS.done_from_status(DS.published_status(CFG.get("repo", "jonsnow-org/Ttbik")))        # donors earlier runs already measured
        found = DS.search_for_seed(seed, limit=int(CFG.get("max_donors", 3)), exclude=[CFG["seed"], *CFG["donors"], *tried])
        say("donor search found", found)
        # 2026-12-23: a run with 4 donors (the configured Base again, which an earlier run had already measured, plus 3 found) spent 21 min per donor on bits-per-byte alone and its scan did not
        # end inside Kaggle's 12 h: CANCEL_ACKNOWLEDGED with nothing saved. A donor an earlier run measured is not measured again, and one run takes at most `max_donors` donors.
        # found donors FIRST: the configured ones are the body's own family base (2026-12-26: a 12 h CPU run measured Qwen3-4B-Base while the search had found the VL body)
        CFG["donors"] = [d for d in dict.fromkeys(found + list(CFG["donors"])) if d not in tried][: max(1, int(CFG.get("max_donors", 1)))]
        TRIED.extend(tried)
        say("donors for this run", CFG["donors"], "(already measured earlier:", sorted(tried), ")")
        if not CFG["donors"]:
            raise RuntimeError("the donor search found no model with the body's shape that an earlier run had not measured")
    donors = [snapshot_download(d, allow_patterns=pat) for d in CFG["donors"]]
    say("donors", CFG["donors"], "downloaded")
except Exception as e:
    fail("setup", e)

gpu = torch.cuda.device_count() > 0
usable, usable_names = [], []
for d, dn in zip(donors, CFG["donors"]):                        # donor bits-per-byte BEFORE the live body is loaded: one full model in memory at a time (cached on disk)
    try:
        t = time.time()
        mod.donor_bpb(d, mod.FileCorpus("/tmp/bundle/corpus").texts("gap_pool"), CFG["max_len"], torch.bfloat16, os.path.join(ROOT, "cache"))
        say("donor bits-per-byte ready:", dn, round(time.time() - t), "s")
        usable.append(d); usable_names.append(dn)
    except Exception as e:                                       # a speech / vision donor the text gate cannot load is set aside, it must not end the whole run
        say("donor set aside (cannot be measured on text):", dn, repr(e)[:200])
if not usable:
    fail("donor-bpb", RuntimeError("no donor could be measured"))
donors, CFG["donors"] = usable, usable_names
mk = lambda: mod.TorchHost(ROOT, mod.FileCorpus("/tmp/bundle/corpus"), donors, None, max_len=CFG["max_len"], layer_stride=CFG["layer_stride"],
                           dtype="float16" if gpu else "bfloat16", device_map="auto" if gpu else None, gap_margin=CFG.get("gap_margin", 0.02), log=say)
order = S.StandingOrder(sources=("donor",), min_days_between_donors=0, min_hours_between=0)
policy = S.Policy(alphas=tuple(CFG["alphas"]), max_components=CFG["max_components"])
# What earlier sessions measured of an unfinished scan (evolve-push.yml puts it in the bundle): this session continues it instead of starting again.
prev = "/tmp/bundle/prev_state.json"
if os.path.exists(prev):
    os.makedirs(ROOT, exist_ok=True)
    sp = os.path.join(ROOT, "state.json")
    st0 = S._load(sp)
    st0["scan_cache"] = S._load(prev).get("scan_cache") or {}
    S._save(sp, st0)
    say("scan tests carried over:", sum(len(v) for v in st0["scan_cache"].values()))
stop = lambda: time.time() - T0 > CFG.get("scan_hours", 9.0) * 3600          # leaves room for confirm / final / guards inside Kaggle's 12 h
cycles = 0
while time.time() - T0 < CFG["hours"] * 3600 and cycles < CFG["max_cycles"]:
    try:
        out = mod.run(ROOT, seed, "/tmp/bundle/corpus", donors, None, order=order, policy=policy, host_factory=mk, dry_run=CFG["dry_run"], log=say, stop=stop)
    except Exception as e:
        mirror()
        fail("cycle", e)
    say(json.dumps(out, ensure_ascii=False, default=str))
    mirror()
    try:
        sp = os.path.join(OUT, "status.json")
        with open(sp, encoding="utf-8") as f:
            st = json.load(f)
        st["donors_tried"] = list(dict.fromkeys(TRIED + ([] if out.get("decision") == "partial" else list(CFG["donors"]))))
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except OSError:
        pass
    cycles += 1
    if out.get("did") == "nothing":
        break
say("done: cycles", cycles)
