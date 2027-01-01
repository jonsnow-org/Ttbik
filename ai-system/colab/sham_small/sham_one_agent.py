"""Sham 1's own agent: one decision at a time (owner 2026-12-30: model logic lives in the model's own code, and no model is mixed with another).

The site is only the hand: it runs the tool this code asks for (with the user's own permissions) and sends the result back. Everything that decides what Sham 1 does is
here: the tools it is shown, the exact tokens it reads (built by the SAME function its training examples are built with, so run time = training), how its call is read,
and what happens when the call is unreadable or repeats one that just failed.

    step(model_write, encode, decode, user, steps, offered) -> {"type": "call", "name", "arguments"} | {"type": "final", "text"} | {"type": "stuck", "text"}
"""
from __future__ import annotations

import ast
import json
import textwrap
import re

from sham_toolcall import CLOSE_TAG, OPEN_TAG, repair_call
from sham_tools_data import build_tool_example

# the tools Sham 1 is shown at run time; the training distractors are drawn over every tool, so any subset in this layout is familiar
CORE_TOOLS = ("web_search", "fetch_page", "computer_run", "computer_read", "computer_write", "computer_edit", "github_list_files", "github_read_file",
              "memory_save", "ask_user", "skill_list", "skill_save", "self_review", "delegate", "computer_handoff", "view_image", "browser", "image_edit", "av_edit", "generate_media", "connector_api", "mcp_list_tools", "mcp_call", "send_file")
MAX_STEPS = 16
MAX_STEPS_HARD = 24        # effort follows difficulty: a task where something failed gets more moves
FULL_RESULTS = 6          # the latest results are read whole, earlier ones by their first lines
OLD_RESULT = 160
GIVE_UP_AFTER = 3          # failures in a row: answer in words from what it has instead of circling
_CALL = re.compile(re.escape(OPEN_TAG) + r"(.*?)" + re.escape(CLOSE_TAG), re.S)


def prompt_ids(encode, user: str, steps: list, offered: list, date_line: str | None = None) -> list[int]:
    """What the model reads before it writes its next move: the training layout itself (build_tool_example with no answer yet)."""
    # a long task must not push the request and the tool list out of what the model reads: older results are kept short
    old = max(0, len(steps) - FULL_RESULTS)
    triples = [(s["name"], s.get("arguments") or {}, str(s.get("result", ""))[: OLD_RESULT if i < old else None]) for i, s in enumerate(steps)]
    return build_tool_example(encode, user, triples, "", offered=list(offered) or None, date_line=date_line)[0]


def read_move(text: str, offered) -> dict:
    """The model's own words -> a call, a final answer, or why the call cannot be run."""
    if OPEN_TAG not in text:
        answer = text.strip()
        return {"type": "final", "text": answer} if answer else {"type": "invalid", "reason": "empty"}
    found = _CALL.search(repair_call(text))
    if not found:
        return {"type": "invalid", "reason": "unreadable call"}
    try:
        body = json.loads(found.group(1).strip())
        name, args = body["name"], body.get("arguments") or {}
    except (ValueError, TypeError, KeyError):
        return {"type": "invalid", "reason": "unreadable call"}
    if name not in offered:
        return {"type": "invalid", "reason": f"no such tool: {str(name)[:60]}"}
    if not isinstance(args, dict):
        return {"type": "invalid", "reason": "arguments must be an object"}
    return {"type": "call", "name": name, "arguments": args}


# An answer is checked by something that is not the model: Python that cannot even be read is written again (compiled only, never run).
_PY_BLOCK = re.compile(r"```(?:python|py)[ \t]*\n(.*?)```", re.S)


def broken_python(text: str) -> bool:
    for code in _PY_BLOCK.findall(text or ""):
        try:
            ast.parse(textwrap.dedent(code))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return True
    return False


def _repeats_a_failure(move: dict, steps: list) -> bool:
    return any(s["name"] == move["name"] and (s.get("arguments") or {}) == move["arguments"] and str(s.get("result", "")).lstrip().lower().startswith("error")
               for s in steps)


def _failed(step_: dict) -> bool:
    return str(step_.get("result", "")).lstrip().lower().startswith("error")


def effort(steps: list) -> tuple[int, int, bool]:
    """(moves allowed, tries to write a readable move, give up) from how the task has gone so far."""
    hard = any(_failed(s) for s in steps)
    stuck = len(steps) >= GIVE_UP_AFTER and all(_failed(s) for s in steps[-GIVE_UP_AFTER:])
    return (MAX_STEPS_HARD if hard else MAX_STEPS), (5 if hard else 3), stuck


def step(model_write, encode, user: str, steps: list, offered=None, attempts: int = 0) -> dict:
    """`model_write(ids, temperature) -> str` writes until it closes a call or ends its answer. An unreadable call, or the very call that just failed, is not run:
    the model writes again with more freedom, so it tries another way. Nothing is added to what it reads (training never showed such a note)."""
    offered = [n for n in (offered or CORE_TOOLS) if n in CORE_TOOLS]
    moves, tries, give_up = effort(steps)
    attempts = attempts or tries
    if give_up or len(steps) >= moves:
        offered_now: list = []                        # out of moves: it must answer in words from what it has
    else:
        offered_now = offered
    import datetime
    from sham_chat import date_context_line
    ids = prompt_ids(encode, user, steps, offered, date_context_line(datetime.date.today()))       # what "latest" means is today, whenever it runs
    why, unreadable_code = "", None
    for i in range(max(1, attempts)):
        move = read_move(model_write(ids, 0.2 + 0.35 * i), offered_now)
        if move["type"] == "final":
            if broken_python(move["text"]):              # try again; if none reads, the first answer stands
                unreadable_code = unreadable_code or move
                continue
            return move
        if move["type"] == "call" and not _repeats_a_failure(move, steps):
            return move
        why = move.get("reason") or "it repeats a call that failed"
    return unreadable_code or {"type": "stuck", "text": why}


def delegate(arguments: dict, child_write, encode, limit: int = 3) -> str:
    """Sham 1's own sub-agents: up to `limit` independent parts, each read and answered by a child of the same model, all at the same time (`child_write(ids) -> str`
    takes its own slot on the host). A child answers in words from what it knows; it runs no tool. Their reports come back as the tool result."""
    from concurrent.futures import ThreadPoolExecutor

    tasks = []
    for item in (arguments.get("tasks") or [])[:limit]:
        if isinstance(item, dict):
            what = str(item.get("task") or f"{item.get('helper', '')}: {item.get('arg', '')}").strip(" :")
            if what:
                tasks.append((str(item.get("title") or item.get("helper") or what)[:60], what[:600]))
    if not tasks:
        return "error: delegate needs tasks: [{title, task}]"

    def one(task):
        try:
            said = child_write(prompt_ids(encode, task[1], [], [])).strip()
        except Exception as exc:  # noqa: BLE001 - one child failing does not lose the others
            said = f"error: {type(exc).__name__}"
        return f"[{task[0]}]\n{said[:500] or 'error: no answer'}"

    with ThreadPoolExecutor(len(tasks)) as pool:
        return "\n\n".join(pool.map(one, tasks))
