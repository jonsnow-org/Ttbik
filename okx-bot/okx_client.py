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
import random
import time
import os
import re
import shutil
from pathlib import Path

import config

_ALLOWED = {
    ("account", "balance"), ("account", "positions"),
    ("swap", "place"), ("swap", "close"), ("swap", "cancel"), ("swap", "orders"), ("swap", "positions"),
    ("swap", "get"), ("swap", "fills"),
    ("market", "ticker"), ("market", "candles"),
    ("swap", "leverage"), ("account", "config"), ("account", "positions-history"),
    ("bot", "grid"), ("swap", "algo"),
    # spot (the "patient" method): market buy with USDT, limit sell at a profit target, read one order, cancel one order
    ("spot", "place"), ("spot", "get"), ("spot", "cancel"),
}
# sub-commands allowed under a module/action pair (everything else, e.g. a future transfer/withdraw, stays blocked)
_ALLOWED_SUB = {("bot", "grid"): {"create", "details", "stop", "orders"},
                # list, amend and place (the stop-loss watchdog restoring a missing protective stop); never cancel
                ("swap", "algo"): {"orders", "amend", "place"}}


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
    # the okx CLI never needs the bot's own secrets: drop anything that looks like a token, secret, key or password
    env = {k: v for k, v in os.environ.items()
           if not any(w in k.upper() for w in ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "PRIVATE"))}
    env.update({"HOME": str(home), "OKX_AUTH_BIN": config.OKX_AUTH_BIN, "NODE_NO_WARNINGS": "1"})
    env.pop("OKX_API_BASE_URL", None)
    return env


# ---------- per-user serialization ----------
# The OKX login helper refreshes an expiring OAuth token itself. Serializing every CLI call of one user keeps two of our
# tasks from racing on the same stored login, and keeps an API-key write from interleaving with a request.
_locks: dict[int, asyncio.Lock] = {}


def user_lock(tg_id: int) -> asyncio.Lock:
    uid = int(tg_id)
    lock = _locks.get(uid)
    if lock is None:
        lock = _locks[uid] = asyncio.Lock()
    return lock


# ---------- connection health (read by the engine to tell an outage from a lost login) ----------
_health: dict[int, dict] = {}


def health(tg_id: int) -> dict:
    return dict(_health.get(int(tg_id), {}))


def _mark(tg_id: int, kind: str) -> None:
    h = _health.setdefault(int(tg_id), {})
    now = time.time()
    if kind == "ok":
        h.update(kind="ok", ok_at=now, transient_since=None)
    elif kind == "transient":
        h["kind"] = "transient"
        if not h.get("transient_since"):
            h["transient_since"] = now
    else:
        h["kind"] = kind


MAX_CLI_PROCESSES = 2        # each CLI process needs ~90 MB and a second of CPU; the container is small
_cli_slots: dict[object, asyncio.Semaphore] = {}


def _cli_slot() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if loop not in _cli_slots:
        _cli_slots.clear()
        _cli_slots[loop] = asyncio.Semaphore(MAX_CLI_PROCESSES)
    return _cli_slots[loop]


async def _exec(args: list[str], tg_id: int, timeout: float = 45.0, env_extra: dict | None = None) -> tuple[int, str, str]:
    async with _cli_slot():
        return await _exec_now(args, tg_id, timeout, env_extra)


async def _exec_now(args: list[str], tg_id: int, timeout: float, env_extra: dict | None) -> tuple[int, str, str]:
    env = _env(tg_id)
    if env_extra:
        env.update(env_extra)
    proc = await asyncio.create_subprocess_exec(
        *args, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    comm = asyncio.ensure_future(proc.communicate())
    try:
        out, err = await asyncio.wait_for(asyncio.shield(comm), timeout=timeout)
    except asyncio.TimeoutError:
        # On the small host the event loop can stall (CPU/IO starvation) past the limit while the CLI has already
        # finished. Keep that finished result instead of failing a call whose answer is already in hand. communicate()
        # is shielded so the timeout does not throw its output away.
        finished = None
        if comm.done() and not comm.cancelled():
            finished = comm
        elif proc.returncode is not None:
            # exited, but its output has not been collected yet because the loop was stalled: collect it now
            try:
                await asyncio.wait_for(asyncio.shield(comm), timeout=LATE_OUTPUT_GRACE_S)
                finished = comm
            except (asyncio.TimeoutError, Exception):
                finished = None     # e.g. a grandchild still holds the pipe: a genuine timeout
        if finished is not None and not finished.cancelled() and finished.exception() is None:
            out, err = finished.result()
        else:
            try:
                proc.kill()
            except ProcessLookupError:
                pass    # already exited and reaped: killing it again must not replace the timeout with ProcessLookupError
            raise OkxError("timeout")
    except asyncio.CancelledError:
        # the caller's own deadline (e.g. the per-user tick limit) cancelled us: do not leave the CLI running
        if not comm.done():
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            comm.cancel()
        raise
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
    async with user_lock(tg_id):
        rc, out, err = await _exec([config.OKX_AUTH_BIN, "login", "--site", "global", "--manual"], tg_id, timeout=60)
    if rc != 0:
        raise OkxError("login_failed")
    return parse_login_output(out)


async def login_status(tg_id: int) -> str:
    """'logged_in', 'pending', 'logged_out' or 'unknown'."""
    if api_key_configured(tg_id):
        return "logged_in"
    if not (user_home(tg_id) / ".okx").exists():
        return "logged_out"
    async with user_lock(tg_id):
        rc, out, _ = await _exec([config.OKX_AUTH_BIN, "status"], tg_id, timeout=20)
    return parse_status(out)


async def logout(tg_id: int) -> None:
    try:
        async with user_lock(tg_id):
            await _exec([config.OKX_AUTH_BIN, "logout"], tg_id, timeout=20)
    finally:
        shutil.rmtree(user_home(tg_id), ignore_errors=True)


# ---------- guarded OKX commands ----------

# Read-only calls may be retried and moved to another OKX domain. Order-changing calls are never retried here: the engine
# reconciles an uncertain order by its client id instead of sending it twice.
_READ_ONLY = {
    ("account", "balance"), ("account", "positions"), ("account", "config"), ("account", "positions-history"),
    ("swap", "orders"), ("swap", "positions"), ("swap", "get"), ("swap", "fills"),
    ("market", "ticker"), ("market", "candles"),
}
_READ_ONLY_SUB = {("bot", "grid"): {"details", "orders"}, ("swap", "algo"): {"orders"}}

# Extra OKX API domains tried when the default route fails with a network/5xx error (aws.okx.com does not resolve).
FALLBACK_BASE_URLS = ("https://www.okx.com", "https://app.okx.com", "https://my.okx.com")
READ_ATTEMPTS = 3
LATE_OUTPUT_GRACE_S = 2.0     # after a timeout, how long to collect output of a CLI that already exited
READ_TIMEOUT_S = 20.0      # a hung read holds this user's connection: fail it early; orders keep the longer limit


def _is_read_only(module: str, action: str, args: tuple) -> bool:
    if (module, action) in _READ_ONLY_SUB:
        return bool(args) and args[0] in _READ_ONLY_SUB[(module, action)]
    return (module, action) in _READ_ONLY


async def run_okx(tg_id: int, module: str, action: str, *args: str, demo: bool = False) -> object:
    if (module, action) not in _ALLOWED:
        raise OkxError("command_not_allowed")
    if (module, action) in _ALLOWED_SUB and (not args or args[0] not in _ALLOWED_SUB[(module, action)]):
        raise OkxError("command_not_allowed")
    flag = ["--demo"] if demo else []
    cmd = [config.OKX_BIN, *flag, "--json", module, action, *args]
    attempts = READ_ATTEMPTS if _is_read_only(module, action, args) else 1
    bases: list[str | None] = [None, *FALLBACK_BASE_URLS]
    last = "okx_error"
    async with user_lock(tg_id):
        for i in range(attempts):
            base = bases[i % len(bases)] if i else None
            try:
                rc, out, err = await _exec(cmd, tg_id, env_extra={"OKX_API_BASE_URL": base} if base else None,
                                           **({"timeout": READ_TIMEOUT_S} if attempts > 1 else {}))
            except OkxError as e:                      # timeout: the CLI was killed
                rc, out, err = 1, "", str(e)
            if rc == 0:
                try:
                    data = json.loads(out)
                except json.JSONDecodeError:
                    raise OkxError("bad_json")
                _mark(tg_id, "ok")
                return data
            last = (err or out).strip()[:400] or "okx_error"
            kind = classify_error(last)
            if kind == "refresh_failed":
                kind = await _diagnose_refresh_failure(tg_id)
            if kind != "transient":
                _mark(tg_id, "auth_lost" if kind == "auth_lost" else "error")
                if kind == "auth_lost" and classify_error(last) != "auth_lost":
                    last = "not logged in: " + last          # confirmed by the login helper's stored state
                raise OkxError(last[:200])
            if i + 1 < attempts:
                await asyncio.sleep(0.6 * (2 ** i) + random.uniform(0, 0.4))
        if classify_error(last) in ("transient", "refresh_failed"):
            _mark(tg_id, "transient")
            raise TransientOkxError(last[:200])
        _mark(tg_id, "error")
        raise OkxError(last[:200])


class TransientOkxError(OkxError):
    """A temporary connection problem (network, timeout, rate limit, OKX 5xx, refresh hiccup). Never a lost login."""


# The stored login is gone or unreadable, or OKX rejected the credentials themselves.
_AUTH_LOST = ("no credentials", "decryption failed", "not logged in", "refresh token expired", "invalid_grant",
              "invalid ok-access-key", "invalid api key", "api key doesn't exist", "50111", "50113", "50105",
              "passphrase is incorrect", "50110")
# Temporary problems: the login is fine, OKX or the network is not reachable right now.
_TRANSIENT = ("timeout", "timed out", "network", "econn", "enotfound", "eai_again", "socket", "connection",
              "fetch failed", "dns", "rate limit", "too many requests", "429", "50001", "50004", "50011", "50013",
              "50026", "50061", "http 500", "http 502", "http 503", "http 504", "service unavailable",
              "system busy", "bad gateway", "non-json")


def classify_error(text: str) -> str:
    """'auth_lost', 'transient', 'refresh_failed' or 'error'.

    The CLI adds the hint "Run `okx auth login`" to many unrelated failures (including a temporary failure to refresh the
    OAuth token), so that hint is never used as proof that the login is lost.
    """
    s_ = (text or "").lower()
    if any(k in s_ for k in _AUTH_LOST):
        return "auth_lost"
    if "refresh failed" in s_ or "token refresh" in s_:
        return "transient" if any(k in s_ for k in _TRANSIENT) else "refresh_failed"
    if any(k in s_ for k in _TRANSIENT):
        return "transient"
    return "error"


async def _diagnose_refresh_failure(tg_id: int) -> str:
    """A bare 'Token refresh failed' can be a network blip or a revoked login: ask the login helper for the stored state."""
    try:
        rc, out, err = await _exec([config.OKX_AUTH_BIN, "status"], tg_id, timeout=20)
    except OkxError:
        return "transient"
    text = (out + "\n" + err).lower()
    if "decrypt" in text or parse_status(out) in ("not_logged_in", "logged_out"):
        return "auth_lost"
    return "transient"          # still logged in (token valid or status unknown): retry later, never declare it lost


def is_auth_lost(err: Exception) -> bool:
    """True only when the stored OKX login/credentials are gone, unreadable or rejected. Temporary failures return False."""
    if isinstance(err, TransientOkxError):
        return False
    return classify_error(str(err)) == "auth_lost"


def is_transient(err: Exception) -> bool:
    return isinstance(err, TransientOkxError) or classify_error(str(err)) in ("transient", "refresh_failed")


# ---------- optional API-key connection (does not expire and is not tied to the machine like the OAuth login) ----------

def _config_path(tg_id: int) -> Path:
    return user_home(tg_id) / ".okx" / "config.toml"


def api_key_configured(tg_id: int) -> bool:
    try:
        return "api_key" in _config_path(tg_id).read_text()
    except OSError:
        return False


def _toml_str(v: str) -> str:
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_api_key(tg_id: int, api_key: str, secret: str, passphrase: str) -> None:
    """Store API credentials in the user's private CLI profile (dir 700, file 600). The CLI prefers them over OAuth."""
    path = _config_path(tg_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("default_profile = \"default\"\n[profiles.default]\n"
                   f"api_key = {_toml_str(api_key)}\nsecret_key = {_toml_str(secret)}\npassphrase = {_toml_str(passphrase)}\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def read_api_key_file(tg_id: int) -> bytes | None:
    try:
        return _config_path(tg_id).read_bytes()
    except OSError:
        return None


def restore_api_key_file(tg_id: int, content: bytes | None) -> None:
    if content is None:
        remove_api_key(tg_id)
        return
    path = _config_path(tg_id)
    path.write_bytes(content)
    os.chmod(path, 0o600)


def remove_api_key(tg_id: int) -> None:
    try:
        _config_path(tg_id).unlink()
    except FileNotFoundError:
        pass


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
    """Unsafe whole-account close was retired: panic actions must pass locally managed positions explicitly."""
    raise OkxError("close_all_requires_managed_positions")


async def close_managed(tg_id: int, managed: list[dict]) -> tuple[int, int]:
    """Stop/close only positions tracked by this bot; never sweep unrelated account trades."""
    closed = skipped = 0
    for p in managed:
        reason = p.get("reason_open") or ""
        if reason.startswith("grid:"):
            try:
                _, algo, _, _, _ = reason.split(":")
                if algo != "paper":
                    await grid_stop(tg_id, p["inst"], algo)
                    closed += 1
                else:
                    skipped += 1
            except (ValueError, KeyError):
                skipped += 1
            continue
        try:
            await close_position(tg_id, p["inst"], await pos_mode(tg_id), p["side"],
                                 expected_contracts=p.get("contracts"),
                                 expected_position_id=p.get("exchange_pos_id"))
            closed += 1
        except OkxError:
            skipped += 1
    return closed, skipped


async def position_history(tg_id: int, inst: str, limit: int = 100) -> list[dict]:
    """Authoritative closed-position history; realizedPnl includes pnl, fees and funding."""
    data = await run_okx(tg_id, "account", "positions-history",
                         "--instType", "SWAP", "--instId", inst, "--limit", str(max(1, min(100, int(limit)))))
    return data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])


async def order_details(tg_id: int, inst: str, *, ord_id: str | None = None,
                        cl_ord_id: str | None = None) -> dict:
    """Read back a market order after submission, including uncertain network outcomes."""
    if not ord_id and not cl_ord_id:
        raise OkxError("order_identifier_required")
    args = ["--instId", inst, "--ordId", str(ord_id)] if ord_id else ["--instId", inst, "--clOrdId", str(cl_ord_id)]
    data = await run_okx(tg_id, "swap", "get", *args)
    return data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})


async def cancel_order(tg_id: int, inst: str, *, ord_id: str | None = None,
                       cl_ord_id: str | None = None) -> dict:
    """Cancel only the identified pending swap order; never performs a broad cancel."""
    if not ord_id and not cl_ord_id:
        raise OkxError("order_identifier_required")
    args = ["--instId", inst]
    args += ["--ordId", str(ord_id)] if ord_id else ["--clOrdId", str(cl_ord_id)]
    data = await run_okx(tg_id, "swap", "cancel", *args)
    return data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})


# ---------- order helpers (pure builders are unit-tested; the async wrappers call run_okx) ----------
from decimal import Decimal, ROUND_DOWN, ROUND_CEILING, InvalidOperation


def fmt_num(x: float) -> str:
    d = Decimal(str(x)).normalize()
    return format(d, "f")


def round_to_step(x: float, step: float) -> float:
    """Round DOWN to a multiple of `step` (lot size / tick size), using Decimal to avoid float noise."""
    st = Decimal(str(step))
    return float((Decimal(str(x)) / st).to_integral_value(rounding=ROUND_DOWN) * st)


def minimum_contracts(min_sz: float, lot_sz: float) -> float:
    """Smallest executable size satisfying both OKX minSz and lotSz constraints."""
    try:
        minimum = Decimal(str(min_sz))
        step = Decimal(str(lot_sz))
        if not minimum.is_finite() or not step.is_finite() or minimum <= 0 or step <= 0:
            return 0.0
        steps = (minimum / step).to_integral_value(rounding=ROUND_CEILING)
        return float(steps * step)
    except (InvalidOperation, TypeError, ValueError, ArithmeticError):
        return 0.0


def contracts_for(notional: float, price: float, ct_val: float, lot_sz: float, min_sz: float) -> float:
    """Floor quote notional to an exchange lot; return 0 below the executable minimum."""
    try:
        values = [Decimal(str(v)) for v in (notional, price, ct_val, lot_sz)]
        if any(not v.is_finite() for v in values):
            return 0.0
        n, px, cv, step = values
        minimum = Decimal(str(minimum_contracts(min_sz, lot_sz)))
        if n <= 0 or px <= 0 or cv <= 0 or step <= 0 or minimum <= 0:
            return 0.0
        contracts = round_to_step(float(n / (px * cv)), float(step))
        return contracts if Decimal(str(contracts)) >= minimum else 0.0
    except (InvalidOperation, TypeError, ValueError, ArithmeticError, ZeroDivisionError):
        return 0.0


def build_place_args(inst: str, side: str, contracts: float, stop: float, tp: float | None, tick: float, pos_mode: str,
                     cl_ord_id: str | None = None) -> list[str]:
    """Market order with the stop loss (and optional take profit) attached on the exchange side. `--x=-1` forms are required by the CLI."""
    args = ["--instId", inst, "--side", "buy" if side == "long" else "sell", "--ordType", "market", "--sz", fmt_num(contracts),
            "--tdMode", "isolated", "--slTriggerPx", fmt_num(round_to_step(stop, tick)), "--slOrdPx=-1"]
    if tp:
        args += ["--tpTriggerPx", fmt_num(round_to_step(tp, tick)), "--tpOrdPx=-1"]
    if pos_mode == "long_short_mode":
        args += ["--posSide", "long" if side == "long" else "short"]
    if cl_ord_id:
        args += ["--clOrdId", cl_ord_id]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


async def pos_mode(tg_id: int, demo: bool = False) -> str:
    data = await run_okx(tg_id, "account", "config", demo=demo)
    row = data[0] if isinstance(data, list) and data else data
    return (row or {}).get("posMode", "net_mode")


async def set_leverage(tg_id: int, inst: str, lever: int, mode: str, demo: bool = False) -> None:
    args = ["--instId", inst, "--lever", str(int(lever)), "--mgnMode", "isolated"]
    if mode == "long_short_mode":
        for side in ("long", "short"):
            await run_okx(tg_id, "swap", "leverage", *args, "--posSide", side, demo=demo)
    else:
        await run_okx(tg_id, "swap", "leverage", *args, demo=demo)


def build_post_only_args(inst: str, side: str, contracts: float, limit_px: float, stop: float, tp: float | None,
                         tick: float, pos_mode: str, cl_ord_id: str | None = None) -> list[str]:
    """Post-only maker limit order with exchange-side stop loss (and optional take profit) attached."""
    px = round_to_step(limit_px, tick)
    if side == "short" and px < limit_px and tick > 0:
        px = round_to_step(limit_px + tick, tick)
    args = ["--instId", inst, "--side", "buy" if side == "long" else "sell", "--ordType", "post_only",
            "--px", fmt_num(px), "--sz", fmt_num(contracts), "--tdMode", "isolated",
            "--slTriggerPx", fmt_num(round_to_step(stop, tick)), "--slOrdPx=-1"]
    if tp:
        args += ["--tpTriggerPx", fmt_num(round_to_step(tp, tick)), "--tpOrdPx=-1"]
    if pos_mode == "long_short_mode":
        args += ["--posSide", "long" if side == "long" else "short"]
    if cl_ord_id:
        args += ["--clOrdId", cl_ord_id]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


async def place_market(tg_id: int, inst: str, side: str, contracts: float, stop: float, tp: float | None, tick: float,
                       mode: str, demo: bool = False, cl_ord_id: str | None = None) -> object:
    return await run_okx(tg_id, "swap", "place",
                         *build_place_args(inst, side, contracts, stop, tp, tick, mode, cl_ord_id), demo=demo)


async def place_post_only(tg_id: int, inst: str, side: str, contracts: float, limit_px: float, stop: float,
                          tp: float | None, tick: float, mode: str, demo: bool = False,
                          cl_ord_id: str | None = None) -> object:
    return await run_okx(tg_id, "swap", "place",
                         *build_post_only_args(inst, side, contracts, limit_px, stop, tp, tick, mode, cl_ord_id),
                         demo=demo)


def maker_cl_ord_id(cl_ord_id: str) -> str:
    """Deterministic sibling ID for the post-only attempt so fallback market order keeps its own idempotent ID."""
    if not cl_ord_id:
        return cl_ord_id
    return cl_ord_id[:-1] + ("m" if cl_ord_id[-1] != "m" else "k")


async def place_maker_first(tg_id: int, inst: str, side: str, contracts: float, limit_px: float, stop: float,
                            tp: float | None, tick: float, mode: str, *, cl_ord_id: str,
                            wait_s: float = 2.0, demo: bool = False) -> object:
    """Attempt a passive post-only limit entry (0.02% maker fee, 0 adverse slippage) with safe market fallback.

    Safety invariants:
    - Exchange-side SL/TP are attached to both the post-only order and any fallback market order.
    - If the post-only submission hits a transient/uncertain error, we NEVER blindly fall back to market (prevents double-fill).
    - If the post-only order fills fully or partially, we return it and NEVER submit a second order.
    - Market fallback runs ONLY after confirming the post-only order was rejected or canceled with zero fill.
    """
    if not limit_px or limit_px <= 0:
        return await place_market(tg_id, inst, side, contracts, stop, tp, tick, mode, demo=demo, cl_ord_id=cl_ord_id)
    m_id = maker_cl_ord_id(cl_ord_id)
    try:
        placed = await place_post_only(tg_id, inst, side, contracts, limit_px, stop, tp, tick, mode,
                                       demo=demo, cl_ord_id=m_id)
    except Exception as exc:
        if is_transient(exc) or is_auth_lost(exc):
            raise
        # Immediate exchange rejection (e.g. post_only would take liquidity): safe to fall back to market.
        return await place_market(tg_id, inst, side, contracts, stop, tp, tick, mode, demo=demo, cl_ord_id=cl_ord_id)

    if wait_s > 0:
        await asyncio.sleep(wait_s)
    snap = await order_details(tg_id, inst, cl_ord_id=m_id)
    state = str((snap or {}).get("state") or "").lower()
    filled = float((snap or {}).get("accFillSz") or 0.0)
    if state == "filled" or filled > 0:
        if state == "partially_filled":
            try:
                await cancel_order(tg_id, inst, cl_ord_id=m_id)
            except Exception:
                pass
            snap = await order_details(tg_id, inst, cl_ord_id=m_id) or snap
        return snap or placed
    if state != "canceled":
        try:
            await cancel_order(tg_id, inst, cl_ord_id=m_id)
        except Exception:
            pass
        snap = await order_details(tg_id, inst, cl_ord_id=m_id)
        state = str((snap or {}).get("state") or "").lower()
        filled = float((snap or {}).get("accFillSz") or 0.0)
        if state == "filled" or filled > 0:
            return snap or placed
    if state != "canceled" or filled > 0:
        return snap or placed
    return await place_market(tg_id, inst, side, contracts, stop, tp, tick, mode, demo=demo, cl_ord_id=cl_ord_id)


async def close_position(tg_id: int, inst: str, mode: str, side: str, demo: bool = False,
                         expected_contracts: float | None = None,
                         expected_position_id: str | None = None) -> object:
    """Close only when the exchange position still matches the bot's tracked size.

    This guard prevents the panic/kill path from closing a manual position that a user
    subsequently added to the same net-mode instrument.
    """
    if expected_contracts is not None:
        current = await open_positions(tg_id)
        matching = [p for p in current if p.get("instId") == inst]
        if mode == "long_short_mode":
            matching = [p for p in matching if p.get("posSide") == side]
        if not matching:
            return {"already_closed": True}
        if len(matching) != 1:
            raise OkxError("ambiguous_exchange_position; refusing_to_close")
        actual_position_id = str(matching[0].get("posId") or "")
        if expected_position_id and actual_position_id != str(expected_position_id):
            raise OkxError("exchange_position_identity_mismatch; refusing_to_close_unrelated_exposure")
        raw_pos = float(matching[0].get("pos") or 0.0)
        if mode == "long_short_mode":
            actual_side = str(matching[0].get("posSide") or "")
            if actual_side and actual_side != side:
                raise OkxError("manual_position_side_mismatch; refusing_to_close_unrelated_exposure")
            actual = abs(raw_pos)
        else:
            actual_side = "long" if raw_pos > 0 else "short" if raw_pos < 0 else ""
            if actual_side != side:
                raise OkxError("manual_position_side_mismatch; refusing_to_close_unrelated_exposure")
            actual = abs(raw_pos)
        tolerance = max(abs(float(expected_contracts)) * 0.005, 1e-8)
        if abs(actual - abs(float(expected_contracts))) > tolerance:
            raise OkxError("manual_position_size_mismatch; refusing_to_close_unrelated_exposure")
    args = ["--instId", inst, "--mgnMode", "isolated", "--autoCxl"]
    if mode == "long_short_mode":
        args += ["--posSide", side]
    return await run_okx(tg_id, "swap", "close", *args, demo=demo)


# ---------- OKX native grid bot (contract grid: short, or neutral with a stop on each side) ----------
def build_grid_args(inst: str, lo: float, hi: float, n: int, margin: float, lever: int, stop_px: float, tick: float,
                    upper_stop: float | None = None) -> list[str]:
    args = ["create", "--instId", inst, "--algoOrdType", "contract_grid", "--maxPx", fmt_num(round_to_step(hi, tick)),
            "--minPx", fmt_num(round_to_step(lo, tick)), "--gridNum", str(int(n)), "--runType", "1", "--direction", "short" if upper_stop is None else "neutral",
            "--lever", str(int(lever)), "--sz", fmt_num(round(margin, 2)), "--slTriggerPx", fmt_num(round_to_step(stop_px, tick))]
    if upper_stop is not None:                        # the trigger above the range: the neutral grid's second stop
        args += ["--tpTriggerPx", fmt_num(round_to_step(upper_stop, tick))]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


# ---------- spot (cash) orders for the "patient" method: no leverage, no borrowing, no stop ----------

def spot_buy_args(inst: str, usdt: float, cl_ord_id: str) -> list[str]:
    args = ["--instId", inst, "--side", "buy", "--ordType", "market", "--sz", fmt_num(usdt), "--tgtCcy", "quote_ccy",
            "--tdMode", "cash", "--clOrdId", cl_ord_id]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


def spot_sell_limit_args(inst: str, qty: float, px: float, cl_ord_id: str) -> list[str]:
    args = ["--instId", inst, "--side", "sell", "--ordType", "limit", "--sz", fmt_num(qty), "--px", fmt_num(px),
            "--tdMode", "cash", "--clOrdId", cl_ord_id]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


async def spot_buy(tg_id: int, inst: str, usdt: float, cl_ord_id: str) -> str:
    row = _first_row(await run_okx(tg_id, "spot", "place", *spot_buy_args(inst, usdt, cl_ord_id)))
    if row.get("sCode") not in (None, "", "0"):
        raise OkxError(f"spot buy rejected: {row.get('sMsg') or row.get('sCode')}")
    return str(row.get("ordId") or "")


async def spot_sell_limit(tg_id: int, inst: str, qty: float, px: float, cl_ord_id: str) -> str:
    row = _first_row(await run_okx(tg_id, "spot", "place", *spot_sell_limit_args(inst, qty, px, cl_ord_id)))
    if row.get("sCode") not in (None, "", "0"):
        raise OkxError(f"spot sell rejected: {row.get('sMsg') or row.get('sCode')}")
    return str(row.get("ordId") or "")


def spot_sell_market_args(inst: str, qty: float, cl_ord_id: str) -> list[str]:
    args = ["--instId", inst, "--side", "sell", "--ordType", "market", "--sz", fmt_num(qty), "--tgtCcy", "base_ccy",
            "--tdMode", "cash", "--clOrdId", cl_ord_id]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


async def spot_sell_market(tg_id: int, inst: str, qty: float, cl_ord_id: str) -> str:
    row = _first_row(await run_okx(tg_id, "spot", "place", *spot_sell_market_args(inst, qty, cl_ord_id)))
    if row.get("sCode") not in (None, "", "0"):
        raise OkxError(f"spot sell rejected: {row.get('sMsg') or row.get('sCode')}")
    return str(row.get("ordId") or "")


async def spot_order(tg_id: int, inst: str, *, ord_id: str | None = None, cl_ord_id: str | None = None) -> dict:
    if not ord_id and not cl_ord_id:
        raise OkxError("order_identifier_required")
    args = ["--instId", inst, "--ordId", str(ord_id)] if ord_id else ["--instId", inst, "--clOrdId", str(cl_ord_id)]
    return _first_row(await run_okx(tg_id, "spot", "get", *args))


async def spot_cancel(tg_id: int, inst: str, ord_id: str) -> None:
    await run_okx(tg_id, "spot", "cancel", inst, "--ordId", str(ord_id))


def _first_row(data: object) -> dict:
    if isinstance(data, list):
        data = data[0] if data else {}
    return data if isinstance(data, dict) else {}


async def grid_create(tg_id: int, inst: str, lo: float, hi: float, n: int, margin: float, lever: int, stop_px: float, tick: float,
                      upper_stop: float | None = None) -> str:
    row = _first_row(await run_okx(tg_id, "bot", "grid", *build_grid_args(inst, lo, hi, n, margin, lever, stop_px, tick, upper_stop)))
    algo = row.get("algoId") or ""
    if not algo:
        raise OkxError("grid_no_algo_id")
    return str(algo)


async def grid_details(tg_id: int, algo_id: str) -> dict:
    """-> {'state': str, 'pnl': float} (state is OKX's: starting/running/stopping/no_close_position/stopped)."""
    row = _first_row(await run_okx(tg_id, "bot", "grid", "details", "--algoOrdType", "contract_grid", "--algoId", algo_id))
    pnl = row.get("totalPnl")
    if pnl in (None, ""):
        pnl = float(row.get("gridProfit") or 0) + float(row.get("floatProfit") or 0)
    return {"state": row.get("state") or "", "pnl": float(pnl)}


async def grid_stop(tg_id: int, inst: str, algo_id: str) -> None:
    """stopType 1 = stop and close the grid's positions at market."""
    await run_okx(tg_id, "bot", "grid", "stop", "--algoId", algo_id, "--algoOrdType", "contract_grid", "--instId", inst, "--stopType", "1")


async def grid_orders(tg_id: int) -> list[dict]:
    """Running contract grids of this account."""
    data = await run_okx(tg_id, "bot", "grid", "orders", "--algoOrdType", "contract_grid")
    return data if isinstance(data, list) else []


async def stop_all_grids(tg_id: int) -> int:
    n = 0
    for row in await grid_orders(tg_id):
        if row.get("algoId") and row.get("instId"):
            await grid_stop(tg_id, row["instId"], row["algoId"])
            n += 1
    return n


# ---------- exchange-side stop: find, verify, tighten ----------

def stop_orders(rows: object, inst: str, side: str, contracts: float, pos_mode_: str) -> list[dict]:
    """Pure. Pending algo orders that are the protective stop of exactly this position."""
    closing = "sell" if side == "long" else "buy"
    out = []
    for r in rows if isinstance(rows, list) else []:
        try:
            if r.get("instId") != inst or r.get("side") != closing or float(r.get("slTriggerPx") or 0) <= 0:
                continue
            if str(r.get("state") or "live") != "live" or not r.get("algoId"):
                continue
            pos_side = str(r.get("posSide") or "")
            if pos_mode_ == "long_short_mode" and pos_side != side:
                continue
            whole = str(r.get("closeFraction") or "") == "1"
            if not whole and abs(float(r.get("sz") or 0) - contracts) > max(contracts * 0.005, 1e-8):
                continue
            out.append(r)
        except (AttributeError, TypeError, ValueError):
            continue
    return out


async def algo_orders(tg_id: int, inst: str) -> list[dict]:
    data = await run_okx(tg_id, "swap", "algo", "orders", "--instId", inst)
    return data if isinstance(data, list) else []


async def tighten_stop(tg_id: int, inst: str, side: str, contracts: float, new_stop: float, pos_mode_: str) -> float:
    """Amend the position's own stop order in place (OKX keeps the old stop if the amend is refused), then read it back.
    Never loosens, never cancels. Returns the stop now resting on the exchange; raises OkxError when unsure."""
    matches = stop_orders(await algo_orders(tg_id, inst), inst, side, contracts, pos_mode_)
    if len(matches) != 1:
        raise OkxError("stop_order_missing" if not matches else "stop_order_ambiguous")
    algo_id, old = str(matches[0]["algoId"]), float(matches[0]["slTriggerPx"])
    if (side == "long" and new_stop <= old) or (side == "short" and new_stop >= old):
        return old
    await run_okx(tg_id, "swap", "algo", "amend", "--instId", inst, "--algoId", algo_id,
                  "--newSlTriggerPx", fmt_num(new_stop), "--newSlOrdPx=-1")
    for row in await algo_orders(tg_id, inst):
        if str(row.get("algoId")) == algo_id and abs(float(row.get("slTriggerPx") or 0) - new_stop) <= new_stop * 1e-6:
            return new_stop
    raise OkxError("stop_amend_unconfirmed")


# ---------- stop-loss watchdog: is the position protected, and restore it ----------

async def pending_algo_orders(tg_id: int, inst: str | None = None) -> list[dict]:
    """Strict variant of algo_orders: an unexpected payload raises instead of looking like "no orders".
    Without an instrument it lists every resting order of the account in one call."""
    data = await run_okx(tg_id, "swap", "algo", "orders", *(("--instId", inst) if inst else ()))
    if not isinstance(data, list):
        raise OkxError("algo_orders_bad_payload")
    return data


def stop_coverage(rows: list, inst: str, side: str, contracts: float, pos_mode_: str) -> list[dict]:
    """Pure. The pending closing-side stops of this instrument/side, if together they cover the position; else [].
    Deliberately generous (split stops, whole-position stops, trailing stops): the watchdog must not act on a doubt."""
    closing = "sell" if side == "long" else "buy"
    found, total, whole = [], 0.0, False
    for r in rows:
        try:
            if r.get("instId") != inst or r.get("side") != closing or not r.get("algoId"):
                continue
            if str(r.get("state") or "live") not in ("live", "pause", "partially_effective"):
                continue
            if pos_mode_ == "long_short_mode" and str(r.get("posSide") or "") != side:
                continue
            if str(r.get("ordType") or "") != "move_order_stop" and float(r.get("slTriggerPx") or 0) <= 0:
                continue
            if str(r.get("closeFraction") or "") == "1":
                whole = True
            else:
                total += float(r.get("sz") or 0)
            found.append(r)
        except (AttributeError, TypeError, ValueError):
            continue
    return found if whole or total >= contracts - max(contracts * 0.005, 1e-8) else []


def build_stop_args(inst: str, side: str, contracts: float, stop: float, pos_mode_: str, td_mode: str,
                    cl_ord_id: str) -> list[str]:
    """A market stop-loss that can only reduce the position."""
    args = ["place", "--instId", inst, "--side", "sell" if side == "long" else "buy", "--ordType", "conditional",
            "--sz", fmt_num(contracts), "--tdMode", td_mode, "--slTriggerPx", fmt_num(stop), "--slOrdPx=-1"]
    if pos_mode_ == "long_short_mode":
        args += ["--posSide", side]                  # closing side + posSide is reduce-only by definition here
    else:
        args += ["--reduceOnly", "--cxlOnClosePos"]
    args += ["--clOrdId", cl_ord_id]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


async def place_stop(tg_id: int, inst: str, side: str, contracts: float, stop: float, pos_mode_: str, td_mode: str,
                     cl_ord_id: str) -> str:
    row = _first_row(await run_okx(tg_id, "swap", "algo",
                                   *build_stop_args(inst, side, contracts, stop, pos_mode_, td_mode, cl_ord_id)))
    if str(row.get("sCode") or "0") != "0" or not row.get("algoId"):
        raise OkxError(f"stop_place_rejected {row.get('sCode', '')} {row.get('sMsg', '')}".strip())
    return str(row["algoId"])


async def key_permissions(tg_id: int) -> set[str] | None:
    """Permissions of the stored credentials from GET /api/v5/account/config ("read_only,trade,withdraw").
    None when OKX did not report them."""
    perm = _first_row(await run_okx(tg_id, "account", "config")).get("perm")
    if not isinstance(perm, str):
        return None
    return {p.strip().lower() for p in perm.split(",") if p.strip()} or None
