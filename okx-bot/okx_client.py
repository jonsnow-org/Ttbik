"""OKX access through the official `okx-auth` / `okx` command line tools.

Every Telegram user gets an isolated HOME directory, so each user has their own OAuth client
registration and tokens (nothing is shared between users). The bot never sees a password or an API key:
the user authorises on okx.com with a link + code (OAuth device flow).

The bot only ever calls read endpoints and the swap order / close commands. It never calls transfer or
withdraw commands, and an allowlist in `run_okx` enforces that.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from pathlib import Path

import config

_ALLOWED = {
    ("account", "balance"), ("account", "positions"),
    ("swap", "place"), ("swap", "close"), ("swap", "cancel"), ("swap", "orders"), ("swap", "positions"),
    ("market", "ticker"), ("market", "candles"),
}


class OkxError(Exception):
    pass


def user_home(tg_id: int) -> Path:
    # int() guarantees no path tricks can come from the id
    return config.DATA_DIR / "users" / str(int(tg_id))


def _env(tg_id: int) -> dict:
    home = user_home(tg_id)
    home.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(home, 0o700)
    except OSError:
        pass
    env = {k: v for k, v in os.environ.items() if k not in {"TELEGRAM_BOT_TOKEN"}}
    env.update({"HOME": str(home), "OKX_AUTH_BIN": config.OKX_AUTH_BIN, "NODE_NO_WARNINGS": "1"})
    return env


async def _exec(args: list[str], tg_id: int, timeout: float = 45.0) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *args, env=_env(tg_id), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise OkxError("timeout")
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


# ---------- login (OAuth device flow) ----------

def parse_login_output(text: str) -> dict:
    """Extract {userCode, verificationUri, expiresIn} from `okx-auth login --manual` output."""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{") and "userCode" in line:
            data = json.loads(line)
            if data.get("userCode") and data.get("verificationUri"):
                return data
    raise OkxError("login_output_unparseable")


def parse_status(text: str) -> str:
    m = re.search(r"Status:\s*(\w+)", text)
    return m.group(1).lower() if m else "unknown"


async def begin_login(tg_id: int) -> dict:
    rc, out, err = await _exec([config.OKX_AUTH_BIN, "login", "--site", "global", "--manual"], tg_id, timeout=60)
    if rc != 0:
        raise OkxError("login_failed")
    return parse_login_output(out)


async def login_status(tg_id: int) -> str:
    """'logged_in', 'pending', 'logged_out' or 'unknown'."""
    if not (user_home(tg_id) / ".okx").exists():
        return "logged_out"
    rc, out, _ = await _exec([config.OKX_AUTH_BIN, "status"], tg_id, timeout=20)
    return parse_status(out)


async def logout(tg_id: int) -> None:
    try:
        await _exec([config.OKX_AUTH_BIN, "logout"], tg_id, timeout=20)
    finally:
        shutil.rmtree(user_home(tg_id), ignore_errors=True)


# ---------- guarded OKX commands ----------

async def run_okx(tg_id: int, module: str, action: str, *args: str) -> object:
    if (module, action) not in _ALLOWED:
        raise OkxError("command_not_allowed")
    rc, out, err = await _exec([config.OKX_BIN, "--json", module, action, *args], tg_id)
    if rc != 0:
        raise OkxError((err or out).strip()[:200] or "okx_error")
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        raise OkxError("bad_json")


def parse_usdt(balance_json: object) -> dict:
    """Return {'available': float, 'equity': float} for USDT from `okx --json account balance`."""
    rows = balance_json if isinstance(balance_json, list) else [balance_json]
    for row in rows:
        for d in (row or {}).get("details", []):
            if d.get("ccy") == "USDT":
                return {"available": float(d.get("availBal") or 0), "equity": float(d.get("eq") or 0)}
    return {"available": 0.0, "equity": 0.0}


async def usdt_balance(tg_id: int) -> dict:
    return parse_usdt(await run_okx(tg_id, "account", "balance"))


async def open_positions(tg_id: int) -> list[dict]:
    data = await run_okx(tg_id, "account", "positions")
    return [p for p in (data if isinstance(data, list) else []) if float(p.get("pos") or 0) != 0]


async def close_all(tg_id: int) -> int:
    """Emergency: close every open position (cancels attached TP/SL). Returns number of positions closed."""
    n = 0
    for p in await open_positions(tg_id):
        await run_okx(tg_id, "swap", "close", "--instId", p["instId"], "--mgnMode", p.get("mgnMode") or "isolated", "--autoCxl")
        n += 1
    return n
