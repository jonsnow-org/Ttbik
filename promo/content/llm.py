"""Free LLM access for the content engine, tried in order until one gives a valid answer:
1. GitHub Models (the workflow's own GITHUB_TOKEN with `models: read`; free tier),
2. Groq (GROQ_API_KEY, free tier),
3. Cloudflare Workers AI (CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN, inside the free daily allowance),
4. OpenRouter free models (OPENROUTER_API_KEY).
Nothing paid. The live model list of each provider decides which preferred models exist. Each answer must be JSON and pass the
caller's checks; a rejected answer gets one correction round on the same model, then the next model is tried.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any

UA = "sham-ai-content-engine"
CF = "https://api.cloudflare.com/client/v4/accounts/{acc}/ai/v1"

# (name, chat url, models url or None, key env, preferred model patterns (live list) or fixed ids, JSON mode)
PROVIDERS: list[tuple[str, str, str | None, str, list[str], bool]] = [
    ("github", "https://models.github.ai/inference/chat/completions", None, "GITHUB_TOKEN",
     ["openai/gpt-4.1", "openai/gpt-4o", "openai/gpt-4.1-mini"], True),
    ("groq", "https://api.groq.com/openai/v1/chat/completions", "https://api.groq.com/openai/v1/models", "GROQ_API_KEY",
     [r"^openai/gpt-oss-120b$", r"^moonshotai/kimi-k2", r"^llama-3\.3-70b", r"^qwen/qwen3", r"^meta-llama/llama-4-maverick", r"^openai/gpt-oss-20b$"], False),
    ("cloudflare", CF + "/chat/completions", None, "CLOUDFLARE_API_TOKEN",
     ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"], False),
    ("openrouter", "https://openrouter.ai/api/v1/chat/completions", "https://openrouter.ai/api/v1/models", "OPENROUTER_API_KEY",
     [r"^deepseek/deepseek-(chat|v3).*:free$", r"^qwen/qwen3-235b.*:free$", r"^meta-llama/llama-3\.3-70b-instruct:free$", r"^google/gemma-.*:free$"], False),
]
_models: dict[str, list[str]] = {}


def _headers(key: str, url: str = "") -> dict[str, str]:
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA}
    if "github.ai" in url:
        h.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    return h


def _read(r: Any) -> Any:
    raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError(f"HTTP {r.status} non-JSON reply ({r.headers.get('content-type')}): {raw[:120]!r}") from None


def _url(u: str) -> str:
    return u.replace("{acc}", os.environ.get("CLOUDFLARE_ACCOUNT_ID", ""))


def _post(url: str, key: str, body: dict[str, Any], timeout: int = 150) -> dict[str, Any]:
    req = urllib.request.Request(_url(url), data=json.dumps(body).encode("utf-8"), method="POST", headers=_headers(key, url))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return _read(r)


def models_for(name: str, list_url: str | None, key: str, prefs: list[str]) -> list[str]:
    """The provider's live model ids, best first by our preference list (at most 3)."""
    if name in _models:
        return _models[name]
    if list_url is None:
        _models[name] = prefs[:3] if (name != "cloudflare" or os.environ.get("CLOUDFLARE_ACCOUNT_ID")) else []
        return _models[name]
    try:
        with urllib.request.urlopen(urllib.request.Request(list_url, headers=_headers(key)), timeout=30) as r:
            data = _read(r)
        rows = data.get("data", data) if isinstance(data, dict) else data
        ids = [str(m.get("id") or m.get("name") or "") for m in rows if isinstance(m, dict)]
        if "--probe" in sys.argv:
            print(name, "has", ", ".join(sorted(i for i in ids if name != "openrouter" or i.endswith(":free")))[:1500], flush=True)
    except urllib.error.HTTPError as e:
        print(f"{name}: model list HTTP {e.code} {e.read().decode('utf-8', 'replace')[:120]}", file=sys.stderr, flush=True)
        ids = []
    except Exception as e:  # noqa: BLE001
        print(f"{name}: model list unavailable ({str(e)[:160]})", file=sys.stderr, flush=True)
        ids = []
    picked: list[str] = []
    for pat in prefs:
        for i in sorted(ids):
            if re.search(pat, i, re.I) and i not in picked:
                picked.append(i)
                break
    _models[name] = picked[:3]
    return _models[name]


def extract_json(text: str) -> Any:
    """The first JSON object or array in a model answer (models sometimes wrap it in prose, a code fence or a reasoning block)."""
    t = re.sub(r"<think>.*?</think>", "", text.strip(), flags=re.S).strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start, end = t.find(open_c), t.rfind(close_c)
        if start >= 0 and end > start:
            try:
                return json.loads(t[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError(f"no JSON in the answer: {t[:100]!r}")


def _wait_hint(detail: str) -> float:
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", detail)
    if not m:
        return 20.0
    return min(75.0, float(m.group(1) or 0) * 60 + float(m.group(2)) + 1)


def chat_json(system: str, user: str, temperature: float = 0.8, max_tokens: int = 3000, validate=None) -> tuple[Any, str]:
    """Returns (parsed JSON, "provider/model"). `validate(obj)` may raise ValueError to reject an answer."""
    errors: list[str] = []
    for name, url, list_url, env, prefs, json_mode in PROVIDERS:
        key = os.environ.get(env, "").strip()
        if not key:
            errors.append(f"{name}: no key")
            continue
        models = models_for(name, list_url, key, prefs)
        if not models:
            errors.append(f"{name}: no usable model")
        for model in models:
            base: dict[str, Any] = {"model": model, "temperature": temperature, "max_tokens": max_tokens}
            if "gpt-oss" in model:  # reasoning models: keep the thinking short so the answer fits
                base["reasoning_effort"] = "low"
                base["max_tokens"] = max_tokens + 1500
            elif name == "groq":  # per-minute output limits of the free tier
                base["max_tokens"] = min(max_tokens, 3000)
            if json_mode:
                base["response_format"] = {"type": "json_object"}
            messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
            fixes = waits = 0
            while True:
                try:
                    data = _post(url, key, {**base, "messages": messages})
                    text = data["choices"][0]["message"].get("content") or ""
                    obj = extract_json(text)
                    if validate:
                        try:
                            validate(obj)
                        except ValueError as bad:
                            if fixes == 0:  # one correction round: show the model its answer and what to fix
                                fixes += 1
                                errors.append(f"{name}/{model}: rejected ({str(bad)[:100]}), asking for a fix")
                                messages = messages[:2] + [{"role": "assistant", "content": text[:12000]},
                                                           {"role": "user", "content": f"Your JSON was rejected: {bad}. Return the full corrected JSON only."}]
                                continue
                            raise
                    return obj, f"{name}/{model}"
                except urllib.error.HTTPError as e:
                    try:
                        detail = e.read().decode("utf-8", "replace")[:300].replace("\n", " ")
                    except Exception:  # noqa: BLE001
                        detail = ""
                    errors.append(f"{name}/{model}: HTTP {e.code} {detail[:160]}")
                    if e.code == 429 and waits < 2:  # per-minute limits: wait as told, then the same model again
                        waits += 1
                        time.sleep(_wait_hint(detail))
                        continue
                    break
                except Exception as e:  # noqa: BLE001 - any other failure moves on to the next model
                    errors.append(f"{name}/{model}: {str(e)[:160]}")
                    break
    print("LLM attempts failed:\n" + "\n".join(errors), file=sys.stderr, flush=True)
    raise RuntimeError("no free model answered")


def _probe_github() -> None:
    key = os.environ.get("GITHUB_TOKEN", "").strip()
    if not key:
        return
    body = {"model": "openai/gpt-4.1-mini", "messages": [{"role": "user", "content": "Say ok"}], "max_tokens": 5}
    for url in ("https://models.github.ai/inference/chat/completions", "https://models.github.ai/orgs/jonsnow-org/inference/chat/completions",
                "https://models.inference.ai.azure.com/chat/completions"):
        for accept in ("application/json", "application/vnd.github+json"):
            h = {**_headers(key, url), "Accept": accept}
            try:
                req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers=h)
                with urllib.request.urlopen(req, timeout=30) as r:
                    print("github probe", url, accept, r.status, r.headers.get("content-type"), r.read()[:80], flush=True)
            except urllib.error.HTTPError as e:
                print("github probe", url, accept, e.code, e.read()[:120], flush=True)
            except Exception as e:  # noqa: BLE001
                print("github probe", url, accept, str(e)[:100], flush=True)


if __name__ == "__main__" and "--probe" in sys.argv:
    _probe_github()
    # which free models are available right now (names only; keys are never printed)
    for name, _u, list_url, env, prefs, _j in PROVIDERS:
        key = os.environ.get(env, "").strip()
        print(name, "key" if key else "no key", models_for(name, list_url, key, prefs) if key else [], flush=True)
