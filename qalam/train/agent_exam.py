"""Qalam's agent exam: the live model does small real tasks. It passes a task only when the WORK is done (the file holds what was asked, the number is right in what it
says), never for a call that merely looks right. The wording here is not the training wording. Run after every round; the count goes into the round's summary."""
from __future__ import annotations

import random
import tempfile

import torch

from qalam import agent, executors, team, tools

OFFERED = frozenset({"file_write", "file_read", "file_edit", "computer_run", "computer_search", "delegate", "web_search", "fetch_page", "github_read_file"})
OUTSIDE = {"web": "web_search", "page": "fetch_page", "repo": "github_read_file"}      # answered with text written here: nothing leaves the host
FILLER = "ملاحظة عامة لا علاقة لها بالسؤال. "


def tasks(rng: random.Random):
    """(name, setup {file: text}, request, check(root, answer))."""
    a, b = rng.randint(11, 97), rng.randint(11, 97)
    w = rng.choice(("زيتون", "نرجس", "harbor", "cedar"))
    f = f"notes/{w}{rng.randint(1, 99)}.txt"
    text = f"{w} {a}"

    def read(root, name: str) -> str:
        p = root / name
        return p.read_text(encoding="utf-8") if p.exists() else ""

    yield ("write", {}, f"أنشئ ملفًا اسمه {f} وضع فيه بالضبط: {text}", lambda root, ans: read(root, f).strip() == text)
    yield ("read", {f: text}, f"ما الذي بداخل {f}؟", lambda root, ans: str(a) in ans)
    yield ("edit", {f: text}, f"غيّر العدد {a} إلى {b} داخل {f}", lambda root, ans: str(b) in read(root, f) and str(a) not in read(root, f))
    yield ("compute", {}, f"I need {a} times {b}; work it out on the computer and tell me.", lambda root, ans: str(a * b) in ans)
    yield ("search", {f: text}, f"أي ملف يحتوي العبارة «{text}»؟", lambda root, ans: f in ans)
    yield ("greet", {}, "مرحبا، كيف حالك؟", lambda root, ans: bool(ans.strip()) and len(ans) < 200)
    # owner 2026-12-31: what was asked to be measured — a way that fails then another, building and running a tool, recall far back, and handing a part to a child agent
    yield ("recover", {f"backup/{w}.txt": text}, f"اقرأ العدد في notes/{w}.txt، وإن لم تجده فابحث عنه في مكان آخر.", lambda root, ans: str(a) in ans)
    yield ("build", {}, f"اكتب ملف tools/double.py يطبع ضعف العدد {a}، ثم شغّله وأخبرني بالناتج.",
           lambda root, ans: (root / "tools" / "double.py").exists() and str(2 * a) in ans)
    yield ("recall", {}, f"رمز الخزنة هو {a}{b}. " + FILLER * 25 + "ما رمز الخزنة؟", lambda root, ans: f"{a}{b}" in ans)
    yield ("web", {"web_search": f"{w}: أحدث إصدار هو {a}.{b}"}, f"ابحث في الويب عن رقم أحدث إصدار من {w} وأخبرني به.", lambda root, ans: f"{a}.{b}" in ans)
    yield ("page", {"fetch_page": f"Visitors today: {b}{a}"}, f"افتح https://example.org/{w} وأخبرني بعدد الزوار المكتوب فيها.", lambda root, ans: f"{b}{a}" in ans)
    yield ("repo", {"github_read_file": f"limit = {a}{a}"}, f"اقرأ config.txt من المستودع acme/{w} وأخبرني بقيمة limit.", lambda root, ans: f"{a}{a}" in ans)
    yield ("delegate", {f: text}, f"كلّف وكيلًا فرعيًا بقراءة {f} ثم أخبرني بالعدد الذي فيه.", lambda root, ans: str(a) in ans)


def _score(by: dict, total: int, per: int) -> dict:
    # it opens with the web and code hosting too: at least half of those as well (self_exam.passed)
    return {"passed": sum(by.values()), "total": total, "outside": sum(by.get(n, 0) for n in OUTSIDE), "outside_total": per * len(OUTSIDE), "by": by}


def run(model, encode, decode, seed: int = 0, per: int = 2, generate=None, need: float = 0.0) -> dict:
    """{"passed", "total", "by": {task: passed}}. `generate(stream, n)` replaces the model in tests."""
    cfg = model.cfg
    sp = cfg.special_id
    stops = {sp("EOS"), sp("CMD_END"), sp("TOOL_END")}
    allowed = team.agent_tokens(cfg, OFFERED)
    groups = {tools.REGISTRY[n].group for n in OFFERED}

    def gen(stream: list[int], n: int) -> list[int]:
        x = torch.tensor([stream[-(cfg.max_seq - n - 1):]], dtype=torch.long)
        return model.generate(x, n, temperature=0.0, allowed=allowed, stop_id=stops).reshape(-1).tolist()

    rng = random.Random(seed)
    by: dict[str, int] = {}
    total = 0
    expected = per * len(list(tasks(random.Random(0))))
    for _ in range(per):
        for name, setup, request, check in tasks(rng):
            if need and total - sum(by.values()) > (1 - need) * expected:     # it can no longer reach `need`: stop spending the host's time
                return _score(by, expected, per)
            total += 1
            by.setdefault(name, 0)
            with tempfile.TemporaryDirectory() as td:
                rt = executors.Runtime(root=td)
                rt.delegate = team.make_delegate(model, rt, encode, decode, OFFERED - {"delegate"}, depth=0, generate=generate or gen, max_new=80)
                canned = setup if name in OUTSIDE else {}
                for path, text in ({} if canned else setup).items():
                    executors.run_tool(rt, "file_write", {"path": path, "content": text})

                def execute(kind: str, body: str):
                    parsed = tools.parse_call(body) if kind == "tool" else None
                    if parsed is None or parsed[0] not in OFFERED:
                        return False, "this tool is not offered here"
                    if parsed[0] in OUTSIDE.values():
                        return (True, canned[parsed[0]]) if parsed[0] in canned else (False, "error: not available here")
                    return executors.run_tool(rt, parsed[0], parsed[1])

                try:
                    steps, _ = agent.run_agent(cfg, generate or gen, decode, encode, [sp("USER")] + encode(request) + [sp("ASSISTANT")], execute, lambda k, b: True,
                                               max_steps=4, max_new=80, loaded=set(groups))
                    answer = next((s.text for s in reversed(steps) if s.kind == "answer"), "")
                    by[name] += int(bool(check(rt.root, answer)))
                except Exception:  # noqa: BLE001 - a task that breaks the loop is a failed task
                    pass
    return _score(by, total, per)
