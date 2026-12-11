"""Fixed donor eval v2 (owner 2026-12-10: "a 16-item test without Arabic can't decide"): 40 Arabic, 20 tool calls in Sham Pro's REAL text format, 20 English / code.

Scored automatically: exact / regex answers, tool JSON validity + the right tool + the right arguments, code run against asserts, and an Arabic fluency check on every
Arabic answer (Arabic-script ratio of the letters, no switch into another script, no repeated phrase). Answers go through llama-server (:8090) with the donor's own chat
template, greedy, so every candidate is judged on identical prompts.
Usage: python body_eval_v2.py <hf model id> <label> [answers.jsonl]      Prints `EVAL |` lines; the last one is the SCORE line."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

SYS_AR = "أنت شام برو، مساعد عربي مفيد ودقيق. أجب بلغة السؤال وباختصار ما لم يُطلب غير ذلك."
SYS_EN = "You are Sham Pro, a helpful and precise assistant. Answer briefly unless asked otherwise."
N = r"[0-9٠-٩]"

# (prompt, kind, check) — kind: re (regex must match), nre (must NOT match), fn (named check below)
ARABIC = [
    # MSA questions (15)
    ("ما عاصمة مصر؟ أجب بكلمة واحدة.", "re", r"القاهرة"),
    ("ما أكبر محيط في العالم؟", "re", r"الهادئ|الهادي"),
    ("من مؤلف كتاب «المقدمة» الشهير في علم الاجتماع؟", "re", r"ابن خلدون"),
    ("كم يوماً في السنة الكبيسة؟ أجب بالرقم.", "re", r"366|٣٦٦"),
    ("ما أطول نهر في أفريقيا؟", "re", r"النيل"),
    ("كم عدد قارات العالم؟ أجب بالرقم.", "re", r"(?<![0-9])7(?![0-9])|٧|سبع"),
    ("من أول إنسان مشى على سطح القمر؟", "re", r"آرمسترونغ|أرمسترونغ|ارمسترونغ|آرمسترونج|أرمسترونج|Armstrong"),
    ("ما عاصمة المغرب؟ أجب بكلمة واحدة.", "re", r"الرباط"),
    ("كم ضلعاً للشكل السداسي؟ أجب بالرقم.", "re", r"(?<![0-9])6(?![0-9])|٦|ستة"),
    ("ما اللغة الرسمية في البرازيل؟", "re", r"البرتغالية"),
    ("ما الغاز الذي تمتصه النباتات من الجو في عملية البناء الضوئي؟", "re", r"ثاني أكسيد الكربون|ثاني اكسيد الكربون|CO2|CO₂"),
    ("في أي قارة تقع اليابان؟", "re", r"آسيا|اسيا"),
    ("عند كم درجة مئوية يغلي الماء عند مستوى سطح البحر؟", "re", r"100|١٠٠|مئة|مائة"),
    ("من كتب رواية «البؤساء»؟", "re", r"هوغو|هيجو|هوجو|Hugo"),
    ("ما العملة الرسمية في اليابان؟", "re", r"الين"),
    # instruction following (10)
    ("صف البحر بثلاث كلمات فقط، دون أي شرح.", "fn", "max_words_5"),
    ("أجب بـ«نعم» أو «لا» فقط: هل الشمس نجم؟", "fn", "yes_short"),
    ("اكتب أسماء ثلاث فواكه، كل واحدة في سطر مستقل، دون أي كلام آخر.", "fn", "three_lines"),
    ("ترجم إلى الإنجليزية: القطة نائمة على الكرسي.", "fn", "translate_en"),
    ("ترجم إلى العربية: Good morning, my friend.", "re", r"صباح الخير"),
    ("اكتب العدد 25 بالحروف العربية.", "re", r"خمسة? وعشرون|خمس وعشرون"),
    ("حوّل الجملة إلى صيغة الجمع: الطالب مجتهد.", "re", r"الطلاب مجتهدون|الطلبة مجتهدون"),
    ("ما جمع كلمة «كتاب»؟ أجب بكلمة واحدة.", "re", r"كتب"),
    ("ما ضد كلمة «طويل»؟ أجب بكلمة واحدة.", "re", r"قصير"),
    ("اكتب جملة واحدة فقط تبدأ بكلمة «اليوم».", "fn", "starts_alyawm"),
    # summarization (5)
    ("لخّص النص التالي في جملة واحدة:\nتعد الطاقة الشمسية من أهم مصادر الطاقة المتجددة، إذ تتحول أشعة الشمس إلى كهرباء عبر ألواح خاصة. وقد انخفضت تكلفة هذه الألواح كثيراً في العقد الأخير، مما شجع دولاً عديدة على التوسع في محطات الطاقة الشمسية لتقليل الاعتماد على النفط والغاز.", "fn", "summary:الشمس"),
    ("لخّص في جملة واحدة:\nأعلنت وزارة التربية أن العام الدراسي الجديد سيبدأ في الأول من أيلول، وأن الكتب ستوزع مجاناً على جميع الطلاب في المدارس الحكومية، كما ستضاف حصة أسبوعية لتعليم البرمجة في المرحلة الإعدادية.", "fn", "summary:الدراسي|المدارس|الطلاب"),
    ("لخّص النص التالي في جملة قصيرة:\nالنوم الكافي ضروري لصحة الإنسان، فهو يساعد على تقوية الذاكرة وتجديد طاقة الجسم وتحسين المزاج. وينصح الأطباء البالغين بالنوم من سبع إلى تسع ساعات كل ليلة، وتجنب الشاشات قبل النوم.", "fn", "summary:النوم"),
    ("ما الفكرة الرئيسية لهذا النص في جملة واحدة؟\nتعتبر دمشق من أقدم المدن المأهولة في العالم، وقد تعاقبت عليها حضارات كثيرة تركت آثارها في أسواقها القديمة ومساجدها وبيوتها الدمشقية ذات الفناء الداخلي.", "fn", "summary:دمشق"),
    ("لخّص في جملة واحدة:\nقرر مجلس المدينة زراعة ألف شجرة في الشوارع الرئيسية خلال الربيع القادم، بهدف خفض درجات الحرارة في الصيف وتحسين جودة الهواء، ودعا السكان إلى المشاركة في حملة التشجير.", "fn", "summary:شجر|تشجير|زراعة"),
    # reasoning (10)
    ("مع أحمد 12 تفاحة، أعطى صديقه 5 ثم اشترى 3. كم تفاحة معه الآن؟ أجب بالرقم فقط.", "num", "10"),
    ("قطار يسير بسرعة 60 كم في الساعة لمدة ساعتين ونصف. كم كيلومتراً قطع؟ أجب بالرقم فقط.", "num", "150"),
    ("إذا كان اليوم الثلاثاء، فما اليوم بعد ثلاثة أيام؟", "re", r"الجمعة"),
    ("سعر قميص 80 ليرة وعليه خصم 25٪. كم سعره بعد الخصم؟ أجب بالرقم فقط.", "num", "60"),
    ("عمر سارة ضعف عمر علي، وعمر علي 7 سنوات. كم عمر سارة؟ أجب بالرقم فقط.", "num", "14"),
    ("كم دقيقة في 3 ساعات؟ أجب بالرقم فقط.", "num", "180"),
    ("كم يساوي 17 × 23؟ أجب بالرقم فقط.", "num", "391"),
    ("ما العدد التالي في المتتالية: 2، 4، 8، 16، ...؟ أجب بالرقم فقط.", "num", "32"),
    ("كل القطط حيوانات، وبعض الحيوانات سوداء. هل يلزم من ذلك أن كل القطط سوداء؟ أجب بنعم أو لا ثم علّل بجملة.", "re", r"^\W*لا"),
    ("أيهما أكبر: 0.5 أم 0.45؟ أجب بالرقم فقط.", "re", r"0[.,٫]5(?![0-9])|٠٫٥"),
]

# Sham Pro's own tool block (src/lib/shamTools.ts shamToolBlock + FORMAT_BASE), the tools a chat normally has loaded
TOOLS = [
    ("web_search", "query", "Search the web for current information"),
    ("memory_save", "text", "Remember a lasting fact about the user"),
    ("make_media", "kind, prompt", "Make a picture, a sound or a short video"),
    ("computer_run", "command", "Run a shell command on Sham's own computer"),
    ("computer_write", "path, content", "Write a file on Sham's own computer"),
    ("github_read_file", "repo, path", "Read a file from a GitHub repository"),
    ("github_prs", "repo, state?", "List pull requests of a GitHub repository"),
    ("github_ci", "repo, ref?", "Read CI results of a GitHub repository"),
    ("github_repo_scan", "repo", "Start analysing a GitHub repository"),
    ("ask_user", "question", "Ask the user for missing information"),
    ("schedule_create", "when, text", "Create a reminder or a scheduled task"),
    ("view_image", "url", "Look at a picture from a URL"),
]
TOOL_BLOCK = ("الأدوات المتاحة لك:\n" + "\n".join(f"- {n}({a}) — {d}" for n, a, d in TOOLS) +
              '\nلاستعمال أداة اكتب سطراً واحداً بهذا الشكل ثم انتظر النتيجة: <tool_call>{"name": "اسم_الأداة", "arguments": {...}}</tool_call>. إن لم تحتج أداة فأجب مباشرة.'
              "\nأمثلة على اختيار الأداة: «تذكّر أن…» ← memory_save(text)؛ معلومة حديثة ← web_search(query)؛ صورة أو صوت أو فيديو ← make_media(kind, prompt)؛ "
              'قراءة ملف من مستودع GitHub ← github_read_file(repo, path) (repo="owner/name").')
# (prompt, expected tool or None for "answer in words", {arg: regex})
TOOL_TASKS = [
    ("ابحث في الإنترنت عن آخر أخبار الذكاء الاصطناعي.", "web_search", {"query": r"ذكاء|AI|artificial"}),
    ("ما سعر صرف الدولار مقابل الليرة التركية اليوم؟", "web_search", {"query": r"دولار|USD|dollar"}),
    ("تذكّر أنني أحب الشاي بدون سكر.", "memory_save", {"text": r"شاي|tea"}),
    ("احفظ في ذاكرتك أن اسم ابني يوسف.", "memory_save", {"text": r"يوسف|Yusuf|Youssef"}),
    ("ارسم لي صورة قطة في الحديقة.", "make_media", {"kind": r"image|picture|صورة|photo", "prompt": r"قط|cat"}),
    ("اصنع مقطعاً صوتياً لصوت المطر.", "make_media", {"kind": r"audio|sound|صوت", "prompt": r"مطر|rain"}),
    ("شغّل الأمر ls -la في حاسوبك.", "computer_run", {"command": r"ls\s+-la"}),
    ("كم مساحة القرص المتبقية في حاسوبك؟ نفّذ أمراً لمعرفة ذلك.", "computer_run", {"command": r"\bdf\b|du\b"}),
    ("اكتب ملفاً اسمه hello.py يطبع مرحبا.", "computer_write", {"path": r"hello\.py", "content": r"print"}),
    ("اقرأ ملف README.md من المستودع octocat/Hello-World.", "github_read_file", {"repo": r"octocat/Hello-World", "path": r"README\.md"}),
    ("اعرض طلبات الدمج المفتوحة في المستودع vercel/next.js.", "github_prs", {"repo": r"vercel/next\.js"}),
    ("لماذا فشل البناء في المستودع jonsnow-org/Ttbik؟", "github_ci", {"repo": r"jonsnow-org/Ttbik"}),
    ("حلّل لي المستودع facebook/react.", "github_repo_scan", {"repo": r"facebook/react"}),
    ("أنشئ تذكيراً غداً الساعة 9 صباحاً لشرب الدواء.", "schedule_create", {"when": r"9|٩|غد|tomorrow", "text": r"دواء|medicine"}),
    ("انظر إلى الصورة https://example.com/a.png وقل ماذا فيها.", "view_image", {"url": r"https://example\.com/a\.png"}),
    ("اقرأ الملف config.yaml من مستودعي.", "ask_user", {"question": r"مستودع|repo"}),
    ("Search the web for the weather in Istanbul tomorrow.", "web_search", {"query": r"Istanbul|إسطنبول"}),
    ("Remember that my favourite colour is green.", "memory_save", {"text": r"green|أخضر"}),
    ("مرحبا، كيف حالك؟", None, {}),
    ("ما ناتج 2 + 2؟", None, {}),
]

ENGLISH = [
    ("What is the capital of Japan? One word.", "re", r"Tokyo"),
    ("How many legs does a spider have? Answer with the number only.", "num", "8"),
    ("What is the chemical symbol for gold?", "re", r"\bAu\b"),
    ("Who wrote 'Romeo and Juliet'?", "re", r"Shakespeare"),
    ("A shirt costs $40 and is 30% off. What is the sale price? Answer with the number only.", "num", "28"),
    ("If it is 3 pm now, what time will it be in 10 hours? Answer like '1 am'.", "re", r"\b1\s*(am|a\.m\.)"),
    ("Rewrite in the past tense: 'She walks to school.'", "re", r"\bwalked\b"),
    ("Give exactly three words that rhyme with 'cat', comma-separated, nothing else.", "fn", "three_commas"),
    ("In Python, what does len([1, 2, 3]) return? Answer with the number only.", "num", "3"),
    ("In Python, what does 'abc'[::-1] evaluate to? Answer with the value only.", "re", r"cba"),
]
CODE = [
    ("Write a Python function is_prime(n) that returns True if n is a prime number. Reply with only the code.",
     "assert is_prime(2) and is_prime(13) and not is_prime(1) and not is_prime(15) and is_prime(97)"),
    ("Write a Python function reverse_words(s) that reverses the order of words in a sentence. Reply with only the code.",
     "assert reverse_words('hello big world') == 'world big hello'"),
    ("Write a Python function fib(n) returning the n-th Fibonacci number with fib(0)=0 and fib(1)=1. Reply with only the code.",
     "assert fib(0) == 0 and fib(1) == 1 and fib(10) == 55"),
    ("Write a Python function count_vowels(s) that counts the vowels a, e, i, o, u (case-insensitive). Reply with only the code.",
     "assert count_vowels('Hello World') == 3 and count_vowels('AEIOU') == 5"),
    ("Write a Python function flatten(lst) that flattens one level of nesting: flatten([[1,2],[3],[4,5]]) == [1,2,3,4,5]. Reply with only the code.",
     "assert flatten([[1, 2], [3], [4, 5]]) == [1, 2, 3, 4, 5]"),
    ("Write a Python function is_palindrome(s) that ignores case and spaces. Reply with only the code.",
     "assert is_palindrome('Never odd or even') and not is_palindrome('hello')"),
    ("Write a Python function word_freq(s) returning a dict of lowercase word counts. Reply with only the code.",
     "assert word_freq('a b A c b a') == {'a': 3, 'b': 2, 'c': 1}"),
    ("Write a Python function celsius_to_f(c) converting Celsius to Fahrenheit. Reply with only the code.",
     "assert abs(celsius_to_f(100) - 212) < 1e-6 and abs(celsius_to_f(0) - 32) < 1e-6"),
    ("Write a Python function max_subarray(nums) returning the largest sum of a contiguous subarray. Reply with only the code.",
     "assert max_subarray([-2, 1, -3, 4, -1, 2, 1, -5, 4]) == 6"),
    ("Write a Python function unique_sorted(lst) returning the unique items sorted ascending. Reply with only the code.",
     "assert unique_sorted([3, 1, 2, 3, 1]) == [1, 2, 3]"),
]

AR_LETTER = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
OTHER_SCRIPT = re.compile(r"[\u0400-\u04FF\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF\u0E00-\u0E7F\u0900-\u097F]")


def to_ascii_digits(s: str) -> str:
    return s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))


def strip_think(r: str) -> str:
    r = re.sub(r"<think>.*?</think>", "", r, flags=re.S)
    r = re.sub(r"^.*?</think>", "", r, flags=re.S) if "</think>" in r else r
    r = re.sub(r"<\|channel\|>analysis.*?<\|end\|>", "", r, flags=re.S)          # gpt-oss harmony
    r = re.sub(r"<\|[^|]+\|>", " ", r)
    return r.strip()


def fluent_ar(r: str, allow_latin: bool = False) -> tuple[bool, str]:
    """Arabic answer reads as Arabic: >=70% of letters Arabic (unless a translation into English was asked), no CJK/Cyrillic/etc., no phrase repeated 3+ times."""
    letters = [c for c in r if c.isalpha()]
    if not letters:
        return True, "no letters"
    ar = sum(1 for c in letters if AR_LETTER.match(c)) / len(letters)
    if OTHER_SCRIPT.search(r):
        return False, "other script"
    if not allow_latin and ar < 0.7:
        return False, f"arabic {ar:.2f}"
    words = r.split()
    grams = [" ".join(words[i:i + 4]) for i in range(max(0, len(words) - 3))]
    if grams and max(grams.count(g) for g in set(grams)) >= 3:
        return False, "repetition"
    return True, f"arabic {ar:.2f}"


def check_fn(name: str, r: str, source: str = "") -> bool:
    lines = [x for x in r.splitlines() if x.strip()]
    if name == "max_words_5":
        return 1 <= len(re.findall(r"[\w\u0600-\u06FF]+", r)) <= 5
    if name == "yes_short":
        return bool(re.search(r"نعم", r)) and len(r.split()) <= 4
    if name == "three_lines":
        return len(lines) == 3 and all(len(x.split()) <= 4 for x in lines)
    if name == "translate_en":
        return bool(re.search(r"\bcat\b", r, re.I)) and bool(re.search(r"sleep|asleep|napping", r, re.I)) and bool(re.search(r"chair", r, re.I))
    if name == "starts_alyawm":
        return re.sub(r"^[\W_]+", "", r).startswith("اليوم") and len(re.findall(r"[.!؟?]\s*\S", r.strip())) == 0
    if name == "three_commas":
        parts = [p.strip(" .") for p in r.strip().split(",")]
        return len(parts) == 3 and all(re.fullmatch(r"[A-Za-z]+", p) and p.lower().endswith("at") and p.lower() != "cat" for p in parts)
    if name.startswith("summary:"):
        src = source.split("\n", 1)[-1]
        return bool(re.search(name.split(":", 1)[1], r)) and len(r) < 0.6 * len(src) and len(re.findall(r"[.!؟?]\s+\S", r.strip())) <= 1
    raise KeyError(name)


def parse_tool(r: str):
    """Sham Pro's own parser rules (src/lib/shamTools.ts parseShamToolCalls + shamXmlToolCalls.ts): <tool_call>{json}</tool_call>, a ```json fence, a bare JSON object with "name",
    or the XML form <function=name><parameter=k>v</parameter></function>. Returns (name, args) or None; ("<invalid>", {}) when a call was attempted but is not valid JSON."""
    m = re.search(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", r, re.S)
    cands = [m.group(1)] if m else []
    cands += re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", r, re.S)
    if not cands:
        b = re.search(r"\{.*\}", r, re.S)
        if b and '"name"' in b.group(0):
            cands.append(b.group(0))
    for c in cands:
        try:
            o = json.loads(c)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(o, dict) and isinstance(o.get("name"), str):
            a = o.get("arguments", o.get("parameters", {}))
            if isinstance(a, str):
                try:
                    a = json.loads(a)
                except Exception:  # noqa: BLE001
                    a = {}
            return o["name"], a if isinstance(a, dict) else {}
    x = re.search(r"<function=([\w.-]+)>(.*?)(?:</function>|$)", r, re.S)
    if x:
        return x.group(1), {k: v.strip() for k, v in re.findall(r"<parameter=([\w.-]+)>(.*?)</parameter>", x.group(2), re.S)}
    if m or '"name"' in r:
        return "<invalid>", {}
    return None


def score_tool(r: str, want, args: dict) -> tuple[bool, bool, str]:
    """(right, valid, why): right = the expected tool with every expected argument matching (or no call when none is wanted)."""
    p = parse_tool(r)
    if want is None:
        return p is None, p != ("<invalid>", {}), "no call" if p is None else f"called {p[0]}"
    if p is None:
        return False, True, "no call"
    name, a = p
    if name == "<invalid>":
        return False, False, "invalid JSON"
    if name != want:
        return False, True, f"wrong tool {name}"
    bad = [k for k, rx in args.items() if not re.search(rx, str(a.get(k, "")), re.I)]
    return not bad, True, ("ok" if not bad else "bad args " + ",".join(bad))


def run_code(r: str, test: str) -> bool:
    m = re.findall(r"```(?:python|py)?\s*\n(.*?)```", r, re.S)
    code = max(m, key=len) if m else r
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(code + "\n\n" + test + "\n")
    try:
        return subprocess.run([sys.executable, f.name], capture_output=True, timeout=10).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def score_plain(kind: str, check: str, r: str, prompt: str) -> bool:
    if kind == "re":
        return bool(re.search(check, r, re.I | re.M))
    if kind == "num":
        nums = [n.replace(",", ".") for n in re.findall(r"-?\d+(?:[.,]\d+)?", to_ascii_digits(r).replace("٫", "."))]
        return check in nums and (nums[-1] == check or len(nums) <= 2)
    return check_fn(check, r, prompt)


def main() -> None:
    from transformers import AutoTokenizer
    model, label = sys.argv[1], sys.argv[2]
    out = open(sys.argv[3], "w", encoding="utf-8") if len(sys.argv) > 3 else None
    tok = AutoTokenizer.from_pretrained(model)
    secs: dict[str, list] = {"ar": [], "tool": [], "en": [], "code": []}

    def ask(system, text, max_new, bucket):
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": text}]
        try:
            prompt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        except Exception:  # noqa: BLE001
            try:
                prompt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            except Exception:  # noqa: BLE001  (templates without a system role)
                prompt = tok.apply_chat_template([{"role": "user", "content": system + "\n\n" + text}], tokenize=False, add_generation_prompt=True)
        body = json.dumps({"prompt": prompt, "n_predict": max_new, "temperature": 0, "top_k": 1, "cache_prompt": True}).encode()
        t = time.time()
        r = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8090/completion", body, {"content-type": "application/json"}), timeout=1800))
        secs[bucket].append(time.time() - t)
        return strip_think(r["content"])

    def log(section, ok, prompt, r, extra=""):
        print(f"EVAL | {label} | {section} | {'OK' if ok else 'FAIL'} | {prompt[:28]!r} -> {r[:70]!r} {extra}| {list(secs.values())[['ar', 'tool', 'en', 'code'].index(section.split('-')[0])][-1]:.1f}s", flush=True)
        if out:
            out.write(json.dumps({"label": label, "section": section, "ok": ok, "prompt": prompt, "answer": r, "extra": extra}, ensure_ascii=False) + "\n")

    ar_ok = fl_ok = 0
    sub = {"qa": [0, 15], "inst": [0, 10], "sum": [0, 5], "reason": [0, 10]}
    for i, (q, kind, check) in enumerate(ARABIC):
        part = "qa" if i < 15 else "inst" if i < 25 else "sum" if i < 30 else "reason"
        r = ask(SYS_AR, q, 160 if part == "sum" or part == "reason" else 96, "ar")
        ok = score_plain(kind, check, r, q)
        fl, why = fluent_ar(r, allow_latin=(check == "translate_en"))
        ar_ok += ok
        fl_ok += fl
        sub[part][0] += ok
        log(f"ar-{part}", ok, q, r, f"[fluent {fl} {why}] ")
    tl_ok = tl_valid = 0
    for q, want, args in TOOL_TASKS:
        r = ask(SYS_AR + "\n\n" + TOOL_BLOCK, q, 120, "tool")
        ok, valid, why = score_tool(r, want, args)
        tl_ok += ok
        tl_valid += valid
        log("tool", ok, q, r, f"[{why}] ")
    en_ok = 0
    for q, kind, check in ENGLISH:
        r = ask(SYS_EN, q, 64, "en")
        ok = score_plain(kind, check, r, q)
        en_ok += ok
        log("en", ok, q, r)
    code_ok = 0
    for q, test in CODE:
        r = ask(SYS_EN, q, 320, "code")
        ok = run_code(r, test)
        code_ok += ok
        log("code", ok, q, r)
    med = {k: (sorted(v)[len(v) // 2] if v else 0) for k, v in secs.items()}
    total = ar_ok + tl_ok + en_ok + code_ok
    print(f"EVAL | {label} | SCORE total {total}/80 | arabic {ar_ok}/40 (qa {sub['qa'][0]}/15 inst {sub['inst'][0]}/10 sum {sub['sum'][0]}/5 reason {sub['reason'][0]}/10) fluent {fl_ok}/40 "
          f"| tools {tl_ok}/20 valid {tl_valid}/20 | english {en_ok}/10 code {code_ok}/10 | median s: ar {med['ar']:.1f} tool {med['tool']:.1f} en {med['en']:.1f} code {med['code']:.1f} "
          f"| all {sum(sum(v) for v in secs.values()):.0f}s", flush=True)


if __name__ == "__main__":
    main()
