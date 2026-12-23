"""Delta-neutral funding carry: long spot, short the same base amount of the USDT perpetual at 1x.

The position earns the funding that perpetual longs pay shorts and carries no directional exposure. The same pure rules
drive the backtest (backtest/research_funding.py), paper trading and the (separately gated) live path.

Safety model for the live path:
* the pair and both client order ids are written to SQLite before any order is sent;
* each leg is read back; a failed or mismatched second leg unwinds the first at once;
* anything that cannot be confirmed marks the pair "broken" and halts new entries for that user - an unhedged leg is
  never left silently.
"""
from __future__ import annotations

import hashlib
import logging
import math
import time
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN

log = logging.getLogger("funding_arb")

DAY_MS = 86_400_000
COINS = ("BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "LINK", "ADA", "AVAX", "LTC")


@dataclass(frozen=True)
class Params:
    lookback_days: int = 14           # trailing realised funding used to decide an entry
    entry_annual: float = 0.05        # floor on annualised funding (the breakeven rule below binds first at taker fees)
    breakeven_days: float = 14.0      # all four fills must be repaid by funding within this many days
    exit_days: int = 7                # exit when the funding summed over this window is negative
    min_hold_days: float = 3.0        # one negative print never closes a pair
    max_pairs: int = 3
    spot_fee: float = 0.0010          # OKX regular tier, taker
    swap_fee: float = 0.0005
    slippage: float = 0.0002          # per fill
    max_price_rise: float = 0.40      # the 1x short is liquidated near +99%; leave far earlier
    min_entry_basis: float = -0.002   # do not short a perpetual trading well below spot
    max_basis: float = 0.02           # exit when spot and perpetual come apart
    max_spread: float = 0.0010
    min_depth_mult: float = 3.0       # near-touch depth must be this many times the leg size


PARAMS = Params()
MIN_PAIR_USDT = 20.0                  # below this the exchange minimum sizes make a hedge impractical
MATCH_TOLERANCE = 0.01                # largest accepted |spot - swap| base mismatch
MARGIN_RATIO_FLOOR = 10.0             # OKX mgnRatio of the isolated short; healthy 1x shorts are far above this
STUCK_MS = 120_000                    # an "opening" pair older than this was interrupted: unwind it


def spot_inst(coin: str) -> str:
    return f"{coin}-USDT"


def swap_inst(coin: str) -> str:
    return f"{coin}-USDT-SWAP"


# ---------------------------------------------------------------- pure economics
def trailing_annual(history: list[tuple[int, float]], now_ms: int, days: float) -> float | None:
    """Annualised sum of the settled rates in (now - days, now]. None when the history does not cover the window.
    Summing by time (not counting prints) keeps 8h and 4h settlement cadences comparable."""
    since = now_ms - int(days * DAY_MS)
    if not history or history[0][0] > since + DAY_MS:
        return None
    total, seen, newest = 0.0, 0, 0
    for ts, rate in reversed(history):
        if ts > now_ms:
            continue
        if ts <= since:
            break
        total += rate
        seen += 1
        newest = max(newest, ts)
    if not seen or now_ms - newest > DAY_MS:      # stale data must never look like a quiet market
        return None
    return total / days * 365.0


def roundtrip_cost(p: Params = PARAMS) -> float:
    """Fees and slippage of opening and closing both legs, as a fraction of one leg's notional."""
    return 2 * (p.spot_fee + p.swap_fee) + 4 * p.slippage


def breakeven_days(annual: float, p: Params = PARAMS) -> float:
    return roundtrip_cost(p) / (annual / 365.0) if annual > 0 else math.inf


def entry_yield(history: list[tuple[int, float]], now_ms: int, p: Params = PARAMS,
                predicted_rate: float | None = None) -> float | None:
    """The conservative annualised yield used to decide an entry: the lower of the long and short trailing windows.
    None = do not enter."""
    long_ = trailing_annual(history, now_ms, p.lookback_days)
    short = trailing_annual(history, now_ms, p.exit_days)
    if long_ is None or short is None:
        return None
    if predicted_rate is not None and predicted_rate < 0:
        return None
    annual = min(long_, short)
    if annual < p.entry_annual or breakeven_days(annual, p) > p.breakeven_days:
        return None
    return annual


def net_yield_on_capital(annual: float, p: Params = PARAMS, hold_days: float = 30.0) -> float:
    """Annualised return on the pair's whole capital (half spot, half margin) after the round trip over hold_days."""
    return (annual - roundtrip_cost(p) * 365.0 / hold_days) / 2.0


def exit_reason(history: list[tuple[int, float]], now_ms: int, opened_ms: int, price_rise: float,
                basis: float | None, p: Params = PARAMS) -> str | None:
    if price_rise >= p.max_price_rise:
        return "margin_guard"
    if basis is not None and abs(basis) > p.max_basis:
        return "basis"
    if now_ms - opened_ms >= p.min_hold_days * DAY_MS:
        recent = trailing_annual(history, now_ms, p.exit_days)
        if recent is not None and recent < 0:
            return "funding_negative"
    return None


def liquidity_ok(book: dict, leg_usdt: float, unit: float = 1.0, p: Params = PARAMS) -> bool:
    """book = {"bids": [[px, sz, ...]], "asks": [...]}; unit converts size to base coin (ctVal for swaps)."""
    try:
        bid, ask = float(book["bids"][0][0]), float(book["asks"][0][0])
        if bid <= 0 or ask < bid or (ask - bid) / ((ask + bid) / 2) > p.max_spread:
            return False
        for side in ("bids", "asks"):
            if sum(float(x[0]) * float(x[1]) * unit for x in book[side]) < leg_usdt * p.min_depth_mult:
                return False
        return True
    except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
        return False


@dataclass(frozen=True)
class PairSize:
    contracts: float          # perpetual contracts to sell
    spot_order_qty: float     # base coin to buy (the buy fee is taken out of it)
    spot_net_qty: float       # base coin expected in the account
    swap_base_qty: float      # base coin the short represents

    @property
    def mismatch(self) -> float:
        return abs(self.spot_net_qty - self.swap_base_qty) / self.swap_base_qty if self.swap_base_qty > 0 else 1.0


def _step(value: Decimal, step: Decimal, rounding) -> Decimal:
    return (value / step).to_integral_value(rounding=rounding) * step


def delta_match(capital: float, spot_px: float, swap_px: float, ct_val: float, lot_sz: float, min_sz: float,
                spot_lot: float, spot_min: float, spot_fee: float) -> PairSize | None:
    """Split capital 50/50 and match base quantities, honouring ctVal / lotSz / minSz on the swap and lotSz / minSz on
    spot, grossing the spot buy up for the fee OKX takes in the bought coin. None when no matched size is possible."""
    try:
        cap, spx, wpx, cv, lot, mn, slot, smin, fee = (Decimal(str(v)) for v in (
            capital, spot_px, swap_px, ct_val, lot_sz, min_sz, spot_lot, spot_min, spot_fee))
        if min(cap, spx, wpx, cv, lot, mn, slot, smin) <= 0 or not 0 <= fee < Decimal("0.01"):
            return None
        leg = cap / 2 * Decimal("0.995")                      # keep a sliver for price movement between the two fills
        base = min(leg / spx * (1 - fee), leg / wpx)
        contracts = _step(base / cv, lot, ROUND_DOWN)
        minimum = _step(mn, lot, ROUND_CEILING)
        while contracts >= minimum:
            swap_base = contracts * cv
            order = _step(swap_base / (1 - fee), slot, ROUND_CEILING)
            if order >= smin and order * spx <= cap / 2:
                size = PairSize(float(contracts), float(order), float(order * (1 - fee)), float(swap_base))
                if size.mismatch <= MATCH_TOLERANCE:
                    return size
            contracts -= lot
        return None
    except (ArithmeticError, TypeError, ValueError):
        return None


def pair_count(sleeve_usdt: float, p: Params = PARAMS) -> int:
    return min(p.max_pairs, int(sleeve_usdt // MIN_PAIR_USDT)) if sleeve_usdt > 0 else 0


def unrealized(pair: dict, spot_px: float, swap_px: float) -> float:
    """Mark-to-market of an open pair including collected funding and the fees already paid."""
    return ((spot_px - pair["spot_entry"]) * pair["spot_qty"]
            - (swap_px - pair["swap_entry"]) * pair["base_qty"]
            + (pair["funding"] or 0.0) - (pair["fees"] or 0.0))


# ---------------------------------------------------------------- market reads
def scan_universe(coins=COINS):
    return [(c, spot_inst(c), swap_inst(c)) for c in coins]


@dataclass
class Candidate:
    coin: str
    annual: float
    basis: float
    spot_px: float
    swap_px: float
    info: dict = field(default_factory=dict)


async def scan(md, now_ms: int, p: Params = PARAMS, coins=COINS) -> list[Candidate]:
    """Coins whose realised + predicted funding and basis pass the entry rule, best yield first.
    A coin whose data cannot be read is skipped."""
    out = []
    for coin in coins:
        try:
            history = await md.funding_history(swap_inst(coin))
            predicted = await md.predicted_funding(swap_inst(coin))
            annual = entry_yield(history, now_ms, p, predicted)
            if annual is None:
                continue
            spot_px, swap_px = await md.last_price(spot_inst(coin)), await md.last_price(swap_inst(coin))
            basis = swap_px / spot_px - 1.0
            if basis < p.min_entry_basis or abs(basis) > p.max_basis / 2:
                continue
            out.append(Candidate(coin, annual, basis, spot_px, swap_px))
        except Exception as exc:                          # noqa: BLE001 - one bad instrument must not stop the scan
            log.debug("funding scan skipped %s: %s", coin, exc)
    return sorted(out, key=lambda c: c.annual, reverse=True)


async def size_for(md, cand: Candidate, capital: float, p: Params = PARAMS) -> PairSize | None:
    """Delta-matched size after checking spread and depth on both books. None = skip."""
    swap = await md.instrument(swap_inst(cand.coin))
    spot = await md.spot_instrument(spot_inst(cand.coin))
    size = delta_match(capital, cand.spot_px, cand.swap_px, swap["ctVal"], swap["lotSz"], swap["minSz"],
                       spot["lotSz"], spot["minSz"], p.spot_fee)
    if not size:
        return None
    leg = size.swap_base_qty * cand.swap_px
    if not liquidity_ok(await md.book(spot_inst(cand.coin)), leg, 1.0, p):
        return None
    if not liquidity_ok(await md.book(swap_inst(cand.coin)), leg, swap["ctVal"], p):
        return None
    cand.info = {"ct_val": swap["ctVal"], "lot_sz": swap["lotSz"], "min_sz": swap["minSz"],
                 "spot_lot": spot["lotSz"], "spot_min": spot["minSz"]}
    return size


async def accrue(store, md, pair: dict, swap_px: float, now_ms: int) -> float:
    """Add the settled funding since the last check to the pair. Short receives a positive rate.
    Notional is valued at the current perpetual price (the settlement mark is not republished), so this is an estimate."""
    history = await md.funding_history(pair["inst"])
    new = [(ts, r) for ts, r in history if pair["last_funding_ts"] < ts <= now_ms]
    if not new:
        return 0.0
    gained = sum(r for _, r in new) * pair["base_qty"] * swap_px
    store.arb_add_funding(pair["id"], gained, max(ts for ts, _ in new))
    pair["funding"] = (pair["funding"] or 0.0) + gained
    pair["last_funding_ts"] = max(ts for ts, _ in new)
    return gained


# ---------------------------------------------------------------- paper execution
def paper_open(store, uid: int, cand: Candidate, size: PairSize, now_ms: int, p: Params = PARAMS) -> int:
    spot_px, swap_px = cand.spot_px * (1 + p.slippage), cand.swap_px * (1 - p.slippage)
    fees = size.spot_order_qty * spot_px * p.spot_fee + size.swap_base_qty * swap_px * p.swap_fee
    # the spot fee is paid in coin: the entry price is per coin actually received, so it is not charged twice
    fees -= size.spot_order_qty * spot_px * p.spot_fee
    entry = size.spot_order_qty * spot_px / size.spot_net_qty
    pair_id = store.arb_create(uid, mode="paper", inst=swap_inst(cand.coin), spot_inst=spot_inst(cand.coin),
                               contracts=size.contracts, ct_val=cand.info["ct_val"], now_ms=now_ms)
    store.arb_update(pair_id, status="open", spot_qty=size.spot_net_qty, base_qty=size.swap_base_qty,
                     spot_entry=entry, swap_entry=swap_px, fees=fees, last_funding_ts=now_ms,
                     entry_annual=cand.annual)
    return pair_id


def paper_close(store, pair: dict, spot_px: float, swap_px: float, reason: str, now_ms: int, p: Params = PARAMS) -> float:
    spot_px, swap_px = spot_px * (1 - p.slippage), swap_px * (1 + p.slippage)
    fees = (pair["fees"] or 0.0) + pair["spot_qty"] * spot_px * p.spot_fee + pair["base_qty"] * swap_px * p.swap_fee
    pnl = unrealized({**pair, "fees": fees}, spot_px, swap_px)
    store.arb_update(pair["id"], status="closed", fees=fees, pnl=pnl, closed_ts=now_ms, reason=reason)
    return pnl


# ---------------------------------------------------------------- live execution
def client_id(pair_id: int, uid: int, tag: str) -> str:
    """Deterministic, alphanumeric, at most 32 characters."""
    return ("fa" + tag + hashlib.sha256(f"{uid}:{pair_id}".encode()).hexdigest())[:32]


def halt(store, uid: int, pair_id: int, why: str) -> None:
    store.arb_update(pair_id, status="broken", reason=why[:200])
    store.meta_set(f"trade_halt:{uid}", f"funding_arb:{why}"[:200])
    store.log(uid, "funding_arb_halt", f"pair={pair_id} {why}"[:500])


class LegError(Exception):
    """The outcome of an order could not be established."""


async def _confirm(okx, uid: int, inst: str, cl_ord_id: str, spot: bool) -> dict:
    """Authoritative fill of one order: {"filled", "px", "fee", "fee_ccy"}; raises LegError when unknown."""
    try:
        row = await (okx.spot_order_details if spot else okx.order_details)(uid, inst, cl_ord_id=cl_ord_id)
    except Exception as exc:
        if "51603" in str(exc) or "does not exist" in str(exc).lower():
            return {"filled": 0.0, "px": 0.0, "fee": 0.0, "fee_ccy": ""}
        raise LegError(f"lookup_failed:{inst}:{exc}"[:160])
    state = str(row.get("state") or "")
    if state not in ("filled", "canceled", "mmp_canceled"):
        raise LegError(f"order_not_terminal:{inst}:{state or 'unknown'}")
    try:
        return {"filled": float(row.get("accFillSz") or 0), "px": float(row.get("avgPx") or 0),
                "fee": float(row.get("fee") or 0), "fee_ccy": str(row.get("feeCcy") or "")}
    except (TypeError, ValueError):
        raise LegError(f"order_unreadable:{inst}")


async def _send(okx, uid: int, inst: str, cl_ord_id: str, spot: bool, place) -> dict:
    """Submit once, then read back by client id. A submit error is not proof of anything, so never resend."""
    try:
        await place()
    except Exception as exc:                  # noqa: BLE001
        log.warning("funding arb submit error %s: %s", inst, exc)
    return await _confirm(okx, uid, inst, cl_ord_id, spot)


def _floor(value: float, step: float) -> float:
    s = Decimal(str(step))
    return float(_step(Decimal(str(value)), s, ROUND_DOWN))


async def _sell_spot(store, okx, uid: int, pair: dict, qty: float, spot_lot: float, spot_min: float, tag: str) -> dict | None:
    qty = _floor(qty, spot_lot)
    if qty < spot_min or qty <= 0:
        return None                                           # dust below the exchange minimum
    cid = client_id(pair["id"], uid, tag)
    store.arb_update(pair["id"], sell_id=cid)                 # recorded first: an unknown outcome is never sold twice
    fill = await _send(okx, uid, pair["spot_inst"], cid, True,
                       lambda: okx.spot_market(uid, pair["spot_inst"], "sell", qty, cid))
    if fill["filled"] < qty * (1 - MATCH_TOLERANCE):
        raise LegError(f"spot_sell_incomplete:{pair['spot_inst']}")
    store.arb_update(pair["id"], sell_id=None, spot_qty=0.0)      # nothing of this pair's coin is left to sell
    return fill


async def _settle_unknown_spot(store, okx, uid: int, pair: dict) -> dict:
    """Before closing: learn what really happened to a buy or sell whose outcome was never confirmed."""
    coin = pair["inst"].split("-")[0]
    if pair["spot_qty"] is None:
        buy = await _confirm(okx, uid, pair["spot_inst"], client_id(pair["id"], uid, "b"), True)
        net = buy["filled"] - (abs(buy["fee"]) if buy["fee_ccy"] == coin else 0.0)
        store.arb_update(pair["id"], spot_qty=net, spot_entry=buy["filled"] * buy["px"] / net if net > 0 else 0.0)
    if pair.get("sell_id"):
        sold = await _confirm(okx, uid, pair["spot_inst"], pair["sell_id"], True)
        held = store.arb_get(pair["id"])["spot_qty"] or 0.0
        left = 0.0 if sold["filled"] >= held * (1 - MATCH_TOLERANCE) else held - sold["filled"]
        store.arb_update(pair["id"], spot_qty=left, sell_id=None)
    return store.arb_get(pair["id"])


async def _buy_back(okx, uid: int, pair: dict, contracts: float, mode: str, tag: str) -> dict | None:
    if contracts <= 0:
        return None
    cid = client_id(pair["id"], uid, tag)
    fill = await _send(okx, uid, pair["inst"], cid, False,
                       lambda: okx.swap_hedge_order(uid, pair["inst"], "buy", contracts, mode, cid, reduce_only=True))
    if fill["filled"] < contracts * (1 - MATCH_TOLERANCE):
        raise LegError(f"swap_cover_incomplete:{pair['inst']}")
    return fill


async def open_live(store, okx, uid: int, cand: Candidate, size: PairSize, now_ms: int) -> int | None:
    """Spot first, then the short. Returns the pair id when both legs are confirmed, else None (flat or halted).
    The caller must have checked the policy gate."""
    inst, sinst, coin = swap_inst(cand.coin), spot_inst(cand.coin), cand.coin
    # prechecks: no order is sent unless every one passes
    if str((await okx.account_config(uid)).get("acctLv") or "1") == "1":
        store.log(uid, "funding_arb_skip", "OKX account is in spot mode: perpetual trading is unavailable")
        return None
    if any(p.get("instId") == inst for p in await okx.open_positions(uid)):
        return None
    if await okx.coin_available(uid, coin) * cand.spot_px > 1.0:     # never mix with coins the user already holds
        store.log(uid, "funding_arb_skip", f"{coin}: the account already holds this coin")
        return None
    if (await okx.usdt_balance(uid))["available"] < size.spot_order_qty * cand.spot_px + size.swap_base_qty * cand.swap_px:
        return None
    mode = await okx.pos_mode(uid)
    await okx.set_leverage(uid, inst, 1, mode)

    pair_id = store.arb_create(uid, mode="live", inst=inst, spot_inst=sinst, contracts=size.contracts,
                               ct_val=cand.info["ct_val"], now_ms=now_ms)
    pair = store.arb_get(pair_id)
    spot_lot, spot_min = cand.info["spot_lot"], cand.info["spot_min"]
    buy_id, short_id = client_id(pair_id, uid, "b"), client_id(pair_id, uid, "s")
    store.meta_set(f"trade_halt:{uid}", f"funding_arb:opening:{inst}")
    try:
        buy = await _send(okx, uid, sinst, buy_id, True,
                          lambda: okx.spot_market(uid, sinst, "buy", size.spot_order_qty, buy_id))
    except LegError as exc:
        halt(store, uid, pair_id, str(exc))
        return None
    if buy["filled"] <= 0:
        store.arb_update(pair_id, status="closed", reason="spot_not_filled", pnl=0.0, closed_ts=now_ms)
        store.meta_set(f"trade_halt:{uid}", "")
        return None
    net = buy["filled"] - (abs(buy["fee"]) if buy["fee_ccy"] == coin else 0.0)
    ct_val, lot = cand.info["ct_val"], cand.info["lot_sz"]
    contracts = _floor(net / ct_val, lot)
    base = contracts * ct_val
    store.arb_update(pair_id, spot_qty=net, spot_entry=buy["filled"] * buy["px"] / net, contracts=contracts, base_qty=base)

    short = {"filled": 0.0, "px": 0.0, "fee": 0.0}
    why = ""
    if contracts < cand.info["min_sz"] or base <= 0 or abs(net - base) / base > MATCH_TOLERANCE:
        why = "spot_fill_too_small_to_hedge"
    else:
        try:
            short = await _send(okx, uid, inst, short_id, False,
                                lambda: okx.swap_hedge_order(uid, inst, "sell", contracts, mode, short_id))
            if abs(short["filled"] - contracts) > max(contracts * 0.005, 1e-9):
                why = "short_leg_mismatch"
        except LegError as exc:
            halt(store, uid, pair_id, str(exc))     # the short may or may not exist: do not guess
            await _best_effort_unwind_spot(store, okx, uid, pair_id, mode)
            return None
    if why:
        try:                                          # emergency unwind: cover whatever was shorted, then sell the coin
            await _buy_back(okx, uid, pair, short["filled"], mode, "x")
            await _sell_spot(store, okx, uid, pair, net, spot_lot, spot_min, "u")
        except Exception as exc:                      # noqa: BLE001
            halt(store, uid, pair_id, f"{why}; unwind failed: {exc}")
            return None
        store.arb_update(pair_id, status="closed", reason=f"unwound:{why}", closed_ts=now_ms)
        store.meta_set(f"trade_halt:{uid}", "")
        store.log(uid, "funding_arb_unwound", f"pair={pair_id} {why}")
        return None
    fees = abs(short["fee"])
    store.arb_update(pair_id, status="open", swap_entry=short["px"], fees=fees, last_funding_ts=now_ms,
                     entry_annual=cand.annual)
    store.meta_set(f"trade_halt:{uid}", "")
    return pair_id


async def _best_effort_unwind_spot(store, okx, uid: int, pair_id: int, mode: str) -> None:
    """The short's state is unknown. Read the exchange: if no short exists, sell the coin so nothing is left exposed.
    The pair stays "broken" and the halt stays on for a human to verify."""
    pair = store.arb_get(pair_id)
    try:
        if not any(p.get("instId") == pair["inst"] for p in await okx.open_positions(uid)):
            coin = pair["inst"].split("-")[0]
            available = min(await okx.coin_available(uid, coin), pair["spot_qty"] or 0.0)
            await _sell_spot(store, okx, uid, pair, available, 1e-8, 1e-8, "u")
            store.log(uid, "funding_arb_unwound", f"pair={pair_id} spot sold after unknown short outcome")
    except Exception as exc:                          # noqa: BLE001
        store.log(uid, "funding_arb_unwind_failed", f"pair={pair_id} {exc}"[:500])


async def recover_opening(store, okx, uid: int, pair: dict, now_ms: int) -> None:
    """A crash interrupted the opening of a live pair. Read both orders by their deterministic ids, then flatten
    whatever filled (cover the short, sell the coin). Anything unreadable halts."""
    coin = pair["inst"].split("-")[0]
    try:
        pair = await _settle_unknown_spot(store, okx, uid, pair)
        short = await _confirm(okx, uid, pair["inst"], client_id(pair["id"], uid, "s"), False)
        mode = await okx.pos_mode(uid)
        await _buy_back(okx, uid, pair, short["filled"], mode, "x")
        net = pair["spot_qty"] or 0.0
        if net > 0:
            await _sell_spot(store, okx, uid, pair, min(net, await okx.coin_available(uid, coin)), 1e-8, 1e-8, "u")
    except Exception as exc:                          # noqa: BLE001
        halt(store, uid, pair["id"], f"interrupted_opening:{exc}")
        return
    store.arb_update(pair["id"], status="closed", reason="unwound:interrupted_opening", closed_ts=now_ms)
    if str(store.meta_get(f"trade_halt:{uid}") or "").startswith("funding_arb:"):
        store.meta_set(f"trade_halt:{uid}", "")


async def close_live(store, okx, md, uid: int, pair: dict, reason: str, now_ms: int) -> bool:
    """Cover the short, then sell the coin this bot bought (never more). False = not confirmed, halted."""
    attempt = str(now_ms % 1_000_000)
    store.arb_update(pair["id"], status="closing", reason=reason[:200])
    try:
        mode = await okx.pos_mode(uid)
        short = [p for p in await okx.open_positions(uid) if p.get("instId") == pair["inst"]]
        held = abs(float(short[0].get("pos") or 0)) if len(short) == 1 else 0.0
        if len(short) > 1:
            raise LegError("ambiguous_exchange_positions")
        cover = await _buy_back(okx, uid, pair, min(held, pair["contracts"]), mode, "c" + attempt)
        pair = await _settle_unknown_spot(store, okx, uid, pair)
        spot = await md.spot_instrument(pair["spot_inst"])
        coin = pair["inst"].split("-")[0]
        qty = min(await okx.coin_available(uid, coin), pair["spot_qty"] or 0.0)
        bought = pair["spot_qty"] or 0.0
        sold = await _sell_spot(store, okx, uid, pair, qty, spot["lotSz"], spot["minSz"], "v" + attempt)
        if any(p.get("instId") == pair["inst"] for p in await okx.open_positions(uid)):
            raise LegError("short_still_open")
    except Exception as exc:                          # noqa: BLE001
        halt(store, uid, pair["id"], f"close_not_confirmed:{exc}")
        return False
    fees = (pair["fees"] or 0.0) + (abs(cover["fee"]) if cover else 0.0) + (abs(sold["fee"]) if sold else 0.0)
    # a leg the bot did not close itself (liquidation, manual sale) is priced at the other leg's fill: an estimate
    pnl = (pair["funding"] or 0.0) - fees
    exit_px = (sold or cover or {}).get("px")
    if exit_px:
        if pair["spot_entry"]:
            pnl += ((sold["px"] if sold else exit_px) - pair["spot_entry"]) * bought
        if pair["swap_entry"] and pair["base_qty"]:
            pnl -= ((cover["px"] if cover else exit_px) - pair["swap_entry"]) * pair["base_qty"]
    note = reason if cover and sold else f"{reason};leg_already_gone(P&L estimated)"
    store.arb_update(pair["id"], status="closed", fees=fees, pnl=pnl, closed_ts=now_ms, reason=note[:200])
    if not any(x["status"] in ("broken", "closing", "opening") for x in store.arb_pairs(uid)):
        if str(store.meta_get(f"trade_halt:{uid}") or "").startswith("funding_arb:"):
            store.meta_set(f"trade_halt:{uid}", "")
    return True


async def live_health(okx, uid: int, pair: dict) -> str | None:
    """Exchange-side check of an open pair. Returns the reason to close it now, or None."""
    rows = [p for p in await okx.open_positions(uid) if p.get("instId") == pair["inst"]]
    if not rows:
        return "short_leg_gone"
    if len(rows) != 1 or abs(abs(float(rows[0].get("pos") or 0)) - pair["contracts"]) > max(pair["contracts"] * 0.005, 1e-9):
        return "short_size_changed"
    ratio = rows[0].get("mgnRatio")
    if ratio not in (None, "") and 0 < float(ratio) < MARGIN_RATIO_FLOOR:
        return "margin_low"
    held = await okx.coin_available(uid, pair["inst"].split("-")[0])
    if held < (pair["spot_qty"] or 0.0) * (1 - MATCH_TOLERANCE):
        return "spot_leg_gone"
    return None


def now_ms() -> int:
    return int(time.time() * 1000)
