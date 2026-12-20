"""Market signal cards: a plain technical-indicator consensus (EMA 9/21/50, MACD, RSI, 24h momentum) on 1H candles for
gold, silver, oil, a few US stocks, HYPE, majors and memes. Like any indicator consensus it describes the CURRENT tape, it does not
predict it: no backtest in this project showed it to be profitable, so a card is a prompt to look, never a promise."""
from __future__ import annotations

import time
from dataclasses import dataclass

import marketdata

UNIVERSE = ("XAU-USDT-SWAP", "XAG-USDT-SWAP", "CL-USDT-SWAP", "TSLA-USDT-SWAP", "NVDA-USDT-SWAP", "AAPL-USDT-SWAP", "SPX-USDT-SWAP",
            "HYPE-USDT-SWAP", "BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "DOGE-USDT-SWAP", "PEPE-USDT-SWAP",
            "WIF-USDT-SWAP")
STRONG = 4              # |score| needed to show a card (score range -5..5)
MIN_ATR_PCT = 0.15      # a market that barely moves (closed stocks/gold at weekends) is not a signal
SCAN_TTL = 600


@dataclass
class Card:
    inst: str
    price: float
    chg24: float        # percent
    score: int
    rsi: float
    atr_pct: float      # 1H ATR as percent of price

    @property
    def side(self) -> str:
        return "long" if self.score > 0 else "short"

    @property
    def label(self) -> str:
        return ("strong_" if abs(self.score) >= STRONG else "") + ("buy" if self.score > 0 else "sell")

    @property
    def base(self) -> str:
        return self.inst.split("-")[0]


def _ema(xs: list[float], n: int) -> list[float]:
    k, out = 2 / (n + 1), [xs[0]]
    for x in xs[1:]:
        out.append(x * k + out[-1] * (1 - k))
    return out


def _rsi(cl: list[float], n: int = 14) -> float:
    gains = [max(b - a, 0) for a, b in zip(cl[-n - 1:-1], cl[-n:])]
    losses = [max(a - b, 0) for a, b in zip(cl[-n - 1:-1], cl[-n:])]
    g, l = sum(gains) / n, sum(losses) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def card_from(inst: str, cs: list) -> Card | None:
    """Pure: candles (oldest first, >= 60) -> Card (score may be weak) or None when data is unusable/flat."""
    if len(cs) < 60:
        return None
    cl = [c.c for c in cs]
    last = cl[-1]
    atr = sum(max(c.h - c.l, abs(c.h - p.c), abs(c.l - p.c)) for p, c in zip(cs[-15:-1], cs[-14:])) / 14
    atr_pct = atr / last * 100
    if atr_pct < MIN_ATR_PCT:
        return None
    e9, e21, e50 = _ema(cl, 9)[-1], _ema(cl, 21)[-1], _ema(cl, 50)[-1]
    macd = [a - b for a, b in zip(_ema(cl, 12), _ema(cl, 26))]
    hist = macd[-1] - _ema(macd, 9)[-1]
    rsi = _rsi(cl)
    chg = (last / cl[-25] - 1) * 100 if len(cl) > 25 else 0.0
    score = (1 if e9 > e21 else -1) + (1 if last > e50 else -1) + (1 if hist > 0 else -1) \
        + (1 if rsi >= 55 else -1 if rsi <= 45 else 0) + (1 if chg >= 1 else -1 if chg <= -1 else 0)
    return Card(inst, last, chg, score, rsi, atr_pct)


_cache: dict = {"ts": 0.0, "cards": []}


async def scan(md=marketdata, now: float | None = None, force: bool = False) -> list[Card]:
    """Strong cards only, strongest first. Cached for 10 minutes so many users share one scan."""
    now = now or time.time()
    if not force and now - _cache["ts"] < SCAN_TTL:
        return _cache["cards"]
    import asyncio

    async def one(inst):
        try:
            return card_from(inst, await md.candles(inst, "1H", 100))
        except Exception:
            return None

    out = [c for c in await asyncio.gather(*(one(i) for i in UNIVERSE)) if c and abs(c.score) >= STRONG]
    out.sort(key=lambda c: (-abs(c.score), -abs(c.chg24)))
    _cache.update(ts=now, cards=out)
    return out


def trade_levels(card_price: float, atr_pct: float, side: str) -> tuple[float, float]:
    """Stop at 1.5x the 1H ATR (clamped 0.8%..4%) and a target at twice that distance."""
    d = min(max(1.5 * atr_pct / 100, 0.008), 0.04)
    return (card_price * (1 - d), card_price * (1 + 2 * d)) if side == "long" else (card_price * (1 + d), card_price * (1 - 2 * d))
