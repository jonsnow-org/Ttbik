"""Trading engine. `tick()` evaluates every active user once; it is idempotent and safe to call every minute.

Decisions live in strategies/, regime.py and risk.py (pure and unit-tested). This module does the bookkeeping:
  1. manage open positions (paper: simulate stop/take-profit on hourly candles; live: reconcile with the exchange),
  2. apply the risk gates (daily loss cap, kill switch at 15% drawdown),
  3. look for fresh signals and open positions that pass risk.size_trade / risk.order_allowed.
Real orders are only sent when LIVE_ENABLED, the user is allowed (allowlist, or LIVE_ALL_USERS), connected and in live mode. Every live order carries an
exchange-side stop loss, so a position stays protected even if this process (or the host) is down.
"""
from __future__ import annotations

import asyncio
import copy as _copy
import logging
import re
import math
import time
import hashlib
import json
from datetime import datetime, timezone
from typing import Awaitable, Callable

import config
import marketdata
import exchanges
import okx_client
import protections
import copytrade
import gridbot
import patient
import prefs
import plan
import regime
import reports
import risk
import intelligence
import analytics
import execution_guard
import trade_learning
import quant
from i18n import t
import signals_feed
import factor_adoption
import forward_paper
import labels
import strategy_governor
import ws_feed
import resmom
import unlock
from strategies import REGISTRY
from strategies.base import Signal

_RESEARCH_SNAPSHOT_TASK = None
_RESEARCH_SNAPSHOT_INTERVAL_MS = 5 * 60_000

log = logging.getLogger("engine")

def _fmt_err(exc: BaseException) -> str:
    msg = str(exc).strip()
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__

okx = exchanges.router
Notify = Callable[[int, str], Awaitable[None]]
_oi_history_seeded_store_id: int | None = None


def _seed_oi_history(md, snapshot_store, now_ms: int) -> None:
    """Warm the 10-minute OI filter from persisted observations once per process/store."""
    global _oi_history_seeded_store_id
    if snapshot_store is None or not hasattr(snapshot_store, "research_snapshots") or not hasattr(md, "seed_oi_samples"):
        return
    store_id = id(snapshot_store)
    if _oi_history_seeded_store_id == store_id:
        return
    rows = snapshot_store.research_snapshots("market_context", since_ts=now_ms - 20 * 60_000, limit=5000)
    grouped: dict[str, list[tuple[float, float]]] = {}
    for row in rows:
        payload = row.get("payload") or {}
        try:
            sample_ts = float(payload.get("oi_sample_ts") or payload.get("sampled_at"))
            oi = float(payload["open_interest"])
        except (TypeError, ValueError, KeyError):
            continue
        if row.get("inst") and sample_ts > 0 and oi > 0:
            grouped.setdefault(str(row["inst"]), []).append((sample_ts, oi))
    for inst, samples in grouped.items():
        md.seed_oi_samples(inst, sorted(samples))
    _oi_history_seeded_store_id = store_id


COST = 0.0014            # paper round-trip cost (fee + slippage), the same figure used in every backtest
HOUR_MS, DAY_MS = 3_600_000, 86_400_000
# gold / stock perps are there for the weekend grid only: they are not opened to copying
WEEKEND_ONLY = frozenset(REGISTRY["wgrid"].instruments) - {i for s in REGISTRY.values() if s.id != "wgrid" for i in s.instruments}
FRESH_MS = 18 * HOUR_MS  # a daily signal is acted on only within 18 h of the bar's close
BAR_MS = {"1D": DAY_MS, "4H": 4 * HOUR_MS, "1H": HOUR_MS, "15m": HOUR_MS // 4}
# auto = leveraged perps (<=3x); auto1x = no leverage (1x perps and grid); both may use the Patient spot sleeve. auto_smart = the bot picks one of the two
AUTO_IDS = ("auto", "auto1x", "auto_smart")
SMART_MIN_CONFIDENCE = 60.0        # leverage only in a clear BTC trend; fixed beforehand, never tuned


def user_level(u: dict) -> float:
    """The risk level the user chose for single methods and signal cards."""
    value = float(u.get("risk_level") or 1.0)
    return value if value in risk.RISK_LEVELS else 1.0


def auto_risk_level(store, uid: int, ledger: str, allocation: float, decision) -> float:
    closed = sorted(store.closed_positions(uid, 200, mode=ledger), key=lambda p: p.get("exit_ts") or 0)
    return risk.auto_level_for_account(getattr(decision, "market_state", "unknown"),
                                       getattr(decision, "confidence_pct", 0.0), allocation,
                                       [float(p.get("pnl") or 0.0) for p in closed])


def smart_mode(decision) -> str:
    clear = getattr(decision, "market_state", "unknown") in ("uptrend", "downtrend")
    return "auto" if clear and float(getattr(decision, "confidence_pct", 0.0) or 0.0) >= SMART_MIN_CONFIDENCE else "auto1x"


def grid_leverage(u: dict) -> int:
    """The short grid's leverage: none on the no-leverage Auto path."""
    return 1 if str(u.get("strategy")) == "auto1x" else gridbot.LEV


def is_auto(u) -> bool:
    return str(u.get("strategy") or "") in AUTO_IDS


FRESH = {"1D": FRESH_MS, "4H": 3 * HOUR_MS, "1H": 45 * 60_000, "15m": 10 * 60_000}   # a signal older than this is stale (the move already happened)
HISTORY = 300            # candles per request (OKX maximum); the backtests use the same depth


# ---------------------------------------------------------------- signals
_BAR_CACHE: dict = {}      # (inst, bar) -> closed candles; bounded by the expansion universe
_SCAN_CACHE: dict = {}     # (strategy, inst) -> (bar_ts, signal or None)


async def _closed_bars(md, inst: str, bar: str, now_ms: int) -> list:
    """Candles for the expansion sleeves: fetched once per closed bar instead of once per tick."""
    if md is not marketdata:
        return await md.candles(inst, bar, HISTORY)
    expected = now_ms // BAR_MS[bar] * BAR_MS[bar] - BAR_MS[bar]
    hit = _BAR_CACHE.get((inst, bar))
    if hit and hit[-1].ts == expected:
        return hit
    cs = await md.candles(inst, bar, HISTORY)
    if cs and cs[-1].ts == expected:
        _BAR_CACHE[(inst, bar)] = cs
    return cs


def _scan_cached(md, strat, inst: str, cs: list):
    if md is not marketdata:
        return strat.signal_from(inst, cs)
    hit = _SCAN_CACHE.get((strat.id, inst))
    if not hit or hit[0] != cs[-1].ts:
        hit = _SCAN_CACHE[(strat.id, inst)] = (cs[-1].ts, strat.signal_from(inst, cs))
    return _copy.copy(hit[1]) if hit[1] else None       # the caller sets risk_scale on it


async def gather_signals(md, now_ms: int, snapshot_store=None) -> dict[str, list]:
    """Scan strategies and persist deduplicated signals plus one compact diagnostic snapshot.

    The diagnostic snapshot is overwritten each scan (not appended), contains no account data,
    and distinguishes a strategy that produced no setup from a market-data or risk-intelligence block.
    """
    started = time.perf_counter()
    diagnostics = {
        "ts_ms": int(now_ms),
        "elapsed_ms": 0,
        "strategies": {},
        "blocked_reasons": {},
        "copy": {"checked": 0, "signals": 0, "blocked": 0, "errors": 0},
    }

    def counters(sid: str) -> dict:
        return diagnostics["strategies"].setdefault(sid, {
            "checked": 0, "no_data": 0, "stale": 0, "no_signal": 0,
            "signals": 0, "blocked": 0, "errors": 0,
        })

    def blocked(reason: str) -> None:
        key = str(reason or "unknown")[:80]
        diagnostics["blocked_reasons"][key] = diagnostics["blocked_reasons"].get(key, 0) + 1

    try:
        _seed_oi_history(md, snapshot_store, now_ms)
    except Exception:
        log.warning("could not restore recent OI research samples")

    async def one(sid, strat, inst):
        snapshot: dict = {}
        stats = counters(sid)
        stats["checked"] += 1
        try:
            once = getattr(strat, "scan_once_per_bar", False)
            if once and md is marketdata and now_ms % BAR_MS[strat.bar] > FRESH[strat.bar]:
                stats["stale"] += 1                         # outside the entry window: no request at all
                return sid, None
            cs = await (_closed_bars(md, inst, strat.bar, now_ms) if once else md.candles(inst, strat.bar, HISTORY))
            if not cs:
                stats["no_data"] += 1
                return sid, None
            if now_ms - (cs[-1].ts + BAR_MS[strat.bar]) > FRESH[strat.bar]:
                stats["stale"] += 1
                return sid, None
            if getattr(strat, "live", False):              # judged against the current price, not a closed bar
                sig = strat.live_signal(inst, cs, prices.get(inst) or 0.0)
            elif once:
                sig = _scan_cached(md, strat, inst, cs)
            else:
                sig = strat.signal_from(inst, cs)
            if not sig:
                stats["no_signal"] += 1
                return sid, None
            snapshot = {
                "strategy": sid, "bar": strat.bar, "side": sig.side,
                "entry": float(sig.entry), "stop": float(sig.stop),
                "signal_bar_ts": int(sig.bar_ts), "reason": str(sig.reason)[:240],
                "signal_generated_at": int(now_ms),
            }
            if once and scan_bias is not None and not regime.bias_allows(strat, sig.side, scan_bias):
                stats["blocked"] += 1                       # Auto would refuse it anyway: skip the order-book requests
                blocked("against_btc_bias")
                return sid, None
            if hasattr(md, "derivatives_context"):
                context = await md.derivatives_context(inst)
                if getattr(strat, "catches_unwind", False) and context.get("oi_change_10m_pct") is None:
                    context = {**context, "oi_change_10m_pct": 0.0}     # a crash cannot wait 10 minutes of history
                if snapshot_store is not None:
                    try:
                        sample_key = context.get("oi_sample_ts")
                        if sample_key:
                            snapshot_store.record_research_snapshot(
                                now_ms, "market_context", inst, str(sample_key), context,
                            )
                    except Exception:
                        log.warning("market-context snapshot write failed for %s", inst)
                allowed, scale, reason = intelligence.evaluate_derivatives_signal(sig.side, context)
                if not allowed and getattr(strat, "catches_unwind", False) and reason in ("open_interest_unwind", "adverse_order_flow"):
                    allowed, scale, reason = True, 0.7, "crash_entry"     # expected in a crash; spread, depth, funding still apply
                snapshot.update({"derivatives": context, "allowed": bool(allowed),
                                 "risk_scale": float(scale), "gate_reason": reason})
                if not allowed:
                    stats["blocked"] += 1
                    blocked(reason)
                    if snapshot_store is not None:
                        try:
                            snapshot_store.record_research_snapshot(
                                now_ms, "strategy_signal", inst,
                                f"{sid}:{strat.bar}:{int(sig.bar_ts)}", snapshot,
                            )
                        except Exception:
                            log.warning("research snapshot write failed for %s", inst)
                    log.info("signal blocked by derivatives intelligence %s %s: %s", inst, sig.side, reason)
                    return sid, None
                sig.risk_scale = scale
            if snapshot_store is not None:
                try:
                    snapshot_store.record_research_snapshot(
                        now_ms, "strategy_signal", inst,
                        f"{sid}:{strat.bar}:{int(sig.bar_ts)}", snapshot,
                    )
                except Exception:
                    log.warning("research snapshot write failed for %s", inst)
            stats["signals"] += 1
            return sid, sig
        except Exception as e:  # one bad instrument must not stop the rest
            stats["errors"] += 1
            reason = "market_context_unavailable" if snapshot else "scan_error"
            blocked(reason)
            if snapshot_store is not None and snapshot:
                snapshot.update({
                    "allowed": False, "risk_scale": 0.0,
                    "gate_reason": "market_context_unavailable",
                    "error": _fmt_err(e)[:240],
                })
                try:
                    snapshot_store.record_research_snapshot(
                        now_ms, "strategy_signal", inst,
                        f"{sid}:{strat.bar}:{int(snapshot.get('signal_bar_ts') or 0)}", snapshot,
                    )
                except Exception:
                    log.warning("failed to persist blocked signal for %s", inst)
            log.warning("signal scan %s failed: %s", inst, _fmt_err(e))
            return sid, None

    prices: dict[str, float] = {}
    if getattr(md, "get_ok", None) is not None:             # one bulk request for every perpetual (test doubles have none)
        try:
            prices = {r["instId"]: float(r["last"]) for r in
                      await md.get_ok("/api/v5/market/tickers", {"instType": "SWAP"}, ttl=5.0) if r.get("last")}
        except Exception:
            log.warning("live prices unavailable; live-price strategies skipped this tick")
    scan_bias = None
    if md is marketdata:
        try:
            scan_bias = regime.btc_bias(await md.candles("BTC-USDT-SWAP", "1D", HISTORY))
        except Exception:
            scan_bias = None
    out: dict[str, list] = {sid: [] for sid in REGISTRY}
    jobs = [one(sid, strat, inst) for sid, strat in REGISTRY.items() for inst in strat.instruments]
    for sid, sig in await asyncio.gather(*jobs):
        if sig:
            out[sid].append(sig)
    get = getattr(md, "get_ok", None)                       # copy sleeve: public lead-trader positions (skipped by test doubles)
    if get is not None and "copy" in out:
        copy_stats = diagnostics["copy"]
        copy_stats["checked"] = 1
        try:
            copy_rows = await copytrade.signals(get, risk.ALLOWED_INSTRUMENTS - WEEKEND_ONLY, now_ms)
            for c in copy_rows:
                scale = 1.0
                if hasattr(md, "derivatives_context"):
                    try:
                        context = await md.derivatives_context(c["inst"])
                        warming = context.get("oi_change_10m_pct") is None
                        if warming:             # a copied coin may not be sampled yet: take it at half size instead
                            context = {**context, "oi_change_10m_pct": 0.0}
                        allowed, scale, reason = intelligence.evaluate_derivatives_signal(c["side"], context)
                        scale = min(scale, 0.5) if warming else scale
                    except Exception as exc:
                        allowed, reason = False, f"market_context_unavailable: {exc}"
                    if not allowed:
                        copy_stats["blocked"] += 1
                        blocked(str(reason).split(":", 1)[0])
                        log.info("copy signal blocked %s %s: %s", c["inst"], c["side"], reason)
                        continue
                if snapshot_store is not None:
                    try:
                        snapshot_store.record_research_snapshot(
                            now_ms, "copy_leader_signal", c["inst"],
                            f"{c.get('code', '')}:{c.get('sub_id', '')}:{c.get('opened', '')}",
                            {**c, "observed_at": int(now_ms)},
                        )
                    except Exception:
                        log.warning("copy-trader research snapshot write failed")
                out["copy"].append(Signal("copy", c["inst"], c["side"], c["entry"], c["stop"], None,
                                          copytrade.tag(c["code"], c["sub_id"]), c["opened"], risk_scale=scale))
                copy_stats["signals"] += 1
        except Exception as ex:
            copy_stats["errors"] += 1
            blocked("copy_scan_error")
            log.warning("copy signals failed: %s", ex)

    diagnostics["elapsed_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
    diagnostics["totals"] = {
        key: sum(int(v.get(key) or 0) for v in diagnostics["strategies"].values())
        for key in ("checked", "no_data", "stale", "no_signal", "signals", "blocked", "errors")
    }
    diagnostics["totals"]["signals"] += int(diagnostics["copy"]["signals"])
    diagnostics["totals"]["blocked"] += int(diagnostics["copy"]["blocked"])
    diagnostics["totals"]["errors"] += int(diagnostics["copy"]["errors"])
    if snapshot_store is not None and hasattr(snapshot_store, "meta_set"):
        try:
            snapshot_store.meta_set("signal_scan_diag", json.dumps(
                diagnostics, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
            ))
        except Exception:
            log.warning("signal-scan diagnostics could not be persisted")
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


GRID_IDS = ("grid", "wgrid")          # both are OKX grid bots with their own lifecycle


def _replay_grid(pos: dict, bars: list, g: dict) -> tuple[float, str]:
    """Paper P&L (share of notional) of either grid on hourly bars."""
    if pos["strategy"] == "wgrid":
        return gridbot.simulate_neutral(bars, pos["entry"], g["lo"], g["hi"], g["n"])
    return gridbot.simulate_short(bars, pos["entry"], g["lo"], g["hi"], g["n"])


async def _grid_unrealized(md, uid: int, pos: dict, live: bool) -> float:
    """A grid holds only the cells it has filled, so it is never valued as a full short of its notional.
    Live: OKX's own figure; paper: the same hourly replay that closes it."""
    g = gridbot.parse_tag(pos.get("reason_open") or "")
    if not g:
        return unrealized(pos, await md.last_price(pos["inst"]))
    if live and g["algo"] != "paper":
        return float((await okx.grid_details(uid, g["algo"]))["pnl"])
    bars = [c for c in await md.candles(pos["inst"], "1H", 200) if c.ts + HOUR_MS > pos["opened_ts"]]
    if not bars:
        return 0.0
    return _replay_grid(pos, bars, g)[0] * pos["notional"]


def _ledger_positions(store, uid: int, live: bool) -> list[dict]:
    """Open positions of the ledger a new entry belongs to: the other ledger's trades never use its slots or risk budget."""
    ledger = "live" if live else "paper"
    return [p for p in store.open_positions(uid) if p.get("mode") == ledger]


async def _equity(store, md, uid: int, alloc: float, mode: str) -> tuple[float, float]:
    """Equity of ONE ledger, including Patient spot lots as well as perpetual positions."""
    realized = sum(p["pnl"] or 0.0 for p in store.closed_positions(uid, None, mode=mode))
    unreal = 0.0
    for p in store.open_positions(uid):
        if p.get("mode") != mode:
            continue
        try:
            if p["strategy"] in GRID_IDS:
                unreal += await _grid_unrealized(md, uid, p, mode == "live")
            else:
                unreal += unrealized(p, await md.last_price(p["inst"]))
        except Exception:
            pass

    # Patient is stored in a separate JSON journal, not the perpetual positions table.
    # Omitting it understated Auto equity and could delay the daily-loss/kill-switch gates.
    patient_state = patient.load(store, int(uid), mode)
    patient_realized = float(patient_state.get("realized") or 0.0)
    realized += patient_realized
    patient_prices = {}
    for lot in patient_state.get("lots", []):
        inst = str(lot.get("inst") or "")
        if not inst or inst in patient_prices:
            continue
        try:
            patient_prices[inst] = float(await md.last_price(inst))
        except Exception:
            continue
    unreal += patient.unrealized(patient_state, patient_prices)
    return alloc + realized + unreal, realized



async def sample_research_context(store, md, now_ms: int) -> dict:
    """Persist timestamped, non-user market observations for genuine forward research.

    The collector is throttled by tick() and runs away from the position-management path.
    It never stores API credentials, user IDs, or private account information.
    """

    instruments = sorted({inst for strat in REGISTRY.values() for inst in strat.instruments})
    semaphore = asyncio.Semaphore(4)
    saved = {"market_context": 0, "settled_funding": 0, "grid_candidates": 0, "copy_leaders": 0}

    async def one_market(inst: str) -> None:
        async with semaphore:
            try:
                context = await md.derivatives_context(inst)
                sample_ts = context.get("oi_sample_ts") or context.get("sampled_at") or now_ms
                store.record_research_snapshot(
                    now_ms, "market_context", inst, str(sample_ts), context,
                )
                saved["market_context"] += 1
            except Exception as exc:
                log.debug("forward market snapshot unavailable for %s: %s", inst, exc)

    async def one_funding(inst: str) -> None:
        loader = getattr(md, "settled_funding_history", None)
        if loader is None:
            return
        try:
            settlements = await loader(inst)
            for funding_ts, realized_rate in settlements:
                if realized_rate is None or int(funding_ts) > int(now_ms):
                    continue
                store.record_research_snapshot(
                    now_ms, "settled_funding", inst, str(int(funding_ts)),
                    {"funding_time": int(funding_ts), "realized_rate": float(realized_rate),
                     "observed_at": int(now_ms), "source": "okx_realizedRate"},
                )
                saved["settled_funding"] += 1
        except Exception as exc:
            log.debug("settled funding snapshot unavailable for %s: %s", inst, exc)

    await asyncio.gather(*(one_market(inst) for inst in instruments))
    await asyncio.gather(*(one_funding(inst) for inst in instruments))

    # Persist Copy leader selection and its point-in-time open positions. A present-but-empty
    # position list is distinct from a failed public API lookup and is recorded as such.
    get = getattr(md, "get_ok", None)
    if get is not None:
        try:
            copytrade.ensure_refresh(get)
            leaders = copytrade.followed()
            bucket = str(now_ms // _RESEARCH_SNAPSHOT_INTERVAL_MS)
            if leaders:
                store.record_research_snapshot(
                    now_ms, "copy_leader_selection", "copy", bucket,
                    {"leaders": leaders, "selection_observed_at": now_ms},
                )
                current = await copytrade.current_positions(get, [x["code"] for x in leaders])
                for code, rows in current.items():
                    meta = next((x for x in leaders if x["code"] == code), {})
                    store.record_research_snapshot(
                        now_ms, "copy_leader_positions", code, bucket,
                        {"leader": meta, "positions": rows, "observed_at": now_ms,
                         "lookup_status": "success"},
                    )
                    saved["copy_leaders"] += 1
        except Exception as exc:
            log.warning("forward Copy-trader snapshot failed: %s", exc)

    # Grid is a path-dependent order ladder. Save the contemporaneous opportunity
    # parameters as observations; this does not pretend OHLCV can reconstruct fills.
    grid = REGISTRY.get("grid")
    if grid is not None:
        for inst in grid.instruments:
            try:
                candles = await md.candles(inst, "1D", HISTORY)
                params = gridbot.grid_params(candles) if candles else None
                price = await md.last_price(inst) if params else (candles[-1].c if candles else 0.0)
                levels = gridbot.levels(price, params["w"]) if params and price > 0 else None
                payload = {
                    "allowed": bool(params), "params": params, "levels": levels,
                    "last_daily_close": candles[-1].c if candles else None,
                    "observed_price": price, "observed_at": now_ms,
                    "note": "Opportunity snapshot only; native OKX grid fills require separate exchange execution history.",
                }
                store.record_research_snapshot(
                    now_ms, "grid_candidate", inst,
                    str(now_ms // _RESEARCH_SNAPSHOT_INTERVAL_MS), payload,
                )
                saved["grid_candidates"] += 1
            except Exception as exc:
                log.debug("forward Grid snapshot unavailable for %s: %s", inst, exc)

    store.meta_set("research_snapshot_last_completed_ms", now_ms)
    store.meta_set("research_snapshot_last_counts", json.dumps(saved, separators=(",", ":")))
    return saved


def schedule_research_context(store, md, now_ms: int) -> None:
    """Start at most one 5-minute forward-snapshot job without blocking open-position management."""
    global _RESEARCH_SNAPSHOT_TASK
    if not hasattr(md, "derivatives_context"):
        return
    if _RESEARCH_SNAPSHOT_TASK is not None and not _RESEARCH_SNAPSHOT_TASK.done():
        return
    try:
        last = int(store.meta_get("research_snapshot_last_started_ms", "0") or 0)
    except (TypeError, ValueError):
        last = 0
    if now_ms - last < _RESEARCH_SNAPSHOT_INTERVAL_MS:
        return
    store.meta_set("research_snapshot_last_started_ms", now_ms)
    _RESEARCH_SNAPSHOT_TASK = asyncio.create_task(sample_research_context(store, md, now_ms))


def record_auto_decision(store, decision, sigs: dict, now_ms: int) -> None:
    """Record one deduplicated Auto decision per five-minute bucket for forward replay."""
    try:
        store.record_research_snapshot(
            now_ms, "auto_decision", "BTC-USDT-SWAP",
            str(now_ms // _RESEARCH_SNAPSHOT_INTERVAL_MS),
            {
                "market_state": getattr(decision, "market_state", "unknown"),
                "btc_bias": getattr(decision, "btc_bias", None),
                "risk_scale": getattr(decision, "risk_scale", 0.0),
                "indicator_confluence_score": getattr(decision, "confidence_pct", 0.0),
                "strategies": list(getattr(decision, "strategies", [])),
                "weights": dict(getattr(decision, "weights", {}) or {}),
                "signal_counts": {key: len(value) for key, value in sigs.items()},
                "signals": [
                    {"strategy": sid, "inst": sig.inst, "side": sig.side,
                     "entry": sig.entry, "stop": sig.stop, "bar_ts": sig.bar_ts}
                    for sid, rows in sigs.items() for sig in rows
                ],
                "why_ar": str(getattr(decision, "why_ar", ""))[:1500],
                "why_en": str(getattr(decision, "why_en", ""))[:1500],
                "observed_at": now_ms,
            },
        )
    except Exception:
        log.exception("Auto decision research snapshot failed")


# ---------------------------------------------------------------- loss baselines, one per ledger
def _ledger_baseline(store, uid: int, mode: str, equity: float, alloc: float, today: str) -> dict:
    """Peak and day-start equity rebuilt from this mode's closed trades, including Patient sales."""
    closed = sorted(store.closed_positions(uid, None, mode=mode), key=lambda p: (p["exit_ts"] or 0, p["id"]))
    running = peak = alloc
    for p in closed:
        running += p["pnl"] or 0.0
        peak = max(peak, running)
    today_pnl = sum(p["pnl"] or 0.0 for p in closed if p["exit_ts"] and _today(p["exit_ts"]) == today)

    # Patient's realised result lives outside the perpetual positions table.
    patient_state = patient.load(store, int(uid), mode)
    patient_today = 0.0
    for row in patient_state.get("closed", []):
        try:
            stamp = int(row.get("sell_ts") or 0)
            if stamp and _today(stamp) == today:
                patient_today += float(row.get("profit") or 0.0)
        except (TypeError, ValueError):
            continue
    today_pnl += patient_today
    return {"peak_equity": max(peak, equity), "day_start_equity": equity - today_pnl, "day_ts": today}


def _sync_baseline(store, u: dict, mode: str, equity: float, alloc: float, today: str) -> dict:
    """users.peak_equity / day_start_equity always belong to `equity_mode`; the other mode's values are stashed."""
    uid, previous = int(u["tg_id"]), u.get("equity_mode")
    if previous == mode:
        return u
    other = "paper" if mode == "live" else "live"
    if previous is None:
        # First run after the upgrade: the stored values mixed both ledgers only if the other one was ever used.
        fields = _ledger_baseline(store, uid, mode, equity, alloc, today) if store.has_positions(uid, other) else {}
    else:
        store.meta_set(f"equity_baseline:{uid}:{previous}", json.dumps(
            {k: u.get(k) for k in ("peak_equity", "day_start_equity", "day_ts")}))
        stash = store.meta_get(f"equity_baseline:{uid}:{mode}")
        fields = json.loads(stash) if stash else _ledger_baseline(store, uid, mode, equity, alloc, today)
    store.set(uid, equity_mode=mode, **fields)
    return store.user(uid)


async def _kill_positions(store, md, notify: Notify, u: dict, mode: str) -> None:
    uid, L = int(u["tg_id"]), u["lang"]
    for p in store.open_positions(uid):
        if p.get("mode") != mode:
            continue
        try:
            px = await md.last_price(p["inst"])
            grid_pnl = None
            if p["strategy"] in GRID_IDS:
                grid_pnl = await _grid_stop_pnl(md, uid, p, mode == "live", px)
            elif mode == "live":
                await _close_live_managed(store, notify, L, p, "kill switch")
                continue
            await _close(store, notify, L, p, px, "kill switch", pnl=grid_pnl)
        except Exception as e:
            log.warning("kill close failed: %s", e)
    if any(p.get("mode") == mode for p in store.open_positions(uid)):
        store.meta_set(f"kill_pending:{uid}", mode)          # retried by manage_card_trades while the user stays paused
    else:
        store.meta_delete(f"kill_pending:{uid}")


async def _guard_background_live(store, md, notify: Notify, u: dict, alloc: float, today: str) -> None:
    """A user now in paper mode can still hold live positions: their kill switch keeps watching them."""
    uid = int(u["tg_id"])
    if not u.get("connected") or not any(p.get("mode") == "live" for p in store.open_positions(uid)):
        return
    equity, _ = await _equity(store, md, uid, alloc, "live")
    key = f"equity_baseline:{uid}:live"
    stash = store.meta_get(key)
    base = json.loads(stash) if stash else _ledger_baseline(store, uid, "live", equity, alloc, today)
    base["peak_equity"] = max(base.get("peak_equity") or alloc, equity)
    store.meta_set(key, json.dumps(base))
    if risk.kill_switch(base["peak_equity"], equity):
        await _kill_positions(store, md, notify, u, "live")
        store.set(uid, paused=1)
        store.log(uid, "kill_switch", f"live equity={equity:.2f} peak={base['peak_equity']:.2f}")
        await notify(uid, t(u["lang"], "kill_switch"))


# ---------------------------------------------------------------- quantitative overlay and trailing stops
CLOSED_BAR_STRATEGIES = ("deepdip", "trend", "momentum4h", "breakout4h", "breakout_alt", "breakout_fast", "volume4h", "momentum_x", "trend_x", "lottery", "indicators", *risk.EXPANSION_METHODS)     # size these on closed bars only


async def _overlay(md, strat, sig, open_pos: list[dict], allocation: float, budget: float) -> tuple[float, str, dict]:
    """Fetch what quant.entry_scale needs. Missing data leaves the hard risk limits as the only limits."""
    if sig.strategy == unlock.ID:          # tested without this overlay
        return 1.0, "", {}
    if sig.strategy == resmom.ID:          # tested without this overlay; its stop and size already follow volatility
        return 1.0, "", {}
    policy = quant.load_policy()
    if not (policy["vol_target"] or policy["correlation_limits"]):
        return 1.0, "", {}

    async def rows(inst, bar="1D"):
        try:
            return await md.candles(inst, bar, HISTORY)
        except Exception:
            return []

    try:
        bar = getattr(strat, "bar", "1D")
        history = [c for c in await rows(sig.inst, bar) if bar == "1D" or c.ts <= sig.bar_ts]
        if sig.strategy in CLOSED_BAR_STRATEGIES:
            history = [c for c in history if c.ts <= sig.bar_ts]
        open_risks = [(p["inst"], p["side"], risk.trade_risk_amount(p["notional"], p["entry"], p["stop"])) for p in open_pos]
        daily = {}
        if policy["correlation_limits"] and open_risks:
            names = list({sig.inst, *(r[0] for r in open_risks)})
            daily = dict(zip(names, await asyncio.gather(*(rows(i) for i in names))))
        return quant.entry_scale(policy, inst=sig.inst, side=sig.side, bar=bar, history=history,
                                 daily=daily, open_risks=open_risks, allocation=allocation, budget=budget,
                                 base_risk_pct=strat.risk_per_trade)
    except Exception:
        log.exception("quant overlay failed for %s; hard risk limits still apply", sig.inst)
        return 1.0, "", {}


async def _stretch_scale(md, strat, sig) -> float:
    """Half size for a signal far from the daily average. Missing data leaves the size as it is."""
    if strat.id not in risk.STRETCH_METHODS:
        return 1.0
    try:
        rows = await md.candles(sig.inst, "1D", HISTORY)
        return risk.stretch_scale(sig.side, [c.c for c in rows])
    except Exception as exc:
        log.warning("stretch check unavailable for %s: %s", sig.inst, _fmt_err(exc))
        return 1.0


TRAIL_MIN_STEP = 0.002          # ignore improvements below 0.2% so the exchange is not amended every tick
TRAIL_RETRY_S = 600


async def _ratchet_stop(store, md, notify: Notify, u: dict, pos: dict, strat, cs: list, live: bool,
                       mark_price: float | None = None) -> None:
    """Combine the strategy trail with a cost-aware R-multiple profit lock; never loosen a stop."""
    uid, L = int(u["tg_id"]), u["lang"]
    current = float(pos.get("trail_stop") or pos["stop"])
    candidates = []
    level = quant.exchange_stop_level(strat, pos["side"], pos["opened_ts"], cs, current,
                                       quant.trail_buffer(quant.load_policy(), pos["strategy"]))
    if level is not None and math.isfinite(float(level)):
        candidates.append(float(level))
    if getattr(strat, "exchange_trail", False) and mark_price:
        trail = strat.trail_level(pos["side"], pos["opened_ts"], cs, float(pos["entry"]))
        # the 4 ATR trail starts beyond the 2.5 ATR stop: only an improvement counts
        if trail is not None and (current < trail < mark_price if pos["side"] == "long" else mark_price < trail < current):
            candidates.append(trail)
    even = risk.breakeven_level(pos.get("strategy"), pos["side"], float(pos["entry"]), float(pos["stop"]), pos["opened_ts"], cs)
    # an exchange stop cannot be placed on the wrong side of the market: then the current stop stays
    if even is not None and (mark_price is None or (mark_price > even if pos["side"] == "long" else mark_price < even)):
        candidates.append(even)
    rule = risk.lock_rule(pos.get("strategy"), pos["side"])
    if mark_price is not None and rule:
        locked = risk.profit_lock_level(
            pos["side"], float(pos["entry"]), float(pos["stop"]), float(mark_price), current,
            start_r=rule[0], gap_r=rule[1],
        )
        if locked is not None:
            candidates.append(float(locked))
    if not candidates:
        return
    level = max(candidates) if pos["side"] == "long" else min(candidates)
    if abs(level / current - 1.0) < TRAIL_MIN_STEP:
        return
    if not live:
        store.set_trail_stop(pos["id"], level)
        return
    retry_key = f"trail_retry:{pos['id']}"
    if time.time() - float(store.meta_get(retry_key, 0) or 0) < TRAIL_RETRY_S or not pos.get("contracts"):
        return
    try:
        info = await exchanges.instrument(uid, md, pos["inst"])
        level = okx_client.round_to_step(level, info["tickSz"])
        resting = await okx.tighten_stop(uid, pos["inst"], pos["side"], abs(float(pos["contracts"])), level,
                                         await okx.pos_mode(uid))
    except Exception as exc:
        if _is_auth_lost(exc):
            raise
        store.meta_set(retry_key, time.time())
        store.log(uid, "trail_stop_unchanged", f"{pos['inst']}: {exc}")
        day = int(time.time() // 86400)
        if "stop_order_missing" in str(exc) and not store.seen(uid, "stop_missing", pos["inst"], day):
            store.mark_seen(uid, "stop_missing", pos["inst"], day)
            await notify(uid, t(L, "stop_missing", inst=pos["inst"]))
        return
    store.set_trail_stop(pos["id"], resting)
    store.log(uid, "trail_stop", f"{pos['inst']} {pos['side']} stop={resting:g}")


# ---------------------------------------------------------------- per-user processing
async def _close(store, notify: Notify, L: str, pos: dict, exit_price: float, reason: str, estimated: bool = False, pnl: float | None = None):
    if pnl is None:
        pnl = pnl_of(pos, exit_price)
    store.close_position(pos["id"], exit_price, pnl, reason)
    store.log(pos["tg_id"], "closed", f"{pos['inst']} {pos['side']} pnl={pnl:.4f} {reason}")
    key = "closed_est" if estimated else "closed"
    await prefs.gated(store, notify, "trades")(pos["tg_id"], t(L, key, inst=labels.coin(pos["inst"]), pnl=f"{pnl:+.2f}", reason=labels.reason(L, reason)))


def _is_auth_lost(exc: Exception) -> bool:
    """Recognize only explicit loss of the user's stored OKX authorization."""
    return isinstance(exc, okx_client.OkxError) and okx_client.is_auth_lost(exc)


def _history_row_for_position(rows: list[dict], pos: dict) -> dict | None:
    """Match an exchange closed-position row by instrument, side and exchange open timestamp."""
    opened = int(pos.get("opened_ts") or 0)
    side = str(pos.get("side") or "")
    candidates = []
    for row in rows:
        if row.get("instId") != pos.get("inst"):
            continue
        expected_pos_id = str(pos.get("exchange_pos_id") or "")
        history_pos_id = str(row.get("posId") or "")
        # If the bot persisted an exchange position ID, require that exact ID.
        # Falling back to timestamps when OKX omits/mismatches the ID can book another
        # position's P&L after a rapid close/reopen on the same instrument.
        if expected_pos_id and history_pos_id != expected_pos_id:
            continue
        direction = str(row.get("direction") or "").lower()
        if direction in ("long", "short") and direction != side:
            continue
        try:
            ctime = int(row.get("cTime") or row.get("openTime") or 0)
            close_px = float(row.get("closeAvgPx") or 0)
            if ctime <= 0 or close_px <= 0:
                continue
            # Timestamp fallback is allowed only for legacy rows with no stored exchange ID.
            if not expected_pos_id and abs(ctime - opened) > 300_000:
                continue
            if "realizedPnl" in row and row.get("realizedPnl") not in (None, ""):
                pnl = float(row["realizedPnl"])
            elif any(row.get(k) not in (None, "") for k in ("pnl", "fee", "fundingFee", "liqPenalty")):
                pnl = sum(float(row.get(k) or 0) for k in ("pnl", "fee", "fundingFee", "liqPenalty", "settledPnl"))
            else:
                continue
            candidates.append((abs(ctime - opened), int(row.get("uTime") or 0), row, pnl))
        except (TypeError, ValueError):
            continue
    # OKX reuses a posId when the same instrument is reopened (for up to 30 days), so older lifetimes share it.
    # Keep the rows of this lifetime: opened when the bot opened, else the only one closed after that.
    if candidates and str(pos.get("exchange_pos_id") or "") and opened:
        near = [c for c in candidates if c[0] <= 300_000]
        candidates = near or [c for c in candidates if c[1] >= opened - 60_000]
    if not candidates:
        return None
    # Require a unique matching record and nonempty OKX position ID.
    position_ids = {str(item[2].get("posId") or "") for item in candidates}
    if len(position_ids) != 1 or not next(iter(position_ids)) or len(candidates) != 1:
        return None
    best = candidates[0][2]
    best["_bot_realized_pnl"] = candidates[0][3]
    return best


def _history_row_for_pending_order(rows: list[dict], pending: dict, details: dict) -> dict | None:
    """Find one settled OKX position for a filled pending order; fail closed on ambiguity."""
    inst = str(pending.get("inst") or "")
    side = str(pending.get("side") or "").lower()
    ord_id = str(details.get("ordId") or pending.get("ord_id") or "")
    cl_ord_id = str(pending.get("cl_ord_id") or "")
    created_ms = int(pending.get("created_ts_ms") or int(pending.get("created_ts") or 0) * 1000)
    try:
        expected_contracts = float(
            details.get("accFillSz") or details.get("fillSz") or pending.get("desired_contracts") or 0
        )
        expected_entry = float(pending.get("entry") or 0)
    except (TypeError, ValueError):
        return None
    if not inst or side not in ("long", "short") or created_ms <= 0:
        return None

    exact, timed = [], []
    for row in rows:
        if row.get("instId") != inst or not str(row.get("posId") or ""):
            continue
        direction = str(row.get("direction") or row.get("posSide") or "").lower()
        if direction != side:
            continue
        try:
            opened_ms = int(row.get("cTime") or row.get("openTime") or 0)
            entry_px = float(row.get("openAvgPx") or row.get("avgPx") or 0)
            close_px = float(row.get("closeAvgPx") or 0)
            if opened_ms <= 0 or entry_px <= 0 or close_px <= 0:
                continue
            if "realizedPnl" in row and row.get("realizedPnl") not in (None, ""):
                realized = float(row["realizedPnl"])
            elif any(row.get(k) not in (None, "") for k in ("pnl", "fee", "fundingFee", "liqPenalty")):
                realized = sum(float(row.get(k) or 0) for k in ("pnl", "fee", "fundingFee", "liqPenalty", "settledPnl"))
            else:
                continue
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (entry_px, close_px, realized)):
            continue
        row_ord = str(row.get("openOrdId") or "")
        row_cl = str(row.get("openClOrdId") or "")
        if (ord_id and row_ord == ord_id) or (cl_ord_id and row_cl == cl_ord_id):
            row["_bot_realized_pnl"] = realized
            exact.append(row)
            continue
        # OKX position-history commonly exposes cTime/openAvgPx/posId but not the
        # opening order ID. Use a narrow timestamp, price and quantity fingerprint.
        # Account positions-history does not guarantee an opening order ID.
        # The fallback fingerprint is therefore deliberately strict to avoid
        # adopting a coincidental manual position on the same instrument.
        if abs(opened_ms - created_ms) > 2 * 60_000:
            continue
        if expected_entry <= 0 or abs(entry_px / expected_entry - 1.0) > 0.01:
            continue
        row_contracts = 0.0
        for key in ("openMaxPos", "closeTotalPos"):
            try:
                value = abs(float(row.get(key) or 0))
                if value > 0:
                    row_contracts = value
                    break
            except (TypeError, ValueError):
                continue
        if expected_contracts <= 0 or row_contracts <= 0:
            continue
        if abs(row_contracts - expected_contracts) > max(expected_contracts * 0.0025, 1e-8):
            continue
        row["_bot_realized_pnl"] = realized
        timed.append(row)

    candidates = exact if exact else timed
    if len(candidates) != 1:
        return None
    return candidates[0]


def _exchange_matches_managed(row: dict, pos: dict) -> bool:
    """Match a live exchange row to a bot position by instrument and direction."""
    if row.get("instId") != pos.get("inst"):
        return False
    pos_side = str(row.get("posSide") or "").lower()
    side = str(pos.get("side") or "").lower()
    if pos_side in ("long", "short"):
        return pos_side == side
    if pos_side == "net":
        try:
            signed = float(row.get("pos") or 0.0)
        except (TypeError, ValueError):
            return False
        return signed > 0 if side == "long" else signed < 0
    return False


def _refresh_trade_halt(store, uid: int) -> None:
    """The account-wide entry halt exists only while an order's outcome is unknown (its exposure is not in the ledger yet).
    A position that still needs reconciling stays in the ledger: it keeps its instrument, slot and risk budget and is retried
    every cycle, so it never has to stop the other instruments."""
    if not store.meta_get(f"pending_order:{uid}"):
        store.meta_set(f"trade_halt:{uid}", "")


ORDER_ABSENT_GRACE_S = 180      # an order OKX still does not know after this long was never accepted
PENDING_ADOPT_AFTER_S = 900     # a filled order whose position size still differs after this long is booked as filled
PENDING_SETTLE_AFTER_S = 1800   # a filled and already closed order with no settled history is booked as an estimate
RECONCILE_NOTICE_AFTER_S = 900  # OKX settlement lag is normal: mention it only when it lasts
HALT_NOTICE_AFTER_S = 3600      # an entry halt heals by itself: mention it only when it does not
_EXCHANGE_REJECTION = re.compile(r"\[5\d{4}\]|scode\W*5\d{4}", re.IGNORECASE)


def _order_missing(exc: Exception | None = None, details: dict | None = None) -> bool:
    """OKX authoritatively knows no such order (error 51603, or an empty answer)."""
    if exc is not None:
        text = str(exc).lower()
        return "51603" in text or "order does not exist" in text
    return isinstance(details, dict) and not details.get("state") and not details.get("ordId")


def _drop_unaccepted_order(store, uid: int, inst: str, why: str) -> None:
    store.meta_delete(f"pending_order:{uid}")
    _refresh_trade_halt(store, uid)
    store.log(uid, "order_never_accepted", f"{inst}: {why}")


async def _reconcile_live_position(store, notify: Notify, L: str, pos: dict, reason_hint: str = "closed on exchange") -> bool:
    """Book live P&L only from OKX position history (including exchange fees/funding)."""
    uid = int(pos["tg_id"])
    try:
        rows = await okx.position_history(uid, pos["inst"])
        row = _history_row_for_position(rows, pos)
    except Exception as exc:
        log.warning("position history lookup failed %s: %s", pos["inst"], exc)
        if _is_auth_lost(exc):
            await _relink_notice(store, notify, store.user(uid))
        row = None
    if row is None:
        store.set_position_reconcile(pos["id"], "pending", "OKX position is absent but settled history is not yet available")
        since_key = f"reconcile_since:{pos['id']}"
        since = _meta_float(store, since_key)
        if not since:
            store.meta_set(since_key, int(time.time()))
        elif time.time() - since >= RECONCILE_NOTICE_AFTER_S:
            day = int(time.time() // 86400)
            if not store.seen(uid, "reconcile_pending", pos["inst"], day):
                store.mark_seen(uid, "reconcile_pending", pos["inst"], day)
                await notify(uid, t(L, "reconcile_pending", inst=pos["inst"]))
        return False
    close_px = float(row.get("closeAvgPx") or 0)
    realized = float(row["_bot_realized_pnl"])
    typ = str(row.get("type") or "")
    reason = "OKX liquidation/ADL" if typ in ("3", "4", "5") else reason_hint
    await _close(store, notify, L, pos, close_px, reason, estimated=False, pnl=realized)
    store.meta_delete(f"reconcile_since:{pos['id']}")
    _refresh_trade_halt(store, uid)
    return True


async def _close_live_managed(store, notify: Notify, L: str, pos: dict, reason: str) -> bool:
    """Close exactly the managed exchange position, then settle it from OKX history."""
    uid = int(pos["tg_id"])
    try:
        await okx.close_position(uid, pos["inst"], await okx.pos_mode(uid), pos["side"],
                                 expected_contracts=pos.get("contracts"),
                                 expected_position_id=pos.get("exchange_pos_id"))
    except Exception as exc:
        store.set_position_reconcile(pos["id"], "pending", f"close request needs review: {exc}")
        log.warning("managed close failed %s: %s", pos["inst"], exc)
        if _is_auth_lost(exc):
            await _relink_notice(store, notify, store.user(uid))
        return False

    try:
        remaining = await okx.open_positions(uid)
        if any(_exchange_matches_managed(p, pos) for p in remaining):
            store.set_position_reconcile(pos["id"], "closing", "close sent; exchange still reports exposure")
            return False
    except Exception as exc:
        store.set_position_reconcile(pos["id"], "closing", f"close sent; read-back failed: {exc}")
        if _is_auth_lost(exc):
            await _relink_notice(store, notify, store.user(uid))
        return False
    return await _reconcile_live_position(store, notify, L, pos, reason)


async def manage_grid(store, md, notify: Notify, u: dict, pos: dict, live: bool, price: float) -> None:
    """Paper: replay the grid on hourly candles. Live: follow the real OKX bot (never close on a failed lookup)."""
    uid, L = u["tg_id"], u["lang"]
    g = gridbot.parse_tag(pos.get("reason_open") or "")
    if not g:
        return
    now_ms = int(time.time() * 1000)
    age_ms = now_ms - pos["opened_ts"]
    weekend = pos["strategy"] == "wgrid"
    max_ms = gridbot.WEEKEND_MAX_MS if weekend else gridbot.MAX_DAYS * 86_400_000
    if not live or g["algo"] == "paper":
        bars = [c for c in await md.candles(pos["inst"], "1H", 200) if c.ts + HOUR_MS > pos["opened_ts"]]
        if not bars:
            return
        frac, status = _replay_grid(pos, bars, g)
        if status == "running" and age_ms > max_ms:
            status = "time"
        if status != "running":
            reason = {"stop": "grid stop", "target": "grid take profit"}.get(status, "grid time stop")
            await _close(store, notify, L, pos, bars[-1].c, reason, pnl=frac * pos["notional"])
        return
    det = await okx.grid_details(uid, g["algo"])
    if det["state"] in ("stopped", "no_close_position"):
        await _close(store, notify, L, pos, price, "grid stopped (exchange)", estimated=False, pnl=det["pnl"])
        return
    target = not weekend and det["state"] == "running" and det["pnl"] >= gridbot.TAKE_PROFIT * float(pos["notional"])
    if (target or age_ms > max_ms) and det["state"] not in ("stopping",):
        await okx.grid_stop(uid, pos["inst"], g["algo"])
        det = await okx.grid_details(uid, g["algo"])
        await _close(store, notify, L, pos, price, "grid take profit" if target else "grid time stop",
                     estimated=False, pnl=det["pnl"])


async def _grid_stop_pnl(md, uid: int, pos: dict, live: bool, price: float) -> float:
    """Stop a grid (live) and return its realised P&L, so the kill switch and the daily cap never book a grid loss as zero.
    Live: OKX's own figure after the stop; paper: the same hourly replay as manage_grid; fallback: a full short at the current price."""
    g = gridbot.parse_tag(pos.get("reason_open") or "")
    if live and g and g["algo"] != "paper":
        await okx.grid_stop(uid, pos["inst"], g["algo"])        # a failed stop raises: the record stays open and the next tick retries
    try:
        if live and g and g["algo"] != "paper":
            return float((await okx.grid_details(uid, g["algo"]))["pnl"])
        if g:
            bars = [c for c in await md.candles(pos["inst"], "1H", 200) if c.ts + HOUR_MS > pos["opened_ts"]]
            if bars:
                frac, _ = _replay_grid(pos, bars, g)
                return frac * pos["notional"]
    except Exception as e:
        log.warning("grid pnl lookup failed; refusing to book an estimated live result: %s", e)
        if live:
            raise
    if live:
        raise RuntimeError("live grid P&L is not reconciled; refusing to estimate")
    return pnl_of(pos, price)


def _finite_exposure(value) -> float:
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) and parsed > 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


async def _find_created_grid(store, uid: int, inst: str, lo: float, hi: float, n: int) -> str | None:
    """The create call timed out: adopt the running grid only when exactly one untracked grid on OKX has this range."""
    known = {(gridbot.parse_tag(p.get("reason_open") or "") or {}).get("algo") for p in store.open_positions(uid)}
    try:
        found = [str(r["algoId"]) for r in await okx.grid_orders(uid)
                 if r.get("instId") == inst and r.get("algoId") and str(r["algoId"]) not in known
                 and int(r.get("gridNum") or 0) == n
                 and abs(float(r.get("minPx") or 0) / lo - 1) < 0.002 and abs(float(r.get("maxPx") or 0) / hi - 1) < 0.002]
    except Exception as exc:
        log.warning("grid read-back failed for %s: %s", inst, exc)
        return None
    return found[0] if len(found) == 1 else None


async def _open_grid(store, md, notify: Notify, u: dict, strat, sig, live: bool, open_pos: list[dict], alloc: float,
                     price: float, risk_scale: float = 1.0, reserved_exposure: float = 0.0) -> bool:
    """Place a short grid only within both its sleeve budget and the remaining portfolio risk budget."""
    uid, L = u["tg_id"], u["lang"]
    lev = grid_leverage(u)
    w = float(sig.reason.split(":")[1]); n = int(sig.reason.split(":")[2])
    neutral = strat.id == "wgrid"
    upper = None
    if neutral:
        lo, hi, stop_px, upper = gridbot.weekend_levels(price, w)
    else:
        lo, hi, stop_px = gridbot.levels(price, w)
    dist = abs(stop_px - price) / price
    portfolio_budget = risk.remaining_portfolio_risk(float(u["amount"]), open_pos)
    trade_budget = min(alloc * strat.risk_per_trade * max(0.0, min(1.0, risk_scale * getattr(sig, "risk_scale", 1.0))),
                       portfolio_budget)
    if dist <= 0 or trade_budget <= 0:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        store.log(uid, "risk_budget", f"{sig.inst}: grid budget exhausted")
        return False
    # Grid fills are path-dependent; reserve a larger cost allowance than a single market round trip.
    grid_cost_reserve = max(0.0032, gridbot.FEE * 4)
    total_exposure_left = max(
        0.0,
        float(u["amount"]) * risk.MAX_GROSS_EXPOSURE_MULTIPLE
        - risk.gross_exposure_used(open_pos) - _finite_exposure(reserved_exposure),
    )
    notional = min(alloc * lev - sum(p["notional"] for p in open_pos if p["strategy"] == strat.id),
                   total_exposure_left, trade_budget / (dist + grid_cost_reserve))
    if notional <= 0 or (neutral and len([p for p in open_pos if p["strategy"] == strat.id]) >= strat.max_positions):
        return False
    margin = notional / lev
    need = gridbot.MIN_MARGIN_USDT
    asker = getattr(md, "grid_min_investment", None)          # OKX's real minimum depends on the instrument, the range and the cell count
    got = (await asker(sig.inst, lo, hi, n, lev, **({"direction": "neutral"} if neutral else {}))
           if asker is not None else None)
    if got:
        need = got * 1.1
        try:
            store.record_research_snapshot(
                int(time.time() * 1000), "native_grid_quote", sig.inst,
                f"{int(sig.bar_ts)}:{lo:.8g}:{hi:.8g}:{n}",
                {"bar_ts": int(sig.bar_ts), "lo": lo, "hi": hi, "grid_count": n,
                 "stop": stop_px, "leverage": lev, "minimum_investment_usdt": float(got),
                 "buffered_minimum_usdt": float(need), "live": bool(live)},
            )
        except Exception:
            log.warning("native-grid research snapshot write failed for %s", sig.inst)                                      # 10% headroom: the price moves between the quote and the order
    elif live:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        store.log(uid, "grid_minimum_unavailable", sig.inst)
        await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_grid_min_unavailable")))
        return False                                          # never size a real OKX grid from a guessed minimum
    if (not neutral and margin < need and _grid_floor_fits(float(u["amount"]), need, lev, dist, portfolio_budget)
            and need * lev <= total_exposure_left):
        margin, notional = need, need * lev              # small account: the exchange minimum, loss at the stop still capped
    if margin < need:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        store.log(uid, "skip_size", f"{sig.inst}: grid_too_small margin={margin:.2f} min={need:.2f}")
        if neutral or u.get("strategy") != "grid":       # several contracts are tried: no message for each in Auto
            return False
        await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_grid_too_small", min=f"{need:.1f}")))
        return False
    ok, gate = risk.order_allowed(sig.inst, lev, len(open_pos), has_stop_loss=True, auto=is_auto(u))
    if not ok:
        store.log(uid, "gate_block", f"{sig.inst}: {gate}")
        return False
    info = await md.instrument(sig.inst)
    algo = "paper"
    if live:
        try:
            if any(p.get("instId") == sig.inst for p in await okx.open_positions(uid)):
                store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
                await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_existing")))
                return False
            if margin * 1.05 > (await okx.usdt_balance(uid))["available"]:
                store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
                await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_balance")))
                return False
            algo = await okx.grid_create(uid, sig.inst, lo, hi, n, margin, lev, stop_px, info["tickSz"],
                                         **({"upper_stop": upper} if neutral else {}))
        except okx.OkxError as e:
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            store.log(uid, "order_error", f"{sig.inst} grid: {e}")
            algo = await _find_created_grid(store, uid, sig.inst, lo, hi, n) if okx.is_transient(e) else None
            if algo is None:
                await notify(uid, t(L, "grid_uncertain" if okx.is_transient(e) else "order_error", inst=sig.inst))
                return False
    pos_id = store.add_position(uid, strategy=strat.id, inst=sig.inst, side="short", mode="live" if live else "paper", notional=notional,
                                contracts=None, entry=price, stop=stop_px, tp=None, reason=gridbot.grid_tag(algo, lo, hi, n))
    store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
    store.log(uid, "opened", f"#{pos_id} {sig.inst} {'weekend' if neutral else 'short'}-grid notional={notional:.2f} margin={margin:.2f} range={lo:.6g}-{hi:.6g} n={n}")
    await prefs.gated(store, notify, "trades")(uid, t(L, "opened", mode=t(L, "mode_live" if live else "mode_paper"), side=t(L, "side_neutral" if neutral else "side_short"), inst=labels.coin(sig.inst),
                        notional=f"{notional:.2f}", entry=f"{price:g}", stop=f"{stop_px:g}", reason=t(L, "wgrid_reason" if neutral else "grid_reason", lo=f"{lo:.6g}", hi=f"{hi:.6g}", n=n)))
    return True


# ---------------------------------------------------------------- stop-loss watchdog
SL_SETTLE_S = 120        # after restoring a stop, give OKX's pending list this long before placing another one
SL_ALERT_EVERY_S = 600   # repeat an unresolved "position may be unprotected" alert at most this often


async def _sl_alert(store, notify: Notify, u: dict, pos: dict, key: str) -> None:
    meta = f"{key}:{pos['id']}"
    if time.time() - _meta_float(store, meta) < SL_ALERT_EVERY_S:
        return
    store.meta_set(meta, int(time.time()))
    await notify(u["tg_id"], t(u["lang"], key, inst=pos["inst"]))


async def _watch_stop(store, md, notify: Notify, u: dict, pos: dict, exchange_pos: dict, price: float,
                      resting: list | None = None) -> bool:
    """Make sure an open live position has a stop loss resting on OKX. Acts only when the pending-algo query succeeded and
    shows no covering stop AND a fresh position query still shows the position. Returns True when it closed (or tried to
    close) the position, so the rest of this cycle's management must leave it alone."""
    uid, L, inst, side = int(u["tg_id"]), u["lang"], pos["inst"], pos["side"]
    try:
        contracts = abs(float(pos.get("contracts") or exchange_pos.get("pos") or 0.0))
        mode = "long_short_mode" if str(exchange_pos.get("posSide") or "").lower() in ("long", "short") else "net_mode"
        if contracts <= 0 or (resting and okx_client.stop_coverage(resting, inst, side, contracts, mode)):
            return False                                  # covered in this cycle's single listing of all resting orders
        if okx_client.stop_coverage(await okx.pending_algo_orders(uid, inst), inst, side, contracts, mode):
            return False                                  # not in the listing: ask about this instrument before acting
        # The stop may have just triggered: read the position again, after the algo list.
        still = [p for p in await okx.open_positions(uid) if _exchange_matches_managed(p, pos)]
        if len(still) != 1:
            return False
    except Exception as exc:
        if _is_auth_lost(exc):
            raise
        log.warning("stop check skipped for %s: %s", inst, exc)
        return False

    try:
        stop = float(pos.get("trail_stop") or pos.get("stop") or 0.0)
    except (TypeError, ValueError):
        stop = 0.0
    valid = math.isfinite(stop) and stop > 0
    store.log(uid, "sl_missing", f"{inst} {side} tracked_stop={stop:g} price={price:g}")

    if valid and (price > stop if side == "long" else price < stop):
        if time.time() - _meta_float(store, f"sl_restored_ts:{pos['id']}") < SL_SETTLE_S:
            return False
        try:
            level = okx_client.round_to_step(stop, (await exchanges.instrument(uid, md, inst))["tickSz"])
        except Exception as exc:
            log.warning("stop restore delayed for %s, no instrument data: %s", inst, exc)
            return False
        client_id = "sl" + hashlib.sha256(f"{uid}:{pos['id']}:{level}:{int(time.time())}".encode("utf-8")).hexdigest()[:30]
        for _ in range(2):          # the same client id both times, so a lost response can never create two stops
            algo_id = None
            try:
                algo_id = await okx.place_stop(uid, inst, side, contracts, level, mode,
                                               str(still[0].get("mgnMode") or "isolated"), client_id)
            except Exception as exc:
                if _is_auth_lost(exc):
                    raise
                log.warning("stop restore failed for %s: %s", inst, exc)
                store.log(uid, "sl_restore_error", f"{inst}: {exc}")
                try:        # a timeout may have placed it: look before doing anything else
                    found = okx_client.stop_coverage(await okx.pending_algo_orders(uid, inst), inst, side, contracts, mode)
                except Exception as read_exc:
                    if _is_auth_lost(read_exc):
                        raise
                    await _sl_alert(store, notify, u, pos, "sl_unconfirmed")    # unknown outcome: recheck next cycle
                    return False
                algo_id = str(found[0]["algoId"]) if found else None
            if algo_id:
                store.meta_set(f"sl_restored_ts:{pos['id']}", time.time())
                store.set_position_sl_order(pos["id"], algo_id)
                store.log(uid, "sl_restored", f"{inst} {side} stop={level:g} algoId={algo_id}")
                await notify(uid, t(L, "sl_restored", inst=inst, stop=f"{level:g}"))
                return False

    # Stop already breached, unusable, or OKX would not accept a new one: never leave the position open and unprotected.
    closed = await _close_live_managed(store, notify, L, pos, "stop-loss watchdog")
    if not closed:
        try:        # False also means "closed, OKX has not published the settlement yet"
            closed = not any(_exchange_matches_managed(p, pos) for p in await okx.open_positions(uid))
        except Exception as exc:
            if _is_auth_lost(exc):
                raise
    if closed:
        store.log(uid, "sl_emergency_close", inst)
        await notify(uid, t(L, "sl_emergency_closed", inst=inst))
    else:
        store.log(uid, "sl_emergency_close_failed", inst)
        await _sl_alert(store, notify, u, pos, "sl_close_failed")
    return True


async def manage_positions(store, md, notify: Notify, u: dict, live: bool = False) -> None:
    """Manage each position according to its persisted execution mode, not the user's current menu selection."""
    uid, L = u["tg_id"], u["lang"]
    managed = store.open_positions(uid)
    has_live = any(p.get("mode") == "live" for p in managed)
    exchange, exchange_error = [], None
    if has_live:
        try:
            exchange = await okx.open_positions(uid)
        except Exception as exc:                  # live trades wait (their exchange stops protect them); paper ones go on
            exchange_error = exc
            managed = [p for p in managed if p.get("mode") != "live"]
    resting = None
    if sum(p.get("mode") == "live" for p in managed) > 1:
        try:
            resting = await okx.pending_algo_orders(uid)
        except Exception:                          # fall back to one query per position
            resting = None
    for pos in managed:
        pos_live = pos.get("mode") == "live"
        strat = REGISTRY.get(pos["strategy"])
        try:
            price = await md.last_price(pos["inst"])
            if pos["strategy"] in GRID_IDS:               # an OKX grid bot is not a plain position: it has its own lifecycle
                await manage_grid(store, md, notify, u, pos, pos_live, price)
                continue
            if pos_live:
                matches = [p for p in exchange if _exchange_matches_managed(p, pos)]
                if len(matches) > 1:
                    store.set_position_reconcile(pos["id"], "pending", "multiple exchange positions match this bot position")
                    continue
                exchange_pos = matches[0] if matches else None
                if exchange_pos is None:       # stopped/closed by OKX; use its settled P&L, never a candle estimate
                    await _reconcile_live_position(store, notify, L, pos, "closed by exchange protection")
                    continue
                exchange_pos_id = str(exchange_pos.get("posId") or "")
                if exchange_pos_id:
                    if pos.get("exchange_pos_id") and str(pos["exchange_pos_id"]) != exchange_pos_id:
                        # the bot's position is gone and another one took its place: settle ours from history, leave theirs alone
                        await _reconcile_live_position(store, notify, L, pos, "closed on exchange")
                        continue
                    if not pos.get("exchange_pos_id"):
                        store.set_position_exchange_id(pos["id"], exchange_pos_id)
                        pos["exchange_pos_id"] = exchange_pos_id
                if pos.get("contracts") is not None:
                    actual = abs(float(exchange_pos.get("pos") or 0.0))
                    expected = abs(float(pos["contracts"]))
                    if abs(actual - expected) > max(expected * 0.005, 1e-8):
                        day = int(time.time() // 86400)
                        if 0 < actual < expected:          # partly closed at OKX: follow the exchange and keep managing the rest
                            notional = float(pos["notional"]) * actual / expected
                            store.set_position_size(pos["id"], actual, notional)
                            pos.update(contracts=actual, notional=notional)
                            store.log(uid, "position_resized", f"{pos['inst']}: {expected:g} -> {actual:g} contracts (OKX)")
                            await notify(uid, t(L, "position_resized", inst=pos["inst"], contracts=f"{actual:g}"))
                        else:          # larger than the bot opened: never close someone else's exposure, only guard our own stop
                            store.set_position_reconcile(pos["id"], "pending", "exchange size differs from the bot ledger; manual adjustment suspected")
                            if not store.seen(uid, "position_size_mismatch", pos["inst"], day):
                                store.mark_seen(uid, "position_size_mismatch", pos["inst"], day)
                                await notify(uid, t(L, "position_size_mismatch", inst=pos["inst"]))
                            await _watch_stop(store, md, notify, u, pos, exchange_pos, price, resting)
                            continue
                if pos.get("reconcile_status") != "ok":
                    store.set_position_reconcile(pos["id"], "ok")
                    _refresh_trade_halt(store, uid)
                if await _watch_stop(store, md, notify, u, pos, exchange_pos, price, resting):
                    continue
            else:
                hourly = await md.candles(pos["inst"], "1H", 100)
                effective = {**pos, "stop": pos["trail_stop"]} if pos.get("trail_stop") else pos
                exit_price, reason, nxt = paper_stop_check(effective, hourly)
                if exit_price is not None:
                    await _close(store, notify, L, pos, exit_price, reason)
                    continue
                if nxt != pos["last_check_ts"]:
                    store.touch_position(pos["id"], nxt)
            if pos["strategy"] == unlock.ID:           # fixed stop, then out when the tested window ends
                if unlock.expired(pos["opened_ts"], int(time.time() * 1000)):
                    if pos_live:
                        await _close_live_managed(store, notify, L, pos, unlock.CLOSE_REASON)
                    else:
                        await _close(store, notify, L, pos, price, unlock.CLOSE_REASON)
                continue
            if pos["strategy"] == resmom.ID:           # fixed stop until a later weekly book drops it
                if resmom.should_exit(resmom.book(store), pos):
                    if pos_live:
                        await _close_live_managed(store, notify, L, pos, resmom.CLOSE_REASON)
                    else:
                        await _close(store, notify, L, pos, price, resmom.CLOSE_REASON)
                continue
            tagged = copytrade.parse_tag(pos.get("reason_open") or "") if pos["strategy"] == "copy" else None
            if tagged and getattr(md, "get_ok", None) is not None and int(time.time() * 1000) - pos["opened_ts"] > 120_000:
                still = await copytrade.lead_open_ids(md.get_ok, tagged[0])
                if still is not None and tagged[1] not in still:      # the lead closed it: we follow (never on a failed lookup)
                    if pos_live:
                        await _close_live_managed(store, notify, L, pos, "lead trader closed")
                    else:
                        await _close(store, notify, L, pos, price, "lead trader closed")
                    continue
            if strat and strat.max_hold_ms and int(time.time() * 1000) - pos["opened_ts"] > strat.max_hold_ms:   # time stop
                if pos_live:
                    await _close_live_managed(store, notify, L, pos, "time stop")
                else:
                    await _close(store, notify, L, pos, price, "time stop")
                continue
            if strat:                                  # strategy-specific exit (channel / EMA / trailing stop) on a bar that closed after entry
                cs = await (_closed_bars(md, pos["inst"], strat.bar, int(time.time() * 1000))
                            if getattr(strat, "scan_once_per_bar", False) else md.candles(pos["inst"], strat.bar, HISTORY))
                if cs and cs[-1].ts + BAR_MS[strat.bar] > pos["opened_ts"] + min(HOUR_MS, BAR_MS[strat.bar] // 4):
                    do_exit, why = strat.exit_for(pos["side"], pos["opened_ts"], pos["entry"], cs)
                    if do_exit:
                        if pos_live:
                            await _close_live_managed(store, notify, L, pos, why)
                        else:
                            await _close(store, notify, L, pos, price, why)
                    else:
                        await _ratchet_stop(store, md, notify, u, pos, strat, cs, pos_live, price)
            else:
                # Manually opened signal-card positions have no registered strategy exit,
                # but still receive the generic R-based profit-lock stop manager.
                if not str(pos.get("reason_open") or "").startswith("card:"):     # strategy cards: the user picks the exit
                    await _ratchet_stop(store, md, notify, u, pos, None, [], pos_live, price)
        except Exception as e:
            err = _fmt_err(e)
            log.warning("manage %s failed: %s", pos["inst"], err)
            store.log(uid, "manage_error", f"{pos['inst']}: {err}")
            if _is_auth_lost(e):
                await _relink_notice(store, notify, u)
    if exchange_error is not None:
        if okx_client.is_transient(exchange_error):
            # Temporary OKX/CLI problem: live positions keep their exchange-side stops and are reconciled next cycle.
            # Do not abort the rest of this user's cycle (Patient settlement, risk checks) over one slow read.
            log.warning("manage_positions %s: OKX positions temporarily unavailable: %s", uid, exchange_error)
            store.log(uid, "manage_error", f"positions: {exchange_error}")
            return
        raise exchange_error


async def _lookup_entry_order(uid: int, pending: dict) -> dict:
    """The entry order on the exchange. A maker-first entry carries its own client ID, so both IDs are checked."""
    maker_id = pending.get("maker_cl_ord_id")
    try:
        details = await okx.order_details(uid, pending["inst"], cl_ord_id=pending["cl_ord_id"])
        if not maker_id or not _order_missing(details=details):
            return details
    except Exception as exc:
        if not maker_id or not _order_missing(exc):
            raise
    details = await okx.order_details(uid, pending["inst"], cl_ord_id=maker_id)
    state = str((details or {}).get("state") or "").lower() if isinstance(details, dict) else ""
    if state in ("canceled", "cancelled") and float(details.get("accFillSz") or 0.0) <= 0:
        return {}      # the passive try is over; the market fallback may still appear, so the usual grace period applies
    return details


def _save_pending_entry(store, uid: int, order_data: dict, reason: str) -> None:
    store.meta_set(f"pending_order:{uid}", json.dumps(order_data, separators=(",", ":")))
    store.meta_set(f"trade_halt:{uid}", f"{order_data.get('inst')}:pending_order_reconciliation")
    store.log(uid, "order_outcome_unknown", f"{order_data.get('inst')}: {reason}")


async def _recover_pending_entry(store, notify: Notify, u: dict, details: dict | None = None) -> bool:
    """Resolve a previously uncertain live order without ever resubmitting it."""
    uid, L = int(u["tg_id"]), u["lang"]
    raw = store.meta_get(f"pending_order:{uid}")
    if not raw:
        return False
    pending, age = None, 0.0
    try:
        pending = json.loads(raw)
        age = time.time() - float(pending.get("created_ts") or 0)
        if details is None:
            details = await _lookup_entry_order(uid, pending)
        if not isinstance(details, dict):
            return False
    except Exception as exc:
        if _is_auth_lost(exc):
            raise
        if _order_missing(exc) and pending and age >= ORDER_ABSENT_GRACE_S:
            details = {}
        else:
            log.warning("pending order read-back failed for %s: %s", uid, exc)
            return False
    if _order_missing(details=details):
        if age < ORDER_ABSENT_GRACE_S:
            return False
        _drop_unaccepted_order(store, uid, str(pending.get("inst")), "OKX has no order with this client id")
        await notify(uid, t(L, "order_error", inst=pending.get("inst", "?")))
        return True

    state = str(details.get("state") or "").lower()
    rejected = {"canceled", "cancelled", "rejected", "mmp_canceled", "order_failed"}
    # OKX may cancel an order after a partial fill. Such an order is not a
    # rejection: its executed contracts still represent real exchange exposure.
    try:
        filled_contracts = float(details.get("accFillSz") or 0.0)
    except (TypeError, ValueError):
        filled_contracts = 0.0
    if state in rejected and filled_contracts <= 0:
        store.meta_delete(f"pending_order:{uid}")
        _refresh_trade_halt(store, uid)
        store.log(uid, "order_reconciled_rejected", f"{pending.get('inst')}: {state}")
        await notify(uid, t(L, "order_error", inst=pending.get("inst", "?")))
        return True
    # Active orders may continue filling after the first observation. Cancel the
    # remaining quantity, then read the exchange again before deciding whether the
    # cumulative fill can be safely entered in the local ledger.
    active_states = {"live", "partially_filled", "partially-filled"}
    if state in active_states:
        order_id = str(details.get("ordId") or pending.get("ord_id") or "")
        lookup = {"ord_id": order_id} if order_id else {"cl_ord_id": pending["cl_ord_id"]}
        try:
            await okx.cancel_order(uid, pending["inst"], **lookup)
        except Exception as cancel_exc:
            log.warning("pending order cancel request failed for %s: %s", uid, cancel_exc)
        try:
            details = await okx.order_details(uid, pending["inst"], **lookup)
        except Exception as read_exc:
            if _is_auth_lost(read_exc):
                raise
            log.warning("pending order post-cancel read-back failed for %s: %s", uid, read_exc)
            return False
        if not isinstance(details, dict):
            return False
        state = str(details.get("state") or "").lower()
        try:
            filled_contracts = float(details.get("accFillSz") or 0.0)
        except (TypeError, ValueError):
            filled_contracts = 0.0
        if state in active_states:
            return False
    if state not in ({"filled"} | rejected) or filled_contracts <= 0:
        return False

    order_id = str(details.get("ordId") or pending.get("ord_id") or "")
    if order_id:
        existing = store.position_by_order_id(uid, order_id)
        if existing:
            # Crash may have happened after local insert but before clearing the pending marker.
            store.meta_delete(f"pending_order:{uid}")
            _refresh_trade_halt(store, uid)
            store.log(uid, "order_reconciled_existing", f"{pending.get('inst')}: order {order_id} already persisted as position {existing['id']}")
            return True

    try:
        rows = await okx.open_positions(uid)
        matches = [p for p in rows if _exchange_matches_managed(
            p, {"inst": pending["inst"], "side": pending["side"]})]
    except Exception as exc:
        if _is_auth_lost(exc):
            raise
        log.warning("pending order position read-back failed for %s: %s", uid, exc)
        return False
    if len(matches) == 0:
        # A filled order may already have hit its exchange-side protection before
        # this process ever observes it in /positions. Adopt only a unique settled row.
        try:
            history = await okx.position_history(uid, pending["inst"])
            settled = _history_row_for_pending_order(history, pending, details)
        except Exception as exc:
            log.warning("closed-before-adoption history lookup failed for %s: %s", pending.get("inst"), exc)
            settled = None
        if settled is None and age >= PENDING_SETTLE_AFTER_S:
            # No exposure is left on OKX. Book it at the stop (the conservative assumption) instead of halting for ever.
            entry = float(details.get("avgPx") or pending["entry"])
            stop = float(pending["stop"])
            position_id = store.add_position(
                uid, strategy=pending["strategy"], inst=pending["inst"], side=pending["side"], mode="live",
                notional=filled_contracts * float(pending["ct_val"]) * entry, contracts=filled_contracts, entry=entry,
                stop=stop, tp=pending.get("tp"), reason=pending["reason"], entry_order_id=order_id or None,
                opened_ts_ms=int(pending.get("created_ts_ms") or 0) or None)
            row = next(p for p in store.open_positions(uid) if p["id"] == position_id)
            store.meta_delete(f"pending_order:{uid}")
            _refresh_trade_halt(store, uid)
            await _close(store, notify, L, row, stop, "closed on OKX; settlement not found", estimated=True)
            return True
        if settled is None:
            store.meta_set(f"trade_halt:{uid}", f"{pending.get('inst')}:pending_closed_order_reconciliation")
            store.log(uid, "pending_order_waiting_settlement", f"{pending.get('inst')}: no unique settled OKX record yet")
            return False
        try:
            contracts = float(
                details.get("accFillSz") or details.get("fillSz")
                or settled.get("openMaxPos") or settled.get("closeTotalPos") or 0
            )
            entry = float(settled.get("openAvgPx") or pending.get("entry") or 0)
            close_px = float(settled.get("closeAvgPx") or 0)
            exit_ts = int(settled.get("uTime") or 0) or None
            opened_ts = int(settled.get("cTime") or pending.get("created_ts_ms") or 0) or None
            realized = float(settled["_bot_realized_pnl"])
            ct_val = float(pending["ct_val"])
            if not all(math.isfinite(v) and v > 0 for v in (contracts, entry, close_px, ct_val)):
                raise ValueError("settled row has invalid fill dimensions")
            if not math.isfinite(realized):
                raise ValueError("settled row has invalid realized P&L")
            position_id = store.add_position(
                uid, strategy=pending["strategy"], inst=pending["inst"], side=pending["side"],
                mode="live", notional=contracts * ct_val * entry, contracts=contracts,
                entry=entry, stop=float(pending["stop"]), tp=pending.get("tp"),
                reason=pending["reason"], entry_order_id=order_id or None,
                exchange_pos_id=str(settled.get("posId") or "") or None,
                opened_ts_ms=opened_ts,
            )
            store.close_position(
                position_id, close_px, realized, "closed before local adoption (OKX settled)",
                exit_ts_ms=exit_ts,
            )
        except Exception as exc:
            log.warning("closed-before-adoption record validation failed for %s: %s", pending.get("inst"), exc)
            store.meta_set(f"trade_halt:{uid}", f"{pending.get('inst')}:pending_closed_order_reconciliation")
            return False
        store.meta_delete(f"pending_order:{uid}")
        _refresh_trade_halt(store, uid)
        store.log(uid, "order_recovered_closed", f"{pending['inst']}: settled P&L={realized:.8f} position={position_id}")
        await notify(uid, t(L, "order_recovered", inst=pending["inst"], entry=f"{entry:g}", contracts=f"{contracts:g}"))
        return True
    if len(matches) != 1:
        store.meta_set(f"trade_halt:{uid}", f"{pending.get('inst')}:ambiguous_pending_position_match")
        store.log(uid, "pending_order_ambiguous", f"{pending.get('inst')}: {len(matches)} exchange positions match")
        return False

    exchange_pos = matches[0]
    entry = float(exchange_pos.get("avgPx") or pending["entry"])
    contracts = abs(float(exchange_pos.get("pos") or 0.0))
    if contracts <= 0:
        return False
    desired = float(pending.get("desired_contracts") or filled_contracts)
    tolerance = max(filled_contracts * 0.005, 1e-8)
    mismatch = filled_contracts > desired * 1.005 or abs(contracts - filled_contracts) > tolerance
    if mismatch and age >= PENDING_ADOPT_AFTER_S:
        # Book what is certainly ours; manage_positions then treats any remaining difference for this instrument only.
        contracts = min(contracts, filled_contracts, desired)
    elif mismatch:
        store.meta_set(f"trade_halt:{uid}", f"{pending['inst']}:pending_position_size_mismatch")
        store.log(
            uid, "pending_order_size_mismatch",
            f"{pending['inst']}: order filled {filled_contracts:g}, "
            f"exchange position {contracts:g}, desired <= {desired:g}",
        )
        day = int(time.time() // 86400)
        if not store.seen(uid, "pending_size_mismatch", pending["inst"], day):     # once, not on every retry
            store.mark_seen(uid, "pending_size_mismatch", pending["inst"], day)
            await notify(uid, t(L, "position_size_mismatch", inst=pending["inst"]))
        return False
    ct_val = float(pending["ct_val"])
    notional = contracts * ct_val * entry
    pos_id = store.add_position(
        uid, strategy=pending["strategy"], inst=pending["inst"], side=pending["side"],
        mode="live", notional=notional, contracts=contracts, entry=entry,
        stop=float(pending["stop"]), tp=pending.get("tp"), reason=pending["reason"],
        entry_order_id=str(details.get("ordId") or pending.get("ord_id") or "") or None,
        exchange_pos_id=str(exchange_pos.get("posId") or "") or None,
        opened_ts_ms=int(pending.get("created_ts_ms") or 0) or None,   # history matching keys on the real open time
    )
    store.meta_delete(f"pending_order:{uid}")
    _refresh_trade_halt(store, uid)
    store.log(uid, "order_recovered", f"#{pos_id} {pending['inst']} {pending['side']} contracts={contracts:g}")
    await notify(uid, t(L, "order_recovered", inst=pending["inst"], entry=f"{entry:g}", contracts=f"{contracts:g}"))
    return True



# ---------------------------------------------------------------- small-account Auto helpers
_GRID_MIN_CACHE: dict[tuple, tuple[float, float | None]] = {}   # (inst, bar_ts) -> (quoted_at, buffered minimum)
GRID_MIN_CACHE_S = 3600


def _log_once_per_bar(store, uid: int, kind: str, inst: str, bar_ts: int, event: str, detail: str) -> None:
    """Write one audit row per (kind, instrument, signal bar) instead of one per ~35s tick."""
    key = "audit:" + kind
    if store.seen(uid, key, inst, int(bar_ts)):
        return
    store.mark_seen(uid, key, inst, int(bar_ts))
    store.log(uid, event, detail)


def _auto_signal_order(strategy_ids: list[str], sigs: dict, store=None, uid: int | None = None) -> list[str]:
    """Give scarce, fresh signal methods first access to shared Auto slots and stop-risk budget.

    Previously consumed bars do not count as available opportunities. Methods with no fresh signal
    are visited last; ties retain the existing decision order.
    """
    order = {sid: index for index, sid in enumerate(strategy_ids)}

    def fresh_count(sid: str) -> float:
        rows = sigs.get(sid, []) or []
        if store is None or uid is None:
            return float(len(rows))
        fresh = sum(
            1 for sig in rows
            if not store.seen(int(uid), sig.strategy, sig.inst, int(sig.bar_ts))
        )
        return float(fresh) if fresh else math.inf

    return sorted(strategy_ids, key=lambda sid: (fresh_count(sid), order[sid]))


def _grid_floor_fits(amount: float, need: float, lev: int, dist: float, portfolio_budget: float) -> bool:
    """A small account may run the exchange-minimum short grid when its stop costs no more than FLOOR_RISK of the amount."""
    return need * lev * (dist + max(0.0032, gridbot.FEE * 4)) <= min(amount * gridbot.FLOOR_RISK, portfolio_budget)


def grid_feasible_margin(amount: float, share: float, risk_scale: float, sig, open_pos: list[dict], portfolio_budget: float, lev: int = gridbot.LEV,
                         need: float | None = None) -> float:
    """The margin _open_grid would size for this grid signal (same formula), so feasibility can be judged before allocating."""
    strat = REGISTRY.get("grid")
    price, stop_px = float(sig.entry), float(sig.stop)
    if price <= 0 or strat is None:
        return 0.0
    if strat.whole_account:
        share = 1.0
    dist = (stop_px - price) / price
    scale = max(0.0, min(1.0, risk_scale * getattr(sig, "risk_scale", 1.0)))
    trade_budget = min(amount * share * strat.risk_per_trade * scale, portfolio_budget)
    if dist <= 0 or trade_budget <= 0:
        return 0.0
    grid_cost_reserve = max(0.0032, gridbot.FEE * 4)
    notional = min(amount * share * lev - sum(p["notional"] for p in open_pos if p["strategy"] == "grid"),
                   trade_budget / (dist + grid_cost_reserve))
    margin = max(0.0, notional / lev)
    if need is not None and margin < need and _grid_floor_fits(amount, need, lev, dist, portfolio_budget):
        return need
    return margin


async def _grid_buffered_minimum(store, md, sig, live: bool, lev: int = gridbot.LEV) -> float | None:
    """OKX's buffered minimum margin for this grid signal; None when unknown (then the allocation is left unchanged)."""
    key = (sig.inst, int(sig.bar_ts), lev)
    cached = _GRID_MIN_CACHE.get(key)
    if cached and time.time() - cached[0] < GRID_MIN_CACHE_S:
        return cached[1]
    got = None
    asker = getattr(md, "grid_min_investment", None)
    if asker is not None:
        try:
            w = float(sig.reason.split(":")[1]); n = int(sig.reason.split(":")[2])
            lo, hi, _ = gridbot.levels(float(sig.entry), w)
            q = await asker(sig.inst, lo, hi, n, lev)
            got = float(q) * 1.1 if q else None
        except Exception:
            got = None
    if got is None:
        try:
            rows = store.research_snapshots("native_grid_quote", since_ts=int(time.time() * 1000) - 3 * 86_400_000, limit=200)
            for r in rows:
                if (r["inst"] == sig.inst and r["payload"].get("leverage", gridbot.LEV) == lev
                        and r["payload"].get("buffered_minimum_usdt")):
                    got = float(r["payload"]["buffered_minimum_usdt"])
                    break
        except Exception:
            got = None
    if got is None and not live:
        got = gridbot.MIN_MARGIN_USDT          # paper without a quote uses the same fallback floor as _open_grid
    _GRID_MIN_CACHE[key] = (time.time(), got)
    return got


async def auto_decision_for_account(store, md, decision, sigs: dict, u: dict, open_pos: list[dict],
                                    live: bool, now_ms: int | None = None):
    """Build an isolated per-account Auto allocation, then apply realized-performance learning."""
    # tick() shares its market decision among concurrent users. Never mutate that shared object.
    account_decision = _copy.copy(decision)
    account_decision.strategies = list(getattr(decision, "strategies", []) or [])
    # Expansion sleeves own no share: keep them out of the reallocation below and put them back at the end.
    extra = [s for s in account_decision.strategies if s in risk.EXPANSION_METHODS]
    if extra:
        account_decision.strategies = [s for s in account_decision.strategies if s not in extra]
        account_decision.why_ar = account_decision.why_ar.split(regime.EXPANSION_NOTE[0])[0]
        account_decision.why_en = account_decision.why_en.split(regime.EXPANSION_NOTE[1])[0]
    account_decision.weights = dict(getattr(decision, "weights", {}) or {})
    amount = float(u["amount"] or 0.0)

    if not exchanges.supports(int(u["tg_id"]), "grid"):
        account_decision = regime.without_patient(regime.without_grid(regime.without_weekend_grid(account_decision)))
    # Both Auto paths offer every method; on the no-leverage path the short grid and the perps run at 1x.
    if "grid" in account_decision.strategies and account_decision.weights.get("grid"):
        grids = list(sigs.get("grid", []) or [])
        if grids:
            share = float(account_decision.weights["grid"])
            budget = risk.remaining_portfolio_risk(amount, open_pos)
            scale = float(getattr(account_decision, "risk_scale", 1.0))
            unknown = False
            feasible = False
            for sig in grids:
                need = await _grid_buffered_minimum(store, md, sig, live, grid_leverage(u))
                if need is None:
                    unknown = True
                    continue
                if grid_feasible_margin(amount, share, scale, sig, open_pos, budget, grid_leverage(u), need) >= need:
                    feasible = True
                    break
            if not feasible and not unknown:
                for sig in grids:
                    _log_once_per_bar(store, int(u["tg_id"]), "grid_unexecutable", sig.inst, int(sig.bar_ts), "skip_size",
                                      f"{sig.inst}: grid_too_small for this account; grid sleeve excluded from Auto and its share reallocated")
                account_decision = regime.without_grid(account_decision)

    ledger = "live" if live else "paper"
    account_decision = trade_learning.adapt_auto_decision(
        store, int(u["tg_id"]), ledger, account_decision,
        int(now_ms if now_ms is not None else time.time() * 1000),
    )
    patient_share = float(account_decision.weights.get("patient", 0.0) or 0.0)
    if patient_share > 0 and amount * patient_share < patient.MIN_LOT_USDT:
        account_decision = regime.without_patient(account_decision)
    return regime.with_expansion(account_decision, extra)


async def _open(store, md, notify: Notify, u: dict, strat, sig, live: bool, open_pos: list[dict],
                sleeve_share: float | None = None, risk_scale: float = 1.0, *,
                reserved_exposure: float = 0.0, apply_learning: bool = True, level: float = 1.0) -> bool:
    """Size against the strategy sleeve, learned strategy quality and whole-portfolio budgets."""
    uid, L = u["tg_id"], u["lang"]
    if getattr(strat, "whole_account", False):
        sleeve_share = None
    fixed = risk.AUTO_FIXED_RISK.get(strat.id) if sleeve_share is not None and is_auto(u) else None
    alloc = float(u["amount"]) * (sleeve_share if sleeve_share is not None and fixed is None else 1.0)
    base_risk = strat.risk_per_trade if fixed is None else fixed
    price = await md.last_price(sig.inst)
    sleeve = strat.id == resmom.ID
    if strat.id == unlock.ID:                          # the stop is measured from the entry price, as tested
        sig = _copy.copy(sig)
        sig.stop = price * (1 + unlock.STOP)
    if sleeve:                                         # the stop distance is measured from the entry price, as tested
        sig = _copy.copy(sig)
        sig.stop = price * (1 - _dir(sig.side) * sig.dist)
    if (sig.side == "long" and price <= sig.stop) or (sig.side == "short" and price >= sig.stop):
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        return False                                     # already through the stop: stale signal
    now_ms = int(time.time() * 1000)
    ledger = "live" if live else "paper"
    # the residual momentum sleeve's weekly batch has its own daily count
    opened_24h = sum(1 for p in open_pos if p.get("mode") == ledger and p["opened_ts"] >= now_ms - 24 * protections.HOUR
                     and (p.get("strategy") == resmom.ID) == sleeve) + sum(
        1 for p in store.closed_positions(uid, 50, mode=ledger) if p["opened_ts"] >= now_ms - 24 * protections.HOUR
        and (p.get("strategy") == resmom.ID) == sleeve)
    # the drawdown breaker is a share of the user's whole budget, not of one Auto sleeve
    allowed, prot = protections.check(store.closed_positions(uid, 200, mode=ledger), opened_24h, sig.inst,
                                      float(u["amount"]), now_ms, "auto" if is_auto(u) else getattr(strat, "protection_profile", "slow"))
    if not allowed:
        day = int(_today(now_ms).replace("-", ""))
        _log_once_per_bar(store, uid, prot, sig.inst, int(sig.bar_ts), "protection", f"{sig.inst}: {prot}")
        if not sleeve and not store.seen(uid, "prot:" + prot, sig.inst, day):          # tell the user once a day per reason, not every minute
            store.mark_seen(uid, "prot:" + prot, sig.inst, day)
            await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, prot)))
        return False
    learning_scale = 1.0
    try:
        # In Auto, the sleeve weight already contains this reduction. The separate
        # minimum-contract ceiling below still consumes the factor so a venue minimum
        # cannot quietly bypass realized-performance learning.
        learning_scale = trade_learning.strategy_risk_scale(store, uid, ledger, sig.strategy, now_ms)
    except Exception as exc:
        log.warning("trade-learning overlay unavailable for %s/%s: %s", sig.strategy, sig.inst, exc)
        learning_scale = 1.0
    signal_learning_scale = learning_scale if apply_learning or fixed is not None else 1.0   # fixed sizing has no sleeve weight
    signal_scale = max(0.0, min(1.0, risk_scale * getattr(sig, "risk_scale", 1.0) * signal_learning_scale))
    factor_scale = 1.0
    if is_auto(u) and strat.id not in GRID_IDS:
        factor_scale, factor_names = await factor_adoption.live_scale(
            store, md, strat, sig, now_ms, open_positions=open_pos,
            baseline_closed=forward_paper.baseline_closed(store),
            allocation=float(u["amount"]), share=float(sleeve_share or 0.0))
        if factor_scale < 1.0:
            store.log(uid, "factor_scale", f"{sig.strategy}/{sig.inst}: {factor_scale:.2f} from {','.join(factor_names)}")
        if factor_scale <= 0:
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            return False
        signal_scale *= factor_scale
    if is_auto(u):
        stretch = await _stretch_scale(md, strat, sig)
        if stretch < 1.0:
            signal_scale *= stretch
            store.log(uid, "stretch_scale", f"{sig.strategy}/{sig.inst}: {stretch:.2f}, price far from its {risk.STRETCH_EMA}-day average")
    portfolio_budget = risk.remaining_portfolio_risk(float(u["amount"]), open_pos)
    if level > 1.0 and is_auto(u):
        flag = await factor_adoption.red_flag(
            store, md, strat, sig, now_ms, open_positions=open_pos, baseline_closed=forward_paper.baseline_closed(store),
            allocation=float(u["amount"]), share=float(sleeve_share or 0.0))
        if flag:
            store.log(uid, "risk_level", f"{sig.inst}: kept at x1, warning from {flag}")
            level = 1.0
    trade_budget = min(alloc * base_risk * signal_scale * level, portfolio_budget)
    if trade_budget <= 0:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        store.log(uid, "risk_budget", f"{sig.inst}: portfolio risk budget exhausted")
        if sleeve:
            return False
        await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_portfolio_risk")))
        return False
    cut = risk.existing_auto_scale(strat.id, is_auto(u) and exchanges.of(uid) == exchanges.DEFAULT)
    trade_budget *= cut
    if sleeve:
        portfolio_budget = risk.resmom_room(float(u["amount"]), open_pos)
        if portfolio_budget <= 0:
            store.log(uid, "risk_budget", f"{sig.inst}: residual momentum risk cap reached")
            return False
        trade_budget = min(trade_budget, portfolio_budget)
    if strat.id in GRID_IDS:
        grid_learning_scale = learning_scale if apply_learning else 1.0
        return await _open_grid(store, md, notify, u, strat, sig, live, open_pos, alloc, price,
                                risk_scale * grid_learning_scale, reserved_exposure)
    q_scale, q_reason, q_info = await _overlay(md, strat, sig, open_pos, float(u["amount"]), trade_budget)
    if q_info:
        try:
            store.record_research_snapshot(now_ms, "quant_overlay", sig.inst, f"{sig.strategy}:{int(sig.bar_ts)}",
                                           {**q_info, "scale": q_scale, "reason": q_reason, "side": sig.side})
        except Exception:
            log.warning("quant snapshot write failed for %s", sig.inst)
    if q_scale <= 0:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        store.log(uid, "quant_skip", f"{sig.inst}: {q_reason}")
        return False
    trade_budget *= q_scale
    execution_scale = 1.0
    execution_metrics = {"samples": 0, "median_bps": 0.0, "p90_bps": 0.0, "reason": "paper_or_unavailable"}
    if live:
        try:
            execution_metrics = execution_guard.decision(store, sig.strategy, sig.inst, now_ms)
            execution_scale = min(1.0, max(0.50, float(execution_metrics.get("risk_scale") or 1.0)))
        except Exception as exc:  # optional safety overlay must never break position management
            log.warning("execution-quality guard unavailable for %s: %s", sig.inst, exc)
            execution_scale = 1.0
        if execution_scale < 1.0:
            trade_budget *= execution_scale
            try:
                store.record_research_snapshot(
                    now_ms, "execution_guard_decision", sig.inst,
                    f"{sig.strategy}:{int(sig.bar_ts)}",
                    {
                        "strategy": sig.strategy,
                        "risk_scale": execution_scale,
                        "samples": int(execution_metrics.get("samples") or 0),
                        "median_bps": float(execution_metrics.get("median_bps") or 0.0),
                        "p90_bps": float(execution_metrics.get("p90_bps") or 0.0),
                        "reason": str(execution_metrics.get("reason") or "")[:80],
                    },
                )
            except Exception:
                log.warning("execution guard decision snapshot write failed for %s", sig.inst)
            store.log(
                uid, "execution_guard",
                f"{sig.strategy}/{sig.inst}: risk scale {execution_scale:.2f}, "
                f"n={execution_metrics.get('samples', 0)}, "
                f"median={execution_metrics.get('median_bps', 0.0):.1f}bps, "
                f"p90={execution_metrics.get('p90_bps', 0.0):.1f}bps",
            )
    try:
        info = await exchanges.instrument(uid, md, sig.inst)
    except exchanges.binance.SymbolUnavailable as exc:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        store.log(uid, "skip_entry", f"{sig.inst}: {exc}")
        return False
    min_contracts = okx_client.minimum_contracts(info["minSz"], info["lotSz"]) if live else 0.0
    min_notional = min_contracts * info["ctVal"] * price if live else 0.0
    lev = max(1, int(math.floor(min(strat.max_leverage, risk.MAX_LEVERAGE))))
    if str(u.get("strategy")) == "auto1x":
        lev = 1                                           # no-leverage Auto: perps at 1x, never borrowed exposure
    open_notional = sum(p["notional"] for p in open_pos if sleeve_share is None or fixed is not None or p["strategy"] == sig.strategy)
    total_exposure_left = max(
        0.0,
        float(u["amount"]) * risk.MAX_GROSS_EXPOSURE_MULTIPLE
        - risk.gross_exposure_used(open_pos) - _finite_exposure(reserved_exposure),
    )
    # Minimum-contract allowance is scaled too, so it cannot bypass the execution-quality guard.
    min_budget = (min(alloc * base_risk, portfolio_budget,
                      q_info.get("cluster_room", portfolio_budget)) * q_scale * learning_scale * execution_scale * factor_scale)
    min_ceiling = min_exposure = None
    floor_pct = risk.AUTO_FIXED_MIN_CONTRACT_RISK if fixed is not None else risk.MIN_CONTRACT_ACCOUNT_RISK_PCT.get(strat.id)
    if floor_pct is not None and sleeve_share is not None:
        # A small sleeve's own budget is below the risk of the smallest exchange contract (see risk.py).
        account_floor = (min(float(u["amount"]) * floor_pct, portfolio_budget,
                             q_info.get("cluster_room", portfolio_budget)) * q_scale * learning_scale * execution_scale * factor_scale)
        if account_floor > min_budget:
            min_budget, min_ceiling = account_floor, account_floor
        min_exposure = total_exposure_left
    cost = risk.ESTIMATED_ROUND_TRIP_COST
    if cut < 1.0:
        min_budget *= cut
        min_ceiling = min_ceiling * cut if min_ceiling is not None else min(min_budget, alloc * risk.RISK_PER_TRADE_PCT)
    if sleeve:
        cost = sig.cost
        lev = resmom.leverage_for(sig.dist, lev)
        min_budget = min(float(u["amount"]) * risk.RESMOM_MIN_CONTRACT_RISK, portfolio_budget) * learning_scale * execution_scale
        min_ceiling = min_budget
        if str(u.get("strategy")) == "auto1x":
            total_exposure_left = max(0.0, min(total_exposure_left, float(u["amount"]) - risk.gross_exposure_used(open_pos)
                                               - _finite_exposure(reserved_exposure)))
        open_notional = 0.0                            # bounded by the account's gross exposure above
    if strat.id == unlock.ID:
        lev = 1
        min_budget = min_ceiling = (min(float(u["amount"]) * unlock.MIN_CONTRACT_RISK, portfolio_budget)
                                    * learning_scale * execution_scale)
        min_exposure = total_exposure_left
    notional, why = risk.size_trade(alloc, price, sig.stop, trade_budget / alloc, lev, min_notional,
                                    open_notional, max_total_notional=total_exposure_left,
                                    min_contract_budget=min_budget, min_contract_ceiling=min_ceiling,
                                    min_contract_exposure=min_exposure, cost_fraction=cost)
    if why == "min_contract" and risk.trade_risk_amount(notional, price, sig.stop) > trade_budget:
        store.log(uid, "min_contract_round_up", f"{sig.inst}: budget {trade_budget:.2f} -> "
                  f"{risk.trade_risk_amount(notional, price, sig.stop):.2f} USDT (limit {min_budget:.2f})")
    if notional <= 0:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        store.log(uid, "skip_size", f"{sig.inst}: {why}")
        if sleeve:                                     # many small orders on a small account: logged, not pushed
            return False
        if live and why == "min_contract_too_risky":
            stop_risk = risk.trade_risk_amount(min_notional, price, sig.stop, COST)
            stop_pct = abs(price - sig.stop) / price * 100.0
            reason_text = t(
                L, "why_min_contract_too_risky",
                min_notional=f"{min_notional:.2f}",
                stop_risk=f"{stop_risk:.2f}",
                risk_budget=f"{max(trade_budget, min_budget):.2f}",
                stop_pct=f"{stop_pct:.2f}",
            )
        else:
            reason_text = t(L, "why_" + why)
        if strat.id not in risk.EXPANSION_METHODS:          # many small extra chances: logged, not pushed to the user
            await prefs.gated(store, notify, "trades")(uid, t(L, "skip_size", inst=sig.inst, why=reason_text))
        return False
    if sleeve:
        ok, gate = risk.resmom_order_allowed(resmom.allowed(store, sig.inst), lev, open_pos, sig.side)
    elif strat.id == unlock.ID:
        ok, gate = risk.unlock_order_allowed(lev, open_pos, unlock.MAX_POSITIONS)
    else:
        ok, gate = risk.order_allowed(sig.inst, lev, risk.open_count(open_pos, sig.strategy, is_auto(u)), has_stop_loss=True,
                                      strategy_id=sig.strategy, auto=is_auto(u))
    if not ok:
        store.log(uid, "gate_block", f"{sig.inst}: {gate}")
        return False
    contracts = None
    entry = price
    entry_order_id = None
    exchange_pos_id = None
    if live:
        contracts = okx.contracts_for(notional, price, info["ctVal"], info["lotSz"], info["minSz"])
        if contracts <= 0:
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_min_contract_too_big")))
            return False
        if any(p.get("instId") == sig.inst for p in await okx.open_positions(uid)):
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_existing")))
            return False
        if notional / lev > 0.95 * (await okx.usdt_balance(uid))["available"]:
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            await notify(uid, t(L, "skip_size", inst=sig.inst, why=t(L, "why_balance")))
            return False
        mode = await okx.pos_mode(uid)
        await okx.set_leverage(uid, sig.inst, lev, mode)
        # A stable client order ID makes an uncertain network response queryable and prevents duplicate submits.
        client_order_id = hashlib.sha256(
            f"{uid}:{sig.strategy}:{sig.inst}:{sig.bar_ts}".encode("utf-8")
        ).hexdigest()[:32]
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
        pending_data = {
            "cl_ord_id": client_order_id, "strategy": sig.strategy, "inst": sig.inst,
            "side": sig.side, "entry": price, "stop": sig.stop, "tp": sig.tp,
            "reason": sig.reason, "ct_val": info["ctVal"], "desired_contracts": contracts, "ord_id": None,
            "created_ts": int(time.time()),
            "created_ts_ms": int(time.time() * 1000),
        }
        maker_limit = 0.0
        if hasattr(okx, "place_maker_first"):
            snap = ws_feed.snapshot(sig.inst) or {}
            maker_limit = float(snap.get("bid" if sig.side == "long" else "ask") or 0.0)
            if maker_limit > 0:
                pending_data["maker_cl_ord_id"] = okx_client.maker_cl_ord_id(client_order_id)
        # Persist the deterministic order identity BEFORE the network request. A process
        # crash after OKX accepts the order can therefore be recovered on the next tick.
        store.meta_set(f"pending_order:{uid}", json.dumps(pending_data, separators=(",", ":")))
        store.meta_set(f"trade_halt:{uid}", f"{sig.inst}:order_submission_in_progress")
        store.log(uid, "order_submitting", f"{sig.inst} clOrdId={client_order_id}")
        # Capture a fresh executable-side quote immediately before the market order.
        # The last-trade fallback is logged but excluded from adaptive risk calibration.
        execution_reference, execution_reference_source = analytics.execution_reference(
            sig.side, price, ws_feed.snapshot(sig.inst),
        )
        order_snapshot: dict | None = None
        try:
            if maker_limit > 0 and str(execution_reference_source or "").startswith("top_of_book"):
                result = await okx.place_maker_first(uid, sig.inst, sig.side, contracts, maker_limit, sig.stop,
                                                     sig.tp, info["tickSz"], mode, cl_ord_id=client_order_id)
            else:
                result = await okx.place_market(uid, sig.inst, sig.side, contracts, sig.stop, sig.tp,
                                                info["tickSz"], mode, cl_ord_id=client_order_id)
        except Exception as exc:
            # The request may have reached OKX even when the client saw a timeout.
            # Read the deterministic client ID; never submit the order a second time.
            rejected = (exchanges.is_rejected(exc) or bool(_EXCHANGE_REJECTION.search(str(exc)))) and not okx_client.is_transient(exc)
            try:
                order_snapshot = await _lookup_entry_order(uid, pending_data)
                result = order_snapshot
                rejected = rejected and _order_missing(details=order_snapshot)
            except Exception as lookup_exc:
                if _is_auth_lost(lookup_exc):
                    raise
                rejected = rejected and _order_missing(lookup_exc)
                if rejected:
                    order_snapshot = result = {}
                else:
                    pending_data["request_error"] = str(exc)[:180]
                    pending_data["lookup_error"] = str(lookup_exc)[:180]
                    _save_pending_entry(store, uid, pending_data, "submit response and order lookup both failed")
                    await notify(uid, t(L, "order_uncertain", inst=sig.inst))
                    return False
            if rejected:
                _drop_unaccepted_order(store, uid, sig.inst, str(exc)[:200])
                await notify(uid, t(L, "order_error", inst=sig.inst))
                return False

        row = result[0] if isinstance(result, list) and result else (result if isinstance(result, dict) else {})
        entry_order_id = str(row.get("ordId") or "") or None
        pending_data["ord_id"] = entry_order_id
        order_lookup = {"ord_id": entry_order_id} if entry_order_id else {"cl_ord_id": pending_data["cl_ord_id"]}

        # A successful submit response is not proof that a market order is terminal.
        # Always verify the exchange's authoritative order state before creating a ledger row.
        if order_snapshot is None:
            try:
                order_snapshot = await okx.order_details(uid, sig.inst, **order_lookup)
            except Exception as exc:
                if _is_auth_lost(exc):
                    raise
                pending_data["readback_error"] = str(exc)[:180]
                _save_pending_entry(store, uid, pending_data, "order accepted but terminal state could not be confirmed")
                await notify(uid, t(L, "order_uncertain", inst=sig.inst))
                return False
        if not isinstance(order_snapshot, dict):
            _save_pending_entry(store, uid, pending_data, "order read-back returned an unexpected payload")
            await notify(uid, t(L, "order_uncertain", inst=sig.inst))
            return False

        entry_order_id = str(order_snapshot.get("ordId") or entry_order_id or "") or None
        pending_data["ord_id"] = entry_order_id
        state = str(order_snapshot.get("state") or "").lower()
        try:
            filled_contracts = float(order_snapshot.get("accFillSz") or 0.0)
        except (TypeError, ValueError):
            filled_contracts = 0.0

        active_states = {"live", "partially_filled", "partially-filled"}
        if state in active_states:
            # Stop the unfilled remainder from growing into exposure the bot has not
            # reconciled. A failed cancel is followed by a fresh read: it may have filled
            # concurrently, otherwise the durable pending marker keeps trading halted.
            try:
                await okx.cancel_order(uid, sig.inst, **order_lookup)
            except Exception as cancel_exc:
                if _is_auth_lost(cancel_exc):
                    raise
                log.warning("could not cancel active market order %s: %s", sig.inst, cancel_exc)
            try:
                order_snapshot = await okx.order_details(uid, sig.inst, **order_lookup)
            except Exception as exc:
                if _is_auth_lost(exc):
                    raise
                pending_data["cancel_readback_error"] = str(exc)[:180]
                _save_pending_entry(store, uid, pending_data, "active order cancellation could not be confirmed")
                await notify(uid, t(L, "order_uncertain", inst=sig.inst))
                return False
            if not isinstance(order_snapshot, dict):
                _save_pending_entry(store, uid, pending_data, "post-cancel order read-back returned an unexpected payload")
                await notify(uid, t(L, "order_uncertain", inst=sig.inst))
                return False
            entry_order_id = str(order_snapshot.get("ordId") or entry_order_id or "") or None
            pending_data["ord_id"] = entry_order_id
            state = str(order_snapshot.get("state") or "").lower()
            try:
                filled_contracts = float(order_snapshot.get("accFillSz") or 0.0)
            except (TypeError, ValueError):
                filled_contracts = 0.0
            if state in active_states:
                _save_pending_entry(store, uid, pending_data, f"order remains active after cancel request ({state})")
                await notify(uid, t(L, "order_uncertain", inst=sig.inst))
                return False

        rejected_states = {"canceled", "cancelled", "rejected", "mmp_canceled", "order_failed"}
        if state in rejected_states:
            if filled_contracts <= 0:
                store.meta_delete(f"pending_order:{uid}")
                _refresh_trade_halt(store, uid)
                store.log(uid, "order_reconciled_rejected", f"{sig.inst}: {state}")
                await notify(uid, t(L, "order_error", inst=sig.inst))
                return False
            # A terminal cancellation can still contain real partial exposure.
            # Recover only the exact cumulative fill matched by the exchange position.
            _save_pending_entry(store, uid, pending_data, f"order terminal with partial fill ({state})")
            recovered = await _recover_pending_entry(store, notify, u, details=order_snapshot)
            if not recovered and "pending_position_size_mismatch" not in str(store.meta_get(f"trade_halt:{uid}") or ""):
                await notify(uid, t(L, "order_uncertain", inst=sig.inst))
            return recovered

        if state != "filled" or filled_contracts <= 0:
            _save_pending_entry(store, uid, pending_data, f"order terminal state/fill not confirmed ({state or 'unknown'})")
            await notify(uid, t(L, "order_uncertain", inst=sig.inst))
            return False
        if filled_contracts > contracts * 1.005:
            _save_pending_entry(store, uid, pending_data, "OKX cumulative fill exceeds the submitted contract quantity")
            await notify(uid, t(L, "position_size_mismatch", inst=sig.inst))
            return False

        exchange_rows = await okx.open_positions(uid)
        matches = [p for p in exchange_rows if _exchange_matches_managed(
            p, {"inst": sig.inst, "side": sig.side})]
        if len(matches) != 1:
            _save_pending_entry(store, uid, pending_data, "filled order but exchange position read-back is missing or ambiguous")
            await notify(uid, t(L, "order_uncertain", inst=sig.inst))
            return False
        exchange_pos = matches[0]
        entry = float(exchange_pos.get("avgPx") or price)
        exchange_pos_id = str(exchange_pos.get("posId") or "") or None
        actual_contracts = abs(float(exchange_pos.get("pos") or 0.0))
        fill_tolerance = max(filled_contracts * 0.005, 1e-8)
        if actual_contracts <= 0 or abs(actual_contracts - filled_contracts) > fill_tolerance:
            _save_pending_entry(store, uid, pending_data, "exchange position size does not match the terminal order fill")
            await notify(uid, t(L, "position_size_mismatch", inst=sig.inst))
            return False
        contracts = actual_contracts
        notional = contracts * info["ctVal"] * entry
    else:
        store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
    pos_id = store.add_position(uid, strategy=sig.strategy, inst=sig.inst, side=sig.side, mode="live" if live else "paper",
                                notional=notional, contracts=contracts, entry=entry, stop=sig.stop, tp=sig.tp,
                                reason=sig.reason, entry_order_id=entry_order_id, exchange_pos_id=exchange_pos_id)
    if live:
        store.meta_delete(f"pending_order:{uid}")
        _refresh_trade_halt(store, uid)
        slip = analytics.slippage_bps(sig.side, execution_reference, entry) if execution_reference is not None else None
        last_trade_slip = analytics.slippage_bps(sig.side, price, entry)
        if slip is not None:
            store.log(
                uid, "execution",
                f"{sig.inst} signal={sig.entry:g} last={price:g} fill={entry:g} "
                f"reference={execution_reference_source}:{execution_reference:g} slippage={slip:.1f}bps",
            )
            try:
                store.record_research_snapshot(
                    now_ms, "execution_quality", sig.inst,
                    f"{uid % 9973}:{int(sig.bar_ts)}:{sig.strategy}",
                    {
                        "slippage_bps": slip,
                        "reference_source": execution_reference_source,
                        "reference_price": execution_reference,
                        "last_price": price,
                        "vs_last_price_bps": last_trade_slip,
                        "vs_signal_bps": analytics.slippage_bps(sig.side, sig.entry, entry),
                    },
                )
            except Exception:
                log.warning("execution snapshot write failed for %s", sig.inst)
    store.log(uid, "opened", f"#{pos_id} {sig.inst} {sig.side} notional={notional:.2f}")
    await prefs.gated(store, notify, "trades")(uid, t(L, "opened", mode=t(L, "mode_live" if live else "mode_paper"), side=t(L, "side_" + sig.side), inst=labels.coin(sig.inst),
                        notional=f"{notional:.2f}", entry=f"{entry:g}", stop=f"{sig.stop:g}", reason=labels.reason(L, sig.reason)))
    return True


def standalone_entry_blocker(store, strategy_id: str, decision, now_ms: int) -> str | None:
    """Apply the same market/research gates to direct strategy selection as Auto.

    Auto already applies these conditions in regime.choose(). Without this guard,
    direct selection could bypass the 4H promotion gate, bearish-only Grid rule,
    Meme regime filter, or Patient spot eligibility.
    """
    state = str(getattr(decision, "market_state", "unknown") or "unknown")
    if strategy_id == "momentum4h":
        return None if strategy_governor.is_active(store, int(now_ms)) else "momentum4h_not_promoted"
    if strategy_id == "grid" and state != "downtrend":
        return "grid_requires_confirmed_downtrend"
    if strategy_id == "lottery":
        above = getattr(decision, "btc_above_ema50", None)
        if state not in ("uptrend", "transition") or above is not True:
            return "meme_requires_bullish_regime"
    if strategy_id == "patient":
        try:
            confidence = float(getattr(decision, "confidence_pct", 0.0) or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        if state not in ("uptrend", "sideways") or confidence < 35.0:
            return "patient_requires_eligible_regime"
    return None


async def _notify_standalone_gate(store, notify: Notify, uid: int, lang: str,
                                  strategy_id: str, reason: str, now_ms: int) -> None:
    day = int(_today(int(now_ms)).replace("-", ""))
    key = f"standalone_gate:{strategy_id}:{reason}"
    if store.seen(uid, key, "-", day):
        return
    store.mark_seen(uid, key, "-", day)
    store.log(uid, "standalone_entry_block", f"{strategy_id}: {reason}")
    messages = {
        "momentum4h_not_promoted": (
            "تم إيقاف الدخول المباشر لاستراتيجية Pro 4H حتى تجتاز بوابة الترقية التاريخية والاختبار الورقي.",
            "Direct Pro 4H entries are disabled until the strategy passes historical promotion and forward-paper gates.",
        ),
        "grid_requires_confirmed_downtrend": (
            "الشبكة القصيرة لا تفتح صفقات إلا في اتجاه هابط مؤكد لـ BTC.",
            "Short Grid only opens in a confirmed BTC downtrend.",
        ),
        "meme_requires_bullish_regime": (
            "اختراق الميم متوقف خارج الاتجاه الصاعد أو المرحلة الانتقالية المؤهلة فوق EMA50.",
            "Meme breakout is blocked outside an eligible uptrend/transition above BTC EMA50.",
        ),
        "patient_requires_eligible_regime": (
            "الشراء الصبور متوقف حتى يكون BTC في اتجاه صاعد أو سوق عرضي بدرجة توافق لا تقل عن 35.",
            "Patient spot buying is paused until BTC is uptrending or sideways with confidence of at least 35/100.",
        ),
    }
    ar, en = messages.get(reason, ("تم منع الدخول بسبب بوابة الاستراتيجية.", "Entry blocked by the strategy governance gate."))
    await notify(uid, ar if lang == "ar" else en)


async def _entry_risk_gate(store, md, notify: Notify, u: dict,
                           ledger: str, now_ms: int) -> tuple[bool, str]:
    """Account loss limits for Patient buys and signal-card taps, without selling any existing spot lot.

    Patient is target-only by design. The 5% daily cap suspends new buys. At the
    15% peak drawdown threshold, the bot closes any managed perpetual exposure,
    pauses new entries, and leaves Patient spot lots and their target-limit sells intact.
    """
    uid, L = int(u["tg_id"]), u["lang"]
    alloc = float(u.get("amount") or 0.0)
    today = _today(int(now_ms))
    equity, _ = await _equity(store, md, uid, alloc, ledger)
    current = _sync_baseline(store, store.user(uid), ledger, equity, alloc, today)
    if current.get("day_ts") != today:
        store.set(uid, day_ts=today, day_start_equity=equity)
        current["day_ts"], current["day_start_equity"] = today, equity

    peak = max(float(current.get("peak_equity") or alloc), equity)
    store.set(uid, peak_equity=peak)

    if risk.kill_switch(peak, equity):
        # Close only positions in the perpetual positions ledger. Patient spot lots
        # live in a separate journal and must keep their existing profit-limit sells.
        await _kill_positions(store, md, notify, store.user(uid), ledger)
        store.set(uid, paused=1)
        store.log(uid, "kill_switch", f"equity={equity:.2f} peak={peak:.2f}; Patient spot lots retained")
        await notify(uid, t(L, "kill_switch"))
        return False, "kill_switch"

    if risk.daily_loss_exceeded(float(current.get("day_start_equity") or equity), equity, alloc):
        day_key = int(today.replace("-", ""))
        if not store.seen(uid, "daycap", "-", day_key):
            store.mark_seen(uid, "daycap", "-", day_key)
            store.log(uid, "daily_cap", f"equity={equity:.2f}; new entries blocked; existing positions retained")
            await notify(uid, t(L, "daily_cap"))
        return False, "daily_cap"

    return True, "ok"


async def process_user(store, md, notify: Notify, u: dict, sigs: dict, decision, now_ms: int) -> None:
    # The active-user list is a tick snapshot. Refresh it here so an amount/mode/pause
    # change made while the market scan was running is respected before sizing new orders.
    uid = int(u["tg_id"])
    u = store.user(uid)
    L, alloc = u["lang"], float(u["amount"] or 0.0)
    live = u["mode"] == "live"
    if live and not (config.live_allowed(uid) and u["connected"]):
        store.set(uid, mode="paper")
        store.log(uid, "live_blocked")
        await notify(uid, t(L, "live_blocked"))
        live = False

    if store.meta_get(f"pending_order:{uid}") and u.get("connected"):
        await _recover_pending_entry(store, notify, u)
    await manage_positions(store, md, notify, u, live)
    # Patient spot lots live in independent paper/live ledgers; keep managing them
    # even if the user switches the selected mode or strategy after opening a lot.
    for patient_ledger in ("paper", "live"):
        if patient.has_lots(store, uid, patient_ledger):
            await patient.settle(store, md, notify, u, patient_ledger == "live", now_ms)

    # Capital or pause settings may have changed during the exchange reconciliation await.
    # Use the latest amount for portfolio sizing and never place a new order after a pause/re-consent.
    u = store.user(uid)
    L, alloc = u["lang"], float(u["amount"] or 0.0)
    live = u["mode"] == "live" and config.live_allowed(uid) and bool(u["connected"])
    if u.get("paused") or u.get("consent_ver") != config.DISCLAIMER_VERSION or alloc <= 0 or not u.get("strategy"):
        return

    if not live and not config.DEMO_ENABLED:                # not activated (or the link is gone): nothing new is opened
        await _guard_background_live(store, md, notify, u, alloc, _today(now_ms))   # real positions stay protected
        if not store.seen(uid, "activate_needed", "-", 0):
            store.mark_seen(uid, "activate_needed", "-", 0)
            await notify(uid, t(L, "activate_needed"))
        return

    if not exchanges.supports(uid, str(u["strategy"])):
        if not store.seen(uid, "not_on_exchange", str(u["strategy"]), 0):
            store.mark_seen(uid, "not_on_exchange", str(u["strategy"]), 0)
            await notify(uid, t(L, "method_okx_only"))
        return

    if u["strategy"] == "patient":
        # Existing lots were settled above. New standalone purchases must use the
        # same BTC-regime eligibility as the Auto Patient sleeve.
        # The loss limits are checked first: they also watch perpetual positions left from another method,
        # so they must run even when no new spot buy is eligible.
        patient_ledger = "live" if live else "paper"
        if not live:
            await _guard_background_live(store, md, notify, u, alloc, _today(now_ms))
            if store.user(uid)["paused"]:
                return
        allowed, _ = await _entry_risk_gate(store, md, notify, u, patient_ledger, now_ms)
        if not allowed:
            return
        gate = standalone_entry_blocker(store, "patient", decision, now_ms)
        if gate:
            await _notify_standalone_gate(store, notify, uid, L, "patient", gate, now_ms)
            return
        if store.meta_get(f"trade_halt:{uid}") or config.NEW_ENTRIES_PAUSED:
            return
        if plan.locked(store, uid, live):                   # open lots were settled above; only new buys are paid
            day = int(now_ms // 86_400_000)
            if not store.seen(uid, "plan_locked", "", day):
                store.mark_seen(uid, "plan_locked", "", day)
                await notify(uid, t(L, "plan_locked_entries"))
            return
        patient_scale = trade_learning.strategy_risk_scale(
            store, uid, patient_ledger, "patient", now_ms,
        )
        await patient.buy_step(
            store, md, notify, u, live, now_ms,
            allocation_amount=alloc * patient_scale,
        )
        return

    ledger = "live" if live else "paper"
    today = _today(now_ms)
    if not live:
        await _guard_background_live(store, md, notify, u, alloc, today)
        if store.user(uid)["paused"]:
            return
    equity, realized = await _equity(store, md, uid, alloc, ledger)
    u = _sync_baseline(store, u, ledger, equity, alloc, today)
    if u.get("day_ts") != today:
        store.set(uid, day_ts=today, day_start_equity=equity)
        u["day_ts"], u["day_start_equity"] = today, equity
    peak = max(u.get("peak_equity") or alloc, equity)
    store.set(uid, peak_equity=peak)

    if risk.kill_switch(peak, equity):                    # -15% from peak: close this ledger's positions and stop
        await _kill_positions(store, md, notify, u, ledger)
        store.set(uid, paused=1)
        store.log(uid, "kill_switch", f"equity={equity:.2f} peak={peak:.2f}")
        await notify(uid, t(L, "kill_switch"))
        return

    if risk.daily_loss_exceeded(u.get("day_start_equity") or equity, equity, alloc):
        if not store.seen(uid, "daycap", "-", int(today.replace("-", ""))):
            store.mark_seen(uid, "daycap", "-", int(today.replace("-", "")))
            await notify(uid, t(L, "daily_cap"))
        return

    # An order with an unknown outcome blocks new entries until reconciled. Checked after the kill switch and the daily cap,
    # so those keep protecting open positions meanwhile.
    if store.meta_get(f"trade_halt:{uid}"):
        _refresh_trade_halt(store, uid)
    halt = store.meta_get(f"trade_halt:{uid}")
    since_key = f"trade_halt_since:{uid}"
    if halt:
        since = _meta_float(store, since_key)
        if not since:
            since = now_ms / 1000
            store.meta_set(since_key, since)
            store.log(uid, "trading_halted", str(halt))
        day = int(today.replace("-", ""))
        if now_ms / 1000 - since >= HALT_NOTICE_AFTER_S and not store.seen(uid, "halt_notice", "-", day):
            store.mark_seen(uid, "halt_notice", "-", day)
            await notify(uid, t(L, "halt_notice", inst=str(halt).partition(":")[0]))
        return
    if store.meta_get(since_key):
        store.meta_delete(since_key)
        store.log(uid, "trading_resumed")

    # Existing positions were managed and risk limits checked above. Do not create new exposure during owner maintenance.
    if config.NEW_ENTRIES_PAUSED:
        pause_day = int(today.replace("-", ""))
        if not store.seen(uid, "owner_entry_pause", "-", pause_day):
            store.mark_seen(uid, "owner_entry_pause", "-", pause_day)
            store.log(uid, "owner_entry_pause", "existing positions remain under management")
            await notify(uid, t(L, "owner_entry_pause"))
        return

    if u["strategy"] == "manual":
        return                  # manual mode: the bot manages what is open; only the user opens (from a signal card)

    open_pos = _ledger_positions(store, uid, live)
    smart = u["strategy"] == "auto_smart"
    if smart:
        u = {**u, "strategy": smart_mode(decision)}        # decides new entries only; open positions keep their own stops
    if is_auto(u):
        decision = await auto_decision_for_account(store, md, decision, sigs, u, open_pos, live, now_ms)
    strat_ids = decision.strategies if is_auto(u) else [u["strategy"]]
    if is_auto(u):
        strat_ids = _auto_signal_order(strat_ids, sigs, store, uid)
        if smart:
            lev_on = u["strategy"] == "auto"
            decision.why_ar += " اختار البوت الآن: " + ("برافعة (اتجاه واضح)." if lev_on else "بلا رافعة (الاتجاه غير واضح).")
            decision.why_en += " The bot chose: " + ("leveraged (clear trend)." if lev_on else "no leverage (trend not clear).")
        level = auto_risk_level(store, uid, "live" if live else "paper", alloc, decision)
        if plan.locked(store, uid, live):
            level = 1.0                                     # the automatic raise is part of the paid plan
        decision.why_ar += f" مستوى المخاطرة: ×{level:g}."
        decision.why_en += f" Risk level: x{level:g}."
        if _resmom_on(uid):
            decision.why_ar += resmom.NOTE[0]
            decision.why_en += resmom.NOTE[1]
        if exchanges.of(uid) == exchanges.DEFAULT:
            watch_ar, watch_en = unlock.note(unlock.book(store))
            decision.why_ar += watch_ar
            decision.why_en += watch_en
        decision_text = decision.why_ar + "|||" + decision.why_en
        if decision_text != u.get("last_decision"):
            store.set(uid, last_decision=decision_text)
            try:
                store.record_research_snapshot(
                    now_ms, "auto_allocation", "",
                    f"{_today(now_ms)}:{getattr(decision, 'market_state', 'unknown')}:{decision_text[-80:]}",
                    {"strategies": list(decision.strategies),
                     "weights": dict(getattr(decision, "weights", {}) or {}),
                     "market_state": getattr(decision, "market_state", "unknown"),
                     "risk_scale": float(getattr(decision, "risk_scale", 0.0)),
                     "btc_bias": getattr(decision, "btc_bias", None)},
                )
            except Exception:
                log.warning("Auto research snapshot write failed for user %s", uid)
    paid_locked = plan.locked(store, uid, live)
    if paid_locked and (smart or u["strategy"] in plan.PAID_METHODS):
        day = int(now_ms // 86_400_000)
        if not store.seen(uid, "plan_locked", "", day):
            store.mark_seen(uid, "plan_locked", "", day)
            await notify(uid, t(L, "plan_locked_entries"))
        return
    if getattr(decision, "market_state", "unknown") == "unknown":
        store.log(uid, "market_data_block", "BTC daily regime is unknown; no new entries")
        return
    if not is_auto(u):
        gate = standalone_entry_blocker(store, str(u["strategy"]), decision, now_ms)
        if gate:
            await _notify_standalone_gate(store, notify, uid, L, str(u["strategy"]), gate, now_ms)
            return
    open_pos = _ledger_positions(store, uid, live)
    weights = getattr(decision, "weights", None) or {}
    patient_ledger = "live" if live else "paper"
    patient_state = patient.load(store, uid, patient_ledger)
    if is_auto(u):
        patient_share = float(weights.get("patient", 0.0) or 0.0)
        if patient_share > 0 and exchanges.supports(uid, "patient"):
            # Patient's internal 50% deployment cap is applied to a sleeve-sized base:
            # 0.5 * effective_amount == account_amount * patient_share.
            patient_budget_base = alloc * patient_share / patient.MAX_DEPLOY_FRAC
            await patient.buy_step(
                store, md, notify, u, live, now_ms,
                allocation_amount=patient_budget_base,
            )
            patient_state = patient.load(store, uid, patient_ledger)
        grid_share = float(weights.get("spotgrid", 0.0) or 0.0)
        if grid_share > 0 and exchanges.supports(uid, "patient"):
            # a small account still gets one lot, never more than the grid's full share of the amount
            grid_budget = min(max(alloc * grid_share, patient.MIN_LOT_USDT), alloc * regime.BASE_WEIGHT["spotgrid"])
            await patient.grid_step(store, md, notify, u, live, now_ms, grid_budget)
            patient_state = patient.load(store, uid, patient_ledger)
    # Spot capital already tied up in Patient counts against the shared gross-exposure ceiling.
    patient_exposure = patient.deployed(patient_state)
    # Reserve/fill the dedicated residual-momentum sleeve first. The remaining methods then compete
    # for the residual shared portfolio budget; otherwise a busy method can consume resmom's 1.2% sleeve.
    if is_auto(u) and not paid_locked and _resmom_on(uid):
        await _open_resmom(store, md, notify, u, live, open_pos, patient_exposure, now_ms)
        open_pos = _ledger_positions(store, uid, live)
    if is_auto(u) and not paid_locked and exchanges.of(uid) == exchanges.DEFAULT:
        await _open_unlock(store, md, notify, u, live, open_pos, patient_exposure, now_ms)
        open_pos = _ledger_positions(store, uid, live)
    if is_auto(u) and weights:
        active = {p["strategy"] for p in open_pos if p["strategy"] in regime.BASE_WEIGHT}
        for sid in strat_ids:
            strat = REGISTRY.get(sid)
            if strat and any(not store.seen(uid, s.strategy, s.inst, s.bar_ts)
                             and regime.bias_allows(strat, s.side, decision.btc_bias) for s in sigs.get(sid, [])):
                active.add(sid)
        weights = regime.idle_boost(weights, active)
    for sid in strat_ids:
        strat = REGISTRY.get(sid)
        if not strat or (paid_locked and sid in plan.PAID_SLEEVES):
            continue                                        # not marked as seen: subscribing picks a fresh signal up
        share = weights.get(sid) if is_auto(u) else None
        if is_auto(u) and sid in risk.EXPANSION_METHODS:
            share = 1.0                                     # sized by risk.AUTO_FIXED_RISK on the whole account
        if is_auto(u) and not share:
            continue
        for sig in sigs.get(sid, []):
            if store.seen(uid, sig.strategy, sig.inst, sig.bar_ts):
                continue
            if not regime.bias_allows(strat, sig.side, decision.btc_bias):   # trade with the BTC daily regime, never against it
                if decision.btc_bias is not None:
                    store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)   # judged once, like the backtest
                continue
            if is_auto(u) and regime.long_guard_blocks(sid, sig.side, decision.btc_bias):
                store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
                store.log(uid, "skip_entry", f"{sig.inst}: {sid} buy skipped, BTC is in a downtrend")
                continue
            if any(p["inst"] == sig.inst for p in open_pos):
                _log_once_per_bar(store, uid, "skip_inst_busy", sig.inst, int(sig.bar_ts), "skip_entry",
                                  f"{sig.inst}: {sid} signal skipped, instrument already has an open position")
                continue
            if len([p for p in open_pos if p["strategy"] == sid]) >= strat.max_positions:
                _log_once_per_bar(store, uid, "skip_max_positions", sig.inst, int(sig.bar_ts), "skip_entry",
                                  f"{sig.inst}: {sid} signal skipped, strategy already holds its maximum positions")
                continue
            if (is_auto(u) and sid in risk.SIGNAL_METHODS
                    and sum(1 for p in open_pos if p["side"] == sig.side and p["strategy"] in risk.SIGNAL_METHODS)
                    >= risk.MAX_SAME_SIDE_POSITIONS):
                _log_once_per_bar(store, uid, "skip_same_side", sig.inst, int(sig.bar_ts), "skip_entry",
                                  f"{sig.inst}: {sid} signal skipped, already {risk.MAX_SAME_SIDE_POSITIONS} {sig.side} positions")
                continue
            try:
                opened = await _open(
                    store, md, notify, u, strat, sig, live, open_pos, share,
                    getattr(decision, "risk_scale", 1.0),
                    reserved_exposure=patient_exposure,
                    apply_learning=(not is_auto(u)),
                    level=((level if sid in risk.AUTO_RAISED_STRATEGIES else 1.0) if is_auto(u) else user_level(u)),
                )
            except Exception as exc:                        # one instrument OKX refuses must not block the others
                if _is_auth_lost(exc):
                    raise
                err = _fmt_err(exc)
                log.warning("open %s %s failed for %s: %s", sid, sig.inst, uid, err)
                _log_once_per_bar(store, uid, "open_error", sig.inst, int(sig.bar_ts), "open_error", f"{sig.inst}: {err}")
                continue
            if opened:
                open_pos = _ledger_positions(store, uid, live)

async def _open_unlock(store, md, notify: Notify, u: dict, live: bool, open_pos: list[dict],
                       reserved: float, now_ms: int) -> None:
    """Today's pre-unlock shorts. Empty until the paper results pass; every account gate has already run."""
    uid = int(u["tg_id"])
    for sig in unlock.signals(unlock.book(store), now_ms):
        if store.seen(uid, sig.strategy, sig.inst, sig.bar_ts) or store.meta_get(f"trade_halt:{uid}"):
            continue
        if any(p["inst"] == sig.inst for p in open_pos):
            continue
        try:
            opened = await _open(store, md, notify, u, unlock.STRATEGY, sig, live, open_pos, None, 1.0,
                                 reserved_exposure=reserved)
        except Exception as exc:
            if _is_auth_lost(exc):
                raise
            err = _fmt_err(exc)
            log.warning("open %s %s failed for %s: %s", unlock.ID, sig.inst, uid, err)
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            _log_once_per_bar(store, uid, "open_error", sig.inst, int(sig.bar_ts), "open_error", f"{sig.inst}: {err}")
            continue
        if opened:
            open_pos = _ledger_positions(store, uid, live)


def _resmom_on(uid: int) -> bool:
    """Permanent live Auto sleeve by owner decision Dec 30 2026; its universe is OKX's."""
    return strategy_governor.owner_exempt(resmom.ID) and exchanges.of(uid) == exchanges.DEFAULT


async def _open_resmom(store, md, notify: Notify, u: dict, live: bool, open_pos: list[dict],
                       reserved: float, now_ms: int) -> None:
    """Fill this week's residual momentum targets before other perps use the shared risk budget."""
    uid, amount = int(u["tg_id"]), float(u["amount"])
    todo = [s for s in resmom.signals(resmom.book(store), now_ms) if not store.seen(uid, s.strategy, s.inst, s.bar_ts)]
    if not todo:
        return
    today = now_ms // DAY_MS
    closed_today = {p["inst"] for p in store.closed_positions(uid, 50, mode="live" if live else "paper")
                    if (p.get("exit_ts") or 0) // DAY_MS >= today}
    for sig in todo:
        if store.meta_get(f"trade_halt:{uid}") or risk.resmom_room(amount, open_pos) <= 0:
            return
        if sig.inst in closed_today or any(p["inst"] == sig.inst for p in open_pos):
            continue                                   # re-entry waits for the next day; one position per coin
        if not risk.resmom_order_allowed(True, 1, open_pos, sig.side)[0]:
            continue
        why = await resmom.entry_gate(md, sig, amount * risk.RESMOM_RISK / sig.dist)
        if why:
            if why != "waiting":
                _log_once_per_bar(store, uid, "resmom_gate", sig.inst, int(sig.bar_ts), "skip_entry", f"{sig.inst}: {why}")
            continue
        try:
            opened = await _open(store, md, notify, u, resmom.STRATEGY, sig, live, open_pos, None, 1.0,
                                 reserved_exposure=reserved, apply_learning=True)
        except Exception as exc:
            if _is_auth_lost(exc):
                raise
            err = _fmt_err(exc)
            log.warning("open %s %s failed for %s: %s", resmom.ID, sig.inst, uid, err)
            store.mark_seen(uid, sig.strategy, sig.inst, sig.bar_ts)
            _log_once_per_bar(store, uid, "open_error", sig.inst, int(sig.bar_ts), "open_error", f"{sig.inst}: {err}")
            continue
        if opened:
            open_pos = _ledger_positions(store, uid, live)


async def manage_card_trades(store, md, notify: Notify, skip_ids: set) -> None:
    """Keep card/manual positions and pending exchange orders reconciled even for paused users."""
    candidates = {u["tg_id"]: u for u in store.users_with_open_positions(config.DISCLAIMER_VERSION)}
    candidates.update({u["tg_id"]: u for u in store.users_with_pending_orders(config.DISCLAIMER_VERSION)})
    for uid, u in candidates.items():
        if uid in skip_ids:
            continue
        try:
            if store.meta_get(f"pending_order:{uid}") and u.get("connected"):
                await _recover_pending_entry(store, notify, u)
            positions = store.open_positions(uid)
            if not positions:
                continue
            has_live = any(p.get("mode") == "live" for p in positions)
            live = has_live and bool(u["connected"])
            await manage_positions(store, md, notify, u, live)
            pending_kill = store.meta_get(f"kill_pending:{uid}")
            if pending_kill:
                if store.user(uid)["paused"]:
                    await _kill_positions(store, md, notify, store.user(uid), str(pending_kill))
                else:
                    store.meta_delete(f"kill_pending:{uid}")          # the user resumed: their call now
        except Exception as exc:
            if _is_auth_lost(exc):
                await _relink_notice(store, notify, u)
            else:
                log.exception("card/pending-order management failed for %s", uid)


async def settle_idle_patient(store, md, notify: Notify, skip_ids: set, now_ms: int) -> None:
    """Follow Patient sells of users the main loop skipped (paused): a filled or user-requested sell must still be booked."""
    for uid in store.patient_users():
        u = store.user(uid)
        if uid in skip_ids or not u.get("connected") or not patient.has_lots(store, uid, "live"):
            continue
        try:
            await patient.settle(store, md, notify, u, True, now_ms)
        except Exception as exc:
            if _is_auth_lost(exc):
                await _relink_notice(store, notify, u)
            else:
                log.warning("patient settle for %s failed: %s", uid, exc)


class _CardStrategy:
    id = "manual"
    risk_per_trade = 0.01       # tapping a card risks at most 1% of the user's amount
    max_leverage = 3.0


async def open_from_card(store, md, notify: Notify, uid: int, inst: str, side: str, seen_price: float, atr_pct: float,
                         now: float | None = None) -> str:
    """Execute a card tap with the same gates as automatic trades. Returns a short status code for the UI."""
    u = store.user(uid)
    if not u["amount"]:
        return "need_amount"
    if config.NEW_ENTRIES_PAUSED:
        return "paused"
    if u.get("strategy") != "manual":
        return "auto_mode"                               # in the automatic modes the bot decides; cards are a manual-mode tool
    live = u["mode"] == "live"
    if live and not (config.live_allowed(uid) and u["connected"]):
        store.set(uid, mode="paper")
        live = False
        await notify(uid, t(u["lang"], "live_blocked"))
    if not live and not config.DEMO_ENABLED:
        await notify(uid, t(u["lang"], "activate_needed"))
        return "blocked"
    if store.meta_get(f"pending_order:{uid}") or store.meta_get(f"trade_halt:{uid}"):
        return "blocked"                                 # an order with an unknown outcome: a second one would lose track of it
    now_ms = int((now or time.time()) * 1000)
    allowed, _ = await _entry_risk_gate(store, md, notify, u, "live" if live else "paper", now_ms)
    if not allowed:
        return "blocked"
    price = await md.last_price(inst)
    if abs(price / seen_price - 1) > 0.004:
        return "stale"                                   # the card is older than the move: refuse instead of chasing
    open_pos = _ledger_positions(store, uid, live)
    if any(p["inst"] == inst for p in open_pos):
        return "already_open"
    stop, tp = signals_feed.trade_levels(price, atr_pct, side)
    sig = Signal("manual", inst, side, price, stop, tp, "signal card", int((now or time.time()) * 1000))
    patient_state = patient.load(store, uid, "live" if live else "paper")
    patient_exposure = patient.deployed(patient_state)
    ok = await _open(
        store, md, notify, u, _CardStrategy(), sig, live, open_pos,
        reserved_exposure=patient_exposure, level=user_level(u),
    )
    return "ok" if ok else "blocked"


async def feed_tick(store, send, md=marketdata, now: float | None = None) -> int:
    """Push at most one strong card per user every 3 hours and 5 a day (UTC quiet hours 22:00-05:00). `send(uid, card, index)`."""
    now = now or time.time()
    hour = datetime.fromtimestamp(now, tz=timezone.utc).hour
    if hour >= 22 or hour < 5:
        return 0
    cards = await signals_feed.scan(md, now)
    if not cards:
        return 0
    today, sent = _today(int(now * 1000)), 0
    for u in store.feed_users(config.DISCLAIMER_VERSION):
        uid = u["tg_id"]
        count = (u.get("feed_count") or 0) if u.get("feed_day") == today else 0
        if prefs.muted(store, uid, "signals") or count >= 5 or now - (u.get("feed_last_ts") or 0) < 3 * 3600:
            continue
        idx = next((i for i, c in enumerate(cards) if c.inst != u.get("feed_last_inst")), None)
        if idx is None:
            continue
        try:
            await send(uid, cards[idx], idx)
        except Exception:
            log.warning("feed send to %s failed", uid)
            continue
        store.set(uid, feed_last_ts=int(now), feed_day=today, feed_count=count + 1, feed_last_inst=cards[idx].inst)
        sent += 1
    return sent


# ---------------------------------------------------------------- independent forward-paper observer
_FORWARD_PAPER_TASK = None


def schedule_forward_paper(store, md, now_ms: int, sigs: dict | None = None, decision=None) -> None:
    """Run isolated virtual portfolios every five minutes without blocking live position management."""
    global _FORWARD_PAPER_TASK
    if _FORWARD_PAPER_TASK is not None and not _FORWARD_PAPER_TASK.done():
        return
    if not forward_paper.is_due(store, now_ms):
        return

    async def run_observer():
        try:
            local_sigs, local_decision = sigs, decision
            if local_sigs is None or local_decision is None:
                local_sigs = await gather_signals(md, now_ms, store)
                try:
                    btc_rows = await md.candles("BTC-USDT-SWAP", "1D", HISTORY)
                except Exception:
                    btc_rows = []
                local_decision = regime.choose(
                    btc_rows,
                    len(local_sigs.get("trend", [])),
                    len(local_sigs.get("lottery", [])),
                    len(local_sigs.get("copy", [])),
                    len(local_sigs.get("grid", [])),
                    breakout_signals=len(local_sigs.get("breakout4h", [])),
                    breakout_fast_signals=len(local_sigs.get("breakout_fast", [])),
                    deepdip_signals=len(local_sigs.get("deepdip", [])),
                    wgrid_signals=len(local_sigs.get("wgrid", [])),
                    volume_signals=len(local_sigs.get("volume4h", [])),
                    breakout_alt_signals=len(local_sigs.get("breakout_alt", [])),
                    momentum_x_signals=len(local_sigs.get("momentum_x", [])),
                    trend_x_signals=len(local_sigs.get("trend_x", [])),
                )
                local_decision.btc_bias = regime.btc_bias(btc_rows)
                record_auto_decision(store, local_decision, local_sigs, now_ms)
            await forward_paper.update(store, md, local_sigs, local_decision, now_ms)
        except Exception:
            log.exception("forward-paper observer failed")

    try:
        _FORWARD_PAPER_TASK = asyncio.create_task(run_observer())
    except RuntimeError:
        log.warning("forward-paper observer could not start outside an event loop")


async def await_forward_paper() -> None:
    """Let one-shot schedulers flush both non-blocking research observers before exit."""
    pending = (
        ("forward-paper", _FORWARD_PAPER_TASK),
        ("market-research", _RESEARCH_SNAPSHOT_TASK),
    )
    for name, task in pending:
        if task is None:
            continue
        try:
            await task
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("%s observer failed during one-shot flush", name)


# ---------------------------------------------------------------- public entry points
RELINK_EVERY = 24 * 3600         # a lost OKX login is announced once per episode, with a reminder at most once a day
OUTAGE_NOTICE_AFTER = 15 * 60     # a temporary OKX/network outage is mentioned once only if it lasts this long


def _meta_float(store, key: str) -> float:
    try:
        return float(store.meta_get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0.0


async def _relink_notice(store, notify: Notify, u: dict) -> None:
    """The user's OKX login can no longer be read: the bot cannot see, manage or close their live positions until they relink.
    The announcement is remembered in SQLite, so a restart or redeploy of the bot never repeats it minutes later."""
    uid = u["tg_id"]
    key = f"relink_notice_ts:{uid}"
    if time.time() - _meta_float(store, key) < RELINK_EVERY:
        return
    store.meta_set(key, int(time.time()))
    store.meta_set(f"relink_open:{uid}", "1")
    store.log(uid, "login_lost")
    await notify(uid, t(u["lang"], "relink_needed"))


async def _connection_followup(store, notify: Notify, u: dict) -> None:
    """After a user's tick: mention a long temporary outage once, and confirm recovery once the connection is back."""
    uid = int(u["tg_id"])
    if not u.get("connected"):
        return
    h = okx_client.health(uid)
    kind = h.get("kind")
    if kind == "transient":
        since = h.get("transient_since") or time.time()
        if time.time() - since >= OUTAGE_NOTICE_AFTER and not store.meta_get(f"outage_notice:{uid}"):
            store.meta_set(f"outage_notice:{uid}", "1")
            store.log(uid, "okx_unreachable", "temporary connection problem; retrying automatically")
            await notify(uid, t(u["lang"], "okx_outage"))
        return
    if kind != "ok":
        return
    if store.meta_get(f"outage_notice:{uid}"):
        store.meta_delete(f"outage_notice:{uid}")
        store.log(uid, "okx_reachable")
        await notify(uid, t(u["lang"], "okx_restored"))
    if store.meta_get(f"relink_open:{uid}"):
        store.meta_delete(f"relink_open:{uid}")
        store.meta_delete(f"relink_notice_ts:{uid}")
        store.log(uid, "login_restored")
        await notify(uid, t(u["lang"], "relink_restored"))


USER_TIMEOUT_S = 150      # upper bound for one user's whole tick (several OKX CLI calls, each with its own 45 s limit)


async def tick(store, notify: Notify, md=marketdata, now: float | None = None, on_signals=None) -> int:
    """Evaluate all active users once. Returns the number of users processed."""
    started = time.time()
    now_ms = int((now or started) * 1000)
    users = store.active_users(config.DISCLAIMER_VERSION)
    store.meta_set("hb_ts", int(started))                       # heartbeat: the status screen shows how long ago the engine last ran
    store.maintenance(now_ms)                                   # once a day: retention + database backup (never raises)
    # Research sampling is independent of user activity. It remains paper-only and does
    # not place orders or alter the management priority for existing positions.
    schedule_research_context(store, md, now_ms)
    await settle_idle_patient(store, md, notify, {u["tg_id"] for u in users}, now_ms)
    if not users and not (on_signals and store.feed_users(config.DISCLAIMER_VERSION)):
        schedule_forward_paper(store, md, now_ms)
        await manage_card_trades(store, md, notify, set())
        store.meta_set("hb_ms", int((time.time() - started) * 1000)); store.meta_set("hb_users", 0)
        return 0
    warm = getattr(md, "warm_open_interest", None)
    if warm is not None:                                        # keep the OI history warm so a fresh signal is not held for ten minutes
        try:
            await warm(risk.ALLOWED_INSTRUMENTS)
        except Exception:                                       # noqa: BLE001
            log.warning("open-interest warm-up failed")
    if any(is_auto(u) for u in users) or store.feed_users(config.DISCLAIMER_VERSION):   # manual users get its cards
        resmom.schedule(store, md, now_ms)
    unlock.schedule(store, md, now_ms)                          # paper watch runs whether or not anyone trades it
    sigs = await gather_signals(md, now_ms, store)
    try:
        btc = await md.candles("BTC-USDT-SWAP", "1D", HISTORY)
    except Exception:
        btc = []
    pro_promoted = strategy_governor.is_active(store, now_ms)
    pro_probation = (not pro_promoted) and strategy_governor.probation_active(store, now_ms)
    decision = regime.choose(
        btc,
        len(sigs.get("trend", [])),
        len(sigs.get("lottery", [])),
        len(sigs.get("copy", [])),
        len(sigs.get("grid", [])),
        momentum4h_signals=len(sigs.get("momentum4h", [])),
        deepdip_signals=len(sigs.get("deepdip", [])),
        wgrid_signals=len(sigs.get("wgrid", [])),
        pro_promoted=pro_promoted,
        pro_probation=pro_probation,
        indicator_signals=len(sigs.get("indicators", [])),
        breakout_signals=len(sigs.get("breakout4h", [])),
        breakout_fast_signals=len(sigs.get("breakout_fast", [])),
        volume_signals=len(sigs.get("volume4h", [])),
        breakout_alt_signals=len(sigs.get("breakout_alt", [])),
        momentum_x_signals=len(sigs.get("momentum_x", [])),
        trend_x_signals=len(sigs.get("trend_x", [])),
    )
    decision.btc_bias = regime.btc_bias(btc)
    decision = regime.with_expansion(decision, [
        sid for sid in risk.EXPANSION_METHODS
        if sigs.get(sid) and sid not in regime.AUTO_HELD])
    record_auto_decision(store, decision, sigs, now_ms)
    if on_signals:
        try:
            await on_signals(sigs, decision.btc_bias, now_ms)
        except Exception:
            log.exception("strategy cards failed")
    if ws_feed.ACTIVE:
        ws_feed.ACTIVE.record(store, now_ms)
    schedule_forward_paper(store, md, now_ms, sigs=sigs, decision=decision)
    sem = asyncio.Semaphore(5)          # each live user needs several exchange calls: bound the parallelism
    done = 0

    async def one(u):
        nonlocal done
        async with sem:
            try:
                await asyncio.wait_for(process_user(store, md, notify, u, sigs, decision, now_ms), timeout=USER_TIMEOUT_S)
                done += 1
            except asyncio.TimeoutError:                           # one stuck exchange call must not stall every other user
                log.warning("user %s: tick timed out after %ss", u["tg_id"], USER_TIMEOUT_S)
                store.log(u["tg_id"], "tick_timeout", f"{USER_TIMEOUT_S}s")
            except Exception as e:
                if isinstance(e, okx_client.OkxError) and okx_client.is_auth_lost(e):
                    log.warning("user %s: OKX login lost", u["tg_id"])
                    await _relink_notice(store, notify, u)
                elif okx_client.is_transient(e):
                    log.warning("user %s: OKX temporarily unreachable: %s", u["tg_id"], e)
                else:
                    log.exception("user %s failed", u["tg_id"])
                store.log(u["tg_id"], "tick_error", repr(e))
            try:
                await _connection_followup(store, notify, store.user(u["tg_id"]))
            except Exception:
                log.exception("connection follow-up failed for %s", u["tg_id"])

    await asyncio.gather(*(one(u) for u in users))
    await manage_card_trades(store, md, notify, {u["tg_id"] for u in users})
    try:
        await send_digests(store, notify, users, now_ms)
    except Exception:
        log.exception("digest failed")
    try:
        await reports.send_due(store, notify, users, now_ms)
    except Exception:
        log.exception("periodic report failed")
    store.meta_set("hb_ms", int((time.time() - started) * 1000))
    store.meta_set("hb_users", done)
    return done


DIGEST_HOUR_UTC = 18


async def send_digests(store, notify: Notify, users: list[dict], now_ms: int) -> None:
    """One short daily summary per active user (after 18:00 UTC): today's closed P&L, open positions, running totals."""
    if datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).hour < DIGEST_HOUR_UTC:
        return
    today = _today(now_ms)
    for u in users:
        uid = u["tg_id"]
        if store.user(uid)["digest_day"] == today or prefs.muted(store, uid, "digest"):
            continue
        store.set(uid, digest_day=today)
        mode = store.user(uid)["mode"]
        spot = patient.load(store, int(uid), mode)
        closed = store.closed_positions(uid, None, mode=mode)
        day_start = int(datetime.strptime(today, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        todays = [p for p in closed if (p["exit_ts"] or 0) >= day_start]
        L = u["lang"]
        sales = spot.get("closed", [])
        sales_today = [s for s in sales if int(s.get("sell_ts") or 0) >= day_start]
        today_pnl = sum(p["pnl"] or 0 for p in todays) + sum(float(s.get("profit") or 0) for s in sales_today)
        total = sum(p["pnl"] or 0 for p in closed) + float(spot.get("realized") or 0.0)
        wins = sum(1 for p in closed if (p['pnl'] or 0) > 0) + sum(1 for s in sales if float(s.get("profit") or 0) > 0)
        await notify(uid, t(L, "digest", today=f"{today_pnl:+.2f}", n_today=len(todays) + len(sales_today),
                            n_open=sum(1 for p in store.open_positions(uid) if p.get("mode") == mode) + len(spot["lots"]),
                            total=f"{total:+.2f}", n_total=len(closed) + len(sales), wins=wins))


def build_feed() -> "ws_feed.Feed":
    """Websocket universe: every perpetual a strategy can trade."""
    swaps = sorted({i for s in REGISTRY.values() for i in s.instruments})
    return ws_feed.Feed(swaps, trade_instruments=swaps)


async def run_loop(store, notify: Notify, interval: int | None = None, send_card=None,
                   stop: asyncio.Event | None = None, send_signal=None) -> None:
    """Tick for ever. Setting `stop` (shutdown) lets the cycle in flight finish, then returns."""
    interval = interval or config.ENGINE_INTERVAL
    stop = stop or asyncio.Event()
    on_signals = None
    if send_signal:
        import manual                                       # here: manual builds on this module

        async def on_signals(sigs, bias, now_ms):
            await manual.push(store, marketdata, send_signal, sigs, bias, now_ms)
    while not stop.is_set():
        try:
            if on_signals:
                await tick(store, notify, on_signals=on_signals)
            else:
                await tick(store, notify)
        except Exception:
            log.exception("tick failed")
        if send_card and not stop.is_set():
            try:
                await feed_tick(store, send_card)
            except Exception:
                log.exception("feed tick failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
