"""Trading engine. `tick()` evaluates every active user once; it is idempotent and safe to call every minute.

Decisions live in strategies/, regime.py and risk.py (pure and unit-tested). This module does the bookkeeping:
  1. manage open positions (paper: simulate stop/take-profit on hourly candles; live: reconcile with the exchange),
  2. apply the risk gates (daily loss cap, kill switch at 15% drawdown),
  3. look for fresh signals and open positions that pass risk.size_trade / risk.order_allowed.
Real orders are only sent when LIVE_ENABLED, the user is allowlisted, connected and in live mode. Every live order carries an
exchange-side stop loss, so a position stays protected even if this process (or the host) is down.
"""
from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Awaitable, Callable

import config
import marketdata
import okx_client
import regime
import risk
from i18n import t
from strategies import REGISTRY

log = logging.getLogger("engine")
okx = okx_client
Notify = Callable[[int, str], Awaitable[None]]

COST = 0.0014            # paper round-trip cost (fee + slippage), the same figure used in every backtest
HOUR_MS, DAY_MS = 3_600_000, 86_400_000
FRESH_MS = 18 * HOUR_MS  # a daily signal is acted on only within 18 h of the bar's close
BAR_MS = {"1D": DAY_MS, "4H": 4 * HOUR_MS, "1H": HOUR_MS}
FRESH = {"1D": FRESH_MS, "4H": 3 * HOUR_MS, "1H": 45 * 60_000}   # a signal older than this is stale (the move already happened)
HISTORY = 300            # candles per request (OKX maximum); the backtests use the same depth


# ---------------------------------------------------------------- signals
async def gather_signals(md, now_ms: int) -> dict[str, list]:
    out: dict[str, list] = {sid: [] for sid in REGISTRY}
    for sid, strat in REGISTRY.items():
        for inst in strat.instruments:
            try:
                cs = await md.candles(inst, strat.bar, HISTORY)
                if not cs or now_ms - (cs[-1].ts + BAR_MS[strat.bar]) > FRESH[strat.bar]:
                    continue
                sig = strat.signal_from(inst, cs)
                if sig:
                    out[sid].append(sig)
            except Exception as e:  # one bad instrument must not stop the rest
                log.warning("signal scan %s failed: %s", inst, e)
    return out


# ---------------------------------------------------------------- helpers
def _dir(side: str) -> int:
    return 1 if side == "long" else -1


def pnl_of(pos: dict, exit_price: float) -> float:
    return _dir(pos["side"]) * (exit_price - pos["entry"]) / pos["entry"] * pos["notional"] - pos["notional"] * COST


def unrealized(pos: dict, price: float) -> float:
    return _dir(pos["side"]) * (price - pos["entry"]) / pos["entry"] * pos["notional"]


def _today(now_ms: int) -> str:
    return datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def paper_stop_check(pos: dict, hourly: list) -> tuple[float | None, str, int]:
    """Scan closed hourly candles after the position opened. Returns (exit_price|None, reason, last_ts_processed+HOUR)."""
    first = ((pos["opened_ts"] + HOUR_MS - 1) // HOUR_MS) * HOUR_MS      # first full hour after entry
    start = max(first, pos["last_check_ts"])
    nxt = pos["last_check_ts"]
    for c in hourly:
        if c.ts < start:
            continue
        nxt = c.ts + HOUR_MS
        if pos["side"] == "long":
            if c.l <= pos["stop"]:
                return min(pos["stop"], c.o), "stop loss", nxt          # gap below the stop fills at the open
            if pos["tp"] and c.h >= pos["tp"]:
                return pos["tp"], "take profit", nxt
        else:
            if c.h >= pos["stop"]:
                return max(pos["stop"], c.o), "stop loss", nxt
            if pos["tp"] and c.l <= pos["tp"]:
                return pos["tp"], "take profit", nxt
    return None, "", nxt


async def _equity(store, md, uid: int, alloc: float) -> tuple[float, float]:
    realized = sum(p["pnl"] or 0.0 for p in store.closed_positions(uid))
    unreal = 0.0
    for p in store.open_positions(uid):
        try:
            unreal += unrealized(p, await md.last_price(p["inst"]))
        except Exception:
            pass
    return alloc + realized + unreal, realized


# ---------------------------------------------------------------- per-user processing
async def _close(store, notify: Notify, L: str, pos: dict, exit_price: float, reason: str, estimated: bool = False):
    pnl = pnl_of(pos, exit_price)
    store.close_position(pos["id"], exit_price, pnl, reason)
    store.log(pos["tg_id"], "closed", f"{pos['inst']} {pos['side']} pnl={pnl:.4f} {reason}")
    key = "closed_est" if estimated else "closed"
    await notify(pos["tg_id"], t(L, key, inst=pos["inst"], pnl=f"{pnl:+.2f}", reason=reason))


async def manage_positions(store, md, notify: Notify, u: dict, live: bool) -> None:
    uid, L = u["tg_id"], u["lang"]
    exchange = None
    if live:
        exchange = {p["instId"] for p in await okx.open_positions(uid)}
    for pos in store.open_positions(uid):
        strat = REGISTRY.get(pos["strategy"])
        try:
            price = await md.last_price(pos["inst"])
            if live:
                if pos["inst"] not in exchange:       # closed by the exchange-side stop / take profit
                    hourly = await md.candles(pos["inst"], "1H", 100)
                    exit_price, reason, _ = paper_stop_check(pos, hourly)
                    await _close(store, notify, L, pos, exit_price or price, (reason or "closed on exchange"), estimated=True)
                    continue
            else:
                hourly = await md.candles(pos["inst"], "1H", 100)
                exit_price, reason, nxt = paper_stop_check(pos, hourly)
                if exit_price is not None:
                    await _close(store, notify, L, pos, exit_price, reason)
                    continue
                if nxt != pos["last_check_ts"]:
                    store.touch_position(pos["id"], nxt)
            if strat:                                  # strategy-specific exit (channel / EMA / trailing stop) on a bar that closed after entry
                cs = await md.candles(pos["inst"], strat.bar, HISTORY)
                if cs and cs[-1].ts + BAR_MS[strat.bar] > pos["opened_ts"] + min(HOUR_MS, BAR_MS[strat.bar] // 4):
                    do_exit, why = strat.exit_for(pos["side"], pos["opened_ts"], pos["entry"], cs)
                    if do_exit:
                        if live:
                            mode = await okx.pos_mode(uid)
                            await okx.close_position(uid, pos["inst"], mode, pos["side"])
                        await _close(store, notify, L, pos, price, why)
        except Exception as e:
            log.warning("manage %s failed: %s", pos["inst"], e)
            store.log(uid, "manage_error", f"{pos['inst']}: {e}")


async def _open(store, md, notify: Notify, u: dict, strat, sig, live: bool, open_pos: list[dict]) -> bool:
    uid, L, alloc = u["tg_id"], u["lang"], float(u["amount"])
    price = await md.last_price(sig.inst)
    if (sig.side == "long" and price <= sig.stop) or (sig.side == "short" and price >= sig.stop):
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        return False                                     # already through the stop: stale signal
    info = await md.instrument(sig.inst)
    min_notional = info["minSz"] * info["ctVal"] * price
    lev = max(1, int(math.floor(min(strat.max_leverage, risk.MAX_LEVERAGE))))
    open_notional = sum(p["notional"] for p in open_pos)
    notional, why = risk.size_trade(alloc, price, sig.stop, strat.risk_per_trade, lev, min_notional, open_notional)
    if notional <= 0:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        store.log(uid, "skip_size", f"{sig.inst}: {why}")
        await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_" + why)))
        return False
    ok, gate = risk.order_allowed(sig.inst, lev, len(open_pos), has_stop_loss=True)
    if not ok:
        store.log(uid, "gate_block", f"{sig.inst}: {gate}")
        return False
    contracts = None
    entry = price
    if live:
        contracts = okx.contracts_for(notional, price, info["ctVal"], info["lotSz"], info["minSz"])
        if contracts <= 0:
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_min_contract_too_big")))
            return False
        try:
            if any(p.get("instId") == sig.inst for p in await okx.open_positions(uid)):   # never touch the user's own position
                store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
                await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_existing")))
                return False
            if notional / lev > 0.95 * (await okx.usdt_balance(uid))["available"]:
                store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
                await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_balance")))
                return False
            mode = await okx.pos_mode(uid)
            await okx.set_leverage(uid, sig.inst, lev, mode)
            await okx.place_market(uid, sig.inst, sig.side, contracts, sig.stop, sig.tp, info["tickSz"], mode)
            for p in await okx.open_positions(uid):      # real entry price from the exchange
                if p.get("instId") == sig.inst and p.get("avgPx"):
                    entry = float(p["avgPx"])
        except okx.OkxError as e:
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            store.log(uid, "order_error", f"{sig.inst}: {e}")
            await notify(uid, t(L, "order_error", inst=sig.inst))
            return False
        notional = contracts * info["ctVal"] * entry
    pos_id = store.add_position(uid, strategy=sig.strategy, inst=sig.inst, side=sig.side, mode="live" if live else "paper",
                                notional=notional, contracts=contracts, entry=entry, stop=sig.stop, tp=sig.tp, reason=sig.reason)
    store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
    store.log(uid, "opened", f"#{pos_id} {sig.inst} {sig.side} notional={notional:.2f}")
    await notify(uid, t(L, "opened", mode=t(L, "mode_live" if live else "mode_paper"), side=t(L, "side_" + sig.side), inst=sig.inst,
                        notional=f"{notional:.2f}", entry=f"{entry:g}", stop=f"{sig.stop:g}", reason=sig.reason))
    return True


async def process_user(store, md, notify: Notify, u: dict, sigs: dict, decision, now_ms: int) -> None:
    uid, L, alloc = u["tg_id"], u["lang"], float(u["amount"])
    live = u["mode"] == "live"
    if live and not (config.LIVE_ENABLED and uid in config.LIVE_ALLOWLIST and u["connected"]):
        store.set(uid, mode="paper")
        store.log(uid, "live_blocked")
        await notify(uid, t(L, "live_blocked"))
        live = False

    await manage_positions(store, md, notify, u, live)

    equity, realized = await _equity(store, md, uid, alloc)
    today = _today(now_ms)
    if u.get("day_ts") != today:
        store.set(uid, day_ts=today, day_start_equity=equity)
        u["day_ts"], u["day_start_equity"] = today, equity
    peak = max(u.get("peak_equity") or alloc, equity)
    store.set(uid, peak_equity=peak)

    if risk.kill_switch(peak, equity):                    # -15% from peak: close everything and stop
        for p in store.open_positions(uid):
            try:
                if live:
                    await okx.close_position(uid, p["inst"], await okx.pos_mode(uid), p["side"])
                await _close(store, notify, L, p, await md.last_price(p["inst"]), "kill switch")
            except Exception as e:
                log.warning("kill close failed: %s", e)
        store.set(uid, paused=1)
        store.log(uid, "kill_switch", f"equity={equity:.2f} peak={peak:.2f}")
        await notify(uid, t(L, "kill_switch"))
        return

    if risk.daily_loss_exceeded(u.get("day_start_equity") or equity, equity, alloc):
        if not store.seen(uid, "daycap", "-", int(today.replace("-", ""))):
            store.mark_seen(uid, "daycap", "-", int(today.replace("-", "")))
            await notify(uid, t(L, "daily_cap"))
        return

    strat_ids = decision.strategies if u["strategy"] == "auto" else [u["strategy"]]
    if u["strategy"] == "auto":
        store.set(uid, last_decision=decision.why_ar + "|||" + decision.why_en)
    open_pos = store.open_positions(uid)
    for sid in strat_ids:
        strat = REGISTRY.get(sid)
        if not strat:
            continue
        for sig in sigs.get(sid, []):
            if store.seen(uid, sig.strategy, sig.inst, sig.bar_ts):
                continue
            if not regime.bias_allows(strat, sig.side, decision.btc_bias):   # trade with the BTC daily regime, never against it
                if decision.btc_bias is not None:
                    store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)   # judged once, like the backtest
                continue
            if any(p["inst"] == sig.inst for p in open_pos):
                continue
            if len([p for p in open_pos if p["strategy"] == sid]) >= strat.max_positions:
                continue
            if await _open(store, md, notify, u, strat, sig, live, open_pos):
                open_pos = store.open_positions(uid)


# ---------------------------------------------------------------- public entry points
async def tick(store, notify: Notify, md=marketdata, now: float | None = None) -> int:
    """Evaluate all active users once. Returns the number of users processed."""
    now_ms = int((now or time.time()) * 1000)
    users = store.active_users(config.DISCLAIMER_VERSION)
    if not users:
        return 0
    sigs = await gather_signals(md, now_ms)
    try:
        btc = await md.candles("BTC-USDT-SWAP", "1D", HISTORY)
    except Exception:
        btc = []
    decision = regime.choose(btc, len(sigs.get("trend", [])), len(sigs.get("lottery", [])))
    decision.btc_bias = regime.btc_bias(btc)
    import asyncio
    sem = asyncio.Semaphore(5)          # each live user needs several exchange calls: bound the parallelism
    done = 0

    async def one(u):
        nonlocal done
        async with sem:
            try:
                await process_user(store, md, notify, u, sigs, decision, now_ms)
                done += 1
            except Exception as e:
                log.exception("user %s failed", u["tg_id"])
                store.log(u["tg_id"], "tick_error", repr(e))

    await asyncio.gather(*(one(u) for u in users))
    try:
        await send_digests(store, notify, users, now_ms)
    except Exception:
        log.exception("digest failed")
    return done


DIGEST_HOUR_UTC = 18


async def send_digests(store, notify: Notify, users: list[dict], now_ms: int) -> None:
    """One short daily summary per active user (after 18:00 UTC): today's closed P&L, open positions, running totals."""
    if datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).hour < DIGEST_HOUR_UTC:
        return
    today = _today(now_ms)
    for u in users:
        uid = u["tg_id"]
        if store.user(uid)["digest_day"] == today:
            continue
        store.set(uid, digest_day=today)
        closed = store.closed_positions(uid)
        day_start = int(datetime.strptime(today, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        todays = [p for p in closed if (p["exit_ts"] or 0) >= day_start]
        L = u["lang"]
        await notify(uid, t(L, "digest", today=f"{sum(p['pnl'] or 0 for p in todays):+.2f}", n_today=len(todays),
                            n_open=len(store.open_positions(uid)), total=f"{sum(p['pnl'] or 0 for p in closed):+.2f}",
                            n_total=len(closed), wins=sum(1 for p in closed if (p['pnl'] or 0) > 0)))


async def run_loop(store, notify: Notify, interval: int = 60) -> None:
    import asyncio
    while True:
        try:
            await tick(store, notify)
        except Exception:
            log.exception("tick failed")
        await asyncio.sleep(interval)
