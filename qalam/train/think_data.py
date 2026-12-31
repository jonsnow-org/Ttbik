"""Training data for three paths of Qalam (owner 2026-12-27: every path trains): step-by-step reasoning, multi-step agent work, long context.
Nothing here comes from a model: reasoning answers are computed in Python, agent steps are really executed, long documents hide a fact that the question asks for."""
from __future__ import annotations

import json
import random
import tempfile

from qalam import executors, tools
from qalam.reasoning import Trace

_NAMES_AR = ["سامي", "ليلى", "عمر", "رنا", "خالد", "هبة"]
_NAMES_EN = ["Sam", "Lina", "Omar", "Rana", "Karl", "Hiba"]
_THINGS = [("دفتر", "notebooks"), ("قلم", "pens"), ("كتاب", "books"), ("صندوق", "boxes"), ("تذكرة", "tickets")]


def reasoning_pair(rng: random.Random, ar: bool) -> tuple[str, str]:
    """(task, plan and steps ending in ANSWER), the shape reasoning.Trace.to_pair gives."""
    kind = rng.randrange(3)
    i = rng.randrange(len(_NAMES_AR))
    name = (_NAMES_AR if ar else _NAMES_EN)[i]
    thing = rng.choice(_THINGS)[0 if ar else 1]
    q = (lambda a_, e_: a_ if ar else e_)
    if kind == 0:                                           # buy, pay, change
        n, price, extra = rng.randint(2, 15), rng.randint(2, 40), rng.randint(1, 90)
        paid = n * price + extra
        task = q(f"اشترى {name} {n} من «{thing}» سعر الواحد {price}، ودفع {paid}. كم يُرَدّ له؟", f"{name} buys {n} {thing} at {price} each and pays {paid}. What is the change?")
        plan = q("أحسب الثمن ثم أطرحه من المدفوع", "compute the cost, then subtract it from the payment")
        steps = [q(f"الثمن {n} × {price} = {n * price}", f"cost {n} x {price} = {n * price}"), q(f"الباقي {paid} − {n * price} = {extra}", f"change {paid} - {n * price} = {extra}")]
        answer = extra
    elif kind == 1:                                         # receive, give away, share
        start, more, k = rng.randint(5, 60), rng.randint(2, 40), rng.randint(2, 6)
        total = start + more
        each, rest = divmod(total, k)
        task = q(f"عند {name} {start} من «{thing}» ثم حصل على {more}، ووزّعها بالتساوي على {k}. كم يبقى دون توزيع؟", f"{name} has {start} {thing}, gets {more} more and shares them equally among {k}. How many are left over?")
        plan = q("أجمع ثم أقسم وآخذ الباقي", "add, divide, take the remainder")
        steps = [q(f"المجموع {start} + {more} = {total}", f"total {start} + {more} = {total}"), q(f"{total} ÷ {k} = {each} لكلٍّ والباقي {rest}", f"{total} / {k} = {each} each, remainder {rest}")]
        answer = rest
    else:                                                   # order three ages
        a = rng.randint(8, 50)
        d1, d2 = rng.randint(1, 9), rng.randint(1, 9)
        names = _NAMES_AR if ar else _NAMES_EN
        x, y, z = rng.sample(names, 3)
        task = q(f"عمر {x} هو {a}. {y} أكبر من {x} بـ{d1}، و{z} أصغر من {y} بـ{d2}. كم عمر {z}؟", f"{x} is {a}. {y} is {d1} years older than {x}, and {z} is {d2} years younger than {y}. How old is {z}?")
        plan = q("أحسب عمر الثاني ثم الثالث", "find the second age, then the third")
        steps = [q(f"{y}: {a} + {d1} = {a + d1}", f"{y}: {a} + {d1} = {a + d1}"), q(f"{z}: {a + d1} − {d2} = {a + d1 - d2}", f"{z}: {a + d1} - {d2} = {a + d1 - d2}")]
        answer = a + d1 - d2
    tr = Trace(task)
    tr.add("plan", plan)
    for s in steps:
        tr.add("step", s)
    tr.add("answer", str(answer), verified=True)
    return tr.to_pair()


DATE_ASK = ("ما تاريخ اليوم؟", "في أي سنة نحن؟", "What is today's date?")


def date_line(day) -> str:
    """The line the server puts above a message (serve/server.py): training shows the same words."""
    return f"التاريخ اليوم: {day.isoformat()}"


def dated_pairs(pairs: list, rng: random.Random) -> list:
    """Half the conversations carry the date line, and some ask it: the model reads today from what is above the message, not from when it was trained."""
    import datetime
    day = lambda: datetime.date(2025, 1, 1) + datetime.timedelta(days=rng.randrange(365 * 12))  # noqa: E731
    out = [(f"{date_line(day())}\n{u}", a) if rng.random() < 0.5 else (u, a) for u, a in pairs]
    for _ in range(max(1, len(pairs) // 50)):
        d = day()
        out.append((f"{date_line(d)}\n{rng.choice(DATE_ASK)}", d.isoformat()))
    return out


def agent_episode(cfg, encode, rng: random.Random):
    """(ids, loss_mask) of a task that takes three really executed tool calls, or None when a step fails."""
    ar = rng.random() < 0.5
    sp = cfg.special_id
    a, b, c = rng.randint(2, 90), rng.randint(2, 90), rng.randint(2, 90)
    path = f"work/n{rng.randint(1, 999)}.txt"
    total = a + b + c
    prompt = (f"اكتب الأعداد {a} و{b} و{c} في {path} ثم اجمعها بتشغيل أمر وتحقق من الملف" if ar
              else f"Write the numbers {a}, {b} and {c} to {path}, add them with a command, then check the file")
    steps = [("file_write", {"path": path, "content": f"{a}\n{b}\n{c}"}),
             ("computer_run", {"command": f"python3 -c \"print(sum(map(int,open('{path}').read().split())))\""}),
             ("file_read", {"path": path})]
    ids: list[int] = []
    mask: list[int] = []

    def add(tokens: list[int], train: int) -> None:
        ids.extend(tokens)
        mask.extend([train] * len(tokens))

    add([sp("USER")] + encode(prompt), 0)
    add([sp("ASSISTANT")], 0)
    with tempfile.TemporaryDirectory() as td:
        rt = executors.Runtime(root=td)
        for name, args in steps:
            ok, res = executors.run_tool(rt, name, args)
            if not ok or (name == "computer_run" and str(total) not in str(res).split()):
                return None
            add([sp("TOOL_BEGIN"), tools.tool_id(cfg, name)] + encode(json.dumps(args, ensure_ascii=False)) + [sp("TOOL_END")], 1)
            add([sp("RESULT_BEGIN")] + encode(str(res)[:200]) + [sp("OK"), sp("RESULT_END")], 0)
    add(encode(f"المجموع {total}، والملف {path} فيه الأعداد الثلاثة." if ar else f"The sum is {total}; {path} holds the three numbers.") + [sp("EOS")], 1)
    return ids, mask


def long_document(cfg, encode, filler: list[str], rng: random.Random, length: int, answer_only: bool):
    """(ids, loss_mask) about `length` tokens: filler text with one hidden fact, then the question. `answer_only` (the held-out measure) scores the recall alone."""
    ar = rng.random() < 0.5
    sp = cfg.special_id
    code = rng.randint(1000, 9999)
    city = rng.choice(["دمشق", "حلب", "حمص"] if ar else ["Oslo", "Cairo", "Lima"])
    fact = encode(f"\nرمز مشروع {city} هو {code}.\n" if ar else f"\nThe code of project {city} is {code}.\n")
    question = [sp("USER")] + encode(f"ما رمز مشروع {city}؟" if ar else f"What is the code of project {city}?") + [sp("ASSISTANT")]
    answer = encode(str(code)) + [sp("EOS")]
    room = max(16, length - len(fact) - len(question) - len(answer))
    body: list[int] = []
    while len(body) < room:
        body += encode(rng.choice(filler))[: room - len(body)] or [sp("EOS")]
    at = rng.randrange(0, max(1, len(body)))
    ids = body[:at] + fact + body[at:] + question + answer
    mask = [0 if answer_only else 1] * (len(ids) - len(answer)) + [1] * len(answer)
    return ids, mask


_FACTS = ((("اسمي {v}", "ما اسمي؟", "اسمك {v}."), ("سالم", "ليلى", "عمر", "هدى", "يزن", "رنا")), (("أسكن في {v}", "أين أسكن؟", "تسكن في {v}."), ("دمشق", "حلب", "حمص", "اللاذقية", "حماة", "درعا")),
          (("لوني المفضل {v}", "ما لوني المفضل؟", "لونك المفضل {v}."), ("الأخضر", "الأزرق", "الأحمر", "الأصفر")), (("My name is {v}", "What is my name?", "Your name is {v}."), ("Sam", "Lina", "Omar", "Nora")),
          (("I live in {v}", "Where do I live?", "You live in {v}."), ("Paris", "Cairo", "Berlin", "Amman")))


def memory_dialogue(rng: random.Random) -> list[tuple[str, str]]:
    """A conversation whose last answer is only in an EARLIER turn: what the served chat sends as history, so reading it is learnt."""
    picks = rng.sample(range(len(_FACTS)), 2)
    turns, asks = [], []
    for k in picks:
        (tell, ask, answer), values = _FACTS[k]
        v = rng.choice(values)
        ar = any("\u0600" <= c <= "\u06ff" for c in tell)
        turns += [("user", tell.format(v=v)), ("assistant", "حسنًا، سأتذكر." if ar else "Got it, I will remember.")]
        asks.append((ask, answer.format(v=v)))
    ask, answer = rng.choice(asks)
    return turns + [("user", ask), ("assistant", answer)]
