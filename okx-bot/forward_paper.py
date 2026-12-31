"""Independent forward-paper portfolios for the OKX bot.

This module is deliberately paper-only: it uses public market data and strategy signals,
persists virtual positions in SQLite metadata, and has no OKX order or account client.
It runs three separate books so Auto, Trend-only and Pro can be compared on identical
market observations without sharing capital or changing user positions.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import strategy_governor
import factor_adoption
import forward_factors

log = logging.getLogger(__name__)

import regime
import risk
from marketdata import Candle
from strategies import REGISTRY

STATE_KEY = "okx_forward_paper_state_v1"
SUMMARY_KEY = "okx_forward_paper_summary_v1"
UPDATE_INTERVAL_MS = 5 * 60_000
ALLOCATION_USDT = 1_000.0
MAX_GROSS_MULTIPLE = 3.0
ROUND_TRIP_COST = 0.0014
FUNDING_FALLBACK_RATE = 0.0001
FUNDING_INTERVAL_MS = 8 * 60 * 60_000
HOUR_MS = 60 * 60_000
BAR_MS = {"1D": 86_400_000, "4H": 14_400_000, "1H": HOUR_MS, "15m": HOUR_MS // 4}
FRESH_MS = {"1D": 18 * HOUR_MS, "4H": 3 * HOUR_MS, "1H": 45 * 60_000}
CLOSED_HISTORY_LIMIT = 500
STATE_VERSION = 4
BOOK_NAMES = ("auto_ohlcv", "auto_full_perps", "trend_only", "pro_4h", "copy_only", "grid_only", "patient_spot", "factor_baseline", *forward_factors.FACTOR_BOOKS.keys())


def _empty_stats(allocation: float, history_basis: str = "since_observer_start") -> dict:
    return {
        "closed_trade_count": 0,
        "wins": 0,
        "losses": 0,
        "gross_profit_usdt": 0.0,
        "gross_loss_usdt": 0.0,
        "realized_net_pnl_usdt": 0.0,
        "realized_equity_usdt": float(allocation),
        "peak_realized_equity_usdt": float(allocation),
        "realized_equity_max_drawdown_pct": 0.0,
        "first_trade_ts": None,
        "history_basis": history_basis,
    }


def _accumulate_closed(stats: dict, trade: dict) -> None:
    pnl = float(trade.get("net_pnl") or 0.0)
    stats["closed_trade_count"] = int(stats.get("closed_trade_count") or 0) + 1
    if pnl > 0:
        stats["wins"] = int(stats.get("wins") or 0) + 1
        stats["gross_profit_usdt"] = float(stats.get("gross_profit_usdt") or 0.0) + pnl
    elif pnl < 0:
        stats["losses"] = int(stats.get("losses") or 0) + 1
        stats["gross_loss_usdt"] = float(stats.get("gross_loss_usdt") or 0.0) + abs(pnl)
    stats["realized_net_pnl_usdt"] = float(stats.get("realized_net_pnl_usdt") or 0.0) + pnl
    equity = float(stats.get("realized_equity_usdt") or ALLOCATION_USDT) + pnl
    peak = max(float(stats.get("peak_realized_equity_usdt") or ALLOCATION_USDT), equity)
    drawdown = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
    stats["realized_equity_usdt"] = equity
    stats["peak_realized_equity_usdt"] = peak
    stats["realized_equity_max_drawdown_pct"] = max(
        float(stats.get("realized_equity_max_drawdown_pct") or 0.0), drawdown
    )
    trade_ts = int(trade.get("exit_ts") or trade.get("opened_ts") or 0)
    if trade_ts and (stats.get("first_trade_ts") is None or trade_ts < int(stats["first_trade_ts"])):
        stats["first_trade_ts"] = trade_ts


def _rebuild_stats(book: dict, snapshots: list[dict], allocation: float, candidate: str) -> dict:
    """Rebuild one legacy book from retained closed-trade snapshots plus its local ring buffer."""
    unique: dict[str, dict] = {}
    for row in snapshots:
        payload = row.get("payload") or {}
        if payload.get("event") != "closed" or payload.get("candidate") != candidate:
            continue
        trade_id = str(payload.get("trade_id") or row.get("snapshot_key") or "")
        if trade_id:
            unique[trade_id] = payload
    for trade in book.get("closed", []):
        trade_id = str(trade.get("trade_id") or "")
        if trade_id:
            unique[trade_id] = trade
    ordered = sorted(unique.values(), key=lambda item: int(item.get("exit_ts") or item.get("opened_ts") or 0))
    stats = _empty_stats(allocation, "available_one_year_forward_snapshots")
    for trade in ordered:
        _accumulate_closed(stats, trade)
    return stats


def _new_state() -> dict:
    books = {}
    for name in BOOK_NAMES:
        book = {
            "allocation": ALLOCATION_USDT,
            "open": [],
            "closed": [],
            "seen": {},
            "stats": _empty_stats(ALLOCATION_USDT),
            "peak_equity": ALLOCATION_USDT,
            "max_equity_drawdown_pct": 0.0,
        }
        if name in forward_factors.FACTOR_BOOKS:
            book["factor_evidence"] = {
                "evaluations": 0, "available": {}, "missing": {}, "reduced": {}, "scale_sum": {},
            }
        books[name] = book
    return {
        "version": STATE_VERSION,
        "last_update_ms": 0,
        "auto_combined_peak_equity": ALLOCATION_USDT,
        "auto_combined_max_marked_equity_drawdown_pct": 0.0,
        "books": books,
    }


def _load_state(store) -> dict:
    raw = store.meta_get(STATE_KEY)
    if not raw:
        return _new_state()
    try:
        state = json.loads(raw)
        version = int(state.get("version") or 0)
        if version not in (1, 2, 3, STATE_VERSION) or not isinstance(state.get("books"), dict):
            return _new_state()
        legacy = version == 1
        fresh = _new_state()
        snapshots = store.research_snapshots("paper_forward_trade", since_ts=0, limit=10000) if legacy else []
        for name in fresh["books"]:
            book = state["books"].get(name)
            if isinstance(book, dict):
                target = fresh["books"][name]
                target.update({
                    "allocation": ALLOCATION_USDT,
                    "open": book.get("open") if isinstance(book.get("open"), list) else [],
                    "closed": book.get("closed") if isinstance(book.get("closed"), list) else [],
                    "seen": book.get("seen") if isinstance(book.get("seen"), dict) else {},
                })
                # Preserve auxiliary Spot-only Patient cooldown/journal state on every reload.
                if "factor_evidence" in book and isinstance(book.get("factor_evidence"), dict):
                    target["factor_evidence"] = book["factor_evidence"]
                for key in ("patient_last_buy", "patient_next_id", "patient_realized", "patient_closed_journal", "factor_skipped"):
                    if key in book:
                        target[key] = book[key]
                peak = float(book.get("peak_equity") or ALLOCATION_USDT)
                max_dd = float(book.get("max_equity_drawdown_pct") or 0.0)
                target["peak_equity"] = peak if math.isfinite(peak) and peak > 0 else ALLOCATION_USDT
                target["max_equity_drawdown_pct"] = max(0.0, max_dd) if math.isfinite(max_dd) else 0.0
                if legacy or not isinstance(book.get("stats"), dict):
                    target["stats"] = _rebuild_stats(book, snapshots, ALLOCATION_USDT, name)
                    # Preserve the older marked-equity high-water mark across migration.
                    target["stats"]["realized_equity_max_drawdown_pct"] = max(
                        float(target["stats"]["realized_equity_max_drawdown_pct"]),
                        float(target["max_equity_drawdown_pct"]),
                    )
                else:
                    stats = _empty_stats(ALLOCATION_USDT)
                    stats.update(book["stats"])
                    target["stats"] = stats
        fresh["last_update_ms"] = max(0, int(state.get("last_update_ms") or 0))
        combined_peak = float(state.get("auto_combined_peak_equity") or ALLOCATION_USDT)
        combined_dd = float(state.get("auto_combined_max_marked_equity_drawdown_pct") or 0.0)
        fresh["auto_combined_peak_equity"] = combined_peak if math.isfinite(combined_peak) and combined_peak > 0 else ALLOCATION_USDT
        fresh["auto_combined_max_marked_equity_drawdown_pct"] = max(0.0, combined_dd) if math.isfinite(combined_dd) else 0.0
        return fresh
    except (TypeError, ValueError, json.JSONDecodeError, KeyError):
        return _new_state()


def is_due(store, now_ms: int) -> bool:
    """Throttle signal evaluation and paper bookkeeping to one pass every five minutes."""
    state = _load_state(store)
    return int(now_ms) - int(state["last_update_ms"]) >= UPDATE_INTERVAL_MS


FACTOR_M4H_SHARE = 0.10


def _candidate_rows(name: str, signals: dict, decision) -> list[tuple[str, float]]:
    if name in forward_factors.FACTOR_BOOKS:
        name = "factor_baseline"
    if name == "factor_baseline":       # auto_ohlcv plus momentum4h: ~170 trades a year instead of ~30
        rows = _candidate_rows("auto_ohlcv", signals, decision)
        if signals.get("momentum4h"):
            rows.append(("momentum4h", FACTOR_M4H_SHARE))
        return rows
    if name == "trend_only":
        return [("trend", 1.0)] if signals.get("trend") else []
    if name == "pro_4h":
        return [("momentum4h", 1.0)] if signals.get("momentum4h") else []
    weights = getattr(decision, "weights", {}) or {}
    selected = set(getattr(decision, "strategies", []) or [])
    if name == "auto_ohlcv":
        ids = ("trend", "lottery")
    elif name == "auto_full_perps":
        ids = ("trend", "lottery", "momentum4h", "copy", "grid")
    elif name == "copy_only":
        ids = ("copy",)
    elif name == "grid_only":
        ids = ("grid",)
    else:
        return []
    fixed = {"copy": 0.30, "grid": 0.12}
    rows = []
    for sid in ids:
        if sid not in selected or not signals.get(sid):
            continue
        share = float(weights.get(sid) or 0.0)
        if name == "auto_ohlcv":
            share = min(0.50, max(0.0, share))
        elif name in ("copy_only", "grid_only") and share <= 0:
            share = fixed[sid]
        if math.isfinite(share) and share > 0:
            rows.append((sid, min(0.80, share)))
    return rows


def _accrue_funding(pos: dict, through_ts: int) -> None:
    """Apply a conservative one-sided 1 bp / 8h funding reserve; never use predicted OKX rates as settled."""
    elapsed = max(0, int(through_ts) - int(pos["opened_ts"]))
    due = elapsed // FUNDING_INTERVAL_MS
    charged = max(0, int(pos.get("funding_events") or 0))
    extra = max(0, due - charged)
    if extra:
        pos["funding_paid"] = float(pos.get("funding_paid") or 0.0) + (
            float(pos["notional"]) * FUNDING_FALLBACK_RATE * extra
        )
        pos["funding_events"] = due


def _stop_exit(pos: dict, candles: list[Candle]) -> tuple[float | None, str, int]:
    """Return the first hourly stop/target exit, prioritising the stop when both touch."""
    first_full_hour = ((int(pos["opened_ts"]) + HOUR_MS - 1) // HOUR_MS) * HOUR_MS
    start = max(first_full_hour, int(pos.get("last_check_ts") or first_full_hour))
    last_processed = int(pos.get("last_check_ts") or first_full_hour)
    rule = risk.lock_rule("momentum4h", pos["side"]) if pos.get("strategy") == "momentum4h" else None
    for candle in candles:
        if candle.ts < start:
            continue
        last_processed = candle.ts + HOUR_MS
        stop = float(pos.get("lock_stop") or pos["stop"])      # "stop" stays the initial one: risk budgeting uses it
        if pos["side"] == "long":
            if candle.l <= stop:
                return min(stop, candle.o), "stop loss", last_processed
            if pos.get("tp") is not None and candle.h >= float(pos["tp"]):
                return float(pos["tp"]), "take profit", last_processed
        else:
            if candle.h >= stop:
                return max(stop, candle.o), "stop loss", last_processed
            if pos.get("tp") is not None and candle.l <= float(pos["tp"]):
                return float(pos["tp"]), "take profit", last_processed
        if rule:     # the live lock for this strategy, if it has one; it applies from the next candle
            locked = risk.profit_lock_level(pos["side"], float(pos["entry"]), float(pos["stop"]),
                                            candle.h if pos["side"] == "long" else candle.l, stop,
                                            start_r=rule[0], gap_r=rule[1])
            if locked is not None:
                pos["lock_stop"] = locked
    return None, "", last_processed


def _finish_trade(book: dict, pos: dict, raw_exit: float, exit_ts: int, reason: str) -> dict:
    _accrue_funding(pos, exit_ts)
    direction = 1.0 if pos["side"] == "long" else -1.0
    gross = direction * (float(raw_exit) - float(pos["entry"])) / float(pos["entry"]) * float(pos["notional"])
    execution_cost = float(pos["notional"]) * ROUND_TRIP_COST
    funding = float(pos.get("funding_paid") or 0.0)
    closed = {
        **pos,
        "status": "closed",
        "exit": float(raw_exit),
        "exit_ts": int(exit_ts),
        "exit_reason": str(reason)[:120],
        "gross_pnl": gross,
        "execution_cost": execution_cost,
        "net_pnl": gross - execution_cost - funding,
    }
    book["closed"].append(closed)
    _accumulate_closed(book.setdefault("stats", _empty_stats(float(book.get("allocation") or ALLOCATION_USDT))), closed)
    if len(book["closed"]) > CLOSED_HISTORY_LIMIT:
        del book["closed"][:-CLOSED_HISTORY_LIMIT]
    book["open"] = [item for item in book["open"] if item["trade_id"] != pos["trade_id"]]
    return closed



def _copy_lead_closed(store, pos: dict) -> bool:
    """Only a successful later public snapshot can prove that a Copy lead closed."""
    import copytrade
    tag = copytrade.parse_tag(str(pos.get("reason") or ""))
    if not tag:
        return False
    code, sub_id = tag
    try:
        rows = store.research_snapshots(
            "copy_leader_positions", since_ts=int(pos.get("opened_ts") or 0), limit=2000,
        )
    except Exception:
        return False
    observed = []
    for row in rows:
        payload = row.get("payload") or {}
        stamp = int(payload.get("observed_at") or row.get("ts") or 0)
        if (str(row.get("inst") or "") == code
                and stamp >= int(pos.get("opened_ts") or 0)
                and payload.get("lookup_status") == "success"
                and isinstance(payload.get("positions"), list)):
            observed.append((stamp, payload["positions"]))
    if not observed:
        return False
    _, live_positions = max(observed, key=lambda item: item[0])
    # The collector requests one page of at most 100 public positions. A full page
    # may be truncated, so absence there is not proof that the leader closed this lot.
    if len(live_positions) >= 100:
        return False
    return not any(str(item.get("subPosId") or "") == str(sub_id) for item in live_positions)


async def _grid_replay(pos: dict, md):
    import gridbot
    hourly = await md.candles(pos["inst"], "1H", 200)
    bars = [row for row in hourly if int(row.ts) >= int(pos["opened_ts"])]
    if not bars:
        return 0.0, "running", None
    grid = pos.get("grid") or {}
    fraction, status = gridbot.simulate_short(
        bars, float(pos["entry"]), float(grid["lo"]), float(grid["hi"]),
        int(grid["n"]), max_bars=gridbot.MAX_DAYS * 24,
    )
    return float(fraction), str(status), bars[-1]


def _finish_grid_trade(book: dict, pos: dict, fraction: float, exit_ts: int,
                       exit_price: float, reason: str) -> dict:
    _accrue_funding(pos, exit_ts)
    gross = float(fraction) * float(pos["notional"])
    funding = float(pos.get("funding_paid") or 0.0)
    closed = {
        **pos, "status": "closed", "exit": float(exit_price), "exit_ts": int(exit_ts),
        "exit_reason": str(reason)[:120], "gross_pnl": gross,
        # Grid simulator includes entry/exit fees for every cell fill.
        "execution_cost": 0.0, "grid_net_fraction": float(fraction),
        "net_pnl": gross - funding,
    }
    book["closed"].append(closed)
    _accumulate_closed(book.setdefault("stats", _empty_stats(float(book.get("allocation") or ALLOCATION_USDT))), closed)
    if len(book["closed"]) > CLOSED_HISTORY_LIMIT:
        del book["closed"][:-CLOSED_HISTORY_LIMIT]
    book["open"] = [item for item in book["open"] if item["trade_id"] != pos["trade_id"]]
    return closed


async def _manage_patient_open(book: dict, md, now_ms: int) -> list[dict]:
    """Spot-only Patient lots: sell at the configured target, never at a loss or on a timer."""
    import patient
    exits = []
    for pos in list(book["open"]):
        try:
            hourly = await md.candles(pos["inst"], "1H", 100)
            target = float(pos["target"])
            fills = [bar for bar in hourly
                     if int(bar.ts) >= int(pos["opened_ts"]) and float(bar.h) >= target]
            if not fills:
                continue
            fill_bar = fills[0]
            qty, cost, entry = float(pos["qty"]), float(pos["notional"]), float(pos["entry"])
            proceeds = qty * target * (1.0 - patient.FEE_SELL)
            gross = qty * (target - entry)
            fees = max(0.0, cost - qty * entry) + qty * target * patient.FEE_SELL
            closed = {
                **pos, "status": "closed", "exit": target,
                "exit_ts": int(fill_bar.ts + HOUR_MS), "exit_reason": "patient profit target",
                "gross_pnl": gross, "execution_cost": fees, "funding_paid": 0.0,
                "net_pnl": proceeds - cost,
            }
            book["closed"].append(closed)
            _accumulate_closed(book.setdefault("stats", _empty_stats(float(book.get("allocation") or ALLOCATION_USDT))), closed)
            book["open"] = [item for item in book["open"] if item["trade_id"] != pos["trade_id"]]
            exits.append(closed)
        except Exception:
            # Missing spot data is never an exit instruction.
            continue
    return exits


async def _open_patient(book: dict, md, decision, now_ms: int) -> list[dict]:
    """Forward-paper Patient spot sleeve, sized with the live account-weight/deployment rule."""
    import patient
    selected = set(getattr(decision, "strategies", []) or [])
    weights = getattr(decision, "weights", {}) or {}
    share = float(weights.get("patient") or 0.0)
    if "patient" not in selected or not math.isfinite(share) or share <= 0:
        return []
    budget_base = float(book["allocation"]) * share / patient.MAX_DEPLOY_FRAC
    state = {
        "lots": [{"inst": p["inst"], "buy_px": p["entry"], "cost": p["notional"], "qty": p["qty"]}
                 for p in book["open"]],
        "closed": book.get("patient_closed_journal", []),
        "realized": float(book.get("patient_realized") or 0.0),
        "next_id": int(book.get("patient_next_id") or 1),
        "last_buy": book.setdefault("patient_last_buy", {}),
    }
    prices = {}
    for inst in patient.COINS:
        try:
            prices[inst] = float(await md.last_price(inst))
        except Exception:
            continue
    unreal = patient.unrealized(state, prices)
    for inst in patient.COINS:
        price = prices.get(inst)
        if not price or not math.isfinite(price) or price <= 0:
            continue
        try:
            hourly = await md.candles(inst, "1H", 30)
            info = await md.spot_instrument(inst)
        except Exception:
            continue
        closes = [float(row.c) for row in hourly][-24:]
        allowed, _ = patient.should_buy(inst, price, closes, state, budget_base, int(now_ms), float(unreal))
        if not allowed:
            continue
        lot_cash = patient.lot_size(budget_base)
        qty = patient.round_down(lot_cash * (1.0 - patient.FEE_BUY) / price, float(info["lotSz"]))
        if qty < float(info["minSz"]):
            continue
        target = patient.target_price(price, float(info["tickSz"]))
        trade_id = f"patient_spot:{inst}:{int(now_ms)}:{state['next_id']}"
        pos = {
            "trade_id": trade_id, "candidate": "patient_spot", "strategy": "patient",
            "inst": inst, "side": "long", "entry": float(price), "stop": None, "tp": float(target),
            "target": float(target), "qty": float(qty), "notional": float(lot_cash),
            "risk_budget_usdt": float(lot_cash), "opened_ts": int(now_ms),
            "last_check_ts": int(now_ms), "signal_bar_ts": int(hourly[-1].ts) if hourly else int(now_ms),
            "reason": "Patient spot dip; target-only exit; no leverage",
            "market_state": str(getattr(decision, "market_state", "unknown")),
            "funding_events": 0, "funding_paid": 0.0, "status": "open", "paper_only": True,
        }
        book["open"].append(pos)
        state["lots"].append({"inst": inst, "buy_px": price, "cost": lot_cash, "qty": qty})
        state["next_id"] += 1
        state["last_buy"][inst] = int(now_ms)
        book["patient_next_id"] = state["next_id"]
        book["patient_last_buy"] = state["last_buy"]
        book["patient_closed_journal"] = state["closed"]
        book["patient_realized"] = state["realized"]
        return [pos]  # same as the live strategy: at most one spot purchase per tick
    return []


async def _manage_open(book: dict, md, now_ms: int, store=None) -> list[dict]:
    exits: list[dict] = []
    candle_cache: dict[tuple[str, str], list[Candle]] = {}
    for pos in list(book["open"]):
        strategy = REGISTRY.get(pos["strategy"])
        if pos.get("strategy") == "grid":
            try:
                fraction, status, last_bar = await _grid_replay(pos, md)
                _accrue_funding(pos, now_ms)
                if status in ("stop", "time") and last_bar is not None:
                    exits.append(_finish_grid_trade(
                        book, pos, fraction, int(last_bar.ts + HOUR_MS),
                        float(last_bar.c), f"grid {status}",
                    ))
            except Exception:
                continue
            continue
        if pos.get("strategy") == "copy" and store is not None and _copy_lead_closed(store, pos):
            try:
                px = float(await md.last_price(pos["inst"]))
                exits.append(_finish_trade(book, pos, px, int(now_ms), "copy lead closed"))
            except Exception:
                continue
            continue
        if strategy is None:
            continue
        key = (pos["inst"], "1H")
        try:
            if key not in candle_cache:
                candle_cache[key] = await md.candles(pos["inst"], "1H", 200)
            hourly = candle_cache[key]
            raw_exit, why, checked_ts = _stop_exit(pos, hourly)
            pos["last_check_ts"] = checked_ts
            exit_ts = int(now_ms)  # the paper fill is observed on this polling pass; funding is charged through detection
            if raw_exit is None:
                bar = strategy.bar
                skey = (pos["inst"], bar)
                if skey not in candle_cache:
                    candle_cache[skey] = await md.candles(pos["inst"], bar, 200)
                bars = candle_cache[skey]
                if bars and bars[-1].ts + BAR_MS.get(bar, HOUR_MS) > (
                    int(pos["opened_ts"]) + min(HOUR_MS, BAR_MS.get(bar, HOUR_MS) // 4)
                ):
                    should_exit, exit_reason = strategy.exit_for(
                        pos["side"], int(pos["opened_ts"]), float(pos["entry"]), bars
                    )
                    if should_exit:
                        try:
                            raw_exit = await md.last_price(pos["inst"])
                        except Exception:
                            raw_exit = bars[-1].c
                        why, exit_ts = exit_reason or "strategy exit", int(now_ms)
                if raw_exit is None and strategy.max_hold_ms and now_ms - int(pos["opened_ts"]) > strategy.max_hold_ms:
                    raw_exit = await md.last_price(pos["inst"])
                    why, exit_ts = "time stop", int(now_ms)
            if raw_exit is None:
                _accrue_funding(pos, now_ms)
                continue
            closed = _finish_trade(book, pos, raw_exit, exit_ts, why)
            exits.append(closed)
        except Exception:
            # A missing candle or ticker is not an exit. Keep the virtual position open.
            continue
    return exits


async def _open_signals(book: dict, candidate: str, signals: dict, decision, md, now_ms: int, store=None,
                       factor_snapshots: dict | None = None, factor_cache: dict | None = None,
                       baseline_closed: list[dict] | None = None) -> list[dict]:
    if getattr(decision, "market_state", "unknown") == "unknown":
        return []
    opened: list[dict] = []
    allocation = float(book["allocation"])
    rows = _candidate_rows(candidate, signals, decision)
    for sid, share in rows:
        strategy = REGISTRY.get(sid)
        if strategy is None or share <= 0:
            continue
        for sig in signals.get(sid, []):
            seen_key = f"{sid}:{sig.inst}"
            try:
                bar_ms = BAR_MS.get(strategy.bar, HOUR_MS)
                fresh_ms = FRESH_MS.get(strategy.bar, 45 * 60_000)
                if now_ms - (int(sig.bar_ts) + bar_ms) > fresh_ms:
                    book["seen"][seen_key] = max(int(book["seen"].get(seen_key) or 0), int(sig.bar_ts))
                    continue
                if int(book["seen"].get(seen_key) or 0) >= int(sig.bar_ts):
                    continue
                if not regime.bias_allows(strategy, sig.side, getattr(decision, "btc_bias", None)):
                    book["seen"][seen_key] = int(sig.bar_ts)
                    continue
                if risk.open_count(book["open"], sid) >= risk.max_open_for(sid):
                    continue
                if sum(1 for p in book["open"] if p["strategy"] == sid) >= strategy.max_positions:
                    continue
                if any(p["inst"] == sig.inst for p in book["open"]):
                    book["seen"][seen_key] = int(sig.bar_ts)
                    continue
                price = float(await md.last_price(sig.inst))
                if not math.isfinite(price) or price <= 0:
                    continue
                if (sig.side == "long" and price <= float(sig.stop)) or (
                    sig.side == "short" and price >= float(sig.stop)
                ):
                    book["seen"][seen_key] = int(sig.bar_ts)
                    continue
                factor_values = None
                factor_scale = 1.0
                if candidate in forward_factors.FACTOR_BOOKS:
                    factor_cache = factor_cache if factor_cache is not None else {}
                    factor_snapshots = factor_snapshots if factor_snapshots is not None else {}
                    key = (str(sig.inst), str(strategy.bar))
                    cached = factor_cache.get(key)
                    if cached is None:
                        async def load_candles(inst, bar, limit=180):
                            try:
                                return await md.candles(inst, bar, limit)
                            except Exception:
                                return []
                        history, daily, four_hour = await asyncio.gather(
                            load_candles(sig.inst, strategy.bar, 180),
                            load_candles(sig.inst, "1D", 180),
                            load_candles(sig.inst, "4H", 180),
                        )
                        try:
                            context_loader = getattr(md, "derivatives_context", None)
                            context = await context_loader(sig.inst) if context_loader else {}
                        except Exception:
                            context = {}
                        cached = {"history": history, "daily": daily, "four_hour": four_hour, "context": context or {}}
                        factor_cache[key] = cached
                    daily_by_inst = {sig.inst: cached["daily"]}
                    for open_pos in book["open"]:
                        other = str(open_pos.get("inst") or "")
                        if other and other not in daily_by_inst:
                            try:
                                daily_by_inst[other] = await md.candles(other, "1D", 180)
                            except Exception:
                                daily_by_inst[other] = []
                    factor_values = forward_factors.calculate_scales(
                        strategy=strategy, signal=sig, decision_ts=forward_factors.decision_time(cached["context"], now_ms),
                        history=cached["history"], daily=cached["daily"], four_hour=cached["four_hour"],
                        context=cached["context"],
                        market_snapshots=factor_snapshots.get("market_context", []),
                        funding_snapshots=factor_snapshots.get("settled_funding", []),
                        execution_snapshots=factor_snapshots.get("execution_quality", []),
                        baseline_closed=baseline_closed or [], open_positions=list(book["open"]),
                        daily_by_inst=daily_by_inst, allocation=allocation, share=share,
                    )
                    selected_factors = forward_factors.FACTOR_BOOKS[candidate]
                    forward_factors.record_evidence(book, selected_factors, factor_values)
                    factor_scale = forward_factors.aggregate(
                        factor_values, selected_factors, forward_factors.AGGREGATION.get(candidate, "product"),
                    )
                    if factor_scale <= 0:
                        book["factor_skipped"] = (list(book.get("factor_skipped") or [])
                                                  + [f"{sid}:{sig.inst}:{int(sig.bar_ts)}"])[-CLOSED_HISTORY_LIMIT:]
                        book["seen"][seen_key] = int(sig.bar_ts)
                        continue
                if sid == "grid":
                    import gridbot
                    try:
                        _, width_text, count_text = str(sig.reason).split(":")
                        width, grid_count = float(width_text), int(count_text)
                        lo, hi, stop_px = gridbot.levels(price, width)
                    except (ValueError, TypeError):
                        book["seen"][seen_key] = int(sig.bar_ts)
                        continue
                    distance = (stop_px - price) / price
                    if distance <= 0:
                        book["seen"][seen_key] = int(sig.bar_ts)
                        continue
                    grid_cost_reserve = max(0.0032, gridbot.FEE * 4)
                    open_notional = sum(float(p["notional"]) for p in book["open"])
                    remaining_risk = risk.remaining_portfolio_risk(
                        allocation, book["open"], cost_fraction=grid_cost_reserve,
                    )
                    market_scale = max(0.0, min(1.0, float(getattr(decision, "risk_scale", 1.0))))
                    signal_scale = max(0.0, min(1.0, float(getattr(sig, "risk_scale", 1.0)))) * factor_scale
                    trade_budget = min(
                        allocation * share * float(strategy.risk_per_trade) * market_scale * signal_scale,
                        remaining_risk,
                    )
                    notional = min(
                        allocation * share * float(gridbot.LEV),
                        max(0.0, allocation * MAX_GROSS_MULTIPLE - open_notional),
                        trade_budget / (distance + grid_cost_reserve) if trade_budget > 0 else 0.0,
                    )
                    margin = notional / float(gridbot.LEV)
                    minimum = float(gridbot.MIN_MARGIN_USDT)
                    try:
                        quotes = (store.research_snapshots(
                            "native_grid_quote", since_ts=int(now_ms) - 3 * 86_400_000, limit=500,
                        ) if store is not None else [])
                    except Exception:
                        quotes = []
                    for quote in quotes:
                        payload = quote.get("payload") or {}
                        if (str(quote.get("inst") or "") == sig.inst
                                and int(payload.get("bar_ts") or -1) == int(sig.bar_ts)
                                and int(payload.get("grid_count") or 0) == grid_count
                                and abs(float(payload.get("lo") or 0) - lo) / max(abs(lo), 1e-12) < 1e-4
                                and abs(float(payload.get("hi") or 0) - hi) / max(abs(hi), 1e-12) < 1e-4):
                            minimum = max(minimum, float(payload.get("buffered_minimum_usdt") or 0.0))
                    if notional <= 0 or margin < minimum:
                        book["seen"][seen_key] = int(sig.bar_ts)
                        continue
                    trade_id = f"{candidate}:grid:{sig.inst}:{int(sig.bar_ts)}"
                    pos = {
                        "trade_id": trade_id, "candidate": candidate, "strategy": "grid",
                        "inst": sig.inst, "side": "short", "entry": price, "stop": stop_px,
                        "tp": None, "notional": float(notional), "margin": float(margin),
                        "risk_budget_usdt": float(trade_budget), "opened_ts": int(now_ms),
                        "last_check_ts": int(now_ms), "signal_bar_ts": int(sig.bar_ts),
                        "reason": str(sig.reason)[:240], "grid": {"lo": lo, "hi": hi, "n": grid_count},
                        "market_state": str(getattr(decision, "market_state", "unknown")),
                        "funding_events": 0, "funding_paid": 0.0,
                        "status": "open", "paper_only": True,
                    }
                    book["open"].append(pos)
                    book["seen"][seen_key] = int(sig.bar_ts)
                    opened.append(pos)
                    continue
                open_notional = sum(float(p["notional"]) for p in book["open"])
                remaining_risk = risk.remaining_portfolio_risk(
                    allocation, book["open"], cost_fraction=ROUND_TRIP_COST
                )
                sleeve_budget = allocation * share * float(strategy.risk_per_trade)
                market_scale = max(0.0, min(1.0, float(getattr(decision, "risk_scale", 1.0))))
                signal_scale = max(0.0, min(1.0, float(getattr(sig, "risk_scale", 1.0)))) * factor_scale
                trade_budget = min(sleeve_budget * market_scale * signal_scale, remaining_risk)
                if trade_budget <= 0:
                    book["seen"][seen_key] = int(sig.bar_ts)
                    continue
                notional, reason = risk.size_trade(
                    allocation,
                    price,
                    float(sig.stop),
                    trade_budget / allocation,
                    float(strategy.max_leverage),
                    0.0,
                    open_notional,
                    max_total_notional=max(0.0, allocation * MAX_GROSS_MULTIPLE - open_notional),
                    cost_fraction=ROUND_TRIP_COST,
                )
                if notional <= 0 or reason not in {"ok", "min_contract"}:
                    book["seen"][seen_key] = int(sig.bar_ts)
                    continue
                trade_id = f"{candidate}:{sid}:{sig.inst}:{int(sig.bar_ts)}"
                pos = {
                    "trade_id": trade_id,
                    "candidate": candidate,
        "factor_evidence": book.get("factor_evidence"),
        "factor_books_are_paper_only": candidate in forward_factors.FACTOR_BOOKS,
                    "strategy": sid,
                    "inst": sig.inst,
                    "side": sig.side,
                    "entry": price,
                    "stop": float(sig.stop),
                    "tp": float(sig.tp) if sig.tp is not None else None,
                    "notional": float(notional),
                    "risk_budget_usdt": float(trade_budget),
                    "opened_ts": int(now_ms),
                    "last_check_ts": int(now_ms),
                    "signal_bar_ts": int(sig.bar_ts),
                    "reason": str(sig.reason)[:240],
                    "market_state": str(getattr(decision, "market_state", "unknown")),
                    "funding_events": 0,
                    "funding_paid": 0.0,
                    "adaptive_factor_scale": float(factor_scale),
                    "factor_applied": candidate in forward_factors.FACTOR_BOOKS,   # earlier books did not scale size
                    "adaptive_factor_values": factor_values or {},
                    "status": "open",
                    "paper_only": True,
                }
                book["open"].append(pos)
                book["seen"][seen_key] = int(sig.bar_ts)
                opened.append(pos)
            except Exception:
                # Paper research fails closed for malformed signals or unavailable prices.
                continue
    return opened


async def _mark_to_market(book: dict, md) -> tuple[float | None, float | None]:
    """Mark open virtual positions conservatively, including the full round-trip cost reserve."""
    unrealized = 0.0
    for pos in book["open"]:
        try:
            price = float(await md.last_price(pos["inst"]))
            if not math.isfinite(price) or price <= 0:
                return None, None
            if pos.get("strategy") == "patient":
                import patient
                unrealized += float(pos["qty"]) * price * (1.0 - patient.FEE_SELL) - float(pos["notional"])
            elif pos.get("strategy") == "grid":
                fraction, _, _ = await _grid_replay(pos, md)
                unrealized += fraction * float(pos["notional"]) - float(pos.get("funding_paid") or 0.0)
            else:
                direction = 1.0 if pos["side"] == "long" else -1.0
                move = direction * (price - float(pos["entry"])) / float(pos["entry"]) * float(pos["notional"])
                unrealized += move - float(pos["notional"]) * ROUND_TRIP_COST - float(pos.get("funding_paid") or 0.0)
        except Exception:
            return None, None
    realized = float(book.get("stats", {}).get("realized_net_pnl_usdt") or 0.0)
    current_equity = float(book["allocation"]) + realized + unrealized
    peak = max(float(book.get("peak_equity") or book["allocation"]), current_equity)
    drawdown = (peak - current_equity) / peak * 100.0 if peak > 0 else 0.0
    book["peak_equity"] = peak
    book["max_equity_drawdown_pct"] = max(
        float(book.get("max_equity_drawdown_pct") or 0.0), drawdown
    )
    return unrealized, current_equity


def _summary(candidate: str, book: dict, now_ms: int, unrealized: float | None, current_equity: float | None) -> dict:
    closed = sorted(book["closed"], key=lambda item: int(item.get("exit_ts") or 0))
    stats = book.get("stats") or _empty_stats(float(book["allocation"]))
    realized = float(stats.get("realized_net_pnl_usdt") or 0.0)
    count = int(stats.get("closed_trade_count") or 0)
    wins = int(stats.get("wins") or 0)
    gross_wins = float(stats.get("gross_profit_usdt") or 0.0)
    gross_losses = float(stats.get("gross_loss_usdt") or 0.0)
    max_dd = float(stats.get("realized_equity_max_drawdown_pct") or 0.0)
    return {
        "candidate": candidate,
        "paper_only": True,
        "allocation_usdt": float(book["allocation"]),
        "closed_trades": count,
        "recent_closed_trades": len(closed),
        "history_limit": CLOSED_HISTORY_LIMIT,
        "statistics_scope": stats.get("history_basis", "since_observer_start"),
        "first_trade_ts": stats.get("first_trade_ts"),
        "open_positions": len(book["open"]),
        "realized_net_pnl_usdt": round(realized, 6),
        "realized_return_pct": round(realized / float(book["allocation"]) * 100.0, 6),
        "win_rate_pct": round(100.0 * wins / count, 4) if count else None,
        "profit_factor": round(gross_wins / gross_losses, 6) if gross_losses > 0 else (None if not wins else "inf"),
        "realized_equity_max_drawdown_pct": round(max_dd, 6),
        "unrealized_pnl_usdt": round(unrealized, 6) if unrealized is not None else None,
        "current_equity_usdt": round(current_equity, 6) if current_equity is not None else None,
        "max_marked_equity_drawdown_pct": round(float(book.get("max_equity_drawdown_pct") or 0.0), 6),
        "gross_open_notional_usdt": round(sum(float(p["notional"]) for p in book["open"]), 6),
        "round_trip_execution_cost_fraction": None if candidate == "patient_spot" else ROUND_TRIP_COST,
        "funding_model": (
            "not applicable: spot-only, no borrowing or perpetual funding"
            if candidate == "patient_spot" else
            "conservative one-sided 1 bp per 8 hours; actual settlement not assumed"
        ),
        "portfolio_scope": (
            "spot-only Patient sleeve. Budget base equals account allocation times Patient weight divided by its 50% deployment cap."
            if candidate == "patient_spot" else
            "full regime-selected perpetual Auto sleeves; Patient spot is reported separately in patient_spot."
            if candidate == "auto_full_perps" else "independent virtual strategy book"
        ),
        "updated_ms": int(now_ms),
        "evidence_note": "Forward paper observations only; no real fills, no user account data, no orders.",
    }



def _combined_auto_summary(store, state: dict, summaries: dict, now_ms: int) -> dict:
    """Combine selected perpetual Auto sleeves plus its Patient spot sleeve on one $1,000 basis."""
    perps = state["books"]["auto_full_perps"]
    patient_book = state["books"]["patient_spot"]
    pstats = perps.get("stats") or _empty_stats(ALLOCATION_USDT)
    sstats = patient_book.get("stats") or _empty_stats(ALLOCATION_USDT)
    realized = float(pstats.get("realized_net_pnl_usdt") or 0.0) + float(sstats.get("realized_net_pnl_usdt") or 0.0)
    gross_profit = float(pstats.get("gross_profit_usdt") or 0.0) + float(sstats.get("gross_profit_usdt") or 0.0)
    gross_loss = float(pstats.get("gross_loss_usdt") or 0.0) + float(sstats.get("gross_loss_usdt") or 0.0)
    count = int(pstats.get("closed_trade_count") or 0) + int(sstats.get("closed_trade_count") or 0)
    wins = int(pstats.get("wins") or 0) + int(sstats.get("wins") or 0)
    perps_unreal = summaries.get("auto_full_perps", {}).get("unrealized_pnl_usdt")
    spot_unreal = summaries.get("patient_spot", {}).get("unrealized_pnl_usdt")
    unreal = (float(perps_unreal) + float(spot_unreal)
              if perps_unreal is not None and spot_unreal is not None else None)
    equity = ALLOCATION_USDT + realized + unreal if unreal is not None else None
    peak = float(state.get("auto_combined_peak_equity") or ALLOCATION_USDT)
    max_marked_dd = float(state.get("auto_combined_max_marked_equity_drawdown_pct") or 0.0)
    if equity is not None and math.isfinite(equity) and equity > 0:
        peak = max(peak, equity)
        dd = (peak - equity) / peak * 100.0
        max_marked_dd = max(max_marked_dd, dd)
        state["auto_combined_peak_equity"] = peak
        state["auto_combined_max_marked_equity_drawdown_pct"] = max_marked_dd

    # Rebuild the combined realized curve from deduplicated forward snapshots. This
    # avoids adding two independent per-book drawdowns, which would be mathematically wrong.
    trades = {}
    for book_name, book in (("auto_full_perps", perps), ("patient_spot", patient_book)):
        for trade in book.get("closed", []):
            trade_id = str(trade.get("trade_id") or "")
            if trade_id:
                trades[trade_id] = trade
    try:
        snapshots = store.research_snapshots("paper_forward_trade", since_ts=0, limit=10000)
    except Exception:
        snapshots = []
    for row in snapshots:
        payload = row.get("payload") or {}
        if (payload.get("candidate") in ("auto_full_perps", "patient_spot")
                and payload.get("event") == "closed"):
            trade_id = str(payload.get("trade_id") or row.get("snapshot_key") or "")
            if trade_id:
                trades[trade_id] = payload
    ordered = sorted(trades.values(), key=lambda item: (int(item.get("exit_ts") or 0), str(item.get("trade_id") or "")))
    realized_equity = ALLOCATION_USDT
    realized_peak = ALLOCATION_USDT
    realized_dd = 0.0
    first_trade = None
    for trade in ordered:
        realized_equity += float(trade.get("net_pnl") or 0.0)
        realized_peak = max(realized_peak, realized_equity)
        if realized_peak > 0:
            realized_dd = max(realized_dd, (realized_peak - realized_equity) / realized_peak * 100.0)
        stamp = int(trade.get("exit_ts") or trade.get("opened_ts") or 0)
        if stamp and (first_trade is None or stamp < first_trade):
            first_trade = stamp

    perp_notional = sum(float(pos.get("notional") or 0.0) for pos in perps.get("open", []))
    spot_cost = sum(float(pos.get("notional") or 0.0) for pos in patient_book.get("open", []))
    return {
        "candidate": "auto_full",
        "paper_only": True,
        "allocation_usdt": ALLOCATION_USDT,
        "closed_trades": count,
        "recent_closed_trades": len(ordered),
        "statistics_scope": "combined full-Auto forward trades; realized drawdown uses all retained (up to one year) snapshots",
        "first_trade_ts": first_trade,
        "open_positions": len(perps.get("open", [])) + len(patient_book.get("open", [])),
        "realized_net_pnl_usdt": round(realized, 6),
        "realized_return_pct": round(realized / ALLOCATION_USDT * 100.0, 6),
        "win_rate_pct": round(100.0 * wins / count, 4) if count else None,
        "profit_factor": round(gross_profit / gross_loss, 6) if gross_loss > 0 else (None if not wins else "inf"),
        "realized_equity_max_drawdown_pct": round(realized_dd, 6),
        "unrealized_pnl_usdt": round(unreal, 6) if unreal is not None else None,
        "current_equity_usdt": round(equity, 6) if equity is not None else None,
        "max_marked_equity_drawdown_pct": round(max_marked_dd, 6),
        "gross_open_notional_usdt": round(perp_notional + spot_cost, 6),
        "perpetual_open_notional_usdt": round(perp_notional, 6),
        "patient_spot_deployed_usdt": round(spot_cost, 6),
        "round_trip_execution_cost_fraction": None,
        "funding_model": "perpetuals: conservative one-sided 1 bp per 8 hours; Patient spot: no funding",
        "portfolio_scope": "one shared $1,000 virtual account; selected trend, Meme, Momentum 4H, Copy and Grid perp sleeves plus the independently costed Patient spot sleeve; unused capital remains cash",
        "updated_ms": int(now_ms),
        "evidence_note": "Forward paper only; Copy exits require successful lead snapshots; Grid uses its hourly path replay; Patient is spot-only and target-only; no exchange orders.",
    }



async def update(store, md, signals: dict, decision, now_ms: int) -> dict:
    """Update all virtual portfolios once per five minutes; never submits an exchange order."""
    state = _load_state(store)
    if int(now_ms) - int(state["last_update_ms"]) < UPDATE_INTERVAL_MS:
        return {
            name: _summary(name, book, now_ms, None, None)
            for name, book in state["books"].items()
        }
    summaries = {}
    factor_cutoff = int(now_ms) - 90 * 86_400_000
    factor_snapshots = {
        kind: store.research_snapshots(kind, since_ts=factor_cutoff, limit=10000)
        for kind in ("market_context", "settled_funding", "execution_quality")
    }
    factor_cache = {}
    for candidate, book in state["books"].items():
        if candidate == "patient_spot":
            closed = await _manage_patient_open(book, md, int(now_ms))
            opened = await _open_patient(book, md, decision, int(now_ms))
        else:
            closed = await _manage_open(book, md, int(now_ms), store=store)
            opened = await _open_signals(
                book, candidate, signals, decision, md, int(now_ms), store=store,
                factor_snapshots=factor_snapshots, factor_cache=factor_cache,
                baseline_closed=state["books"]["factor_baseline"]["closed"],
            )
        for trade in opened:
            store.record_research_snapshot(
                int(now_ms), "paper_forward_trade", trade["inst"], trade["trade_id"],
                {**trade, "event": "opened"},
            )
        for trade in closed:
            store.record_research_snapshot(
                int(now_ms), "paper_forward_trade", trade["inst"], trade["trade_id"],
                {**trade, "event": "closed"},
            )
        unrealized, current_equity = await _mark_to_market(book, md)
        summaries[candidate] = _summary(candidate, book, int(now_ms), unrealized, current_equity)
        if candidate == "pro_4h":
            strategy_governor.evaluate(store, book, int(now_ms))
        store.record_research_snapshot(
            int(now_ms), "paper_forward_summary", candidate, "latest", summaries[candidate]
        )
    summaries["auto_full"] = _combined_auto_summary(store, state, summaries, int(now_ms))
    factor_adoption.evaluate(store, state["books"], int(now_ms))
    # The independent recovery-exit dataset is research-only. It reads the Pro paper
    # book and public 4H candles; failures must never interrupt the paper or live engine.
    try:
        import exit_ml_forward
        await exit_ml_forward.update(store, md, state["books"]["pro_4h"], int(now_ms))
    except Exception:  # noqa: BLE001 - a research observer cannot own the trading loop
        log.exception("forward exit-ML dataset observer failed")
    state["last_update_ms"] = int(now_ms)
    store.meta_set(STATE_KEY, json.dumps(state, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    store.meta_set(SUMMARY_KEY, json.dumps(summaries, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    return summaries


def baseline_closed(store) -> list[dict]:
    """Closed trades of the baseline paper book (input of the recent-performance factor)."""
    return _load_state(store)["books"]["factor_baseline"]["closed"]


def report(store) -> dict:
    """Read the latest persistent paper-only comparison without touching OKX."""
    raw = store.meta_get(SUMMARY_KEY)
    if not raw:
        state = _new_state()
        summaries = {
            name: _summary(name, book, 0, None, None)
            for name, book in state["books"].items()
        }
        summaries["auto_full"] = _combined_auto_summary(store, state, summaries, 0)
        return summaries
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return {}
        if "auto_full" not in data:
            state = _load_state(store)
            data["auto_full"] = _combined_auto_summary(store, state, data, int(max((row.get("updated_ms") or 0) for row in data.values() if isinstance(row, dict)), default=0))
        return data
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
