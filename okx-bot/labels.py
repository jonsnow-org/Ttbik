"""Readable Arabic / English for the internal codes the engine stores (reasons, instruments, log details).

The ledger and the audit log keep the raw codes (the engine parses some of them); only what a user reads is translated.
"""
from __future__ import annotations

import re

from i18n import TXT

_EXACT = {   # code: (Arabic, English)
    "residual momentum rank": ("ترتيب الزخم المتبقي الأسبوعي", "weekly residual momentum ranking"),
    "residual momentum rebalance": ("خرج من ترتيب الزخم المتبقي", "dropped in the weekly residual momentum ranking"),
    "lead trader closed": ("أغلقها المتداول المنسوخ", "the copied trader closed it"),
    "time stop": ("انتهت مدة الصفقة", "maximum holding time reached"),
    "kill switch": ("حد الخسارة العام", "account loss limit"),
    "grid stop": ("وقف الشبكة", "grid stop"),
    "grid stopped (exchange)": ("أوقفت المنصة الشبكة", "grid stopped by the exchange"),
    "grid time stop": ("انتهت مدة الشبكة", "grid time limit reached"),
    "closed by exchange protection": ("وقف الخسارة أو الهدف على المنصة", "stop-loss or target on the exchange"),
    "closed on exchange": ("أُغلقت على المنصة", "closed on the exchange"),
    "closed on OKX; settlement not found": ("أُغلقت على المنصة دون سجل تسوية", "closed on OKX, no settlement record"),
    "closed by user": ("أغلقتَها أنت", "you closed it"),
    "OKX liquidation/ADL": ("تصفية من المنصة", "liquidated by the exchange"),
    "1H 120-bar breakout": ("اختراق نطاق 5 أيام على شموع الساعة", "5-day range breakout on hourly bars"),
    "daily indicator consensus": ("إجماع المؤشرات اليومية", "daily indicator consensus"),
    "signal card": ("بطاقة المؤشرات العامة", "general indicator card"),
    "20-day closing high on 2x average volume": ("أعلى إغلاق في 20 يوماً بحجم مضاعف", "20-day closing high on double volume"),
    "min_contract_too_risky": ("أصغر أمر يتجاوز المخاطرة المسموحة", "smallest order exceeds the allowed risk"),
    "min_contract_too_big": ("أصغر أمر أكبر من المتاح", "smallest order exceeds what is available"),
    "correlated_exposure": ("صفقات مشابهة كثيرة مفتوحة", "too many similar positions open"),
    "portfolio risk budget exhausted": ("اكتملت المخاطرة المسموحة للمحفظة", "portfolio risk budget used up"),
}
_PATTERNS = (   # regex, (Arabic, English)
    (r"token unlock window ended", ("انتهت فترة فك التجميد", "unlock window ended")),
    (r"token unlock", ("قبل فك تجميد كبير", "ahead of a large unlock")),
    (r"copy:.*", ("نسخ متداول محترف", "copying a lead trader")),
    (r"trailing stop .*", ("الوقف المتحرك", "trailing stop")),
    (r"momentum turned .*", ("انعكس الزخم", "momentum reversed")),
    (r"close below EMA10", ("إغلاق تحت المتوسط", "close below the average")),
    (r"still losing after (\d+) days", ("خاسرة بعد {0} يوماً", "still losing after {0} days")),
    (r"close (below|above) the (\d+)-day (low|high)", ("خروج قناة {1} يوماً", "{1}-day channel exit")),
    (r"(downtrend: )?close \S+ (above|below) the (\d+)-day (high|low).*", ("اختراق {2} يوماً", "{2}-day breakout")),
    (r".*-bar momentum (up|down).*", ("زخم 4 ساعات", "4-hour momentum")),
    (r"close \S+ above the (\d+)-bar \(4H\) high.*", ("اختراق {0} شمعة على 4 ساعات", "{0}-bar 4H breakout")),
)
_WORDS = {"long": ("شراء", "long"), "short": ("بيع", "short")}


def coin(inst: str) -> str:
    return str(inst).split("-")[0]


def method(L: str, sid: str | None) -> str:
    return TXT[L].get("name_" + str(sid), str(sid or "-"))


def reason(L: str, code: str) -> str:
    i, text = 0 if L == "ar" else 1, str(code or "")
    if text.startswith("card:"):
        return ("إشارة اخترتَها: " if i == 0 else "signal you chose: ") + method(L, text[5:])
    if text in _EXACT:
        return _EXACT[text][i]
    for pattern, out in _PATTERNS:
        m = re.fullmatch(pattern, text)
        if m:
            return out[i].format(*m.groups())
    return text


def detail(L: str, text: str) -> str:
    """One audit-log detail line made readable: instruments, sides, profit and reason codes."""
    out, i = str(text or ""), 0 if L == "ar" else 1
    out = re.sub(r"-USDT(-SWAP)?", "", out)
    out = re.sub(r"pnl=(-?\d+(?:\.\d+)?)", lambda m: f"{float(m.group(1)):+.2f} USDT", out)
    for code, names in _EXACT.items():
        out = out.replace(code, names[i])
    out = re.sub(r"copy:\S+", _PATTERNS[0][1][i], out)
    return re.sub(r"\b(long|short)\b", lambda m: _WORDS[m.group(1)][i], out)
