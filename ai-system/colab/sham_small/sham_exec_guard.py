"""
Tool results come from tools: Sham Pro never writes a command's output, a file it «created» or a result it «got» unless a tool call in THIS turn produced it.

Live 2026-12-17 (path probe 49908958435): «شغّل الأمر echo ZX7Q-482» -> «الناتج: ZX7Q-4821» with no call (an invented, and wrong, output); «أنشئ ملفاً … واقرأه» -> «أنشأت ملفًا
… المحتوى QW9-5503» with no call. The model's server now:
  explicit_command(text)   -> the command the user named («شغّل الأمر X», «run the command X», a command in backticks with a run verb), or ''. It is run on the model's own
                              computer before the body writes anything, and the body answers from the real output.
  asks_execution(text)     -> the turn asks to run / create / read / install something on the computer.
  claims_result(text)      -> the reply states an output or a done action.
  turn_results(prompt)     -> the tools whose results are in the prompt after the user's last turn (engine notes are not user turns).
  run_output / answer_from_output -> a named command's reply is written from its real output, with no body call.
Offline self-test: python sham_exec_guard.py
"""
from __future__ import annotations

import re

_VERB = r"(?:شغّ?ل|شغل|نفّ?ذ|نفذ|اجرِ?|أجرِ?|run|execute|exec)"
_CMD_WORD = r"(?:الأمر|الامر|أمر|امر|الأوامر|الاوامر|the\s+command|command)"
_EXPLICIT = re.compile(_VERB + r"\s+(?:لي\s+|لنا\s+)?" + _CMD_WORD + r"\s*[:：]?\s*(?P<q>[" + "\x60" + r"«\"'])?(?P<cmd>.+?)(?(q)[" + "\x60" + r"»\"']|)\s*"
                       r"(?:\s(?:على|في)\s+(?:حاسوبك|الحاسوب|جهازك|الطرفية|الترمنال|سطر\s+الأوامر)|\s(?:on|in)\s+(?:your|the)\s+(?:computer|terminal|shell)|[.؟?!،,]?\s*$)", re.I | re.S)
_TICKS = re.compile(_VERB + r"[^" + "\x60" + r"\n]{0,40}" + "\x60" + r"(?P<cmd>[^" + "\x60" + r"\n]{1,300})" + "\x60", re.I)
_ASK = re.compile(_VERB + r"|أنشئ|انشئ|اكتب\s+(?:ملف|ملفا|ملفاً)|اقرأ\s+(?:الملف|ملف)|ثبّ?ت|ثبت|احذف\s+(?:الملف|ملف)|اعرض\s+(?:الملفات|محتوى|المجلد)|"
                  r"\b(?:install|create\s+a\s+file|write\s+a\s+file|read\s+the\s+file|list\s+the\s+files)\b|حاسوبك|الطرفية|terminal|shell|bash", re.I)
_CLAIM = re.compile(r"الناتج|النتيجة\s*[:：]|المخرجات|الخرج|المحتوى\s*[:：]|أنشأت|انشأت|نفّ?ذت|شغّ?لت|ثبّ?ت(?:ُ)?\s|قرأت|حذفت|كتبت\s+(?:الملف|ملف)|"
                    r"\b(?:output|result)\s*[:：]|\b(?:i\s+ran|i\s+executed|i\s+created|i\s+installed|created\s+the\s+file)\b", re.I)
EXEC_TOOLS = ("computer_run", "sandbox_exec")
_EXEC_LIKE = re.compile(r"^(?:computer_|sandbox_|browser$|desktop$)")


def explicit_command(text: str) -> str:
    t = (text or "").strip()
    m = _TICKS.search(t) or _EXPLICIT.search(t)
    if not m:
        return ""
    cmd = _unwrap(m.group("cmd"))
    if not cmd or len(cmd) > 300 or "\n" in cmd:
        return ""
    return cmd


def _unwrap(cmd: str) -> str:
    """The command without the quotes the user wrapped it in. A quote that belongs to the command stays: live 2026-12-17 (matrix T1) «echo X && python3 -c 'print(6*7)'»
    lost its closing «'» and bash failed with exit code 2. Only a wrapping pair, guillemets, or a quote left unbalanced at one end are removed."""
    c = (cmd or "").strip().strip("«»").strip()
    for _ in range(2):
        for q in ("\x60", '"', "'"):
            if len(c) >= 2 and c[0] == q and c[-1] == q and c[1:-1].count(q) % 2 == 0:
                c = c[1:-1].strip()
    for q in ("\x60", '"', "'"):
        if c.count(q) % 2 == 1:
            if c.endswith(q):
                c = c[:-1].rstrip()
            elif c.startswith(q):
                c = c[1:].lstrip()
    return c


def asks_execution(text: str) -> bool:
    return bool(_ASK.search(text or ""))


def claims_result(text: str) -> bool:
    return bool(_CLAIM.search(text or ""))


def user_start(prompt: str) -> int:
    """Where the user's own last turn starts in the app's agent prompt, or -1. The engine's notes are written as user lines too («المستخدم: [تصحيح من المحرك] …»,
    live 2026-12-17 mission 49934847133: the guard took that note for the request); they are skipped."""
    p = prompt or ""
    for m in reversed(list(re.finditer(r"(?:^|\n)المستخدم: ", p))):
        s = m.start() + (1 if p[m.start()] == "\n" else 0)
        if not p.startswith("المستخدم: [", s):
            return s
    return -1


def turn_results(prompt: str) -> set[str]:
    p = prompt or ""
    i = user_start(p)
    return set(re.findall(r"نتيجة الأداة (\S+?):", p[i:])) if i >= 0 else set()


def run_output(prompt: str, tool: str) -> str | None:
    """The newest result of tool in this turn, as the app put it in the prompt, or None."""
    p = prompt or ""
    i = user_start(p)
    if i < 0:
        return None
    k = p.rfind(f"نتيجة الأداة {tool}:", i)
    if k < 0:
        return None
    rest = p[k + len(f"نتيجة الأداة {tool}:"):]
    cut = min([j for j in (rest.find(x) for x in ("\nشام:", "\nالمستخدم: ", "\nنتيجة الأداة ")) if j >= 0] or [len(rest)])
    return rest[:cut].strip()


def answer_from_output(cmd: str, out: str) -> str:
    """The reply to a command the user named, written from the tool's real output only (no body call, so nothing can be invented)."""
    out = (out or "").strip()
    if re.match(r"error", out, re.I):
        return f"لم ينجح تنفيذ الأمر \x60{cmd}\x60 على حاسوبي. رسالة الأداة كما هي:\n\x60\x60\x60\n{out[:3000]}\n\x60\x60\x60"
    m = re.match(r"exit code (-?\d+)\s*(.*)", out, re.S | re.I)
    code, text = (m.group(1), m.group(2).strip()) if m else ("", out)
    head = f"نفّذتُ الأمر \x60{cmd}\x60 على حاسوبي" + (f" (رمز الخروج {code})" if code else "") + "، وهذا ناتجه الحقيقي:"
    return f"{head}\n\x60\x60\x60\n{text[:3000] or '(لا ناتج)'}\n\x60\x60\x60"


def exec_tool(active_names) -> str:
    return next((n for n in EXEC_TOOLS if n in (active_names or ())), "")


def offers_exec(active_names) -> bool:
    return any(_EXEC_LIKE.match(n or "") for n in (active_names or ()))


def _selftest() -> None:
    assert explicit_command("شغّل الأمر echo ZX7Q-482") == "echo ZX7Q-482"
    assert explicit_command("شغل الامر \x60ls -la /tmp\x60 على حاسوبك") == "ls -la /tmp"
    assert explicit_command("نفّذ الأمر: python3 --version") == "python3 --version"
    assert explicit_command("run the command uname -a on your computer") == "uname -a"
    assert explicit_command("شغّل \x60date\x60") == "date"
    assert explicit_command("شغّل الموسيقى") == "" and explicit_command("ما الأمر؟") == ""
    assert asks_execution("أنشئ على حاسوبك ملفاً باسم note.txt") and asks_execution("شغّل الأمر ls")
    assert not asks_execution("ما عاصمة فرنسا؟") and not asks_execution("ما الفرق بين الطقس والمناخ؟")
    assert claims_result("الناتج: ZX7Q-4821") and claims_result("- أنشأت ملفًا باسم note.txt") and not claims_result("باريس هي عاصمة فرنسا")
    p = "- computer_run(command) — x\n\nالمستخدم: شغّل الأمر echo A\nشام: <tool_call>{}</tool_call>\nنتيجة الأداة computer_run:\nA\nشام:"
    assert turn_results(p) == {"computer_run"}
    assert turn_results("المستخدم: قديم\nنتيجة الأداة computer_run:\nx\nالمستخدم: جديد\nشام:") == set()
    note = "المستخدم: شغّل الأمر echo A\nشام: <tool_call>{}</tool_call>\nنتيجة الأداة computer_run:\nexit code 0\nA\nالمستخدم: [تصحيح من المحرك] نفّذتَ هذا الاستدعاء نفسه\nشام:"
    assert turn_results(note) == {"computer_run"} and run_output(note, "computer_run") == "exit code 0\nA"
    assert "A" in answer_from_output("echo A", "exit code 0\nA") and "رمز الخروج 0" in answer_from_output("echo A", "exit code 0 A")
    assert run_output("المستخدم: شغّل الأمر ls\nشام:", "computer_run") is None
    assert exec_tool(["web_search", "computer_run"]) == "computer_run" and exec_tool(["web_search"]) == ""
    assert offers_exec(["computer_write"]) and not offers_exec(["web_search"])
    print("sham_exec_guard self-test OK")


if __name__ == "__main__":
    _selftest()
