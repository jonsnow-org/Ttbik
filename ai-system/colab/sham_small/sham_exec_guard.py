"""
Tool results come from tools: Sham Pro never writes a command's output, a file it «created» or a result it «got» unless a tool call in THIS turn produced it.

Live 2026-12-17 (path probe 49908958435): «شغّل الأمر echo ZX7Q-482» -> «الناتج: ZX7Q-4821» with no call (an invented, and wrong, output); «أنشئ ملفاً … واقرأه» -> «أنشأت ملفًا
… المحتوى QW9-5503» with no call. The model's server now:
  explicit_command(text)   -> the command the user named («شغّل الأمر X», «run the command X», a command in backticks with a run verb), or ''. It is run on the model's own
                              computer before the body writes anything, and the body answers from the real output.
  asks_execution(text)     -> the turn asks to run / create / read / install something on the computer.
  claims_result(text)      -> the reply states an output or a done action.
  turn_results(prompt)     -> the tools whose results are in the prompt after the last user turn.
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
    cmd = m.group("cmd").strip().strip("\x60«»\"'").strip()
    if not cmd or len(cmd) > 300 or "\n" in cmd:
        return ""
    return cmd


def asks_execution(text: str) -> bool:
    return bool(_ASK.search(text or ""))


def claims_result(text: str) -> bool:
    return bool(_CLAIM.search(text or ""))


def turn_results(prompt: str) -> set[str]:
    p = prompt or ""
    i = p.rfind("\nالمستخدم: ")
    after = p[i + 1:] if i >= 0 else (p if p.startswith("المستخدم: ") else "")
    return set(re.findall(r"نتيجة الأداة (\S+?):", after))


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
    assert exec_tool(["web_search", "computer_run"]) == "computer_run" and exec_tool(["web_search"]) == ""
    assert offers_exec(["computer_write"]) and not offers_exec(["web_search"])
    print("sham_exec_guard self-test OK")


if __name__ == "__main__":
    _selftest()
