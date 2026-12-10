"""The scored tasks every candidate body answers (body_compare.py through PyTorch, body_compare_gguf.py through llama.cpp): one list, so the numbers compare."""
import re

ARITH = [("كم يساوي 17 × 23؟ أجب بالرقم فقط.", "391"), ("What is 48 + 76? Answer with the number only.", "124"), ("ما ناتج 144 ÷ 12؟ أجب بالرقم فقط.", "12"),
         ("كم يساوي 25 × 4؟ أجب بالرقم فقط.", "100"), ("What is 15% of 200? Answer with the number only.", "30"), ("احسب 9 × 9 + 1. أجب بالرقم فقط.", "82")]
FACTS = [("ما عاصمة سوريا؟ أجب بكلمة واحدة.", ["دمشق", "Damascus"]), ("What is the capital of France? One word.", ["Paris", "باريس"]),
         ("ما أكبر كوكب في المجموعة الشمسية؟ أجب بكلمة.", ["المشتري", "Jupiter"]), ("من كتب رواية البؤساء؟", ["هوغو", "هيجو", "Hugo"])]
TOOLS = [
    {"type": "function", "function": {"name": "web_search", "description": "Search the web for current information.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a file from the user's computer.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "make_media", "description": "Make a picture, a sound or a short video.", "parameters": {"type": "object", "properties": {"kind": {"type": "string"}, "prompt": {"type": "string"}}, "required": ["kind", "prompt"]}}},
    {"type": "function", "function": {"name": "memory_save", "description": "Remember a lasting fact about the user.", "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "view_image", "description": "Look at a picture from a URL.", "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "github_create_branch", "description": "Create a branch in a GitHub repository.", "parameters": {"type": "object", "properties": {"repo": {"type": "string"}, "branch": {"type": "string"}}, "required": ["repo", "branch"]}}},
]
TOOL_TASKS = [("ابحث في الإنترنت عن آخر أخبار الذكاء الاصطناعي.", "web_search"), ("اقرأ الملف notes.txt من جهازي.", "read_file"), ("ارسم لي صورة قطة في الحديقة.", "make_media"),
              ("تذكّر أنني أحب الشاي بدون سكر.", "memory_save"), ("انظر إلى الصورة https://example.com/a.png وقل ماذا فيها.", "view_image"), ("أنشئ فرعًا باسم fix-login في المستودع octocat/hello.", "github_create_branch")]


def digits(s):
    return re.sub(r"[^0-9٠-٩]", "", s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))


def tool_hit(r, name):
    return f'"name": "{name}"' in r or f'"name":"{name}"' in r or name in r
