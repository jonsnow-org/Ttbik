"""Short contract-grid sleeve (OKX native grid bot, direction short) for confirmed downtrends.

Rule (reworked 2026-12-28, see RESEARCH.md; picked on mid-2022..2024, checked on 2025-2026):
  * only when the daily close is below its EMA20 AND daily ADX14 >= 20,
  * range from 0.8*w below to 1.2*w above the current price, w = 2.5 * daily ATR% clamped to 4%..15%,
  * cell width ~1.5% (N = 2w / 0.015, 4..40 cells), 2x leverage, protective stop 3% above the range top,
  * closed when its total profit reaches 2% of its notional, else after 7 days.
Honest limits: profitable over the whole test but 2024 and 2025 lost, and the summed drawdown reached half a grid's notional.
Everything here is pure (no I/O) so it is unit-tested; the engine places/monitors the real OKX bot.
"""
from __future__ import annotations

from marketdata import Candle

ADX_MIN = 20.0
EMA_N = 20
WIDTH_MULT = 2.5
W_MIN, W_MAX = 0.04, 0.15
CELLS = 4                # 2026-12-29: 4 wide cells beat ~18 narrow ones on every coin and need a quarter of the money
FLOOR_RISK = 0.02        # a small account may open the exchange-minimum grid only if its stop costs at most this share
STOP_PCT = 0.03          # stop above the range top
MAX_DAYS = 7
TAKE_PROFIT = 0.02       # total profit (cells + open) as a share of the notional
LEV = 2
FEE = 0.0008             # per fill, same conservative figure as the backtest
UP, DOWN = 1.2, 0.8      # range = price*(1-0.8w) .. price*(1+1.2w)
MIN_MARGIN_USDT = 2.0    # fallback floor only; the real minimum is read from OKX (marketdata.grid_min_investment) before every creation


def grid_params(daily: list[Candle]) -> dict | None:
    """Return {'w','n'} when a short grid is allowed right now, else None."""
    from strategies.base import adx, atr, ema        # lazy: strategies/grid.py imports this module at class-definition time
    if len(daily) < 60:
        return None
    a = adx(daily, 14)
    last = daily[-1].c
    if a is None or a < ADX_MIN or last >= ema([c.c for c in daily], EMA_N):
        return None
    w = min(max(WIDTH_MULT * atr(daily, 14) / last, W_MIN), W_MAX)
    return {"w": w, "n": CELLS}


def levels(price: float, w: float) -> tuple[float, float, float]:
    """(lo, hi, stop_px) for a grid started at `price`."""
    lo, hi = price * (1 - DOWN * w), price * (1 + UP * w)
    return lo, hi, hi * (1 + STOP_PCT)


def simulate_short(bars: list[Candle], p0: float, lo: float, hi: float, n: int, max_bars: int = MAX_DAYS * 24,
                   take_profit: float | None = TAKE_PROFIT) -> tuple[float, str]:
    """Replay a short grid on hourly bars. -> (pnl as a fraction of the grid's notional, 'running' | 'stop' | 'target' | 'time').
    Cells below the start price begin short at p0; a cell is sold at its upper line and bought back at its lower line."""
    lines = [lo + (hi - lo) * k / n for k in range(n + 1)]
    per = 1.0 / n
    held = [lines[k] < p0 for k in range(n)]
    ent = [p0 if held[k] else 0.0 for k in range(n)]
    real = -per * FEE * sum(held)
    stop_px = hi * (1 + STOP_PCT)

    def mtm(px: float) -> float:
        return sum(per * (1 - px / ent[k]) - per * FEE for k in range(n) if held[k])

    for i, b in enumerate(bars):
        path = [b.o, b.l, b.h, b.c] if b.c >= b.o else [b.o, b.h, b.l, b.c]
        prev = path[0]
        for px in path[1:]:
            for k in range(n):
                if px > prev and not held[k] and prev <= lines[k + 1] <= px:        # price rose through the cell top: sell (open short)
                    held[k], ent[k] = True, lines[k + 1]
                    real -= per * FEE
                elif px < prev and held[k] and px <= lines[k] <= prev:              # price fell through the cell bottom: buy back
                    held[k] = False
                    real += per * (ent[k] / lines[k] - 1) - per * FEE
            prev = px
        if b.c > stop_px:
            return real + mtm(b.c), "stop"
        if take_profit is not None and real + mtm(b.c) >= take_profit:
            return real + mtm(b.c), "target"
        if i + 1 >= max_bars:
            return real + mtm(b.c), "time"
    return real + (mtm(bars[-1].c) if bars else 0.0), "running"


def grid_tag(algo_id: str, lo: float, hi: float, n: int) -> str:
    return f"grid:{algo_id}:{lo:.10g}:{hi:.10g}:{n}"


def parse_tag(reason: str) -> dict | None:
    if reason and reason.startswith("grid:"):
        try:
            _, algo, lo, hi, n = reason.split(":")
            return {"algo": algo, "lo": float(lo), "hi": float(hi), "n": int(n)}
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------- weekend grid (neutral, gold / commodity / stock perps)
WEEKEND_CELLS = 6
WEEKEND_WIDTH = 1.5           # x the average daily range of the last 12 days
WEEKEND_STOP = 1.5            # stops this many half-widths beyond each edge
WEEKEND_W_MIN, WEEKEND_W_MAX = 0.005, 0.20
WEEKEND_MAX_MS = 48 * 3_600_000        # Friday 21:00 UTC -> Sunday 21:00 UTC


def weekend_levels(price: float, w: float) -> tuple[float, float, float, float]:
    """(lo, hi, lower stop, upper stop) of a neutral grid centred on `price`."""
    lo, hi = price * (1 - w), price * (1 + w)
    return lo, hi, lo - WEEKEND_STOP * w * price, hi + WEEKEND_STOP * w * price


def simulate_neutral(bars: list[Candle], p0: float, lo: float, hi: float, n: int) -> tuple[float, str]:
    """Paper replay of a neutral grid -> (P&L as a share of the notional, 'stop' | 'running'). Cells under the start
    price buy low / sell high, cells above sell high / buy low; nothing is held at the start."""
    w = (hi - lo) / (hi + lo)
    stop_lo, stop_hi = lo - WEEKEND_STOP * w * p0, hi + WEEKEND_STOP * w * p0
    step, q = (hi - lo) / n, 1.0 / n
    cells = [[lo + i * step, lo + (i + 1) * step, 1 if lo + (i + 0.5) * step < p0 else -1, None] for i in range(n)]
    real, px = 0.0, p0

    def mtm(x: float) -> float:
        return sum(d * q * (x / e - 1) for _, _, d, e in cells if e)

    for bar in bars:
        for x in ((bar.o, bar.l, bar.h, bar.c) if bar.c >= bar.o else (bar.o, bar.h, bar.l, bar.c)):
            up = x > px
            for c in cells:
                a, b, d, e = c
                enter, leave = (a, b) if d > 0 else (b, a)
                if e is None and ((d > 0 and not up and px > enter >= x) or (d < 0 and up and px < enter <= x)):
                    c[3] = enter
                    real -= q * FEE
                elif e is not None and ((d > 0 and up and px < leave <= x) or (d < 0 and not up and px > leave >= x)):
                    real += d * q * (leave / e - 1) - q * FEE
                    c[3] = None
            px = x
            if x <= stop_lo or x >= stop_hi:
                return real + mtm(x) - sum(q * FEE for c in cells if c[3]), "stop"
    return real + mtm(px), "running"
