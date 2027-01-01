"""The agent contract: generated text is DATA. This module only decides whether a call is allowed; it never executes anything."""
from __future__ import annotations

import ast
import re
import textwrap
from dataclasses import dataclass

from . import tools

# a terminal command line is only accepted when its first word is on this list (no pipes, no redirection, no substitution)
COMMANDS = {"ls", "cat", "head", "tail", "wc", "grep", "rg", "echo", "pwd", "python3", "git", "mkdir", "touch"}
SENSITIVE_COMMANDS = {"mkdir", "touch", "git", "python3"}
_FORBIDDEN = re.compile(r"[|&;<>`$\\]|\.\./|(^|\s)(rm|sudo|su|chmod|chown|curl|wget|nc|ssh|dd|mkfs|shutdown|reboot|passwd)(\s|$)")
_TOOL = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(\{.*\})?\s*$", re.S)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    needs_approval: bool
    reason: str
    needs_confirmation: bool = False      # destructive: a typed confirmation, not a click


def check_tool(text: str, loaded: frozenset[str] | set[str] = frozenset()) -> Decision:
    """`text` is the content between TOOL_BEGIN and TOOL_END: `name {json arguments}`, checked against the typed registry (src/qalam/tools.py)."""
    call = tools.parse_call(text)
    if call is None:
        return Decision(False, False, "not `name {json}`")
    v = tools.validate(call[0], call[1], loaded)
    return Decision(v.ok, v.needs_approval, v.reason, v.needs_confirmation)


def check_command(line: str) -> Decision:
    """`line` is the content between CMD_BEGIN and CMD_END: one command line."""
    line = (line or "").strip()
    if not line or "\n" in line:
        return Decision(False, False, "one command line only")
    if _FORBIDDEN.search(line):
        return Decision(False, False, "forbidden syntax or program")
    first = line.split()[0]
    if first not in COMMANDS:
        return Decision(False, False, "program is not on the allowlist")
    return Decision(True, first in SENSITIVE_COMMANDS, "ok")


# ----------------------------------------------------------------------------------------------- the loop (the terminal is the body)
from typing import Callable  # noqa: E402

from .config import ModelConfig  # noqa: E402


# An answer is checked by something that is not the model (owner 2027-01-01, best attempt at answer time): Python that cannot even be read is written again.
# Compiled only, never run; the extra attempts are spent only when the first one fails.
ANSWER_ATTEMPTS = 3
_PY_BLOCK = re.compile(r"```(?:python|py)[ \t]*\n(.*?)```", re.S)


def broken_python(text: str) -> bool:
    for code in _PY_BLOCK.findall(text or ""):
        try:
            ast.parse(textwrap.dedent(code))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return True
    return False


@dataclass
class Step:
    kind: str            # "command" | "tool" | "answer" | "refused" | "declined" | "budget" | "stopped"
    text: str
    result: str = ""


def run_agent(cfg: ModelConfig, generate: Callable[[list[int], int], list[int]], decode: Callable[[list[int]], str], encode: Callable[[str], list[int]],
              prompt: list[int], execute: Callable[[str, str], tuple[bool, str]], approve: Callable[[str, str], bool],
              max_steps: int = 12, think_budget: int = 256, max_new: int = 256,
              confirm: Callable[[str, str], bool] | None = None, loaded: set[str] | None = None,
              audit=None, stop=None) -> tuple[list[Step], list[int]]:
    """The terminal loop of T-LDM: the model writes ONE command line (CMD_BEGIN..CMD_END) or one tool call (TOOL_BEGIN <tool id> {json} TOOL_END) or an answer;
    the result goes back into the stream (RESULT_BEGIN .. OK|FAIL .. RESULT_END) and the model continues. `generate(stream, max_new)` returns new ids
    (it stops at a closing special). The model's text is only checked here; `execute(kind, text)` is the caller's sandbox; `approve` is a person's click for
    write/external/secret calls and `confirm` the typed confirmation for destructive ones (absent = refused). Tool groups load lazily: `load_tools` is handled
    here (it only widens what the model may call). Thinking (THINK_BEGIN..THINK_END) is bounded by `think_budget` and never executed."""
    sp = cfg.special_id
    loaded = set(loaded or ())
    stream, steps = list(prompt), []
    # Effort follows difficulty (owner 2026-12-31): a task that goes well keeps the step budget; each failure earns one more step (at most twice the budget). A call that
    # just failed is not run again, and three failures in a row end the task: the model says what it has instead of circling.
    failed: set[str] = set()
    in_a_row = taken = extra = 0
    while taken < max_steps + extra:
        taken += 1
        if stop is not None and stop.engaged():                               # the emergency stop: nothing more runs
            steps.append(Step("stopped", "emergency stop engaged"))
            if audit is not None:
                audit.append("stopped", reason="emergency stop")
            return steps, stream
        new = generate(stream, max_new)
        if sp("THINK_BEGIN") in new:                                           # thinking is private reasoning: cut to the budget, never run, never shown as the answer
            a = new.index(sp("THINK_BEGIN"))
            b = new.index(sp("THINK_END")) if sp("THINK_END") in new else len(new)
            if b - a > think_budget:
                new = new[:a + think_budget] + [sp("THINK_END")] + new[b + 1:]
        kind = None
        for begin, end, name in ((sp("CMD_BEGIN"), sp("CMD_END"), "command"), (sp("TOOL_BEGIN"), sp("TOOL_END"), "tool")):
            if begin in new and end in new[new.index(begin):]:
                i = new.index(begin)
                j = new.index(end, i)
                inner = new[i + 1:j]
                if name == "tool" and inner and cfg.modality_of(inner[0]) == "tool":      # a native tool token: one id instead of a spelled name
                    nm = tools.tool_name(cfg, inner[0])
                    body = (nm or "?") + " " + decode(inner[1:]).strip()
                else:
                    body = decode(inner)
                kind, new = name, new[:j + 1]
                break
        if kind is None and broken_python(decode([t for t in new if t < cfg.text_vocab])):
            for _ in range(ANSWER_ATTEMPTS - 1):
                other = generate(stream, max_new)
                if not any(sp(b) in other for b in ("THINK_BEGIN", "CMD_BEGIN", "TOOL_BEGIN")) and not broken_python(decode([t for t in other if t < cfg.text_vocab])):
                    new = other
                    break                                                      # none passes: the first answer stands
        stream += new
        if kind is None:
            steps.append(Step("answer", decode([t for t in new if t < cfg.text_vocab])))
            return steps, stream
        d = check_command(body) if kind == "command" else check_tool(body, loaded)
        if body in failed:
            steps.append(Step("refused", body, "this exact call already failed"))
            result = (False, "refused: this exact call already failed; take another way")
        elif not d.allowed:
            steps.append(Step("refused", body, d.reason))
            result = (False, "refused: " + d.reason)
        elif d.needs_confirmation and not (confirm and confirm(kind, body)):
            steps.append(Step("declined", body, "not confirmed"))
            result = (False, "declined: needs a typed confirmation")
        elif d.needs_approval and not approve(kind, body):
            steps.append(Step("declined", body, "not approved"))
            result = (False, "declined: not approved")
        elif kind == "tool" and body.split()[0] == "load_tools":
            group = (tools.parse_call(body) or ("", {}))[1].get("group", "")
            if group in tools.GROUPS and group != tools.CORE_GROUP:
                loaded.add(group)
                result = (True, "loaded: " + " ".join(n for n, s in tools.REGISTRY.items() if s.group == group))
            else:
                result = (False, "unknown group; groups: " + " ".join(g for g in tools.GROUPS if g != tools.CORE_GROUP))
            steps.append(Step("tool", body, result[1]))
        else:
            ok, out = execute(kind, body)
            steps.append(Step(kind, body, out))
            result = (ok, out)
        if audit is not None:
            audit.append("agent_step", step_kind=steps[-1].kind, text=body[:300], ok=result[0])
        stream += [sp("RESULT_BEGIN")] + encode(tools.shape_result(result[1])) + [sp("OK") if result[0] else sp("FAIL"), sp("RESULT_END")]
        circling = steps[-1].result == "this exact call already failed"
        if (steps[-1].kind == "refused" and not circling) or steps[-1].kind == "declined" or body.split()[:1] == ["load_tools"]:
            pass                               # a refusal is not an attempt: after the group is loaded or the person agrees, the same call is fine
        elif result[0]:
            in_a_row = 0
        else:
            failed.add(body)
            in_a_row += 1
            extra = min(max_steps, extra + 1)
            if in_a_row >= 3:
                steps.append(Step("stopped", "three failures in a row"))
                return steps, stream
    steps.append(Step("budget", "step budget reached"))
    return steps, stream
