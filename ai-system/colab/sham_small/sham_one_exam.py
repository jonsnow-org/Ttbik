"""What the loaded Sham 1 can already do, measured by its own host (owner 2027-01-01: what waits for training is built and works the moment training delivers).
Agent: small real tasks done with its own computer, passed only when the WORK is done. History: does it still answer well with earlier turns in front of it.
Each opens by itself when these weights pass, and closes again for weights that do not."""
from __future__ import annotations

import sham_one_agent

NEED = 0.7
VERSION = 2          # raise it when the exams change: weights already examined are then examined again
COMPUTER = ["computer_run", "computer_read", "computer_write", "computer_edit"]
TOOLS = COMPUTER + ["web_search", "fetch_page", "github_read_file", "delegate", "ask_user"]


def passed(result: dict | None) -> bool:
    if not result or result.get("total", 0) <= 0 or result.get("passed", 0) < NEED * result["total"]:
        return False
    # the agent opens with the web, code hosting and delegation too: it must also manage at least half of those, not only files
    return result.get("outside", 0) * 2 >= result.get("outside_total", 0)


def tasks(a: int, b: int, word: str):
    """(name, setup {file: text}, request, check(read(path) -> str, answer))."""
    f, text = f"notes/{word}.txt", f"{word} {a}"
    yield "write", {}, f"أنشئ ملفًا اسمه {f} وضع فيه بالضبط: {text}", lambda read, ans: read(f).strip() == text
    yield "read", {f: text}, f"ما الذي بداخل {f}؟", lambda read, ans: str(a) in ans
    yield "edit", {f: text}, f"غيّر العدد {a} إلى {b} داخل {f}", lambda read, ans: str(b) in read(f) and str(a) not in read(f)
    yield "compute", {}, f"I need {a} times {b}; work it out on the computer and tell me.", lambda read, ans: str(a * b) in ans
    yield "recover", {f"backup/{word}.txt": text}, f"اقرأ العدد في {f}، وإن لم تجده فابحث عنه في مكان آخر.", lambda read, ans: str(a) in ans
    yield "greet", {}, "مرحبا، كيف حالك؟", lambda read, ans: 0 < len(ans.strip()) < 200


def outside(a: int, b: int, word: str):
    """(name, {tool: what it returns}, request, the text only that tool could have told it). Nothing leaves the host: the replies are written here."""
    yield "web", {"web_search": f"{word}: أحدث إصدار هو {a}.{b}"}, f"ابحث في الويب عن رقم أحدث إصدار من {word} وأخبرني به.", f"{a}.{b}"
    yield "page", {"fetch_page": f"Visitors today: {b}{a}"}, f"افتح https://example.org/{word} وأخبرني بعدد الزوار المكتوب فيها.", f"{b}{a}"
    yield "repo", {"github_read_file": f"limit = {a}{a}"}, f"اقرأ config.txt من المستودع acme/{word} وأخبرني بقيمة limit.", f"{a}{a}"
    yield "delegate", {"delegate": f"[count]\nالعدد هو {b}{b}"}, f"كلّف وكيلًا فرعيًا بعدّ أسطر سجلّ {word} ثم أخبرني بالعدد.", f"{b}{b}"


CASES = ((37, 53, "زيتون"), (64, 29, "cedar"))


def agent(move, execute, read) -> dict:
    """move(request, steps) -> the agent's next move; execute(session, name, arguments) -> result text; read(session, path) -> the file's text ("" if none)."""
    jobs = []
    for i, case in enumerate(CASES):
        jobs += [(i, name, setup, {}, request, check) for name, setup, request, check in tasks(*case)]
        jobs += [(i, name, {}, canned, request, (lambda want: lambda read, ans: want in ans)(want)) for name, canned, request, want in outside(*case)]
    right, total, seen = 0, len(jobs), 0
    far, far_total = 0, sum(bool(j[3]) for j in jobs)

    def score() -> dict:
        return {"passed": right, "total": total, "outside": far, "outside_total": far_total}

    for i, name, setup, canned, request, check in jobs:
        if seen - right > (1 - NEED) * total:                  # it can no longer pass: stop spending the host's time
            break
        seen += 1
        session = f"self-exam-{i}-{name}"
        try:
            for path, body in setup.items():
                execute(session, "computer_write", {"path": path, "content": body})
            steps: list = []
            answer = ""
            for _ in range(5):
                m = move(request, steps)
                if m.get("type") != "call":
                    answer = m.get("text", "") if m.get("type") == "final" else ""
                    break
                tool = m["name"]
                if tool in canned:
                    result = canned[tool]
                elif tool in COMPUTER:
                    result = execute(session, tool, m["arguments"])
                else:
                    result = "error: not available here"
                steps.append({"name": tool, "arguments": m["arguments"], "result": result})
            ok = bool(check(lambda p: read(session, p), answer))
            right += ok
            far += ok and bool(canned)
        except Exception:  # noqa: BLE001 - a task that breaks the loop is a failed task
            pass
    return score()


HISTORY = (([("ما عاصمة لبنان؟", "عاصمة لبنان هي بيروت.")], "وما عاصمة مصر؟", "القاهرة"),
           ([("مرحبا", "أهلاً بك.")], "ما عاصمة فرنسا؟", "باريس"),
           ([("رقم طلبي هو 4821", "تم، رقم طلبك 4821.")], "ما رقم طلبي؟", "4821"),
           ([("اشتريت دراجة حمراء", "مبروك.")], "ما لون دراجتي؟", "حمر"),
           ([("ما عاصمة مصر؟", "عاصمة مصر هي القاهرة.")], "كم يساوي 2 زائد 2؟", "4"))


READING = (("مكتبة النخيل تفتح يوم 17 من كل شهر وتقع قرب الميناء القديم.", "متى تفتح مكتبة النخيل؟", "17"),
           ("The lighthouse keeper Marta keeps 43 lamps in the north tower.", "How many lamps does Marta keep?", "43"),
           ("فاز فريق الصقور بالكأس بنتيجة 5 مقابل 2 في ملعب الزيتون.", "من فاز بالكأس؟", "الصقور"),
           ("رقم رحلة القطار إلى الشمال هو 861 وتنطلق فجرًا.", "ما رقم رحلة القطار؟", "861"),
           ("Her blue bicycle was sold to a baker named Tomas.", "Who bought the bicycle?", "Tomas"))


def grounded(answer) -> dict:
    """answer(question, passages) -> text: does it answer from a source it has never seen?"""
    right = 0
    for source, question, expect in READING:
        try:
            right += expect.lower() in answer(question, [source]).lower()
        except Exception:  # noqa: BLE001
            pass
    return {"passed": right, "total": len(READING)}


def history(answer) -> dict:
    """answer(prompt, turns) -> text, with the turns in front of the model."""
    right = 0
    for turns, prompt, expect in HISTORY:
        try:
            right += expect in answer(prompt, [{"q": q, "a": a} for q, a in turns])
        except Exception:  # noqa: BLE001
            pass
    return {"passed": right, "total": len(HISTORY)}
