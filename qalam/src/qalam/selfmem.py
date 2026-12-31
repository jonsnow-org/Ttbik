"""What Qalam keeps of its own life, in its own code (owner 2026-12-31: every ability lives in the model, wherever it is hosted; a bot or an app only carries messages).

Three stores in one folder beside its server: lessons its owner teaches from a picture or a sound, public web pages it read, and how its past tasks went.
The training round collects the first two over the server's GET /learned. No other model reads or writes here.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
from pathlib import Path

PUBLIC_TOOLS = ("web_search", "fetch_page", "deep_research")      # public web only: never chats, files, mail or repositories (the weights are published)
MAX_B64 = 1_500_000
KEEP = {"lessons": 200, "reading": 2000, "tasks": 300, "turns": 4000}
_PRIVATE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|https?://\S+|\b(?:sk|ghp|gho|github_pat|hf)[-_][\w-]{12,}|\+?\d[\d ()-]{8,}\d")
_SECRET_TALK = re.compile(r"كلمة\s*(ال)?(سر|مرور)|كلمه\s*(ال)?(سر|مرور)|الرقم\s*السري|الرمز\s*السري|رمز\s*(الدخول|التحقق)|pass\s?(word|wd|code|phrase)|\bpwd\b|\bpin\b|\btoken\b|"
                          r"api[ _-]?key|secret|seed phrase|private key|توكن|\b(sk|ghp|gho|github_pat|hf)[-_][\w-]{8,}|\b\d{8,10}:[\w-]{30,}", re.I)
_TEACH = re.compile(r"^/(?:علّم|علم|teach)(?:@\w+)?\s+(?:(?:قلم|qalam)\s+)?([\s\S]+)$")
LESSON_PREFIX = "خبرة سابقة في طلب مشابه"


def lesson_of(text: str) -> str | None:
    """«/علّم وصف» -> the owner's words for what was sent; anything else is an ordinary message."""
    m = _TEACH.match(str(text or "").strip())
    cap = " ".join(m.group(1).split())[:300] if m else ""
    return cap if len(cap) >= 4 else None


def _words(t: str) -> set[str]:
    t = re.sub("[أإآ]", "ا", str(t).lower()).replace("ة", "ه").replace("ى", "ي")
    return set(re.findall(r"[\w./-]{3,}", t))


class SelfMemory:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.lock = threading.Lock()

    def _rows(self, name: str) -> list[dict]:
        try:
            return json.loads((self.folder / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _add(self, name: str, row: dict, keep: int | None = None) -> bool:
        with self.lock:
            rows = self._rows(name)
            if row.get("key") and any(r.get("key") == row["key"] for r in rows):
                return False
            rows = (rows + [row])[-(keep or KEEP[name]):]
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / f"{name}.json.part"
            tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.folder / f"{name}.json")
            return True

    def keep_lesson(self, kind: str, data: str, caption: str) -> bool:
        data = str(data).split(",")[-1]
        if kind not in ("image", "audio") or not data or len(data) > MAX_B64:
            return False
        try:
            base64.b64decode(data, validate=True)
        except ValueError:
            return False
        key = hashlib.sha256(f"{kind}:{caption}:{data}".encode()).hexdigest()
        self._add("lessons", {"key": key, "kind": kind, "b64": data, "caption": caption})
        return True

    def keep_reading(self, tool: str, result: str) -> bool:
        if tool not in PUBLIC_TOOLS or str(result).lstrip().lower().startswith("error"):
            return False
        text = _PRIVATE.sub(" ", str(result))[:8000].strip()
        if len(text) < 200:
            return False
        return self._add("reading", {"key": hashlib.sha256(text.encode()).hexdigest(), "text": text})

    def keep_task(self, user: str, request: str, used: list[str], failed: list[str], ok: bool) -> None:
        if user and used:
            self._add("tasks", {"user": user, "request": str(request)[:600], "used": used[:8], "failed": failed[:8], "ok": bool(ok), "at": time.time()},
                      keep=KEEP["tasks"] * 10)

    def lesson_line(self, user: str, request: str) -> str:
        """One line about the most similar finished task of this user, in the words its training shows; "" when none is close."""
        x = _words(request)
        if not user or not x:
            return ""
        best, score = None, 0.34
        for r in self._rows("tasks"):
            y = _words(r.get("request", ""))
            if r.get("user") != user or not y:
                continue
            s = len(x & y) / len(x | y)
            if s >= score:                                     # the newest of equally similar ones
                best, score = r, s
        if not best:
            return ""
        failed = list(dict.fromkeys(best["failed"]))[:3]
        worked = [t for t in dict.fromkeys(best["used"]) if t not in failed][:4]
        if best["ok"] and worked:
            return f"{LESSON_PREFIX}: نجحت الأدوات {'، '.join(worked)}." + (f" وفشلت {'، '.join(failed)}." if failed else "")
        tried = failed or worked
        return f"{LESSON_PREFIX}: لم تنجح {'، '.join(tried)}، فجرّب طريقة أخرى." if tried else ""

    def keep_turn(self, user: str, q: str, a: str) -> None:
        if user and str(a).strip():
            self._add("turns", {"user": user, "q": str(q)[:2000], "a": str(a)[:2000]})

    def history(self, user: str, limit: int = 6) -> list[dict]:
        """This user's last turns, for a caller that carries none of its own (an app, a terminal)."""
        return [{"q": r["q"], "a": r["a"]} for r in self._rows("turns") if user and r.get("user") == user][-limit:]

    def forget(self, user: str) -> int:
        """Everything kept about one user: their turns and how their tasks went."""
        gone = 0
        with self.lock:
            for name in ("turns", "tasks"):
                rows = self._rows(name)
                left = [r for r in rows if r.get("user") != user]
                if len(left) != len(rows):
                    gone += len(rows) - len(left)
                    tmp = self.folder / f"{name}.json.part"
                    tmp.write_text(json.dumps(left, ensure_ascii=False), encoding="utf-8")
                    tmp.replace(self.folder / f"{name}.json")
        return gone

    def user_words(self) -> list[str]:
        """The people's own words from the kept turns, for training (owner 01-01): never the model's answers; a message that speaks of a password or a key is left out,
        and addresses and numbers are removed. «forget» removes a person's turns, so also their words from here."""
        out = []
        for r in self._rows("turns"):
            q = str(r.get("q", ""))
            if _SECRET_TALK.search(q):
                continue
            q = _PRIVATE.sub(" ", q).strip()
            if len(q) >= 40:
                out.append(q)
        return list(dict.fromkeys(out))

    def export(self) -> dict:
        return {"texts": [r["text"] for r in self._rows("reading")] + self.user_words(), "lessons": [{k: r[k] for k in ("kind", "b64", "caption")} for r in self._rows("lessons")]}
