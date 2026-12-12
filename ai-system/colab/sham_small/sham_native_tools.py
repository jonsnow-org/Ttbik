"""Structured boundary between Sham v2's constrained text generation and its native agent API.

The model is still autoregressive text generation; this module converts the single
constrained call envelope into a typed function-call object. Execution, schema checks,
consent and side effects remain in the Sham web runtime.
"""
from __future__ import annotations

import ast
import json
import re

from sham_toolcall import CLOSE_TAG, OPEN_TAG, repair_call, tool_names_from_prompt


def _python_style_tool_call(raw: str, prompt: str, available_tool_names: list[str] | None) -> dict | None:
    """Parse one literal-only function call; never evaluate model-generated Python."""
    source = str(raw or "").strip()
    if not source or len(source) > 16000:
        return None
    try:
        expression = ast.parse(source, mode="eval").body
    except (SyntaxError, ValueError, TypeError):
        return None
    if not isinstance(expression, ast.Call) or not isinstance(expression.func, ast.Name):
        return None
    name = expression.func.id
    allowed = set(tool_names_from_prompt(prompt))
    if available_tool_names is not None:
        allowed.intersection_update(str(item).strip() for item in available_tool_names)
    if name not in allowed:
        return None
    signature = re.search(r"^- " + re.escape(name) + r"\(([^)]*)\)", prompt, re.M)
    if not signature:
        return None
    parameters = []
    for item in signature.group(1).split(","):
        parameter = item.strip().rstrip("?").strip()
        if not parameter:
            continue
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", parameter):
            return None
        parameters.append(parameter)
    if not parameters or len(expression.args) > len(parameters):
        return None
    arguments: dict[str, object] = {}
    try:
        for index, node in enumerate(expression.args):
            if isinstance(node, ast.Starred):
                return None
            arguments[parameters[index]] = ast.literal_eval(node)
        for keyword in expression.keywords:
            if keyword.arg is None or keyword.arg not in parameters or keyword.arg in arguments:
                return None
            arguments[keyword.arg] = ast.literal_eval(keyword.value)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None
    return {"name": name, "arguments": arguments, "text": ""}


def _first_valid_call(text: str, prompt: str, available_tool_names: list[str] | None) -> dict | None:
    """Several calls in one answer (live 2026-12-12: «{"name": "computer_write"...}» bare, then two <tool_call> blocks, the last one cut): the engine runs ONE step per Studio call, so the FIRST
    complete call whose tool exists is the step. Every `{` is tried with a JSON decoder; text after that call is dropped (the model writes the next call after the result)."""
    allowed = set(tool_names_from_prompt(prompt))
    if available_tool_names is not None:
        allowed.intersection_update(str(item).strip() for item in available_tool_names)
    decoder = json.JSONDecoder()
    raw = str(text or "")
    i = raw.find("{")
    while i >= 0:
        try:
            payload, end = decoder.raw_decode(raw, i)
        except (TypeError, ValueError, json.JSONDecodeError):
            i = raw.find("{", i + 1)
            continue
        if isinstance(payload, dict):
            name = str(payload.get("name") or payload.get("tool") or "").strip()
            arguments = payload.get("arguments", payload.get("args", payload.get("parameters", {})))
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except (TypeError, ValueError, json.JSONDecodeError):
                    arguments = None
            if name and name in allowed and isinstance(arguments, dict):
                before = raw[:i].replace(OPEN_TAG, "").replace(CLOSE_TAG, "").strip()
                return {"name": name, "arguments": arguments, "text": before}
        i = raw.find("{", end if isinstance(payload, dict) else i + 1)
    return None


def extract_tool_call(text: str, prompt: str, available_tool_names: list[str] | None = None) -> dict | None:
    """Return one allowed call as {name, arguments, text}; reject unknown names or invalid arguments."""
    raw = str(text or "").strip()
    if not raw:
        return None

    repaired = repair_call(raw)
    match = re.search(re.escape(OPEN_TAG) + r"\s*([\s\S]*?)\s*" + re.escape(CLOSE_TAG), repaired)
    payload_text = ""
    remainder = ""
    if match:
        payload_text = match.group(1).strip()
        remainder = (repaired[:match.start()] + repaired[match.end():]).strip()
    else:
        # Normalize fenced/bare JSON calls into the same structured envelope.
        fenced = re.search(r"\x60{3}(?:json)?\s*([\s\S]*?)\s*\x60{3}", repaired, re.IGNORECASE)
        if fenced:
            payload_text = fenced.group(1).strip()
            remainder = (repaired[:fenced.start()] + repaired[fenced.end():]).strip()
        elif repaired.startswith("{") and repaired.endswith("}"):
            payload_text = repaired
        else:
            # live mission 2026-12-12: a complete call followed by a stray «</tool_call>» ({"name": "web_search", "arguments": {...}} </tool_call>) is not «bare JSON» to the check above
            return _python_style_tool_call(repaired, prompt, available_tool_names) or _first_valid_call(raw, prompt, available_tool_names)

    try:
        payload = json.loads(payload_text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return _first_valid_call(raw, prompt, available_tool_names)
    if not isinstance(payload, dict):
        return _first_valid_call(raw, prompt, available_tool_names)

    name = str(payload.get("name") or payload.get("tool") or "").strip()
    allowed = set(tool_names_from_prompt(prompt))
    if available_tool_names is not None:
        allowed.intersection_update(str(item).strip() for item in available_tool_names)
    if not name or name not in allowed:
        return _first_valid_call(raw, prompt, available_tool_names)

    arguments = payload.get("arguments", payload.get("args", payload.get("parameters", {})))
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except (TypeError, ValueError, json.JSONDecodeError):
            return _first_valid_call(raw, prompt, available_tool_names)
    if not isinstance(arguments, dict):
        return _first_valid_call(raw, prompt, available_tool_names)

    return {"name": name, "arguments": arguments, "text": remainder}
