#!/usr/bin/env python3
"""Read the live Nova Gradio status without exposing prompts, logs, or credentials."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


BASE = "http://127.0.0.1:7860"
TOKEN = os.environ.get("CODER_API_TOKEN", "").strip()


def call(path: str, data: dict | None = None, timeout: int = 15):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    if data is not None:
        headers["Content-Type"] = "application/json"
        request = urllib.request.Request(BASE + path, data=json.dumps(data).encode(), headers=headers, method="POST")
    else:
        request = urllib.request.Request(BASE + path, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def main() -> int:
    if not TOKEN:
        print('{"reachable":false,"error":"auth token missing"}')
        return 2
    try:
        submitted = json.loads(call("/gradio_api/call/v2/status", {}))
        event_id = submitted.get("event_id")
        if not event_id:
            raise RuntimeError("status endpoint did not return an event id")
        stream = call("/gradio_api/call/status/" + str(event_id), timeout=25)
        result = None
        for line in stream.splitlines():
            if not line.startswith("data:"):
                continue
            values = json.loads(line[5:].strip())
            if isinstance(values, list) and values:
                value = values[0]
                result = json.loads(value) if isinstance(value, str) else value
        if not isinstance(result, dict):
            raise RuntimeError("unrecognised Gradio status response")
        mem = result.get("mem_available_gb")
        safe = {
            "reachable": True,
            "phase": result.get("phase"),
            "model": result.get("model"),
            "vision": bool(result.get("vision")),
            "context": result.get("ctx"),
            "threads": result.get("threads"),
            "cpu": result.get("cpu"),
            "mem_available_gb": mem,
            "error": str(result.get("error") or "")[:240],
        }
        print(json.dumps(safe, ensure_ascii=False))
        return 0 if safe["phase"] == "ready" else 3
    except urllib.error.HTTPError as exc:
        print(json.dumps({"reachable": False, "http": exc.code, "error": "API request rejected"}))
        return 2
    except Exception as exc:
        print(json.dumps({"reachable": False, "error": f"{type(exc).__name__}: {str(exc)[:180]}"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
