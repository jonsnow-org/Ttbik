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
    # (name, url, env var for the key, models in order of preference)
    ("github", "https://models.github.ai/inference/chat/completions", "GITHUB_TOKEN", ["openai/gpt-4.1", "openai/gpt-4o", "openai/gpt-4.1-mini", "meta/Llama-3.3-70B-Instruct"]),
    ("groq", "https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"]),
    ("openrouter", "https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY", ["deepseek/deepseek-chat-v3-0324:free", "meta-llama/llama-3.3-70b-instruct:free"]),
]


def _post(url: str, key: str, body: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json",
        "User-Agent": "sham-ai-content-engine",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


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
    for name, url, env, models in PROVIDERS:
        key = os.environ.get(env, "").strip()
        if not key:
            errors.append(f"{name}: no key")
            continue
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
                    obj = extract_json(text)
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
                    msg = f"{name}/{model}: HTTP {e.code}"
                    errors.append(msg)
                    if e.code == 429 and attempt == 0:
                        time.sleep(8)
                        continue
                    break
                except Exception as e:  # noqa: BLE001 - any failure moves on to the next model
                    errors.append(f"{name}/{model}: {str(e)[:120]}")
                    break
    print("LLM attempts failed:\n" + "\n".join(errors), file=sys.stderr)
    raise RuntimeError("no free model answered")
