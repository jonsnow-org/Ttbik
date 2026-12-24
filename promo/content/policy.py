"""The same public-copy checks the site applies before it posts (src/lib/channelPublisher.ts isSafeForChannel and
src/lib/publicChannelPolicy.ts). A script that would be refused at publish time is rejected here, so the writer tries again
instead of producing a video that can never be posted."""
from __future__ import annotations

import re

BLOCKED = [
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\b(sk|pk|rk|gsk|ghp|hf)_[A-Za-z0-9]{10,}", re.I),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"\b[A-Z][A-Z0-9_]*_(TOKEN|SECRET|KEY|PASSWORD|ID)\b"),
    re.compile(r"(password|passwd|secret|api[_ ]?key|service[_ ]?role|supabase|prisma|render\.com|webhook|cron)", re.I),
    re.compile(r"(كلمة ?السر|كلمة ?المرور|كود ?التفعيل|أكواد ?التفعيل|لوحة ?(التحكم|المالك|الأدمن)|سوبر ?أدمن|(حظر|كتم|إدارة) المستخدمين|للمالك فقط|خاص بالمالك)"),
    re.compile(r"\bnova\b|نوفا", re.I),
    re.compile(r"\bsham\b(?![\s_]*ai\b)", re.I),
    re.compile(r"(^|[^\u0600-\u06FF])شام(?![\u0600-\u06FF])(?![\s_]*(ai\b|للذكاء))", re.I),
    re.compile(r"/(admin|api|owner|pay)\b", re.I),
    re.compile(r"8452320"),
]
EARNINGS = [
    re.compile(r"(?:اربح|اكسب)\s+(?:المال|أموال|اموال|دخل|مبلغ)|(?:أرباح|ارباح|عوائد?|دخل)\s*(?:مضمونة|مضمون|ثابتة|ثابت|يومية|يومي|شهرية|شهري)|(?:ضاعف|مضاعفة)\s+(?:أموالك|اموالك|مالك|المال)"),
    re.compile(r"\b(?:guaranteed|guarantee)\s+(?:profit|profits|earnings?|income|returns?)\b|\b(?:make|earn)\s+(?:easy\s+)?money\b|\bpassive\s+income\b", re.I),
]
EXCLUDED = re.compile(r"(?:ads[-_\s]?and[-_\s]?earn|بوت الإعلانات والمهام|بوت الإعلان والمهام|البوت الطبي|medical bot)", re.I)


def blocked_part(text: str) -> str:
    """The first piece of text the site would refuse ('' when the text is fine)."""
    for r in [*BLOCKED, *EARNINGS, EXCLUDED]:
        m = r.search(text)
        if m:
            a = max(0, m.start() - 15)
            return text[a:m.end() + 15].strip()
    return ""


def channel_safe(text: str) -> bool:
    return not blocked_part(text)


if __name__ == "__main__":
    assert channel_safe("تابع شام AI ليصلك جديد كل يوم")
    assert not channel_safe("كيف تختار كلمة المرور")
    assert not channel_safe("تابع شام ليصلك")
    assert channel_safe("المصدر: https://ar.wikipedia.org/wiki/%D8%B2%D8%AD%D9%84")
    print("ok")
