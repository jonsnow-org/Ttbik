#!/usr/bin/env python3
"""Live smoke test for Sham v2's native-role Qwen3 chat API."""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Owner 2026-12-02: the official serving path is the international Studio. The cn Studio is
# training and explicit necessity only (SHAM_V2_CN_FALLBACK=1). A CN-only run may set SHAM_V2_URL
# and SHAM_V2_EXPECTED_MODEL explicitly. Do not use Nova's empty 16 GB cn Studio.
DEFAULT_V2_URL = "https://studio-jonjithup-sham-v2-server.api-inference.modelscope.ai"
DEFAULT_V2_MODEL = "Jonjithup/sham-v2"
DEFAULT_V2_CN_URL = "https://studio-novaai2026-sham-v2-server.api-inference.modelscope.net"
DEFAULT_V2_CN_MODEL = "novaai2026/sham-v2"
BASE = (os.environ.get("SHAM_V2_URL") or DEFAULT_V2_URL).strip().rstrip("/")
EXPECTED_MODEL = (os.environ.get("SHAM_V2_EXPECTED_MODEL") or DEFAULT_V2_MODEL).strip() or DEFAULT_V2_MODEL


def cn_fallback_on() -> bool:
    return bool(re.match(r"^(1|true|yes)$", (os.environ.get("SHAM_V2_CN_FALLBACK") or "").strip(), re.I))


def token_for(base: str) -> str:
    """International Studios use the international token; cn uses the cn token. Never mix them."""
    if "modelscope.ai" in (base or "").lower():
        return (os.environ.get("MODELSCOPE_AI_TOKEN") or os.environ.get("MODELSCOPE_TOKEN") or os.environ.get("MODELSCOPE_API_TOKEN") or "").strip()
    return (os.environ.get("MODELSCOPE_TOKEN") or os.environ.get("MODELSCOPE_API_TOKEN") or "").strip()


TOKEN = token_for(BASE)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)
def _http_error_text(exc: HTTPError) -> str:
    """Status and a short body for diagnosis. Never include tokens or Authorization values."""
    raw = ""
    try:
        raw = exc.read().decode("utf-8", errors="replace")[:200]
    except Exception:
        raw = ""
    raw = re.sub(r"(?i)bearer\s+\S+", "Bearer ***", raw)
    raw = re.sub(r"(?i)(authorization|api[_-]?key|token)\s*[:=]\s*\S+", r"\1=***", raw)
    return f"HTTP {exc.code} {exc.reason}" + (f": {raw}" if raw else "")


def request_json(url: str, method: str = "GET", payload: dict | None = None, timeout: int = 45):
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8") if payload is not None else None
    # the shared gateway answers 429/502-504 when several live checks hit it at once: wait and retry a few times
    waits = [3, 8, 15, 30]
    for attempt in range(len(waits) + 1):
        req = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=timeout) as res:
                return json.loads(res.read().decode("utf-8"))
        except HTTPError as exc:
            # 404 here means ModelScope has no domain for the Studio yet (it is restarting), and 500/502-504 mean the worker
            # or gateway is coming back. A live run showed exactly that: two checks passed, then 500 and three 404s while the
            # Studio restarted -- reported as "the model failed" though nothing was wrong with the model. Still bounded.
            if exc.code not in (404, 429, 500, 502, 503, 504) or attempt == len(waits):
                path = url.split("?", 1)[0]
                raise RuntimeError(f"{path}: {_http_error_text(exc)}") from exc
            time.sleep(waits[attempt])


def unwrap_line(line: str):
    if not line.startswith("data:"):
        return None
    try:
        values = json.loads(line[5:].strip())
    except json.JSONDecodeError:
        return None
    value = values[0] if isinstance(values, list) and values else values
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value



def apply_cn_fallback_if_international_is_blocked() -> None:
    """One probe of the international primary. On 403/401/blacklist, and only when the explicit
    flag is on, retarget official smoke to the existing sham-v2 cn Studio (not Nova's 16 GB box).
    When the ban is lifted the probe succeeds and this function leaves the international target."""
    global BASE, TOKEN, EXPECTED_MODEL
    if not cn_fallback_on():
        return
    if "modelscope.ai" not in BASE.lower():
        return
    try:
        request_json(f"{BASE}/", "GET", None, timeout=20)
        return
    except Exception as exc:  # noqa: BLE001 - a single probe; 403 is the reason we fall back
        text = f"{type(exc).__name__}: {exc}"
        if not re.search(r"403|401|blacklist|blacklisted|PermissionDenied", text, re.I):
            return
    print("International Studio refused (blocked account); SHAM_V2_CN_FALLBACK=1 — official smoke uses the cn sham-v2 Studio.", flush=True)
    BASE = DEFAULT_V2_CN_URL
    EXPECTED_MODEL = DEFAULT_V2_CN_MODEL
    TOKEN = token_for(BASE)


class StudioBusy(RuntimeError):
    """The Studio answered 'شام مشغول بطلب آخر الآن' — it has ONE slot, so a second probe (or the owner's chat) made
    every check fail at once and the run looked like a broken model. That is a wait, not a failure."""


# generate_tldm Interface inputs, in order (app.py). Named POST to /call/v2/generate_tldm fails on
# modelscope.ai (Nova live 2026-11-29 HTTP 500; Sham Pro deploy 46864728392 HTTP 401).
def tldm_data(payload: dict) -> list:
    def s(key: str, default: str = "") -> str:
        v = payload.get(key, default)
        return "" if v is None else str(v)
    def n(key: str, default: float) -> float:
        v = payload.get(key, default)
        try:
            return float(v) if v is not None and v != "" else float(default)
        except (TypeError, ValueError):
            return float(default)
    return [
        s("messages_json"), s("session"), n("max_new_tokens", 512), n("tldm_flag", 1),
        s("confirm_cmd"), n("confirm_ok", 0), s("deny_list"), n("owner", 0),
        s("resume_tool_name"), s("resume_tool_arguments_json"), s("resume_tool_result"),
        n("resume_tool_error", 0), s("resume_tool_request_id"),
    ]


def call(api: str, payload: dict, timeout: int = 180):
    # generate_tldm: positional list on the plain endpoint. Other APIs keep the named /v2/ route.
    if api == "generate_tldm":
        submitted = request_json(f"{BASE}/gradio_api/call/generate_tldm", "POST", {"data": tldm_data(payload)}, timeout=40)
    else:
        submitted = request_json(f"{BASE}/gradio_api/call/v2/{api}", "POST", payload, timeout=40)
    event_id = submitted.get("event_id")
    if not event_id:
        raise RuntimeError(f"{api}: no event_id returned")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        req = Request(f"{BASE}/gradio_api/call/{api}/{event_id}", headers={"Authorization": f"Bearer {TOKEN}"})
        try:
            with urlopen(req, timeout=min(30, max(5, int(deadline - time.monotonic())))) as res:
                while time.monotonic() < deadline:
                    line = res.readline()
                    if not line:
                        break
                    value = unwrap_line(line.decode("utf-8", errors="replace"))
                    if value is not None:
                        if isinstance(value, dict) and value.get("type") == "busy":
                            raise StudioBusy(str(value.get("text") or "busy")[:200])
                        return value
        except (TimeoutError, URLError, OSError):
            pass
        time.sleep(1)
    raise TimeoutError(f"{api}: timed out after {timeout}s")


def retry_busy(check, attempts: int = 4, wait: int = 20):
    """Run a check; when the single-slot Studio is busy with someone else's request, wait and try again a few times."""
    for attempt in range(1, attempts + 1):
        try:
            return check()
        except StudioBusy as exc:
            if attempt == attempts:
                raise
            print(f"   Studio busy ({exc}) — waiting {wait}s, attempt {attempt + 1}/{attempts}", flush=True)
            time.sleep(wait)



def chat(messages: list[dict], max_new_tokens: int = 256) -> str:
    result = call("generate_chat", {
        "messages_json": json.dumps(messages, ensure_ascii=False),
        "max_new_tokens": max_new_tokens,
        "temperature": 0.2,
        "think_tokens": 0,
    }, timeout=240)
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except json.JSONDecodeError:
            result = {"type": "text", "text": result}
    if not isinstance(result, dict) or result.get("type") != "text":
        raise RuntimeError(f"generate_chat did not return text: {str(result)[:300]}")
    answer = str(result.get("text") or "").strip()
    if not answer:
        raise RuntimeError("generate_chat returned an empty answer")
    return answer




def native_model_terminal_smoke() -> None:
    """Have Sham v2 choose computer_run itself, then execute that exact safe call on its own Studio."""
    marker = "SHAM_V2_MODEL_TERMINAL_TOOL_OK"
    session = f"ci-sham-v2-agent:{os.environ.get('GITHUB_RUN_ID', 'manual')}:{uuid.uuid4().hex[:10]}"
    tools = [{
        "type": "function",
        "function": {
            "name": "computer_run",
            "description": "Run a real Bash command in the selected model's persistent Linux computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Bash command"},
                    "cwd": {"type": "string"},
                    "timeout": {"type": "number"},
                },
                "required": ["command"],
            },
        },
    }]
    command = f"printf '{marker}'; id -u"
    prompt = (
        "أنت وكيل يعمل على حاسوب Linux خاص بالنموذج المحدد.\n"
        "الأدوات المتاحة لك:\n"
        "- computer_run(command, cwd?, timeout?) — نفّذ أمراً حقيقياً في طرفيتك الدائمة.\n"
        "طلب المستخدم: اختبر الطرفية الآن. استدعِ computer_run مرة واحدة فقط، "
        "واجعل arguments.command يساوي حرفياً هذا الأمر الآمن: " + command + ". "
        "لا تكتب إجابة نهائية قبل استدعاء الأداة."
    )
    response = call("agent_step", {
        "prompt": prompt,
        "tools_json": json.dumps(tools, ensure_ascii=False, separators=(",", ":")),
        "max_new_tokens": 192,
        "session": session,
    }, timeout=240)
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except json.JSONDecodeError:
            raise RuntimeError("agent_step did not return a structured result")
    # Sham v2's computer is part of the model's OWN loop (owner 2026-11-08): the model writes computer_run, the Studio runs it inside the serving process and the reply is one
    # embedded_step (the call + its result) that the app records and then asks again: one short Studio call per step, never a long open connection.
    if not isinstance(response, dict) or response.get("type") != "embedded_step":
        raise RuntimeError("Sham v2 did not run computer_run inside its own loop: " + str(response)[:280])
    fn = (response.get("tool_call") or {}).get("function") or {}
    if fn.get("name") != "computer_run":
        raise RuntimeError("Sham v2 chose a tool other than computer_run: " + str(fn)[:160])
    generated_command = str((json.loads(fn.get("arguments") or "{}")).get("command") or "")
    safe_command = re.fullmatch(r"\s*printf\s+(['\"])"+re.escape(marker)+r"\1\s*;\s*id\s+-u\s*", generated_command)
    if not safe_command:
        raise RuntimeError("Sham v2 requested an unexpected terminal command: " + generated_command[:120])
    output = str(response.get("result") or "")
    if marker not in output:
        raise RuntimeError("Sham v2's embedded computer did not run the command: " + output[:180])
    uid = output.splitlines()[-1].strip() if output.splitlines() else ""
    if uid == "0":
        raise RuntimeError("Sham v2 computer terminal unexpectedly executed as root")
    print(f"PASS Sham v2 itself selected computer_run and its own embedded computer ran it inside the model's loop (uid={uid})", flush=True)

    # The Studio has one slot. Live 46864728392: the computer_run step passed, then the follow-up
    # agent_step (96 tokens, no tools) timed out at 180s because the previous call had just released
    # the lock. Wait for the slot to settle, give the follow-up the same 300s budget as generate_tldm,
    # and retry once after another short wait if it still times out.
    time.sleep(20)
    follow_up = {
        "prompt": (
            "نتيجة أداة computer_run التي استدعيتها: " + output[:240] +
            "\\nأخبر المستخدم باختصار أن الأمر نُفّذ بالفعل، واذكر الرمز " + marker + ". لا تستدع أي أداة."
        ),
        "tools_json": "[]",
        "max_new_tokens": 96,
        "session": session,
    }
    final = None
    last_timeout = None
    for attempt in (1, 2):
        try:
            final = call("agent_step", follow_up, timeout=300)
            break
        except TimeoutError as exc:
            last_timeout = exc
            if attempt == 2:
                raise
            print(f"   agent_step follow-up timed out — waiting 20s, attempt {attempt + 1}/2", flush=True)
            time.sleep(20)
    if last_timeout and final is None:
        raise last_timeout
    if isinstance(final, str):
        try:
            final = json.loads(final)
        except json.JSONDecodeError:
            raise RuntimeError("Sham v2 did not return a final tool-result response")
    if not isinstance(final, dict) or final.get("type") != "text" or marker not in str(final.get("text") or ""):
        raise RuntimeError("Sham v2 did not correctly read the computer tool result")
    print("PASS Sham v2 read the real terminal result and answered from it", flush=True)


def stream_pieces(messages: list[dict], max_new_tokens: int = 96, timeout: int = 240) -> list[str]:
    """generate_chat_stream: every SSE data line until 'complete' (one line per piece the model wrote)."""
    submitted = request_json(f"{BASE}/gradio_api/call/v2/generate_chat_stream", "POST", {
        "messages_json": json.dumps(messages, ensure_ascii=False), "max_new_tokens": max_new_tokens, "temperature": 0.2, "think_tokens": 0}, timeout=40)
    event_id = submitted.get("event_id")
    if not event_id:
        raise RuntimeError("generate_chat_stream: no event_id returned")
    pieces: list[str] = []
    event = ""
    req = Request(f"{BASE}/gradio_api/call/generate_chat_stream/{event_id}", headers={"Authorization": f"Bearer {TOKEN}"})
    with urlopen(req, timeout=timeout) as res:
        for raw in res:
            line = raw.decode("utf-8", errors="replace").rstrip("\n")
            if line.startswith("event:"):
                event = line[6:].strip()
                if event == "error":
                    raise RuntimeError("generate_chat_stream returned an error event")
                continue
            value = unwrap_line(line)
            if value is None:
                continue
            if event == "complete":
                break
            if isinstance(value, dict) and value.get("type") == "error":
                raise RuntimeError("generate_chat_stream error: " + str(value.get("text"))[:200])
            if isinstance(value, str) and value:
                pieces.append(value)
    return pieces


def streaming_smoke() -> None:
    pieces = stream_pieces([{"role": "user", "content": "اكتب جملتين عن دمشق."}], 64)
    text = "".join(pieces).strip()
    if len(pieces) < 2 or not text:
        raise RuntimeError(f"generate_chat_stream did not stream (pieces={len(pieces)}): {text[:200]!r}")
    print(f"PASS Sham v2 streamed {len(pieces)} pieces: {text[:160]}")


def factual_and_multiturn_smoke() -> None:
    answer = chat([{"role": "user", "content": "ما عاصمة سوريا؟"}], 128)
    if answer.strip() == "ما عاصمة سوريا؟":
        raise RuntimeError("model returned the question verbatim")
    if "دمشق" not in answer:
        raise RuntimeError(f"model failed the Syria-capital smoke check: {answer[:240]!r}")
    print(f"PASS Sham v2 factual response: {answer[:300]}")
    latin_words = re.findall(r"[A-Za-z]{3,}", answer)
    if len(latin_words) > 2:      # an Arabic answer that drifts into English words is a quality warning, not a failure
        print(f"WARN Sham v2 answer mixes scripts ({len(latin_words)} Latin words): {' '.join(latin_words[:6])}")

    followup = chat([
        {"role": "user", "content": "اسمي سارة."},
        {"role": "assistant", "content": "مرحباً سارة."},
        {"role": "user", "content": "ما اسمي؟"},
    ], 128)
    print(f"PASS Sham v2 multi-turn response: {followup[:240]}")


# Short, long, and multi-turn questions plus one computer task. Until 2026-12-02 the smoke sent only
# «how many files are in this folder?» to generate_tldm and treated a working command as the only success;
# the head's fixed apology then failed every CN/international deploy from 30 November, including after #1523.
# generate_tldm must never return those lines: conversation and head failures are answered by the body.
TLDM_FIXED_LINES = ("تعذّر عليّ تحديد أمر مناسب لهذا الطلب.", "I could not finish within the allowed number of steps.")

TLDM_CASES = (
    {"id": "short", "messages": [{"role": "user", "content": "مرحبا"}]},
    {"id": "short-factual", "messages": [{"role": "user", "content": "ما عاصمة سوريا؟"}], "expect_any": ("دمشق", "Damascus")},
    {"id": "long", "messages": [{"role": "user", "content": (
        "اشرح لي باختصار كيف أرتّب مجلد مشاريع البرمجة عندي، مع ذكر ثلاث خطوات عملية واضحة "
        "ولماذا كل واحدة مفيدة، ثم اختم بجملة واحدة عن الفائدة العامة للترتيب."
    )}], "max_new_tokens": 64, "timeout": 420},
    {"id": "multi-turn", "messages": [
        {"role": "user", "content": "اسمي سارة."},
        {"role": "assistant", "content": "مرحباً سارة."},
        {"role": "user", "content": "ما اسمي؟"},
    ], "expect": "سارة"},
    {"id": "computer", "messages": [{"role": "user", "content": "how many files are in this folder?"}], "computer": True},
)


def tldm_smoke(status: dict) -> None:
    """T-LDM on the published head (novaai2026/sham2-tldm-head). Until it is published the Studio reports tldm_head=false: SKIP, not a failure."""
    if not status.get("tldm_head"):
        print(f"SKIP T-LDM: the Sham 2 head is not published yet ({status.get('tldm_repo') or 'novaai2026/sham2-tldm-head'})")
        return
    failures = []
    for case in TLDM_CASES:
        session = f"ci-tldm-sham_v2:{case['id']}:{os.environ.get('GITHUB_RUN_ID', 'manual')}:{uuid.uuid4().hex[:8]}"
        try:
            res = call("generate_tldm", {
                "messages_json": json.dumps(case["messages"], ensure_ascii=False),
                "session": session, "max_new_tokens": int(case.get("max_new_tokens") or 256), "tldm_flag": 1,
                "confirm_cmd": "", "confirm_ok": 0, "deny_list": "", "owner": 0,
            }, timeout=int(case.get("timeout") or 300))
            if isinstance(res, str):
                try:
                    res = json.loads(res)
                except json.JSONDecodeError:
                    raise RuntimeError("generate_tldm did not return JSON: " + res[:200])
            if not isinstance(res, dict) or res.get("type") not in ("text", "confirm", "tool_request") or not res.get("tldm"):
                raise RuntimeError("T-LDM did not answer from the published head: " + json.dumps(res, ensure_ascii=False)[:300])
            if res.get("computer") != "model_computer":
                raise RuntimeError("T-LDM did not run on Sham 2's own computer: " + json.dumps(res, ensure_ascii=False)[:200])
            ok, why = tldm_verdict(res, case)
            if not ok:
                raise RuntimeError(why)
            print(f"PASS Sham 2 T-LDM {case['id']} ({why}): {str(res.get('text') or res.get('tool_name') or '')[:160]}")
        except Exception as exc:  # noqa: BLE001 - collected so every question is tried
            failures.append(f"{case['id']}: {type(exc).__name__}: {str(exc)[:240]}")
            print("FAIL T-LDM " + failures[-1])
            # A timed-out generate_tldm may still hold the Studio's one slot; wait before the next case
            # so a single slow answer does not make the rest time out as well (CN live #1539/#1540).
            if isinstance(exc, TimeoutError):
                time.sleep(20)
    if failures:
        raise RuntimeError(f"{len(failures)}/{len(TLDM_CASES)} T-LDM case(s) failed: " + " | ".join(failures))


def tldm_verdict(res: dict, case: dict | None = None) -> tuple[bool, str]:
    """Success: generate_tldm never returns the head's fixed apology, and the text is a real answer
    (from the body on conversation / head failure, or from the head after a command). A confirmation
    or a read-only tool request is also a pass. A computer case may include working commands, but a
    readable body answer without a command is enough — the native terminal smoke already checks computer_run."""
    case = case or {}
    if res.get("type") == "confirm":
        return (True, "approval asked for: " + str(res.get("command") or "")[:80]) if str(res.get("command") or "").strip() else (False, "a confirmation without a command")
    if res.get("type") == "tool_request":
        name = str(res.get("tool_name") or "").strip()
        return (True, "tool requested: " + name[:80]) if name else (False, "a tool request without a name")
    text = str(res.get("text") or "").strip()
    steps = [s for s in (res.get("computer_steps") or []) if isinstance(s, dict)]
    worked = [s for s in steps if s.get("ok") is not False and str(s.get("command") or "").strip()]
    if text in TLDM_FIXED_LINES:
        return False, f"the head's fixed line {text!r} ({len(steps)} command(s) run)"
    if not text or "\ufffd" in text:
        return False, f"unreadable reply {text[:80]!r} after {len(worked)} working command(s)"
    last_user = ""
    msgs = case.get("messages") or []
    if msgs and isinstance(msgs[-1], dict):
        last_user = str(msgs[-1].get("content") or "").strip()
    if last_user and text == last_user:
        return False, "model returned the question verbatim"
    needles = tuple(case.get("expect_any") or (() if not case.get("expect") else (case.get("expect"),)))
    if needles:
        low = text.lower()
        if not any(str(n) in text or str(n).lower() in low for n in needles if str(n).strip()):
            wanted = " or ".join(repr(str(n)) for n in needles)
            return False, f"expected {wanted} in the answer: {text[:160]!r}"
    if worked:
        return True, f"{len(worked)} working command(s): {str(worked[0].get('command'))[:60]}"
    via = "body" if res.get("body") else "text"
    return True, f"{via} answer, no command required ({len(text)} chars)"


def main() -> int:
    apply_cn_fallback_if_international_is_blocked()
    if not TOKEN:
        raise RuntimeError("MODELSCOPE_TOKEN is missing")
    if "sham-v1" in BASE.lower() or "nova-inference-server" in BASE.lower() or "coder-inference" in BASE.lower():
        raise RuntimeError("Refusing to test a non-v2 Studio URL")
    if "sham-v2-server" not in BASE.lower():
        raise RuntimeError("Refusing to test anything except Sham v2's dedicated primary Studio")

    status = None
    deadline = time.time() + 300
    while time.time() < deadline:
        try:
            status = call("status", {}, timeout=30)
        except (TimeoutError, URLError, OSError) as exc:
            # During a Studio restart ModelScope may briefly return HTTP 404/503.
            # Treat that as "deploying" and retry within the same 300s deadline.
            status = {"phase": "deploying", "error": type(exc).__name__}
            time.sleep(5)
            continue
        if isinstance(status, str):
            try:
                status = json.loads(status)
            except json.JSONDecodeError:
                status = {}
        context = int(status.get("context_tokens") or 0) if isinstance(status, dict) else 0
        if (isinstance(status, dict) and status.get("phase") == "ready"
                and status.get("model") == EXPECTED_MODEL and context >= 4096):
            break
        # The runtime-code publish and Studio restart are triggered by the same push.
        # Wait for the new worker instead of failing against the old ready worker.
        time.sleep(5)
    if not isinstance(status, dict) or status.get("phase") != "ready":
        raise RuntimeError(f"Sham v2 Studio is not ready: {json.dumps(status, ensure_ascii=False)[:500]}")
    if status.get("model") != EXPECTED_MODEL:
        raise RuntimeError(f"Wrong model in v2 Studio: {status.get('model')!r}")
    context = int(status.get("context_tokens") or 0)
    if context < 4096:
        raise RuntimeError(f"v2 context did not reach 4096 tokens before the 300s deadline (reported {context}); check the Studio deploy logs")

    identity = retry_busy(lambda: chat([{"role": "user", "content": "من أنت؟"}], 160))
    if not identity or not identity.strip():
        raise RuntimeError("Sham v2 identity prompt returned an empty answer")
    # The live self-name is Sham Pro / «شام برو», from the identity LoRA in the published head (applied to the body at start, every chat).
    # Before the head is published (status identity_lora=false) a donor that still says Qwen is reported, not failed, so media smoke can run.
    wrong = re.search(r"qwen|alibaba|openai|chatgpt|gpt-?\d|claude", identity, re.I) or not re.search(r"شام\s*برو|sham\s*pro", identity, re.I)
    failures: list[str] = []
    if wrong and status.get("identity_lora"):
        failures.append(f"Sham Pro identity LoRA is applied but the model does not answer as Sham Pro: {identity[:240]!r}")
        print("FAIL " + failures[-1])
    elif wrong:
        print(f"KNOWN_FAILURE Sham Pro identity: head not published/applied yet ({status.get('identity_lora_why') or 'no head'}): {identity[:240]!r}")
    else:
        print(f"PASS Sham Pro model-authored identity response (wording unrestricted, but it is Sham Pro): {identity[:240]}")

    # every check runs (one failure does not hide the others); the script fails at the end
    for check in (factual_and_multiturn_smoke, streaming_smoke, native_model_terminal_smoke, lambda: tldm_smoke(status)):
        try:
            retry_busy(check)
        except Exception as exc:  # noqa: BLE001 - reported, then the next check runs
            failures.append(f"{type(exc).__name__}: {str(exc)[:300]}")
            print("FAIL " + failures[-1])
    if failures:
        raise RuntimeError(f"{len(failures)} Sham v2 chat check(s) failed: " + " | ".join(f[:160] for f in failures))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
