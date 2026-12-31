"""Copy-trading sleeve: mirror new positions of vetted public OKX lead traders, with OUR risk rules around them.

Data is OKX's public copy-trading API (no credentials). Nothing here copies another *bot* (closed bots such as Grok/Mira expose no
API or logic); it follows lead traders whose full public trade history we can check ourselves.

Selection (pure, same rule that was tested walk-forward on 90 days of public histories):
  * a lead trader needs >= MIN_TRADES closed trades in their public history,
  * a positive mean price return per trade AFTER round-trip costs,
  * the best MAX_TRADERS by that mean are followed; the list is rebuilt every REFRESH_S.

Following: when a followed trader opens a position on an allowed instrument, the engine opens its own position (our sizing, our
mandatory exchange-side stop STOP_PCT away) and closes it when the lead trader closes theirs (or after MAX_HOLD_MS).

Honest limits (measured, see README): the edge only exists with a WIDE stop. With the 8% stop used here the followed set had profit
factor 1.56 over the test half (1.82 first half, 1.29 second half); with a 2-3% stop it vanished (PF ~0.96). It is not a proven
method; the amount at risk is small by construction (1.5% of the sleeve per trade).
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import time

log = logging.getLogger("copytrade")

def _fmt_err(exc: BaseException) -> str:
    msg = str(exc).strip()
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


COST = 0.0024            # round-trip fees + slippage as a fraction of price (same as the backtest)
MIN_TRADES = 15
MAX_TRADERS = 15
STOP_PCT = 0.08          # our own protective stop, as a fraction of price
FRESH_MS = 15 * 60_000   # only mirror positions the lead opened in the last 15 minutes
MAX_HOLD_MS = 5 * 86_400_000
REFRESH_S = 6 * 3600
SORTS = ("pnl", "pnl_ratio", "aum", "win_ratio")

_state = {"codes": [], "meta": {}, "ts": 0.0, "running": False}


def trade_return(h: dict) -> float | None:
    """Price return of one closed lead-trader position (sign-adjusted for shorts), or None if the row is unusable."""
    try:
        o, c = float(h["openAvgPx"]), float(h["closeAvgPx"])
        return (1 if h["posSide"] == "long" else -1) * (c / o - 1) if o > 0 else None
    except (KeyError, TypeError, ValueError):
        return None


MAX_AVG_LEVERAGE = 20.0      # a public record built on very high leverage is not a record we want to mirror


def quality(rets: list[float]) -> float:
    """Risk-adjusted quality of chronological net returns: t-statistic of the mean, scaled by the share of equal-sized
    segments that made money and divided by (1 + drawdown relative to the total gain)."""
    n = len(rets)
    mean = sum(rets) / n
    sd = statistics.pstdev(rets)
    t_stat = mean / (sd / n ** 0.5) if sd > 0 else (n ** 0.5 if mean > 0 else 0.0)
    total = peak = worst = 0.0
    for r in rets:
        total += r
        peak = max(peak, total)
        worst = max(worst, peak - total)
    size = max(1, n // 4)
    segments = [sum(rets[i:i + size]) for i in range(0, n - size + 1, size)]
    consistency = sum(s > 0 for s in segments) / len(segments)
    return t_stat * consistency / (1.0 + (worst / total if total > 0 else 10.0))


def _average_leverage(hist: list[dict]) -> float | None:
    values = []
    for h in hist:
        try:
            values.append(float(h["lever"]))
        except (KeyError, TypeError, ValueError):
            continue
    return sum(values) / len(values) if values else None


def select_traders(histories: dict[str, list[dict]], *, min_trades: int = MIN_TRADES, top: int = MAX_TRADERS,
                   by_quality: bool = True) -> list[tuple[str, float, int]]:
    """Pure. -> [(uniqueCode, mean net return per trade, n)] best first. Only positive-expectancy traders with enough history
    and sane leverage, ranked by risk-adjusted quality (by_quality=False: the old raw-mean ranking, kept for comparison)."""
    ranked = []
    for code, hist in histories.items():
        rets = [r for r in (trade_return(h) for h in hist) if r is not None]
        if len(rets) < min_trades:
            continue
        mean = statistics.mean(rets) - COST
        if mean <= 0:
            continue
        lever = _average_leverage(hist)
        if by_quality and lever is not None and lever > MAX_AVG_LEVERAGE:
            continue
        ordered = sorted(hist, key=lambda h: int(h.get("closeTime") or 0))
        net = [r - COST for r in (trade_return(h) for h in ordered) if r is not None]
        score = quality(net) if by_quality else mean
        ranked.append((score, code, mean, len(rets)))
    ranked.sort(key=lambda x: -x[0])
    return [(code, mean, n) for _, code, mean, n in ranked[:top]]


def position_side(r: dict) -> str:
    """Side of an open lead position. In one-way mode OKX reports posSide "net" and the sign of subPos gives the side."""
    side = r.get("posSide")
    if side == "net":
        try:
            return "short" if float(r.get("subPos") or 0) < 0 else "long"
        except (TypeError, ValueError):
            return "long"
    return "long" if side == "long" else "short"


def fresh_signals(current: dict[str, list[dict]], allowed: frozenset | set, now_ms: int, code_meta: dict | None = None) -> list[dict]:
    """Pure. Positions a followed trader opened recently on an allowed instrument -> plain dicts the engine turns into Signals."""
    out = []
    for code, rows in current.items():
        for r in rows:
            try:
                opened = int(r["openTime"])
                inst = r["instId"]
                px = float(r["markPx"])
            except (KeyError, TypeError, ValueError):
                continue
            if inst not in allowed or not (0 <= now_ms - opened <= FRESH_MS) or px <= 0:
                continue
            side = position_side(r)
            stop = px * (1 - STOP_PCT) if side == "long" else px * (1 + STOP_PCT)
            out.append({"inst": inst, "side": side, "entry": px, "stop": stop, "opened": opened, "code": code, "sub_id": r.get("subPosId", "")})
    return out


def tag(code: str, sub_id: str) -> str:
    return f"copy:{code}:{sub_id}"


def parse_tag(reason: str) -> tuple[str, str] | None:
    if reason and reason.startswith("copy:"):
        parts = reason.split(":")
        if len(parts) >= 3:
            return parts[1], parts[2]
    return None


# ---------------------------------------------------------------- network side (kept thin; the logic above is pure)
async def _history(get, code: str, pages: int = 3) -> list[dict]:
    hist: list[dict] = []
    after = ""
    for _ in range(pages):
        p = {"instType": "SWAP", "uniqueCode": code, "limit": "100"}
        if after:
            p["after"] = after
        rows = await get("/api/v5/copytrading/public-subpositions-history", p, 3600.0)
        if not rows:
            break
        hist += rows
        after = rows[-1].get("subPosId", "")
        if len(rows) < 100 or not after:
            break
    return hist


def hides_positions(rows: list[dict] | None) -> bool:
    return bool(rows) and not any(r.get("instId") for r in rows)


def holds_losers(closed_mean: float, closed_n: int, rows: list[dict] | None) -> bool:
    """A record of closed trades looks good while the losers are simply kept open. True when the open positions are, on
    average, past our own stop, or when closing them now would erase the trader's positive average."""
    open_rets = []
    for r in rows or []:
        try:
            entry, mark = float(r["openAvgPx"]), float(r["markPx"])
        except (KeyError, TypeError, ValueError):
            continue
        if r.get("instId") and entry > 0 and mark > 0:
            open_rets.append((-1 if position_side(r) == "short" else 1) * (mark / entry - 1))
    if not open_rets:
        return False
    total = closed_mean * closed_n + sum(x - COST for x in open_rets)
    return sum(open_rets) / len(open_rets) < -STOP_PCT or total / (closed_n + len(open_rets)) <= 0


async def refresh(get) -> list[str]:
    """Rebuild the followed list from public data. `get(path, params, ttl)` is marketdata._get."""
    cands: dict[str, dict] = {}
    for sort in SORTS:
        for page in (1, 2):
            data = await get("/api/v5/copytrading/public-lead-traders", {"instType": "SWAP", "sortType": sort, "limit": "20", "page": str(page)}, 3600.0)
            for t in (data[0].get("ranks", []) if data else []):
                cands[t["uniqueCode"]] = t
    histories = {}
    for code in cands:
        try:
            histories[code] = await _history(get, code)
        except Exception as e:
            if "59269" in str(e):                # the leaderboard still lists a trader OKX no longer serves: skip it quietly
                log.debug("lead trader %s is gone: %s", code, e)
                continue
            log.warning("history %s failed: %s", code, _fmt_err(e))
        await asyncio.sleep(0.1)
    # Some leaders hide their open positions from the public API (rows without an instrument). They can never produce a
    # signal, so their place goes to the next qualified trader. The qualification rule itself is unchanged.
    chosen, unchecked = [], False
    for item in select_traders(histories, top=len(histories)):
        if len(chosen) >= MAX_TRADERS:
            break
        gone: set = set()
        rows = (await current_positions(get, [item[0]], gone)).get(item[0])
        if rows is None and not gone:                      # one retry: an unread book cannot be checked for open losses
            await asyncio.sleep(1.0)
            rows = (await current_positions(get, [item[0]], gone)).get(item[0])
        if rows is None:
            unchecked = unchecked or not gone
            continue
        if hides_positions(rows):
            log.debug("lead trader %s hides open positions", item[0])
            continue
        if holds_losers(item[1], item[2], rows):
            log.debug("lead trader %s is holding large open losses", item[0])
            continue
        chosen.append(item)
        await asyncio.sleep(0.1)
    if unchecked and not chosen and _state["codes"]:
        raise RuntimeError("no lead trader's open positions could be read")
    _state["codes"] = [c for c, _, _ in chosen]
    _state["meta"] = {c: {"mean": m, "n": n, "name": cands[c].get("nickName", "")} for c, m, n in chosen}
    _state["ts"] = time.time() - (REFRESH_S - 600 if unchecked else 0)     # look again soon at those left unchecked
    return _state["codes"]


def ensure_refresh(get) -> None:
    """Start a background refresh when the list is stale (never blocks the engine tick)."""
    if _state["running"] or time.time() - _state["ts"] < REFRESH_S:
        return
    _state["running"] = True

    async def run():
        try:
            await refresh(get)
        except Exception as e:
            log.warning("copy refresh failed: %s", _fmt_err(e))
            _state["ts"] = time.time() - REFRESH_S + 600       # retry in 10 minutes
        finally:
            _state["running"] = False

    asyncio.get_event_loop().create_task(run())


async def current_positions(get, codes: list[str], gone: set | None = None) -> dict[str, list[dict]]:
    async def one(code):
        try:
            return code, await get("/api/v5/copytrading/public-current-subpositions", {"instType": "SWAP", "uniqueCode": code, "limit": "100"}, 10.0)
        except Exception as e:
            if "59269" in str(e):                          # gone since the last refresh: stop polling it
                log.debug("lead trader %s is gone: %s", code, e)
                if gone is not None:
                    gone.add(code)
                _state["codes"] = [c for c in _state["codes"] if c != code]
            else:
                log.warning("current %s failed: %s", code, _fmt_err(e))
            return code, None
    return {c: rows for c, rows in await asyncio.gather(*(one(c) for c in codes)) if rows is not None}


async def signals(get, allowed, now_ms: int) -> list[dict]:
    ensure_refresh(get)
    codes = list(_state["codes"])
    if not codes:
        return []
    return fresh_signals(await current_positions(get, codes), allowed, now_ms, _state["meta"])


async def lead_open_ids(get, code: str) -> set[str] | None:
    """Sub-position ids a lead trader still holds, or None when the lookup failed (then we never close on a guess)."""
    cur = await current_positions(get, [code])
    if code not in cur:
        return None
    return {r.get("subPosId", "") for r in cur[code]}


def followed() -> list[dict]:
    return [{"code": c, **_state["meta"].get(c, {})} for c in _state["codes"]]
