"""Manual mode: every strategy sends its own signal card and the user alone decides what to open and when to sell.

Free for everyone. An opened perpetual is booked as a manual position: the bot keeps its stop-loss on the exchange but
never applies a strategy's exit rule to it. The short grid and the Patient spot lot keep their own mechanics.
"""
from __future__ import annotations

import dataclasses
import logging
import time

import config
import engine
import patient
import exchanges
import prefs
import regime
import resmom
import unlock
from strategies import REGISTRY
from strategies.base import Signal

log = logging.getLogger("tgbot.manual")

SIGNAL_STRATEGIES = ("deepdip", "trend", "breakout4h", "breakout_alt", "volume4h", "momentum_x", "trend_x", "lottery", "momentum4h", "copy", "grid", "wgrid", "indicators",
                     "trend_x_wide", "momentum4h_wide", "breakout1h", "breakout_fast")   # last: they must not crowd out the older cards
CARDS_PER_DAY = 20
DAY_MS = 86_400_000
PATIENT_BUCKET_MS = 6 * 3_600_000      # at most one Patient dip card per coin in this window
LATEST: dict[tuple[str, str, str], Signal] = {}     # what a tapped card refers to; replaced on every engine tick


async def _patient_signals(md, now_ms: int) -> list[Signal]:
    out = []
    for inst in patient.COINS:
        try:
            price = await md.last_price(inst)
            closes = [c.c for c in await md.candles(inst, "1H", 30)][-24:]
        except Exception:                                   # noqa: BLE001 - one coin must not hide the others
            continue
        ok, _ = patient.should_buy(inst, price, closes, {"lots": [], "last_buy": {}}, 1000.0, now_ms, 0.0)
        if ok:
            out.append(Signal("patient", inst, "long", price, 0.0, price * (1 + patient.TARGET), "dip",
                              now_ms // PATIENT_BUCKET_MS * PATIENT_BUCKET_MS))
    return out


async def _spotgrid_signals(md, now_ms: int) -> list[Signal]:
    return [Signal("spotgrid", inst, "long", px, 0.0, px + step, "grid", now_ms // DAY_MS * DAY_MS)
            for inst, px, step in await patient.grid_offers(md)]


async def push(store, md, send, sigs: dict, bias, now_ms: int) -> int:
    """Send each manual-mode user the strategy signals they have not seen yet. `send(uid, signal)`."""
    signals = [s for sid in SIGNAL_STRATEGIES for s in sigs.get(sid, []) if regime.bias_allows(REGISTRY[sid], s.side, bias)]
    users = store.feed_users(config.DISCLAIMER_VERSION)
    if users:
        signals += await _patient_signals(md, now_ms)
        signals += await _spotgrid_signals(md, now_ms)
    # One card per coin per weekly book. Long and short together, so the BTC direction filter does not apply.
    book = resmom.book(store)
    signals += [dataclasses.replace(s, bar_ts=book["day"] * resmom.DAY) for s in resmom.signals(book, now_ms)]
    signals += unlock.signals(unlock.book(store), now_ms)    # only after the paper watch passes
    LATEST.clear()
    LATEST.update({(s.strategy, s.inst, s.side): s for s in signals})
    sent, day = 0, now_ms // 86_400_000
    for u in users:
        uid = u["tg_id"]
        if prefs.muted(store, uid, "signals"):
            continue
        key = f"cards:{uid}:{day}"
        count = int(store.meta_get(key) or 0)
        for s in signals:
            if count >= CARDS_PER_DAY:
                break
            if store.seen(uid, "card:" + s.strategy, s.inst, s.bar_ts):
                continue
            if s.strategy in (resmom.ID, unlock.ID) and exchanges.of(uid) != exchanges.DEFAULT:
                continue                                    # its coin universe is OKX's
            try:
                await send(uid, s)
            except Exception:                               # noqa: BLE001
                log.warning("strategy card to %s failed", uid)
                break
            store.mark_seen(uid, "card:" + s.strategy, s.inst, s.bar_ts)
            count += 1
            store.meta_set(key, count)
            sent += 1
    return sent


async def open_signal(store, md, notify, uid: int, sid: str, inst: str, side: str, now: float | None = None) -> str:
    """Execute a tapped strategy card with the same money gates as any entry. Returns a short status code."""
    u = store.user(uid)
    if not u["amount"]:
        return "need_amount"
    if config.NEW_ENTRIES_PAUSED:
        return "paused"
    if u.get("strategy") != "manual":
        return "auto_mode"
    live = u["mode"] == "live" and config.live_allowed(uid) and bool(u["connected"])
    if not live and not config.DEMO_ENABLED:
        await notify(uid, engine.t(u["lang"], "activate_needed"))
        return "blocked"
    if store.meta_get(f"pending_order:{uid}") or store.meta_get(f"trade_halt:{uid}"):
        return "blocked"
    sig = LATEST.get((sid, inst, side))
    if sig is None:
        return "stale"
    ledger = "live" if live else "paper"
    now_ms = int((now or time.time()) * 1000)
    allowed, _ = await engine._entry_risk_gate(store, md, notify, u, ledger, now_ms)
    if not allowed:
        return "blocked"
    price = await md.last_price(inst)
    if sid == "patient":
        before = len(patient.load(store, uid, ledger)["lots"])
        await patient.buy_step(store, md, notify, u, live, now_ms, only=inst)
        return "ok" if len(patient.load(store, uid, ledger)["lots"]) > before else "blocked"
    if sid == "spotgrid":
        if not exchanges.supports(uid, "patient"):
            return "blocked"
        amount = float(u["amount"])
        ok = await patient.grid_buy_one(store, md, notify, u, live, now_ms, inst,
                                        amount * regime.BASE_WEIGHT["spotgrid"])
        return "ok" if ok else "blocked"
    if abs(price - sig.entry) > 0.5 * abs(sig.entry - sig.stop):
        return "stale"                                      # half the stop distance already gone: not this signal any more
    open_pos = engine._ledger_positions(store, uid, live)
    if any(p["inst"] == inst for p in open_pos):
        return "already_open"
    if sid == unlock.ID:
        ok = await engine._open(store, md, notify, u, unlock.STRATEGY, sig, live, open_pos,
                                reserved_exposure=patient.deployed(patient.load(store, uid, ledger)))
    elif sid == resmom.ID:
        # kept under its own id: the sleeve's size, instrument list and weekly exit apply, as tested
        ok = await engine._open(store, md, notify, u, resmom.STRATEGY, sig, live, open_pos,
                                reserved_exposure=patient.deployed(patient.load(store, uid, ledger)))
    elif sid in engine.GRID_IDS:
        ok = await engine._open_grid(store, md, notify, u, REGISTRY[sid], dataclasses.replace(sig, entry=price), live,
                                     open_pos, float(u["amount"]), price)
    else:
        ok = await engine._open(
            store, md, notify, u, engine._CardStrategy(),
            dataclasses.replace(sig, strategy="manual", entry=price, reason=f"card:{sid}"), live, open_pos,
            reserved_exposure=patient.deployed(patient.load(store, uid, ledger)), level=engine.user_level(u))
    return "ok" if ok else "blocked"


async def close_position(store, md, notify, uid: int, pos_id: int) -> str:
    """The user's own sell button for one open position: 'ok', 'gone' or 'pending' (the exchange has not confirmed)."""
    pos = next((p for p in store.open_positions(uid) if p["id"] == pos_id), None)
    if pos is None:
        return "gone"
    L = store.user(uid)["lang"]
    live = pos.get("mode") == "live"
    try:
        price = await md.last_price(pos["inst"])
        if pos["strategy"] in engine.GRID_IDS:
            pnl = await engine._grid_stop_pnl(md, uid, pos, live, price)
            await engine._close(store, notify, L, pos, price, "closed by user", pnl=pnl)
        elif live:
            return "ok" if await engine._close_live_managed(store, notify, L, pos, "closed by user") else "pending"
        else:
            await engine._close(store, notify, L, pos, price, "closed by user")
    except Exception as exc:                                # noqa: BLE001 - the record stays open and is retried by the engine
        log.warning("user close %s failed for %s: %s", pos["inst"], uid, exc)
        return "pending"
    return "ok"
