"""Training episodes for EVERY tool in Qalam's registry (owner 2026-12-09: Qalam trains on all its tools). One episode = a request, the native call [TOOL_BEGIN, <tool id>, {json}, TOOL_END]
(the only part trained on besides the answer), the result (masked: it comes from the tool), and a short answer. The calls are built from the tool's OWN typed arguments and are checked by
`tools.validate` (the verifier is the registry, never a model), so a bad episode cannot exist. Requests are written in several SHAPES; training sees some shapes and the held-out slices see shapes the
training never used, so a model that only memorised one phrasing is measured as such. Deterministic by seed; no personal data, no secret, nothing copied from any other model."""
from __future__ import annotations

import json
import random
from typing import Callable

from . import tools
from .config import ModelConfig

# what a tool name's verb means, in the person's words (Arabic / English)
VERB_AR = {"read": "اقرأ", "write": "اكتب", "edit": "عدّل", "list": "اعرض قائمة", "search": "ابحث في", "create": "أنشئ", "delete": "احذف", "merge": "ادمج", "run": "شغّل", "view": "انظر إلى",
           "generate": "ولّد", "send": "أرسل", "download": "نزّل", "upload": "ارفع", "convert": "حوّل", "install": "ثبّت", "build": "ابنِ", "deploy": "انشر", "fetch": "اجلب", "load": "حمّل",
           "save": "احفظ", "forget": "انسَ", "recall": "تذكّر", "plan": "خطّط", "ask": "اسأل", "think": "فكّر في", "notify": "أبلغ", "diff": "قارن", "check": "افحص", "update": "حدّث"}
VERB_EN = {"read": "read", "write": "write", "edit": "edit", "list": "list", "search": "search", "create": "create", "delete": "delete", "merge": "merge", "run": "run", "view": "look at",
           "generate": "generate", "send": "send", "download": "download", "upload": "upload", "convert": "convert", "install": "install", "build": "build", "deploy": "deploy", "fetch": "fetch",
           "load": "load", "save": "save", "forget": "forget", "recall": "recall", "plan": "plan", "ask": "ask", "think": "think about", "notify": "notify", "diff": "compare", "check": "check",
           "update": "update"}
PATHS = ["src/app.py", "docs/notes.md", "data/table.csv", "out/result.png", "README.md", "tests/test_main.py", "reports/q3.docx", "media/clip.mp4"]
WORDS = ["المشروع", "التقرير", "الفاتورة", "report", "budget", "weather", "نتائج الاختبار", "release notes", "قائمة المهام", "design"]
REPOS = ["octocat/hello-world", "acme/shop", "user/project"]
URLS = ["https://example.com/page", "https://docs.python.org/3/", "https://news.example.org/feed.xml"]
SHAPES = ("lines", "inline", "polite", "terse", "question")       # request shapes; TRAIN_SHAPES are used for training, HELD_SHAPES only for the held-out slices
TRAIN_SHAPES = ("lines", "inline", "polite")
HELD_SHAPES = ("terse", "question")


def _value(rng: random.Random, tool: str, a: tools.Arg) -> object:
    n, k = a.name, a.kind
    if k == "enum":
        return rng.choice(a.choices)
    if k == "bool":
        return rng.choice([True, False])
    if k == "int":
        return rng.choice([1, 3, 5, 10, 20, 50]) if a.default is None else rng.choice([int(a.default), 5, 10])
    if k == "float":
        return rng.choice([0.5, 1.0, 2.5, 5.0])
    if k == "path":
        return rng.choice(PATHS)
    if k == "url":
        return rng.choice(URLS)
    if k == "list":
        return rng.sample(PATHS, 2) if n in ("paths", "files", "packages", "attachments") else [rng.choice(WORDS)]
    if k == "json":
        return {"key": rng.choice(WORDS)}
    if n == "repo":
        return rng.choice(REPOS)
    if n == "number":
        return rng.choice([3, 7, 12, 42])
    if n in ("branch", "ref"):
        return rng.choice(["main", "dev", "feature/search"])
    return rng.choice(WORDS)


def make_args(rng: random.Random, spec: tools.ToolSpec) -> dict:
    if spec.name == "computer_batch":                    # a batch is a list of {tool, args} steps (readable computer tools only), 2 to 4 of them
        pool = ["computer_read", "computer_search", "computer_run"]
        steps = []
        for t in rng.sample(pool, rng.randint(2, 3)):
            steps.append({"tool": t, "args": make_args(rng, tools.REGISTRY[t])})
        return {"steps": steps}
    must = set(tools.REQUIRED.get(spec.name, ()))
    args: dict = {}
    for a in spec.args:
        if a.required or a.name in must or rng.random() < 0.35:
            args[a.name] = _value(rng, spec.name, a)
    return args


def _verb(name: str, ar: bool) -> str:
    table = VERB_AR if ar else VERB_EN
    for part in name.split("_"):
        if part in table:
            return table[part]
    return ("نفّذ الأداة" if ar else "use the tool")


def request(rng: random.Random, spec: tools.ToolSpec, args: dict, shape: str, ar: bool) -> str:
    verb = _verb(spec.name, ar)
    what = spec.name.replace("_", " ")
    kv = [f"{k} = {json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v}" for k, v in args.items()]
    if shape == "lines":
        head = f"{verb} ({what})" if ar else f"{verb} — {what}"
        return head + "\n" + "\n".join(kv)
    if shape == "inline":
        return f"{verb} {what}: " + "، ".join(kv) if ar else f"{verb} {what}: " + ", ".join(kv)
    if shape == "polite":
        return (f"من فضلك {verb} باستخدام {what}. " if ar else f"Please {verb} using {what}. ") + " ".join(kv)
    if shape == "terse":
        return f"{what} " + " ".join(f"{k}={v}" if isinstance(v, str) else f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in args.items())
    return (f"هل يمكنك أن {verb} هذا؟ " if ar else f"Can you {verb} this? ") + " ".join(kv) + (f" ({what})" if rng.random() < 0.5 else "")


def episode_text(spec: tools.ToolSpec, args: dict) -> tuple[str, str, str]:
    """(call json, a short plausible result, the answer). The result is only context (masked); the answer states what the call did."""
    call = json.dumps(args, ensure_ascii=False, sort_keys=True)
    result = f"ok: {spec.name} completed"
    answer = f"تم تنفيذ {spec.name.replace('_', ' ')}."
    return call, result, answer


def encode_episode(cfg: ModelConfig, encode: Callable[[str], list[int]], spec: tools.ToolSpec, args: dict, prompt: str) -> tuple[list[int], list[int]]:
    """ids and loss mask: only the call and the answer are trained on."""
    sp = cfg.special_id
    call, result, answer = episode_text(spec, args)
    ids: list[int] = []
    mask: list[int] = []

    def add(tokens: list[int], train: int) -> None:
        ids.extend(tokens)
        mask.extend([train] * len(tokens))

    add([sp("USER")] + encode(prompt), 0)
    add([sp("ASSISTANT")], 0)
    add([sp("TOOL_BEGIN"), tools.tool_id(cfg, spec.name)] + encode(call) + [sp("TOOL_END")], 1)
    add([sp("RESULT_BEGIN")] + encode(result) + [sp("OK"), sp("RESULT_END")], 0)
    add(encode(answer) + [sp("EOS")], 1)
    return ids, mask


def episodes(cfg: ModelConfig, encode: Callable[[str], list[int]], per_tool: int = 6, seed: int = 0, shapes: tuple = TRAIN_SHAPES) -> list[dict]:
    """Every tool of the registry, `per_tool` episodes each (languages and shapes alternate). Each item: {"tool", "args", "prompt", "ids", "mask", "shape"}."""
    rng = random.Random(seed)
    out: list[dict] = []
    loaded = frozenset(s.group for s in tools.REGISTRY.values())
    for name in tools.ORDER:
        spec = tools.REGISTRY[name]
        made, tries = 0, 0
        while made < per_tool and tries < per_tool * 20:
            tries += 1
            args = make_args(rng, spec)
            if not tools.validate(name, args, loaded=loaded).ok:
                continue
            shape = shapes[(made + seed) % len(shapes)]
            prompt = request(rng, spec, args, shape, ar=(made % 2 == 0))
            ids, mask = encode_episode(cfg, encode, spec, args, prompt)
            out.append({"tool": name, "args": args, "prompt": prompt, "ids": ids, "mask": mask, "shape": shape})
            made += 1
    return out


def coverage(items: list[dict]) -> dict[str, int]:
    c: dict[str, int] = {}
    for it in items:
        c[it["tool"]] = c.get(it["tool"], 0) + 1
    return c
