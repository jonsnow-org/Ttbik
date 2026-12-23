"""OKX access through the official `okx-auth` / `okx` command line tools.

Every Telegram user gets an isolated HOME directory, so each user has their own OAuth client
registration and tokens (nothing is shared between users). The bot never sees a password or an API key:
the user authorises on okx.com with a link + code (OAuth device flow).

The bot only ever calls read endpoints, the swap order / close commands and market spot orders (the spot leg of the
delta-neutral funding pair, gated by quant_policy.json). It never calls transfer or withdraw commands, and an allowlist
in `run_okx` enforces that.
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
    ("swap", "get"), ("swap", "fills"),
    ("spot", "place"), ("spot", "get"),          # the spot leg of the delta-neutral funding pair
    ("market", "ticker"), ("market", "candles"),
    ("swap", "leverage"), ("account", "config"), ("account", "positions-history"),
    ("bot", "grid"), ("swap", "algo"),
}
# sub-commands allowed under a module/action pair (everything else, e.g. a future transfer/withdraw, stays blocked)
_ALLOWED_SUB = {("bot", "grid"): {"create", "details", "stop", "orders"},
                # list and amend only: the bot can tighten a stop, it can never place or cancel algo orders
                ("swap", "algo"): {"orders", "amend"}}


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

async def run_okx(tg_id: int, module: str, action: str, *args: str, demo: bool = False) -> object:
    if (module, action) not in _ALLOWED:
        raise OkxError("command_not_allowed")
    if (module, action) in _ALLOWED_SUB and (not args or args[0] not in _ALLOWED_SUB[(module, action)]):
        raise OkxError("command_not_allowed")
    flag = ["--demo"] if demo else []
    rc, out, err = await _exec([config.OKX_BIN, *flag, "--json", module, action, *args], tg_id)
    if rc != 0:
        raise OkxError((err or out).strip()[:200] or "okx_error")
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        raise OkxError("bad_json")


_AUTH_LOST = ("no credentials", "decryption failed", "okx auth login", "not logged in")


def is_auth_lost(err: Exception) -> bool:
    """True when the CLI says this user's stored OKX login is gone or can no longer be read."""
    s = str(err).lower()
    return any(k in s for k in _AUTH_LOST)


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


# ---------- funding-arbitrage legs ----------
def build_spot_args(inst: str, side: str, qty: float, cl_ord_id: str) -> list[str]:
    """Cash spot market order sized in the BASE coin (OKX otherwise reads a market buy's size as quote currency)."""
    args = ["--instId", inst, "--tdMode", "cash", "--side", side, "--ordType", "market", "--sz", fmt_num(qty),
            "--tgtCcy", "base_ccy", "--clOrdId", cl_ord_id]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


def build_hedge_args(inst: str, side: str, contracts: float, mode: str, cl_ord_id: str, reduce_only: bool = False) -> list[str]:
    """Market order for the short leg of a pair. No stop is attached: a stopped short would leave the coin unhedged."""
    args = ["--instId", inst, "--side", side, "--ordType", "market", "--sz", fmt_num(contracts), "--tdMode", "isolated",
            "--clOrdId", cl_ord_id]
    if mode == "long_short_mode":
        args += ["--posSide", "short"]
    elif reduce_only:
        args += ["--reduceOnly"]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


async def spot_market(tg_id: int, inst: str, side: str, qty: float, cl_ord_id: str) -> object:
    return await run_okx(tg_id, "spot", "place", *build_spot_args(inst, side, qty, cl_ord_id))


async def spot_order_details(tg_id: int, inst: str, *, cl_ord_id: str) -> dict:
    data = await run_okx(tg_id, "spot", "get", "--instId", inst, "--clOrdId", cl_ord_id)
    return data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})


async def swap_hedge_order(tg_id: int, inst: str, side: str, contracts: float, mode: str, cl_ord_id: str,
                           reduce_only: bool = False) -> object:
    return await run_okx(tg_id, "swap", "place", *build_hedge_args(inst, side, contracts, mode, cl_ord_id, reduce_only))


async def account_config(tg_id: int) -> dict:
    data = await run_okx(tg_id, "account", "config")
    return (data[0] if isinstance(data, list) and data else data) or {}


async def coin_available(tg_id: int, coin: str) -> float:
    """Spot balance of one coin in the trading account."""
    data = await run_okx(tg_id, "account", "balance")
    for row in data if isinstance(data, list) else [data]:
        for d in (row or {}).get("details", []):
            if d.get("ccy") == coin:
                return float(d.get("availBal") or 0)
    return 0.0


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
                     cl_ord_id: str | None = None, post_only_px: float | None = None) -> list[str]:
    """Market order (post-only limit order when `post_only_px` is given) with the stop loss (and optional take profit) attached on the exchange side. `--x=-1` forms are required by the CLI."""
    order = ["--ordType", "market"] if post_only_px is None else ["--ordType", "post_only", "--px", fmt_num(round_to_step(post_only_px, tick))]
    args = ["--instId", inst, "--side", "buy" if side == "long" else "sell", *order, "--sz", fmt_num(contracts),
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


async def place_market(tg_id: int, inst: str, side: str, contracts: float, stop: float, tp: float | None, tick: float,
                       mode: str, demo: bool = False, cl_ord_id: str | None = None) -> object:
    return await run_okx(tg_id, "swap", "place",
                         *build_place_args(inst, side, contracts, stop, tp, tick, mode, cl_ord_id), demo=demo)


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


# ---------- OKX native grid bot (contract grid, short) ----------
def build_grid_args(inst: str, lo: float, hi: float, n: int, margin: float, lever: int, stop_px: float, tick: float) -> list[str]:
    args = ["create", "--instId", inst, "--algoOrdType", "contract_grid", "--maxPx", fmt_num(round_to_step(hi, tick)),
            "--minPx", fmt_num(round_to_step(lo, tick)), "--gridNum", str(int(n)), "--runType", "1", "--direction", "short",
            "--lever", str(int(lever)), "--sz", fmt_num(round(margin, 2)), "--slTriggerPx", fmt_num(round_to_step(stop_px, tick))]
    if config.OKX_AI_BUILDER_CODE:
        args += ["--aiBuilderCode", config.OKX_AI_BUILDER_CODE]
    return args


def _first_row(data: object) -> dict:
    if isinstance(data, list):
        data = data[0] if data else {}
    return data if isinstance(data, dict) else {}


async def grid_create(tg_id: int, inst: str, lo: float, hi: float, n: int, margin: float, lever: int, stop_px: float, tick: float) -> str:
    row = _first_row(await run_okx(tg_id, "bot", "grid", *build_grid_args(inst, lo, hi, n, margin, lever, stop_px, tick)))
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


async def stop_all_grids(tg_id: int) -> int:
    data = await run_okx(tg_id, "bot", "grid", "orders", "--algoOrdType", "contract_grid")
    n = 0
    for row in (data if isinstance(data, list) else []):
        if row.get("algoId") and row.get("instId"):
            await grid_stop(tg_id, row["instId"], row["algoId"])
            n += 1
    return n


async def place_post_only(tg_id: int, inst: str, side: str, contracts: float, stop: float, tp: float | None, tick: float,
                          mode: str, px: float, cl_ord_id: str, demo: bool = False) -> object:
    return await run_okx(tg_id, "swap", "place",
                         *build_place_args(inst, side, contracts, stop, tp, tick, mode, cl_ord_id, post_only_px=px), demo=demo)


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


async def has_stop_loss(tg_id: int, inst: str, side: str, contracts: float, pos_mode_: str) -> bool:
    return bool(stop_orders(await algo_orders(tg_id, inst), inst, side, contracts, pos_mode_))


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
