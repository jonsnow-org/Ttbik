"""Free LLM access for the content engine, tried in order until one answers:
1. GitHub Models (the workflow's own GITHUB_TOKEN with `models: read`; free tier),
2. Groq (GROQ_API_KEY, free tier),
3. OpenRouter free models (OPENROUTER_API_KEY).
Nothing paid. Each call asks for JSON and is validated by the caller; a provider that fails or returns bad JSON is skipped.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
from typing import Any

PROVIDERS = [
    # (name, chat url, models url, env var for the key, preferred model patterns in order; the live model list decides what exists)
    ("github", "https://models.github.ai/inference/chat/completions", "https://models.github.ai/catalog/models", "GITHUB_TOKEN",
     [r"^openai/gpt-4\.1$", r"^openai/gpt-4o$", r"^openai/gpt-5(-chat)?$", r"^deepseek/deepseek-v3", r"^openai/gpt-4\.1-mini$", r"^meta/(meta-)?llama-3\.3-70b"]),
    ("groq", "https://api.groq.com/openai/v1/chat/completions", "https://api.groq.com/openai/v1/models", "GROQ_API_KEY",
     [r"^openai/gpt-oss-120b$", r"^moonshotai/kimi-k2", r"^llama-3\.3-70b", r"^qwen/qwen3-32b$", r"^meta-llama/llama-4-maverick", r"^openai/gpt-oss-20b$"]),
    ("openrouter", "https://openrouter.ai/api/v1/chat/completions", "https://openrouter.ai/api/v1/models", "OPENROUTER_API_KEY",
     [r"^deepseek/deepseek-chat.*:free$", r"^deepseek/deepseek-v3.*:free$", r"^qwen/qwen3-235b.*:free$", r"^meta-llama/llama-3\.3-70b-instruct:free$", r"^google/gemma-3-27b-it:free$", r":free$"]),
]
_models: dict[str, list[str]] = {}


def _get_json(url: str, key: str) -> Any:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "sham-ai-content-engine"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def models_for(name: str, url: str, key: str, prefs: list[str]) -> list[str]:
    """The provider's live model ids, best first by our preference list (at most 4)."""
    if name in _models:
        return _models[name]
    try:
        data = _get_json(url, key)
        rows = data.get("data", data) if isinstance(data, dict) else data
        ids = [str(m.get("id") or m.get("name") or "") for m in rows if isinstance(m, dict)]
    except Exception as e:  # noqa: BLE001
        print(f"{name}: model list unavailable ({str(e)[:80]})", file=sys.stderr)
        ids = []
    picked: list[str] = []
    for pat in prefs:
        for i in sorted(ids):
            if re.search(pat, i, re.I) and i not in picked:
                picked.append(i)
                break
    _models[name] = picked[:4]
    return _models[name]


def _post(url: str, key: str, body: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json",
        "User-Agent": "sham-ai-content-engine",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError(f"HTTP {r.status} non-JSON reply ({r.headers.get('content-type')}): {raw[:120]!r}") from None


def extract_json(text: str) -> Any:
    """The first JSON object or array in a model answer (models sometimes wrap it in prose or a code fence)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start = t.find(open_c)
        end = t.rfind(close_c)
        if start >= 0 and end > start:
            try:
                return json.loads(t[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError("no JSON in the answer")


def chat_json(system: str, user: str, temperature: float = 0.8, max_tokens: int = 3000, validate=None) -> tuple[Any, str]:
    """Returns (parsed JSON, "provider/model"). `validate(obj)` may raise ValueError to reject an answer and try the next model."""
    errors = []
    for name, url, list_url, env, prefs in PROVIDERS:
        key = os.environ.get(env, "").strip()
        if not key:
            errors.append(f"{name}: no key")
            continue
        models = models_for(name, list_url, key, prefs)
        if not models:
            errors.append(f"{name}: no usable model")
        for model in models:
            body = {
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            }
            if name != "openrouter":
                body["response_format"] = {"type": "json_object"}
            messages = body["messages"]
            fixes = 0
            for attempt in range(3):
                try:
                    data = _post(url, key, {**body, "messages": messages})
                    text = data["choices"][0]["message"]["content"] or ""
                    try:
                        obj = extract_json(text)
                    except ValueError:
                        raise ValueError(f"no JSON in the answer: {text[:100]!r}") from None
                    if validate:
                        try:
                            validate(obj)
                        except ValueError as bad:
                            # one correction round on the same model: show it its answer and what to fix
                            if fixes == 0:
                                fixes += 1
                                errors.append(f"{name}/{model}: rejected ({str(bad)[:100]}), asking for a fix")
                                messages = messages[:2] + [{"role": "assistant", "content": text[:12000]},
                                                           {"role": "user", "content": f"Your JSON was rejected: {bad}. Return the full corrected JSON only."}]
                                continue
                            raise
                    return obj, f"{name}/{model}"
                except urllib.error.HTTPError as e:
                    try:
                        detail = e.read().decode("utf-8", "replace")[:160].replace("\n", " ")
                    except Exception:  # noqa: BLE001
                        detail = ""
                    msg = f"{name}/{model}: HTTP {e.code} {detail}"
                    errors.append(msg)
                    if e.code == 429 and attempt == 0:
                        time.sleep(8)
                        continue
                    break
                except Exception as e:  # noqa: BLE001 - any failure moves on to the next model
                    errors.append(f"{name}/{model}: {str(e)[:120]}")
                    break
    print("LLM attempts failed:\n" + "\n".join(errors), file=sys.stderr, flush=True)
    raise RuntimeError("no free model answered")


if __name__ == "__main__" and "--probe" in sys.argv:
    # which free models answer right now (names only; keys are never printed)
    for name, url, list_url, env, prefs in PROVIDERS:
        key = os.environ.get(env, "").strip()
        print(name, "key" if key else "no key", models_for(name, list_url, key, prefs) if key else [], flush=True)
