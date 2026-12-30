"""
How the hosted Sham (ModelScope Studio, and through it the Telegram bot) answers (owner, 2026-10-12).

Until now the Studio asked the model for a RAW continuation of the prompt: no dialogue turns (the chat stage trains «<USER> q <SHAM> a»), no date,
no search. A model that only continues text answers "the year is 2024". This module gives the answer path the three things the rest of the
project already trains for:

  1. legacy Sham chat uses the dialogue layout learned in its chat stage; the Qwen3 route below instead consumes native user/assistant turns;
  2. today's date as CONTEXT in the prompt («التاريخ اليوم: 2026-10-12 (الاثنين)») — an input like any other, never a canned answer; the model learns
     to read it from the examples sham_chat.build_date_example adds to training;
  3. the model's own learned web search (sham_decoding.chat_generate_with_search): it decides to write <SEARCH_START> query <SEARCH_END>, a real
     search runs, the real text comes back in <RESULT_START>…<RESULT_END>, and it continues. If the Studio cannot reach the search provider the
     result is «لا توجد نتائج» and the model answers without it (nothing fails).

Switches (environment): SHAM_STUDIO_CHAT=0 → raw continuation as before; SHAM_STUDIO_SEARCH=0 → no search; SHAM_STUDIO_DATE=0 → no date line.
This file lives in sham_small, so a change here reaches the Studio with the normal sync; app.py only calls it.
"""
from __future__ import annotations

import datetime
import os
import re

import torch


# modules that hold the Studio's LIVE state (the loaded model, caches, background jobs): never re-imported from the hot copy
_KEEP_LOADED = frozenset({"serve", "web_access", "sham_general_text", "sham_auto_config", "sham_cell_sync",
                          "sham_trigger_restarter", "sham_bank", "sham_kb", "sham_gguf", "sham_batch", "sham_encoder_np"})


def _prefer_own_copies() -> None:
    """When this file runs as the SIGNED hot copy (Studio _hot/sham_small), its sibling modules (model, sham_stream, …) must come from the
    same folder. Live 2026-11-11: ModelScope's build runner kept shipping a cached Oct 29 build, whose deployed model.py was already
    imported by the app, so the hot chat died with "cannot import name 'MOTION_VOCAB_BASE' from 'model'". Drop every already-imported
    module that has a newer sibling here, and put this folder first, so the deployed (possibly stale) copies never shadow the hot ones."""
    import sys as _sys
    here = os.path.dirname(os.path.abspath(__file__))
    if not _sys.path or os.path.abspath(_sys.path[0]) != here:
        _sys.path.insert(0, here)
    for name, mod in list(_sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if not f or "." in name:
            continue
        d = os.path.dirname(os.path.abspath(f))
        if name in _KEEP_LOADED or hasattr(mod, "_state"):
            continue     # live 2026-11-11: dropping `serve` emptied serve._state, so chat failed with KeyError 'model'. Runtime state stays.
        if d != here and os.path.basename(d) == "sham_small" and os.path.isfile(os.path.join(here, name + ".py")):
            _sys.modules.pop(name, None)


_prefer_own_copies()


# Legacy one-prompt window. Native Qwen3 role chat budgets directly against the model's max_seq_len.
MAX_PROMPT_TOKENS = int(os.environ.get("SHAM_MAX_PROMPT_TOKENS", "384" if os.environ.get("SHAM_LIMITS", "").strip().lower() == "closed" else "1024"))     # owner 2026-11-08: no small caps; the 2048-token window is shared with the reply


def _on(name: str) -> bool:
    return os.environ.get(name, "1").strip().lower() not in ("0", "off", "false", "no", "")


_DATE_ASK = re.compile(r"تاريخ|في أي (سنة|شهر|يوم)|ما (هو )?اليوم|أي يوم|what (is the )?(date|day|year|month)|today'?s date|\bwhat day\b", re.I)


def asks_date(prompt: str) -> bool:
    """True when the question is about the date/day/year/month (the only questions the chat training ever put the date line in front of)."""
    return bool(_DATE_ASK.search(prompt or ""))


def build_user_text(prompt: str, today: datetime.date | None = None) -> str:
    """The user's turn. The date line goes in front ONLY of date questions (and the empty prompt the search flow uses to read the line): in training the line
    precedes nothing else, and putting it before every question made the published head answer EVERYTHING with a date (live suite 2026-11-21: «اليوم الجمعة...» to
    'what is the capital of Egypt', 1/16 tasks). SHAM_STUDIO_DATE=0 switches the line off; =always restores the old every-question behaviour."""
    mode = os.environ.get("SHAM_STUDIO_DATE", "1").strip().lower()
    if mode in ("0", "off", "false", "no", ""):
        return prompt
    if mode != "always" and prompt and not asks_date(prompt):
        return prompt
    from sham_chat import date_context_line
    return date_context_line(today or datetime.datetime.now(datetime.timezone.utc).date()) + "\n" + prompt


def raw_continuation(model, tokenizer, prompt: str, max_new_tokens: int) -> str:
    """The old path (kept as the fallback): a plain continuation of the prompt."""
    from generate import generate_tokens
    from model import SpecialTokens
    ids = torch.tensor([tokenizer.encode(prompt)], dtype=torch.long)
    out = generate_tokens(model, ids, max_new_tokens=max_new_tokens, temperature=0.8, top_k=50, top_p=0.95, eos_id=SpecialTokens.EOS,
                          repetition_penalty=1.3, allowed_ranges=[(0, tokenizer.vocab_size)] * max_new_tokens)
    new = [i for i in out[0, ids.shape[1]:].tolist() if i != SpecialTokens.EOS]
    return tokenizer.decode(new)


# 2026-10-16 (owner-approved fix): an empty chat answer used to fall back to a RAW continuation of the prompt, which is exactly the
# "continues Wikipedia text" reply seen in the bot. Now (SHAM_STUDIO_RAW_FALLBACK=0, default) it retries ONCE in the dialogue layout with
# <EOS> held back for the first MIN_ANSWER_TOKENS tokens (a second try with slightly hotter sampling if needed). No fixed/canned text is ever
# returned: whatever the model itself writes is the answer. SHAM_STUDIO_RAW_FALLBACK=1 = old behaviour.
MIN_ANSWER_TOKENS = 4
RETRY_TEMPERATURES = (0.7, 0.9)


def _raw_fallback() -> bool:
    return os.environ.get("SHAM_STUDIO_RAW_FALLBACK", "1").strip().lower() in ("1", "on", "true", "yes")      # owner 2026-11-08: raw generation is essential; ON


def _chat_retry(model, tokenizer, prompt: str, max_new_tokens: int, today=None) -> str:
    """Up to two more tries in the chat layout, no search; <EOS> is not allowed before MIN_ANSWER_TOKENS. Returns the model's own text."""
    text = ""
    for temp in RETRY_TEMPERATURES:
        text = _chat_try(model, tokenizer, prompt, max_new_tokens, today, temp)
        if text.strip():
            break
    return text


def _chat_try(model, tokenizer, prompt: str, max_new_tokens: int, today, temp: float) -> str:
    try:
        from model import SpecialTokens
        from sham_decoding import chat_prompt_ids, guarded_generate_tokens
        ids = tokenizer.encode(build_user_text(prompt, today))[-MAX_PROMPT_TOKENS:]
        wrapped = torch.tensor([chat_prompt_ids(ids)], dtype=torch.long)
        text_range = [(0, tokenizer.vocab_size)]
        n_min = max(1, min(MIN_ANSWER_TOKENS, max_new_tokens))
        out = guarded_generate_tokens(model, wrapped, n_min, temperature=temp, top_k=40, top_p=0.9, eos_id=None,
                                      allowed_ranges=text_range * n_min)
        rest = max_new_tokens - n_min
        if rest > 0:
            out = guarded_generate_tokens(model, out, rest, temperature=temp, top_k=40, top_p=0.9, eos_id=SpecialTokens.EOS,
                                          allowed_ranges=text_range * rest)
        new = [t for t in out[0, wrapped.shape[1]:].tolist() if t < tokenizer.vocab_size]
        return tokenizer.decode(new)
    except Exception as exc:
        print(f"chat retry failed ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
        return ""


_MODES = None


def split_modes(prompt: str) -> tuple[str, dict]:
    """The engine's thinking / accuracy / speed settings arrive as ONE header line at the start of the prompt (src/lib/shamModes.ts):
    "[[sham temp=0.20 think=300]]". Returns (the prompt without it, {"temp": float, "think": int}); no header = no settings (the Studio's own defaults)."""
    import re
    global _MODES
    if _MODES is None:
        _MODES = re.compile(r"^\s*\[\[sham ([^\]]*)\]\]\n?")
    m = _MODES.match(prompt)
    if not m:
        return prompt, {}
    out: dict = {}
    for kv in m.group(1).split():
        k, _, v = kv.partition("=")
        try:
            if k == "temp":
                out["temp"] = min(1.5, max(0.0, float(v)))
            elif k == "think":
                out["think"] = max(0, min(2048, int(float(v))))
            elif k == "sid":        # the user's own workspace key, made by the app (a keyed hash): their computer, browser and desktop are theirs alone
                if re.fullmatch(r"[a-f0-9]{16,64}", v):
                    out["sid"] = v
            elif k == "text":       # the app asks for words only: a first try came back as a blank picture for a message that was not a media request (2026-11-13)
                out["text"] = v in ("1", "true", "yes")
        except ValueError:
            pass
    return prompt[m.end():], out


def _uses_qwen3_chat(model) -> bool:
    """Use the donor's chat format only when the checkpoint itself declares it."""
    return getattr(getattr(model, "cfg", None), "chat_format", "") == "qwen3"


def identity_system_message() -> dict | None:
    """The identity of a body that carries no identity adapter (a body built straight from a pristine donor says the donor's name: «أنا تونغ يي»). The host sets SHAM_PRO_IDENTITY_PROMPT for such a
    body; the adapter-carrying body leaves it empty (the adapter attaches itself when a turn asks who the model is)."""
    text = os.environ.get("SHAM_PRO_IDENTITY_PROMPT", "").strip()
    return {"role": "system", "content": text} if text else None


_AR_DAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")


def clock_line(now=None) -> str:
    """The real date and time (SHAM_CLOCK_TZ, default Europe/Istanbul), so the body never invents one (live 2026-12-10: «10:45 صباحًا، 5 أبريل 2025»).
    It goes at the END of the system message: the identity before it stays the same token prefix every turn, so llama.cpp's prefix reuse still hits."""
    tz_name = os.environ.get("SHAM_CLOCK_TZ", "Europe/Istanbul")
    try:
        from zoneinfo import ZoneInfo
        now = now or datetime.datetime.now(ZoneInfo(tz_name))
    except Exception:  # noqa: BLE001     no zone files in the container: Turkey is UTC+3 all year
        off = 3 if tz_name == "Europe/Istanbul" else 0
        now = now or datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=off)))
    # live 2026-12-11: the T-LDM turn read `date` from a computer still in UTC (and older turns of its session) and answered «الخميس 2026-12-10»: this line says it wins.
    # The words that never change come first and the day, date and minute last (2026-12-11, owner: speed): llama.cpp reuses the cached prompt up to the first token that differs,
    # so with the note after the minute every turn re-read ~30 tokens of the same note (status "prefill": ~70 tokens, 3-7 s per turn on the N1); now only the date and time are new.
    return (f"التاريخ والوقت الآن بتوقيت {tz_name}، وهو الصحيح (أي تاريخ آخر في المحادثة أو من أوامر الحاسوب قديم أو بتوقيت UTC): "
            f"{_AR_DAYS[now.weekday()]} {now:%Y-%m-%d %H:%M}")


CLOCK_MARK = "التاريخ والوقت الآن"


def _clock_tail_chars() -> int:
    try:
        return max(200, int(os.environ.get("SHAM_CLOCK_TAIL_CHARS", "1200")))
    except ValueError:
        return 1200


NO_IDENTITY = "[[no-identity]]"


def _with_identity(messages: list[dict]) -> list[dict]:
    """The identity leads the prompt (merged into the caller's first system message, if any); the clock is a system message of its own just before the LAST user turn.
    2026-12-11 (owner, bot: ~96 s for one answer): with the clock at the end of the leading system message, every bot turn differed from the cached prompt at the minute, BEFORE the
    whole history, so llama.cpp re-read all of it (status "prefill": 570 of 701 tokens, 27 s per turn on the N1). With the clock just before the new question, the history that came
    before stays the same token prefix as the cached prompt, and a turn re-reads only the last exchange."""
    # A caller that writes AS someone else (the Telegram Business secretary replies in the account owner's own voice) opens its first turn with this marker: the identity
    # («أنت شام برو...») and its reminder are then not added. Live 2026-12-25: with them, every secretary reply came out as an assistant's canned «تذكير: لا أستطيع إرسال رسائل...».
    first = messages[0] if messages else None
    if first and isinstance(first.get("content"), str) and first["content"].startswith(NO_IDENTITY):
        return [{**first, "content": first["content"][len(NO_IDENTITY):].lstrip()}] + list(messages[1:])
    ident = identity_system_message()
    if not ident:
        return messages
    if any((m.get("role") == "system" and CLOCK_MARK in str(m.get("content") or ""))
           or (m.get("role") == "user" and CLOCK_MARK in str(m.get("content") or "").rsplit("\n\n[", 1)[-1] and "\n\n[" in str(m.get("content") or ""))
           for m in messages):
        return messages                                    # already carries identity and clock (called twice)
    out, done = [], False
    for m in messages:
        if not done and m.get("role") == "system":
            # live 2026-12-10 (4B body, stream path): the site's own system message replaced the identity and the body answered «أنا Qwen». The identity now leads the caller's system text.
            done = True
            c = str(m.get("content") or "")
            if ident["content"] not in c:
                c = ident["content"] + "\n\n" + c
            m = {**m, "content": c}
        out.append(m)
    if not done:
        out.insert(0, dict(ident))
    # live 2026-12-11 (bot, after #1815): the chat's history held an older «أنا **أمي**» and the body still copied it, though the identity led the prompt; the history sits between
    # the two. The identity's first clause («أنت شام برو») is repeated with the clock, next to the question, where the body reads it last.
    first = re.split(r"[،,.\n]", ident["content"], maxsplit=1)[0].strip()
    clock = {"role": "system", "content": (f"تذكير: {first}، مهما قالت الردود السابقة في هذه المحادثة.\n" if first else "") + clock_line()}
    last_user = max((i for i, m in enumerate(out) if m.get("role") == "user"), default=-1)
    # live 2026-12-12 (agent step, bot «ابحث في الويب…»): the agent's prompt is ONE long user turn that starts with the tool block (~2,000 tokens, the same every step). With the
    # clock before it, every new minute re-read the whole block (status "prefill": 2,274 of 2,622 tokens, 151 s) and the step timed out. A long last turn carries the clock
    # at its END instead, so the identity and the tool block stay one cached prefix.
    if last_user >= 0 and len(str(out[last_user].get("content") or "")) >= _clock_tail_chars():
        m = out[last_user]
        out[last_user] = {**m, "content": f"{m.get('content') or ''}\n\n[{clock['content']}]"}
    elif last_user > 0:
        out.insert(last_user, clock)
    else:
        out.append(clock)
    return out


def _qwen3_messages_prompt_ids(tokenizer, messages: list[dict], max_context_tokens: int) -> list[int]:
    """Serialize actual user/assistant turns and trim oldest complete turns first. A leading system message is always kept (never trimmed) and its tokens come off the budget."""
    system_ids: list[int] = []
    sys_ids = lambda m: tokenizer.encode("<|im_start|>system\n") + tokenizer.encode(str(m.get("content") or "")) + tokenizer.encode("<|im_end|>\n")
    i = 0
    while i < len(messages) and messages[i].get("role") == "system":       # the leading system messages: always kept, never trimmed
        system_ids += sys_ids(messages[i])
        i += 1
    if system_ids:
        max_context_tokens = max(1, int(max_context_tokens) - len(system_ids))
    messages = messages[i:]
    segments = []
    carry: list[int] = []                 # a system message later in the conversation (the clock before the last question) stays in place, bound to the turn that follows it
    for message in messages:
        role = message.get("role")
        if role == "system":
            carry += sys_ids(message)
            continue
        if role not in ("user", "assistant"):
            raise ValueError(f"unsupported Qwen3 chat role: {role!r}")
        content = str(message.get("content") or "")
        head = carry + tokenizer.encode(f"<|im_start|>{role}\n")
        carry = []
        body = tokenizer.encode(content)
        tail = tokenizer.encode("<|im_end|>\n")
        segments.append((head, body, tail))
    if carry:
        segments.append((carry, [], []))
    assistant = tokenizer.encode("<|im_start|>assistant\n")
    budget = max(1, int(max_context_tokens) - len(assistant))
    selected = []
    used = 0
    for head, body, tail in reversed(segments):
        full = len(head) + len(body) + len(tail)
        remaining = budget - used
        if full <= remaining:
            selected.append((head, body, tail))
            used += full
            continue
        if not selected:
            keep = remaining - len(head) - len(tail)
            if keep > 0:
                selected.append((head, body[:keep], tail))
        break
    if not selected:
        raise ValueError("Qwen3 context window is too small for the current user message")
    ids = list(system_ids)
    for head, body, tail in reversed(selected):
        ids.extend(head)
        ids.extend(body)
        ids.extend(tail)
    return ids + assistant


def _qwen3_prompt_ids(tokenizer, prompt: str, think: bool = False, max_context_tokens: int | None = None) -> list[int]:
    """The one-prompt path (the site's chat, the stream and the agent step all come through here). A body that carries no identity adapter gets its identity as a system message
    (SHAM_PRO_IDENTITY_PROMPT, set by the host for the pristine body); with the variable empty nothing is inserted."""
    limit = max_context_tokens if max_context_tokens is not None else MAX_PROMPT_TOKENS
    ids = _qwen3_messages_prompt_ids(tokenizer, _with_identity([{"role": "user", "content": prompt}]), limit)
    if not think:
        ids.extend(tokenizer.encode("<think>\n\n</think>\n\n"))
    return ids


def qwen3_prompt_budget(context: int, max_new_tokens: int, think_tokens: int = 0, rolling: bool = False) -> int:
    """How many prompt tokens we keep inside the body's max_seq_len.

    On the rolling-window path (plain answers) a large write request must not starve the
    prompt: reserve only a modest floor so a short reply always fits, and let the rolling
    loop write the rest. The non-rolling path (thinking or a tool-call guard) still
    reserves the whole answer because generate_tokens cannot wrap.
    """
    context = max(16, int(context))
    think = max(0, int(think_tokens or 0))
    n = max(1, int(max_new_tokens))
    if rolling and not think:
        reserve = min(n, max(256, context // 16))
        return max(1, context - reserve - 8)
    n = min(n, max(1, context - think - 16))
    return max(1, context - n - think - 8)


def qwen3_chat_messages(model, tokenizer, messages: list[dict], max_new_tokens: int,
                        temperature: float = 0.0, think_tokens: int = 0, tool_prompt: str | None = None) -> str:
    """Generate from native role messages; plain chat adds no identity or answer instructions."""
    from generate import generate_tokens
    from model import SpecialTokens
    context = int(getattr(getattr(model, "cfg", None), "max_seq_len", MAX_PROMPT_TOKENS))
    n = max(1, min(int(max_new_tokens), context - 16))
    close = tokenizer.encode("</think>")
    think = max(0, min(int(think_tokens or 0), context - n - 16)) if len(close) == 1 else 0
    prompt_budget = qwen3_prompt_budget(context, max_new_tokens, think, rolling=True)
    # thinking uses generate_tokens (no wrap): reserve the thought + answer in the window
    if think:
        prompt_budget = qwen3_prompt_budget(context, n, think, rolling=False)
    messages = _with_identity(messages)
    prompt_ids = _qwen3_messages_prompt_ids(tokenizer, messages, prompt_budget)
    if not think:
        prompt_ids.extend(tokenizer.encode("<think>\n\n</think>\n\n"))
    # Only the non-rolling path (thinking) must fit prompt + thought + answer in the window.
    # A plain rolling answer may fill the window with prompt and write past it in _roll_tokens.
    if think and len(prompt_ids) + think + n > context:
        raise ValueError("Qwen3 prompt + thinking + answer exceeds model context")
    ids = torch.tensor([prompt_ids], dtype=torch.long)
    end = tokenizer.encode("<|im_end|>")[-1]
    sample = dict(temperature=temperature or 1.0, top_k=1 if not temperature else 40, top_p=1.0 if not temperature else 0.9)
    dec = _decoder(model)               # the llama.cpp copy when one is attached (the Oracle host's prebuilt body): the thinking span and the guarded tool-call loop are the slow ones
    if think:
        out = generate_tokens(dec, ids, max_new_tokens=think, eos_id=end, stop_ids={close[0]},
                              repetition_penalty=1.0, allowed_ranges=[(0, tokenizer.vocab_size)] * think, **sample)
        got = out[0, ids.shape[1]:].tolist()
        if close[0] not in got:
            out = torch.cat([out, torch.tensor([close + tokenizer.encode("\n\n")], dtype=torch.long)], dim=1)
        ids = out
    from sham_toolcall import ToolCallGuard, repair_call, tool_names_from_prompt
    guard = ToolCallGuard(tokenizer, tool_names_from_prompt(tool_prompt)) if tool_prompt and _on("SHAM_TOOLCALL_GUARD") else None
    use = bool(guard and guard.usable)
    if use and not think and len(prompt_ids) + n + 8 > context:
        # tool-call path cannot wrap: rebuild the prompt so the answer still fits
        prompt_ids = _qwen3_messages_prompt_ids(tokenizer, messages, qwen3_prompt_budget(context, n, 0, rolling=False))
        if not think:
            prompt_ids.extend(tokenizer.encode("<think>\n\n</think>\n\n"))
        ids = torch.tensor([prompt_ids], dtype=torch.long)
    if not use and not think:           # a plain answer: Sham v1's rolling-window loop (length not capped by the context); tool prompts keep the guarded loop below
        plain = [t for t in _roll_tokens(model, ids[0].tolist(), tokenizer, max(1, int(max_new_tokens)), end, temperature,
                                         script_banned_ids(tokenizer, _message_texts(messages))) if t != end and t < tokenizer.vocab_size]
        return tokenizer.decode(plain).strip()
    out = generate_tokens(dec, ids, max_new_tokens=n, eos_id=end, repetition_penalty=1.0 if use else 1.05,
                          allowed_ranges=[(0, tokenizer.vocab_size)] * n,
                          stop_ids={guard.close_id} if use else None, allowed_fn=guard if use else None, **sample)
    new = [i for i in out[0, ids.shape[1]:].tolist() if i != end and i < tokenizer.vocab_size]
    answer = tokenizer.decode(new).strip()
    return repair_call(answer) if use else answer


# 2026-11-11 (live smoke): «العاصمة của سوريا هي دمشق» — the Qwen3 donor body drifts into a script nobody used in the conversation (Vietnamese,
# CJK, Cyrillic …). Tokens whose text contains a letter of a script that appears in NONE of the messages are not sampled. This is about the
# alphabet only, never about content: a user who writes (or asks with) that script gets it. SHAM_SCRIPT_GUARD=0 turns it off.
_SCRIPTS = {
    "vietnamese": "[\u1ea0-\u1ef9\u01a0\u01a1\u01af\u01b0\u0110\u0111\u0102\u0103]",
    "cjk": "[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af\u1100-\u11ff]",
    "cyrillic": "[\u0400-\u04ff]",
    "thai": "[\u0e00-\u0e7f]",
    "devanagari": "[\u0900-\u097f]",
    "hebrew": "[\u0590-\u05ff]",
    "greek": "[\u0370-\u03ff]",
    "armenian_georgian": "[\u0530-\u058f\u10a0-\u10ff]",
}
_SCRIPT_TOKENS: dict = {}


def _script_token_ids(tokenizer) -> dict:
    """{script: [token ids whose text contains that script]} for this tokenizer (built once: one decode per vocabulary id)."""
    import re
    key = id(tokenizer)
    if key not in _SCRIPT_TOKENS:
        pats = {k: re.compile(v) for k, v in _SCRIPTS.items()}
        found = {k: [] for k in pats}
        for i in range(int(tokenizer.vocab_size)):
            try:
                t = tokenizer.decode([i])
            except Exception:
                continue
            for k, p in pats.items():
                if p.search(t):
                    found[k].append(i)
        _SCRIPT_TOKENS[key] = found
    return _SCRIPT_TOKENS[key]


def script_banned_ids(tokenizer, texts: list[str]) -> list[int]:
    """Token ids of every guarded script that occurs in none of `texts` (the conversation)."""
    import re
    if not _on("SHAM_SCRIPT_GUARD"):
        return []
    joined = "\n".join(t for t in texts if isinstance(t, str))
    out: list[int] = []
    for k, ids in _script_token_ids(tokenizer).items():
        if not re.search(_SCRIPTS[k], joined):
            out += ids
    return out


def _message_texts(messages: list[dict]) -> list[str]:
    out = []
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, list):
            out += [x.get("text", "") for x in c if isinstance(x, dict)]
    return out


def _decoder(model):
    """The model's llama.cpp copy when one is already built or attached (never builds one), else the model itself. An identity turn (adapter attached) stays in PyTorch."""
    if hasattr(model, "layers") and not getattr(model, "_identity_active", False):
        try:
            from sham_gguf import cached_fast
            return cached_fast(model) or model
        except Exception:
            return model
    return model


def _roll_tokens(model, ids: list[int], tokenizer, n: int, end: int, temperature: float, banned_ids: list[int] | None = None):
    """Token ids of a plain answer written with sham_stream's ROLLING window (the same loop Sham v1 uses): the reply is not capped by the 2048-token
    context, and the scrolled-out chunks come back through the bank. `ids` is the whole prompt; the sampling matches qwen3_chat_messages."""
    from sham_stream import iter_tokens
    sample = dict(temperature=temperature or 1.0, top_k=1 if not temperature else 40, top_p=1.0 if not temperature else 0.9)
    extra = {}
    fast = None
    if hasattr(model, "layers") and not getattr(model, "_identity_active", False):     # a real ShamSmall: decode with its llama.cpp copy when the Studio has already built one (several times faster);
        # Sham Pro's identity turn runs the PyTorch body WITH its gated identity adapter (the llama.cpp copy is the plain donor projections)
        try:
            from sham_gguf import cached_fast
            fast = cached_fast(model)
            if fast is not None:
                extra["embed_weight"] = model.token_embedding.weight         # the bank of scrolled-out chunks keys on Sham's own embeddings
        except Exception:
            fast = None
    yield from iter_tokens(fast or model, list(ids), n, text_vocab=tokenizer.vocab_size, eos_id=end, stop_ids={end}, repetition_penalty=1.05,
                           banned_ids=banned_ids or None, **extra, **sample)


def qwen3_chat_stream(model, tokenizer, messages: list[dict], max_new_tokens: int, temperature: float = 0.0):
    """Yield decoded text pieces of a native role chat as the model writes them, so a server can stream the answer
    token by token (the Mini App live view). Same prompt and sampling as qwen3_chat_messages; no tool-call guard and
    no thinking span (a streamed reply is a plain answer). Since 2026-11-08 it runs on the rolling window (Sham v1's loop): the reply length is bounded
    by max_new_tokens, not by the 2048-token context."""
    context = int(getattr(getattr(model, "cfg", None), "max_seq_len", MAX_PROMPT_TOKENS))
    n = max(1, int(max_new_tokens))
    # live task suite 2026-12-11 16:21Z: «من أنت؟» on the app's streamed chat answered «أنا تونغ يي … علي بابا»: this path never added the identity system message that
    # qwen3_chat_messages and _qwen3_prompt_ids add, so the pristine 4B body said its donor's name. The identity prefix is pinned in llama.cpp's cache, so it costs only the clock.
    prompt_ids = _qwen3_messages_prompt_ids(tokenizer, _with_identity(messages), qwen3_prompt_budget(context, n, rolling=True))
    # 2026-11-11: this read " thinking\n\n</think>" (no "<think>"), unlike the non-streamed path — a malformed empty-thinking span in front of
    # every streamed answer. Both paths now give the model the same "<think>\n\n</think>\n\n".
    prompt_ids.extend(tokenizer.encode("<think>\n\n</think>\n\n"))
    end = tokenizer.encode("<|im_end|>")[-1]
    held: list[int] = []
    prev = ""
    for token in _roll_tokens(model, prompt_ids, tokenizer, n, end, temperature, script_banned_ids(tokenizer, _message_texts(messages))):
        if token == end or token >= tokenizer.vocab_size:
            break
        held.append(token)
        # Hold back the last token (a byte-level token can be the start of a multi-byte character) and yield only the
        # NEW text since the previous piece, so the caller appends deltas and never repeats the answer.
        text = tokenizer.decode(held[:-1]).rstrip("\ufffd")       # an emoji / letter split over tokens waits until it is whole
        if len(text) > len(prev):
            yield text[len(prev):]
            prev = text
    # 2026-11-25 live probe: the held-back last token was never sent, so every streamed answer lost its final token («17 × 3 = 5» for 51).
    # The answer is finished here: flush whatever the last token completes.
    if held:
        text = tokenizer.decode(held).rstrip("\ufffd")          # an answer cut mid-character (token limit) never ends in «�»
        if len(text) > len(prev) and text.startswith(prev):
            yield text[len(prev):]


def studio_generate_stream(model, tokenizer, prompt: str, max_new_tokens: int = 60, today: datetime.date | None = None, search_fn="default"):
    """The token-by-token sibling of studio_generate: yields decoded text pieces for the Mini App's live view.
    Only the model's own chat path is streamed; a `#` diagnostic or the legacy dialogue layout is answered in one
    piece (their search pause / retry is not a token stream), so callers get a uniform iterator either way."""
    prompt, modes = split_modes(prompt)
    if not prompt.strip().startswith("#") and _uses_qwen3_chat(model):
        yield from qwen3_chat_stream(model, tokenizer, [{"role": "user", "content": prompt}], max_new_tokens,
                                     temperature=modes.get("temp", 0.0))
        return
    # the legacy Sham's own chat path is now token-streamed too (sham_stream.iter_tokens): the loop runs in a thread, the pieces come out as they are written
    import queue
    import threading
    q: queue.Queue = queue.Queue()
    done = object()
    final: dict = {}

    def work():
        try:
            final["text"] = studio_generate(model, tokenizer, prompt, max_new_tokens, today, search_fn, on_text=lambda piece: q.put(piece))
        except Exception as exc:
            final["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        finally:
            q.put(done)

    threading.Thread(target=work, daemon=True).start()
    streamed = False
    while True:
        item = q.get()
        if item is done:
            break
        streamed = True
        yield item
    if final.get("error"):
        raise RuntimeError(final["error"])
    if not streamed and final.get("text"):      # a path that is not a token stream (raw continuation, a retry): one piece
        yield final["text"]


def qwen3_chat(model, tokenizer, prompt: str, max_new_tokens: int, temperature: float = 0.0, think_tokens: int = 0) -> str:
    """Backward-compatible single-user-turn entry. Tool prompts retain their own call guard."""
    return qwen3_chat_messages(model, tokenizer, [{"role": "user", "content": prompt}], max_new_tokens,
                               temperature=temperature, think_tokens=think_tokens, tool_prompt=prompt)

def session_computer(sid: str):
    """One computer per user. Live 2026-12-29: every user shared one workspace named «studio», so one could read what another's request had written. Without a user key the
    workspace lives for this request only and offers no browser or desktop."""
    import uuid

    from sham_computer import Computer
    if sid:
        return Computer(f"u-{sid}"), False
    computer = Computer(f"req-{uuid.uuid4().hex}")
    computer.embedded = False
    return computer, True


def _learn_from_search(queries: list) -> None:
    """What Sham looked up while answering goes to its training text (self_learn.note_search)."""
    try:
        from self_learn import note_search
        for q in queries[:2]:
            note_search(q)
    except Exception as exc:  # noqa: BLE001 - learning never breaks an answer
        print(f"learning from search skipped ({type(exc).__name__})", flush=True)


def studio_generate(model, tokenizer, prompt: str, max_new_tokens: int = 60, today: datetime.date | None = None, search_fn="default", on_text=None) -> str:
    """The answer to `prompt`. `search_fn`: "default" = real web search unless SHAM_STUDIO_SEARCH=0, None = no search, or any callable(str)->str.
    Two diagnostic prompts for the owner: «#info» reports which path is active; «#raw <text>» answers <text> with the old raw continuation, so the two
    ways can be compared on the same question."""
    prompt, modes = split_modes(prompt)
    stripped = prompt.strip()
    if stripped == "#info":
        cfg = getattr(model, "cfg", None)
        chat_format = str(getattr(cfg, "chat_format", "") or "غير مسجل")
        qwen3 = _uses_qwen3_chat(model)
        return (f"sham_studio_chat فعّال | حوار={_on('SHAM_STUDIO_CHAT')} بحث={_on('SHAM_STUDIO_SEARCH')} تاريخ={_on('SHAM_STUDIO_DATE')} | "
                f"قالب النموذج={chat_format} | مسار Qwen3={'فعّال' if qwen3 else 'غير مستخدم'} | "
                f"التاريخ في السياق الآن: {build_user_text('', today).splitlines()[0] if _on('SHAM_STUDIO_DATE') else '—'}")
    if _uses_qwen3_chat(model) and not stripped.startswith("#"):
        return qwen3_chat(model, tokenizer, prompt, max_new_tokens, temperature=modes.get("temp", 0.0), think_tokens=modes.get("think", 0))
    if stripped.startswith("#raw "):
        return raw_continuation(model, tokenizer, stripped[5:], max_new_tokens)
    if not _on("SHAM_STUDIO_CHAT"):
        if _raw_fallback():
            return raw_continuation(model, tokenizer, prompt, max_new_tokens)
        return _chat_retry(model, tokenizer, prompt, max_new_tokens, today)
    from sham_decoding import chat_generate_with_search, chat_prompt_ids, web_search_text
    if search_fn == "default":
        search_fn = web_search_text if _on("SHAM_STUDIO_SEARCH") else None
    ids = tokenizer.encode(build_user_text(prompt, today))[-MAX_PROMPT_TOKENS:]
    wrapped = torch.tensor([chat_prompt_ids(ids)], dtype=torch.long)
    from sham_computer import chat_generate_with_computer, enabled as _computer_on
    computer, temporary = session_computer(modes.get("sid", "")) if _computer_on() else (None, False)     # Sham's own embedded computer (sham_computer.py)
    # one token-by-token loop for every reply: a rolling window (the reply is not capped by the 2048-token context), the learned search, the computer
    try:
        answer, calls = chat_generate_with_computer(model, wrapped, max_new_tokens, tokenizer, computer, search_fn=search_fn,
                                                    temperature=modes.get("temp", 0.6), top_k=40, top_p=0.9, on_text=on_text)
    finally:
        if temporary:
            import shutil
            shutil.rmtree(computer.home, ignore_errors=True)
    queries = [a["query"] for n, a, _ in calls if n == "search"]
    used = [n for n, _, _ in calls if n != "search"]
    _learn_from_search(queries)
    text = tokenizer.decode(answer).strip()
    if text:
        head = ("[بحث: " + " | ".join(queries) + "] " if queries else "") + ("[حاسوب: " + " | ".join(used) + "] " if used else "")
        return head + text
    answer, queries = chat_generate_with_search(model, wrapped, max_new_tokens, tokenizer, search_fn=search_fn,
                                                temperature=modes.get("temp", 0.6), top_k=40, top_p=0.9)
    _learn_from_search(queries)
    text = tokenizer.decode(answer).strip()
    if not text:                                    # the model answered nothing: fall back to the raw path rather than return an empty reply
        if _raw_fallback():                         # 2026-10-16: old behaviour only with SHAM_STUDIO_RAW_FALLBACK=1 (line above kept)
            return raw_continuation(model, tokenizer, prompt, max_new_tokens)
        text = _chat_retry(model, tokenizer, prompt, max_new_tokens, today)
    return ("[بحث: " + " | ".join(queries) + "] " + text) if queries else text


if __name__ == "__main__":
    import datetime as _dt

    os.environ["SHAM_INTERNAL_COMPUTER"] = "0"       # these checks are about the chat / search / raw paths; the computer loop has its own self-test (sham_computer.py)
    from model import ShamSmall, ShamSmallConfig, SpecialTokens

    class Tok:                       # byte-ish tokenizer inside a small text range
        vocab_size = 400

        def encode(self, t):
            return [3 + (ord(c) % 390) for c in t]

        def decode(self, ids):
            return "".join(chr(0x0621 + (i % 40)) for i in ids)

    d = _dt.date(2026, 10, 12)
    assert build_user_text("ما تاريخ اليوم؟", d).startswith("التاريخ اليوم: 2026-10-12 (الاثنين)\n") and build_user_text("what is the date", d).startswith("التاريخ اليوم")
    assert build_user_text("ما عاصمة مصر؟", d) == "ما عاصمة مصر؟" and build_user_text("مرحبا", d) == "مرحبا"     # the line only precedes date questions (as in training)
    assert build_user_text("", d) == "التاريخ اليوم: 2026-10-12 (الاثنين)\n"                                       # the search flow reads the line from the empty prompt
    os.environ["SHAM_STUDIO_DATE"] = "always"
    assert build_user_text("سؤال", d).startswith("التاريخ اليوم: 2026-10-12 (الاثنين)\n")
    os.environ["SHAM_STUDIO_DATE"] = "0"
    assert build_user_text("سؤال", d) == "سؤال" and build_user_text("ما تاريخ اليوم؟", d) == "ما تاريخ اليوم؟"
    os.environ.pop("SHAM_STUDIO_DATE")
    torch.manual_seed(0)
    cfg = ShamSmallConfig(vocab_size=SpecialTokens.RESULT_END + 8, d_model=32, n_layers=1, n_heads=2, n_kv_heads=1, mlp_hidden=64, max_seq_len=1024)
    model = ShamSmall(cfg).train(False)
    seen = []
    out = studio_generate(model, Tok(), "ما هي عاصمة فرنسا؟", 12, today=d, search_fn=lambda q: seen.append(q) or "نتيجة")
    assert isinstance(out, str) and out
    out2 = studio_generate(model, Tok(), "سؤال", 8, today=d, search_fn=None)
    assert isinstance(out2, str) and out2
    assert "sham_studio_chat" in studio_generate(model, Tok(), "#info", 8, today=d) and "2026-10-12" in studio_generate(model, Tok(), "#info", 8, today=d)
    assert isinstance(studio_generate(model, Tok(), "#raw سؤال", 8), str)
    os.environ["SHAM_STUDIO_CHAT"] = "0"
    assert isinstance(studio_generate(model, Tok(), "سؤال", 8), str)
    os.environ.pop("SHAM_STUDIO_CHAT")
    import sham_decoding as _sd                      # empty first answer -> retry in chat layout (never raw), then the honest message
    _orig = _sd.chat_generate_with_search
    _sd.chat_generate_with_search = lambda *a, **k: ([], [])
    import sham_computer as _sc
    _orig_cc = _sc.chat_generate_with_computer
    _sc.chat_generate_with_computer = lambda *a, **k: ([], [])
    calls = []
    _orig_raw = raw_continuation
    globals()["raw_continuation"] = lambda *a, **k: calls.append(1) or "RAW"
    os.environ["SHAM_STUDIO_RAW_FALLBACK"] = "0"      # the default is ON since 2026-11-08; the chat-retry branch is checked with it switched off
    r = studio_generate(model, Tok(), "سؤال", 8, today=d, search_fn=None)
    assert r and r != "RAW" and not calls, r
    globals()["_chat_retry"], _keep = (lambda *a, **k: "نص النموذج"), _chat_retry
    assert studio_generate(model, Tok(), "سؤال", 8, today=d, search_fn=None) == "نص النموذج" and not calls
    os.environ["SHAM_STUDIO_RAW_FALLBACK"] = "1"
    assert studio_generate(model, Tok(), "سؤال", 8, today=d, search_fn=None) == "RAW" and calls
    os.environ.pop("SHAM_STUDIO_RAW_FALLBACK")
    assert _raw_fallback(), "raw generation must be ON by default (owner's order 2026-11-08)"
    globals()["_chat_retry"], globals()["raw_continuation"], _sd.chat_generate_with_search = _keep, _orig_raw, _orig
    _sc.chat_generate_with_computer = _orig_cc
    assert len(_chat_retry(model, Tok(), "سؤال", 8, today=d)) >= 1
    # the engine's thinking / accuracy / speed header: read, removed, clamped; no header = nothing
    assert split_modes("[[sham temp=0.20 think=300]]\nسؤال") == ("سؤال", {"temp": 0.2, "think": 300})
    assert split_modes("[[sham temp=9 think=99999]]\nx")[1] == {"temp": 1.5, "think": 2048}
    assert split_modes("سؤال عادي") == ("سؤال عادي", {}) and split_modes("[[sham temp=abc]]\nx") == ("x", {})
    class Tok2:                      # specials as single ids: <|im_end|> 398, </think> 399
        vocab_size = 398

        def encode(self, t):
            return [398] if t == "<|im_end|>" else [399] if t == "</think>" else [3 + (ord(c) % 380) for c in t]

        def decode(self, ids):
            return "".join(chr(0x0621 + (i % 40)) for i in ids)

    cfgq = ShamSmallConfig(vocab_size=402, d_model=32, n_layers=1, n_heads=2, n_kv_heads=1, mlp_hidden=64, max_seq_len=1024)
    mq = ShamSmall(cfgq).train(False)
    calls = []
    import generate as _g
    _real = _g.generate_tokens
    _g.generate_tokens = lambda *a, **k: (calls.append(k.get("max_new_tokens")), _real(*a, **k))[1]
    a1 = qwen3_chat(mq, Tok2(), "سؤال", 10, temperature=0.2, think_tokens=6)       # a thought of at most 6 tokens, then the answer
    a0 = qwen3_chat(mq, Tok2(), "سؤال", 10, temperature=0.0, think_tokens=0)       # no thought
    _g.generate_tokens = _real
    assert calls == [6, 10], calls        # the thought + its answer use the guarded loop; the plain no-thought answer uses the rolling window (Sham v1's loop), not generate_tokens
    assert isinstance(a1, str) and isinstance(a0, str)
    # token streaming (the Mini App's live view): the streamed pieces reassemble to a prefix of the one-shot answer
    cfgq3 = ShamSmallConfig(vocab_size=402, d_model=32, n_layers=1, n_heads=2, n_kv_heads=1, mlp_hidden=64, max_seq_len=1024, chat_format="qwen3")
    mq3 = ShamSmall(cfgq3).train(False)
    pieces = list(studio_generate_stream(mq3, Tok2(), "سؤال", 10))
    joined = "".join(pieces)
    full = qwen3_chat(mq3, Tok2(), "سؤال", 10, temperature=0.0, think_tokens=0)
    assert pieces and all(isinstance(p, str) for p in pieces), pieces
    assert joined and full.startswith(joined), (joined, full)
    longer = "".join(studio_generate_stream(mq3, Tok2(), "سؤال", 1500))                  # longer than the 1024-token window: the rolling window goes on, no cap/crash
    assert len(longer) > 10, len(longer)                  # (a random toy model may stop early on its end token; the point is that a request beyond the window works)
    print("sham_studio_chat self-test OK")
