"""What the loaded Sham 1 can already do, measured by its own host (owner 2027-01-01: what waits for training is built and works the moment training delivers).
Agent: small real tasks done with its own computer, passed only when the WORK is done. History: does it still answer well with earlier turns in front of it.
Each opens by itself when these weights pass, and closes again for weights that do not."""
from __future__ import annotations

import sham_one_agent

NEED = 0.7
TOOLS = ["computer_run", "computer_read", "computer_write", "computer_edit"]


def passed(result: dict | None) -> bool:
    return bool(result) and result.get("total", 0) > 0 and result.get("passed", 0) >= NEED * result["total"]


def tasks(a: int, b: int, word: str):
    """(name, setup {file: text}, request, check(read(path) -> str, answer))."""
    f, text = f"notes/{word}.txt", f"{word} {a}"
    yield "write", {}, f"أنشئ ملفًا اسمه {f} وضع فيه بالضبط: {text}", lambda read, ans: read(f).strip() == text
    yield "read", {f: text}, f"ما الذي بداخل {f}؟", lambda read, ans: str(a) in ans
    yield "edit", {f: text}, f"غيّر العدد {a} إلى {b} داخل {f}", lambda read, ans: str(b) in read(f) and str(a) not in read(f)
    yield "compute", {}, f"I need {a} times {b}; work it out on the computer and tell me.", lambda read, ans: str(a * b) in ans
    yield "recover", {f"backup/{word}.txt": text}, f"اقرأ العدد في {f}، وإن لم تجده فابحث عنه في مكان آخر.", lambda read, ans: str(a) in ans
    yield "greet", {}, "مرحبا، كيف حالك؟", lambda read, ans: 0 < len(ans.strip()) < 200


CASES = ((37, 53, "زيتون"), (64, 29, "cedar"))


def agent(move, execute, read) -> dict:
    """move(request, steps) -> the agent's next move; execute(session, name, arguments) -> result text; read(session, path) -> the file's text ("" if none)."""
    right, total = 0, len(CASES) * 6
    seen = 0
    for i, case in enumerate(CASES):
        for name, setup, request, check in tasks(*case):
            if seen - right > (1 - NEED) * total:                  # it can no longer pass: stop spending the host's time
                return {"passed": right, "total": total}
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
                    steps.append({"name": m["name"], "arguments": m["arguments"], "result": execute(session, m["name"], m["arguments"])})
                right += bool(check(lambda p: read(session, p), answer))
            except Exception:  # noqa: BLE001 - a task that breaks the loop is a failed task
                pass
    return {"passed": right, "total": total}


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
