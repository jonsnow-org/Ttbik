"""Patient ("صبور"): spot only, no leverage, no borrowing, no stop loss, and the bot NEVER sells at a loss.

How it works
  * It buys small lots of BTC / ETH / SOL when the price dips below its 24 h average.
  * Right after each buy it places a LIMIT sell on the exchange at a small profit target (+4 % gross, about +3.8 % after fees).
    The exchange itself sells when the price reaches it; the bot does not have to be running.
  * A lot that is under water simply waits. The bot has no code path that sells a lot below its target.
  * The cost of waiting is bounded, not removed: at most 50 % of the user's amount is ever invested, at most 2 lots per coin,
    a second lot of the same coin only after a 3 % lower price, and buying stops while unrealised losses exceed 10 % of the amount.
  * Not guaranteed: history (2023-2026, BTC/ETH/SOL) shows ~95 % of entries reach +4 % (half within 3 days), but ~5 % never did
    and were ~-53 % at the end of the data. The user is told this in the method description.

The spot grid ("الشبكة الفورية", Auto only) keeps its lots in the same ledger, tagged kind="grid", so settling, the screens,
the exposure limits and "close" cover them. Unlike Patient it buys levels one daily ATR apart below a centre, sells each lot one
level higher, and DOES sell at a loss: when BTC turns down (below its daily EMA100), or when a coin falls under the lowest
level while its grid is 5 % down.

State is one JSON document per user and ledger (live / paper) in the `meta` table, so it survives restarts.
"""
from __future__ import annotations

import json
import logging
import re
import time
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN, InvalidOperation

from exchanges import router as okx
import prefs
from i18n import t

log = logging.getLogger("patient")

COINS = ("BTC-USDT", "ETH-USDT", "SOL-USDT")
LOT_FRAC = 0.12              # one lot = 12 % of the user's amount ...
MIN_LOT_USDT = 5.0           # ... but never below 5 USDT (below it fees and OKX minimums dominate)
MAX_LOTS_PER_COIN = 2
MAX_DEPLOY_FRAC = 0.50       # never more than half of the amount sits in coins
TARGET = 0.04                # sell at +4 % gross: better than +1.2 % in every tested year (RESEARCH.md)
DIP = 0.99                   # buy only when the price is at least 1 % under its 24 h average
ADD_STEP = 0.97              # a second lot of the same coin only when the price is 3 % under the previous buy
COOLDOWN_MS = 6 * 3_600_000  # at most one buy per coin per 6 hours
BRAKE_FRAC = 0.10            # stop buying while unrealised losses exceed 10 % of the amount
FEE_BUY, FEE_SELL = 0.001, 0.0008   # paper-ledger fees (OKX taker / maker, regular tier)
HOUR_MS = 3_600_000
CLOSED_KEEP = 40
RESELL_FAIL_LIMIT = 5

GRID_LEVELS = 6
GRID_SPACING_ATR = 1.0       # distance between levels, in daily ATRs
GRID_STOP = 0.05             # below the lowest level and 5 % down: sell that coin's grid
GRID_BLOCK_MS = 72 * HOUR_MS
GRID_RECENTRE_MS = 168 * HOUR_MS


# ---------- state ----------

def _key(uid: int, ledger: str) -> str:
    return f"patient:{int(uid)}:{ledger}"


def load(store, uid: int, ledger: str) -> dict:
    raw = store.meta_get(_key(uid, ledger))
    if raw:
        try:
            st = json.loads(raw)
            if isinstance(st, dict) and isinstance(st.get("lots"), list):
                st.setdefault("closed", [])
                st.setdefault("realized", 0.0)
                st.setdefault("next_id", 1)
                st.setdefault("last_buy", {})
                return st
        except (ValueError, TypeError):
            log.warning("patient state for %s unreadable; starting empty", uid)
    return {"lots": [], "closed": [], "realized": 0.0, "next_id": 1, "last_buy": {}}


def save(store, uid: int, ledger: str, st: dict) -> None:
    st["closed"] = st["closed"][-CLOSED_KEEP:]
    store.meta_set(_key(uid, ledger), json.dumps(st, separators=(",", ":")))


def has_lots(store, uid: int, ledger: str | None = None) -> bool:
    for lg in ([ledger] if ledger else ["live", "paper"]):
        if load(store, uid, lg)["lots"]:
            return True
    return False


# ---------- pure helpers (unit-tested) ----------

def round_down(x: float, step: float) -> float:
    try:
        d = (Decimal(str(x)) / Decimal(str(step))).to_integral_value(rounding=ROUND_DOWN) * Decimal(str(step))
        return float(d)
    except (InvalidOperation, ZeroDivisionError):
        return 0.0


def round_up(x: float, step: float) -> float:
    try:
        d = (Decimal(str(x)) / Decimal(str(step))).to_integral_value(rounding=ROUND_CEILING) * Decimal(str(step))
        return float(d)
    except (InvalidOperation, ZeroDivisionError):
        return 0.0


def target_price(buy_px: float, tick: float) -> float:
    """The limit-sell price: always above the buy price, rounded UP to the tick so the target is never lowered."""
    return round_up(buy_px * (1 + TARGET), tick)


def lot_size(amount: float) -> float:
    return round(max(MIN_LOT_USDT, amount * LOT_FRAC), 2)


def deployed(st: dict) -> float:
    return sum(float(l.get("cost") or 0.0) for l in st["lots"])


def unrealized(st: dict, prices: dict[str, float]) -> float:
    total = 0.0
    for l in st["lots"]:
        px = prices.get(l["inst"])
        if px and l.get("qty"):
            total += l["qty"] * px * (1 - FEE_SELL) - float(l.get("cost") or 0.0)
    return total


def should_buy(inst: str, price: float, closes_24h: list[float], st: dict, amount: float, now_ms: int,
               unreal: float) -> tuple[bool, str]:
    """The whole entry decision, side-effect free. Returns (buy?, reason key)."""
    if amount <= 0:
        return False, "no_amount"
    if unreal < -BRAKE_FRAC * amount:
        return False, "brake"
    lot = lot_size(amount)
    if deployed({"lots": [l for l in st["lots"] if l.get("kind") != "grid"]}) + lot > amount * MAX_DEPLOY_FRAC + 1e-9:
        return False, "cap"
    mine = [l for l in st["lots"] if l["inst"] == inst and l.get("kind") != "grid"]
    if len(mine) >= MAX_LOTS_PER_COIN:
        return False, "max_lots"
    if now_ms - int(st["last_buy"].get(inst, 0)) < COOLDOWN_MS:
        return False, "cooldown"
    if len(closes_24h) < 20:
        return False, "no_data"
    mean = sum(closes_24h) / len(closes_24h)
    if price > mean * DIP:
        return False, "no_dip"
    if mine and price > min(float(l["buy_px"]) for l in mine) * ADD_STEP:
        return False, "add_step"
    return True, "ok"


def net_base_qty(fill_sz: float, fee: float, fee_ccy: str, base: str, lot_sz: float) -> float:
    """Coins we actually hold after a spot buy: OKX takes the buy fee in the coin itself (fee is negative)."""
    qty = fill_sz + (fee if fee_ccy.upper() == base.upper() else 0.0)
    return round_down(max(qty, 0.0), lot_sz)


def _cl_id(uid: int, now_ms: int, tag: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", f"pt{tag}{int(uid)}x{int(now_ms)}")[:32]


# ---------- the engine entry points ----------

async def settle(store, md, notify, u: dict, live: bool, now_ms: int) -> None:
    """Resolve pending buys, place missing sells, record sells that filled. Runs even when the user is paused."""
    uid, L = int(u["tg_id"]), u["lang"]
    ledger = "live" if live else "paper"
    st = load(store, uid, ledger)
    if not st["lots"]:
        return
    changed = False
    for lot in list(st["lots"]):
        try:
            if live:
                changed |= await _settle_live(store, md, notify, uid, L, st, lot, now_ms)
            else:
                changed |= await _settle_paper(md, prefs.gated(store, notify, "trades"), uid, L, st, lot, now_ms)
        except Exception as exc:                      # an auth loss must reach the engine; anything else retries next tick
            if okx.is_auth_lost(exc):
                if changed:
                    save(store, uid, ledger, st)
                raise
            log.warning("patient settle %s lot %s: %s", uid, lot.get("id"), exc)
            store.log(uid, "patient_settle_error", f"{lot.get('inst')}: {exc}"[:200])
    if changed:
        save(store, uid, ledger, st)
    await _grid_exits(store, md, notify, u, live, now_ms)


async def sell_lot(store, md, u: dict, live: bool, lot_id: int, now_ms: int) -> str:
    """The user sells one lot now: replace its profit target with a market sell. 'ok', 'gone' or 'pending'."""
    uid = int(u["tg_id"])
    ledger = "live" if live else "paper"
    st = load(store, uid, ledger)
    lot = next((l for l in st["lots"] if l["id"] == lot_id), None)
    if lot is None:
        return "gone"
    if lot["status"] == "buying":
        return "pending"
    if not live:
        px = await md.last_price(lot["inst"])

        async def quiet(*_):
            return None
        await _record_sale(quiet, uid, u["lang"], st, lot, lot["qty"] * px * (1 - FEE_SELL), px)
        save(store, uid, ledger, st)
        return "ok"
    if lot["status"] == "selling":
        await okx.spot_cancel(uid, lot["inst"], lot["sell_ord"])      # raises if the target filled first: settle records it
        lot.update(status="sell_pending", sell_ord=None)
        save(store, uid, ledger, st)
    lot["sell_ord"] = await okx.spot_sell_market(uid, lot["inst"], lot["qty"], _cl_id(uid, now_ms, "m"))
    lot["status"] = "selling"                                          # settle() books the fill and its fee
    save(store, uid, ledger, st)
    return "ok"


async def _record_sale(notify, uid: int, L: str, st: dict, lot: dict, proceeds: float, px: float) -> None:
    profit = proceeds - float(lot["cost"])
    st["lots"] = [l for l in st["lots"] if l["id"] != lot["id"]]
    st["realized"] = float(st["realized"]) + profit
    st["closed"].append({"inst": lot["inst"], "profit": round(profit, 4), "cost": round(float(lot["cost"]), 4),
                         "buy_ts": lot["buy_ts"], "sell_ts": int(time.time() * 1000)})
    await notify(uid, t(L, "grid_sold" if lot.get("kind") == "grid" else "patient_sold", inst=lot["inst"], px=_fmt(px), profit=f"{profit:+.3f}",
                        total=f"{st['realized']:+.3f}", days=f"{(time.time() * 1000 - lot['buy_ts']) / 86_400_000:.1f}"))


def _fmt(x: float) -> str:
    return okx.fmt_num(round(float(x), 6))


async def _settle_paper(md, notify, uid: int, L: str, st: dict, lot: dict, now_ms: int) -> bool:
    candles = await md.candles(lot["inst"], "1H", 100)
    for c in candles:
        if c.ts >= lot["buy_ts"] and c.h >= lot["target"]:      # only candles that opened after the buy count
            await _record_sale(notify, uid, L, st, lot, lot["qty"] * lot["target"] * (1 - FEE_SELL), lot["target"])
            return True
    return False


async def _settle_live(store, md, notify, uid: int, L: str, st: dict, lot: dict, now_ms: int) -> bool:
    inst = lot["inst"]
    if lot["status"] == "buying":
        o = await okx.spot_order(uid, inst, ord_id=lot["buy_ord"])
        state = (o.get("state") or "").lower()
        if state in ("canceled", "mmp_canceled"):
            st["lots"] = [l for l in st["lots"] if l["id"] != lot["id"]]
            store.log(uid, "patient_buy_canceled", inst)
            return True
        if state != "filled":
            return False
        info = await md.spot_instrument(inst)
        fill = float(o.get("accFillSz") or 0)
        avg = float(o.get("avgPx") or 0)
        qty = net_base_qty(fill, float(o.get("fee") or 0), o.get("feeCcy") or "", info["base"], info["lotSz"])
        if qty < info["minSz"] or avg <= 0:
            st["lots"] = [l for l in st["lots"] if l["id"] != lot["id"]]
            store.log(uid, "patient_dust", f"{inst} qty={qty}")
            return True
        lot.update(status="sell_pending", qty=qty, buy_px=avg, cost=round(avg * fill, 6),
                   target=_lot_target(lot, avg, info["tickSz"]), fails=0)
        await prefs.gated(store, notify, "trades")(uid, t(L, _bought_key(lot), inst=inst, usdt=f"{lot['cost']:.2f}", px=_fmt(avg), target=_fmt(lot["target"])))
    if lot["status"] == "sell_pending":
        try:
            lot["sell_ord"] = await okx.spot_sell_limit(uid, inst, lot["qty"], lot["target"], _cl_id(uid, now_ms, "s"))
            lot["status"] = "selling"
        except okx.OkxError as exc:
            if okx.is_auth_lost(exc) or okx.is_transient(exc):
                raise
            lot["fails"] = int(lot.get("fails") or 0) + 1
            store.log(uid, "patient_sell_place_error", f"{inst}: {exc}"[:200])
            if lot["fails"] == RESELL_FAIL_LIMIT:
                await notify(uid, t(L, "patient_attention", inst=inst))
        return True
    if lot["status"] == "selling":
        o = await okx.spot_order(uid, inst, ord_id=lot["sell_ord"])
        state = (o.get("state") or "").lower()
        if state == "filled":
            avg = float(o.get("avgPx") or lot["target"])
            fill = float(o.get("accFillSz") or lot["qty"])
            fee = float(o.get("fee") or 0)                       # negative, in USDT for a sell
            await _record_sale(prefs.gated(store, notify, "trades"), uid, L, st, lot, avg * fill + fee, avg)
            return True
        if state in ("canceled", "mmp_canceled"):                # cancelled by hand on OKX: put the same profit target back
            lot["status"] = "sell_pending"
            lot["sell_ord"] = None
            lot.pop("exit", None)                                # a cancelled market exit is tried again
            return True
    return False


async def buy_step(store, md, notify, u: dict, live: bool, now_ms: int,
                   allocation_amount: float | None = None, only: str | None = None) -> None:
    """At most one new lot per tick, only when every entry rule passes. Never sells.

    Auto may pass an isolated sleeve budget; standalone Patient mode keeps using
    the user's full configured allocation.
    """
    uid, L = int(u["tg_id"]), u["lang"]
    amount = float((u.get("amount") or 0.0) if allocation_amount is None else allocation_amount)
    ledger = "live" if live else "paper"
    st = load(store, uid, ledger)
    prices: dict[str, float] = {}
    for inst in COINS:
        try:
            prices[inst] = await md.last_price(inst)
        except Exception:
            continue
    unreal = unrealized(st, prices)
    brake_day = int(time.strftime("%Y%m%d", time.gmtime(now_ms / 1000)))
    for inst in COINS:
        px = prices.get(inst)
        if not px or (only and inst != only):
            continue
        try:
            cs = await md.candles(inst, "1H", 30)
        except Exception:
            continue
        closes = [c.c for c in cs][-24:]
        ok, why = should_buy(inst, px, closes, st, amount, now_ms, unreal)
        if why == "brake" and not store.seen(uid, "patient_brake", "-", brake_day):
            store.mark_seen(uid, "patient_brake", "-", brake_day)
            await notify(uid, t(L, "patient_brake", pct=int(BRAKE_FRAC * 100)))
        if not ok:
            continue
        await _buy(store, md, notify, u, live, now_ms, st, ledger, inst, px, lot_size(amount), {})
        return                                                      # one buy per tick


# ---------- the spot grid ----------

def _lot_target(lot: dict, price: float, tick: float) -> float:
    if lot.get("kind") == "grid":
        return round_up(price * (1 + float(lot["gain"])), tick)
    return target_price(price, tick)


def _bought_key(lot: dict) -> str:
    return "grid_bought" if lot.get("kind") == "grid" else "patient_bought"


def _grid_lots(st: dict, inst: str | None = None) -> list[dict]:
    return [l for l in st["lots"] if l.get("kind") == "grid" and (inst is None or l["inst"] == inst)]


def daily_atr_pct(daily: list) -> float:
    """Wilder ATR(14) of finished daily candles as a share of the last close; 0 when there is not enough data."""
    if len(daily) < 30:
        return 0.0
    atr = daily[0].h - daily[0].l
    for prev, c in zip(daily, daily[1:]):
        atr = (atr * 13 + max(c.h - c.l, abs(c.h - prev.c), abs(c.l - prev.c))) / 14
    return atr / daily[-1].c if daily[-1].c > 0 else 0.0


async def _btc_bias(md) -> int | None:
    import regime                                    # lazy: regime imports the strategies package
    try:
        return regime.btc_bias(await md.candles("BTC-USDT-SWAP", "1D", 300))
    except Exception:
        return None


async def _grid_exits(store, md, notify, u: dict, live: bool, now_ms: int) -> None:
    """The grid's only selling-at-a-loss paths. Runs wherever lots are settled, also while the user is paused."""
    uid, L = int(u["tg_id"]), u["lang"]
    ledger = "live" if live else "paper"
    st = load(store, uid, ledger)
    mine = [l for l in _grid_lots(st) if l["status"] != "buying" and not l.get("exit")]
    if not mine:
        return
    down = (await _btc_bias(md)) == -1                  # unknown is not "down": never dump on missing data
    reasons: dict[str, str] = {}
    for inst in {l["inst"] for l in mine}:
        if down:
            reasons[inst] = "grid_exit_btc"
            continue
        g = st.get("grid", {}).get(inst)
        if not g:
            continue
        try:
            px = await md.last_price(inst)
        except Exception:
            continue
        lots = [l for l in mine if l["inst"] == inst]
        cost = sum(float(l["cost"]) for l in lots)
        value = sum(float(l["qty"]) * px * (1 - FEE_SELL) for l in lots)
        if cost and px < g["c"] - GRID_LEVELS * g["step"] and (cost - value) / cost > GRID_STOP:
            reasons[inst] = "grid_exit_stop"
    for inst, why in reasons.items():
        for lot in [l for l in mine if l["inst"] == inst]:
            try:
                if await sell_lot(store, md, u, live, lot["id"], now_ms) != "ok":
                    continue
            except Exception as exc:
                if okx.is_auth_lost(exc):
                    raise
                log.warning("grid exit %s lot %s: %s", uid, lot["id"], exc)   # retried on the next tick
                continue
            fresh = load(store, uid, ledger)
            for l in fresh["lots"]:
                if l["id"] == lot["id"]:
                    l["exit"] = True
            save(store, uid, ledger, fresh)
            await notify(uid, t(L, why, inst=inst))
        fresh = load(store, uid, ledger)
        fresh.setdefault("grid", {}).pop(inst, None)
        fresh.setdefault("grid_block", {})[inst] = now_ms + GRID_BLOCK_MS
        save(store, uid, ledger, fresh)


async def grid_step(store, md, notify, u: dict, live: bool, now_ms: int, budget: float) -> None:
    """At most one new grid lot per tick, only while BTC is above its daily EMA100. `budget` caps the money in grid lots."""
    uid, L = int(u["tg_id"]), u["lang"]
    lot_usdt = round(max(MIN_LOT_USDT, budget / 16), 2)
    bias = await _btc_bias(md)
    if bias == -1:                                       # forget centres drawn before the downturn
        st = load(store, uid, "live" if live else "paper")
        held = {l["inst"] for l in _grid_lots(st)}
        if any(c not in held for c in st.get("grid", {})):
            st["grid"] = {c: g for c, g in st["grid"].items() if c in held}
            save(store, uid, "live" if live else "paper", st)
    if budget < MIN_LOT_USDT or bias != 1:
        return
    ledger = "live" if live else "paper"
    st = load(store, uid, ledger)
    grids, blocks = st.setdefault("grid", {}), st.setdefault("grid_block", {})
    if deployed({"lots": _grid_lots(st)}) + lot_usdt > budget + 1e-9:
        return
    for inst in COINS:
        if now_ms < int(blocks.get(inst, 0)):
            continue
        try:
            px = await md.last_price(inst)
        except Exception:
            continue
        g, held = grids.get(inst), _grid_lots(st, inst)
        if g and not held and (px > g["c"] + g["step"] or now_ms - g["t"] > GRID_RECENTRE_MS):
            g = None
        if not g:
            try:
                atr_pct = daily_atr_pct(await md.candles(inst, "1D", 120))
            except Exception:
                continue
            if atr_pct <= 0:
                continue
            grids[inst] = {"c": px, "step": px * atr_pct * GRID_SPACING_ATR, "t": now_ms}
            save(store, uid, ledger, st)
            continue
        taken = {l.get("level") for l in held}
        level = next((n for n in range(1, GRID_LEVELS + 1) if n not in taken and px <= g["c"] - n * g["step"]), None)
        if level is None:
            continue
        tag = {"kind": "grid", "level": level, "gain": g["step"] / (g["c"] - level * g["step"])}
        await _buy(store, md, notify, u, live, now_ms, st, ledger, inst, px, lot_usdt, tag)
        return


async def _grid_step_size(md, inst: str) -> tuple[float, float]:
    """(centre, step) for a user-tapped grid lot: the last finished daily close and one daily ATR under it."""
    daily = await md.candles(inst, "1D", 120)
    pct = daily_atr_pct(daily)
    return (daily[-1].c, daily[-1].c * pct * GRID_SPACING_ATR) if pct > 0 else (0.0, 0.0)


async def grid_offers(md) -> list[tuple[str, float, float]]:
    """(coin, price, step) where the spot grid's first level is reached now; nothing unless BTC trends up."""
    if await _btc_bias(md) != 1:
        return []
    out = []
    for inst in COINS:
        try:
            px = await md.last_price(inst)
            centre, step = await _grid_step_size(md, inst)
        except Exception:                                # noqa: BLE001 - one coin must not hide the others
            continue
        if step > 0 and px <= centre - step:
            out.append((inst, px, step))
    return out


async def grid_buy_one(store, md, notify, u: dict, live: bool, now_ms: int, inst: str, budget: float) -> bool:
    """The manual twin of grid_step: one lot of one coin the user tapped, under the same levels, budget and block."""
    uid = int(u["tg_id"])
    if inst not in COINS or budget < MIN_LOT_USDT or await _btc_bias(md) != 1:
        return False
    ledger = "live" if live else "paper"
    st = load(store, uid, ledger)
    grids, blocks = st.setdefault("grid", {}), st.setdefault("grid_block", {})
    lot_usdt = round(max(MIN_LOT_USDT, budget / 16), 2)
    if now_ms < int(blocks.get(inst, 0)) or deployed({"lots": _grid_lots(st)}) + lot_usdt > budget + 1e-9:
        return False
    px = await md.last_price(inst)
    held, g = _grid_lots(st, inst), grids.get(inst)
    if not held or not g:                                # an empty grid is centred afresh
        centre, step = await _grid_step_size(md, inst)
        if step <= 0:
            return False
        g = grids[inst] = {"c": centre, "step": step, "t": now_ms}
    taken = {l.get("level") for l in held}
    level = next((n for n in range(1, GRID_LEVELS + 1) if n not in taken and px <= g["c"] - n * g["step"]), None)
    if level is None:
        return False
    before = len(st["lots"])
    await _buy(store, md, notify, u, live, now_ms, st, ledger, inst, px, lot_usdt,
               {"kind": "grid", "level": level, "gain": g["step"] / (g["c"] - level * g["step"])})
    return len(load(store, uid, ledger)["lots"]) > before


async def _buy(store, md, notify, u: dict, live: bool, now_ms: int, st: dict, ledger: str,
               inst: str, px: float, lot_usdt: float, extra: dict) -> None:
    """One spot market buy, recorded before anything else can fail; the profit sell follows in _settle_live."""
    uid, L = int(u["tg_id"]), u["lang"]
    if live:
        bal = await okx.usdt_balance(uid)
        if float(bal.get("available") or 0) < lot_usdt * 1.01:
            store.log(uid, "patient_skip", "not enough available USDT")
            return
        ord_id = await okx.spot_buy(uid, inst, lot_usdt, _cl_id(uid, now_ms, "b"))
        lot = {"id": st["next_id"], "inst": inst, "status": "buying", "buy_ord": ord_id, "buy_ts": now_ms,
               "cost": lot_usdt, "qty": 0.0, **extra}
        st["lots"].append(lot)
        st["next_id"] += 1
        st["last_buy"][inst] = now_ms
        save(store, uid, ledger, st)                           # persist BEFORE reading the fill: a crash must not lose the lot
        store.log(uid, "patient_buy", f"{inst} {lot_usdt} ord={ord_id}")
        try:
            if await _settle_live(store, md, notify, uid, L, st, lot, now_ms):
                save(store, uid, ledger, st)
        except Exception as exc:
            if okx.is_auth_lost(exc):
                raise
            log.warning("patient first settle %s: %s", uid, exc)
    else:
        info = await md.spot_instrument(inst)
        qty = round_down(lot_usdt * (1 - FEE_BUY) / px, info["lotSz"])
        if qty < info["minSz"]:
            return
        lot = {"id": st["next_id"], "inst": inst, "status": "selling", "buy_ts": now_ms, "cost": lot_usdt,
               "qty": qty, "buy_px": px, **extra}
        lot["target"] = _lot_target(lot, px, info["tickSz"])
        st["lots"].append(lot)
        st["next_id"] += 1
        st["last_buy"][inst] = now_ms
        save(store, uid, ledger, st)
        store.log(uid, "patient_buy_paper", f"{inst} {lot_usdt}")
        await prefs.gated(store, notify, "trades")(uid, t(L, _bought_key(lot), inst=inst, usdt=f"{lot_usdt:.2f}", px=_fmt(px), target=_fmt(lot["target"])))


# ---------- reporting ----------

async def summary(store, md, uid: int, ledger: str) -> dict:
    st = load(store, uid, ledger)
    prices: dict[str, float] = {}
    for inst in {l["inst"] for l in st["lots"]}:
        try:
            prices[inst] = await md.last_price(inst)
        except Exception:
            pass
    worst = 0.0
    oldest = 0.0
    now = time.time() * 1000
    for l in st["lots"]:
        px = prices.get(l["inst"])
        if px and l.get("buy_px"):
            worst = min(worst, (px / float(l["buy_px"]) - 1) * 100)
        oldest = max(oldest, (now - l["buy_ts"]) / 86_400_000)
    return {"lots": len(st["lots"]), "deployed": deployed(st), "unrealized": unrealized(st, prices),
            "realized": float(st["realized"]), "sold": len(st["closed"]), "worst_pct": worst, "oldest_days": oldest}


async def status_line(store, md, L: str, uid: int, live: bool) -> str:
    s = await summary(store, md, uid, "live" if live else "paper")
    return t(L, "patient_status", lots=s["lots"], deployed=f"{s['deployed']:.2f}", unreal=f"{s['unrealized']:+.2f}",
             realized=f"{s['realized']:+.2f}", sold=s["sold"], worst=f"{s['worst_pct']:.1f}", days=f"{s['oldest_days']:.0f}")
