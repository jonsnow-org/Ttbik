"""Fast 4-hour channel breakout on ten liquid perps, long only, with a 4xATR trailing stop.

A shorter 20-bar channel than `breakout4h` (55 bars): more entries and more activity in live Auto.
Developed on public OKX 4H candles, 2022-2026: the same rule on the five core coins and, checked
separately, on five other liquid coins it was not selected on (see RESEARCH.md 2027-01-01).
The BTC daily direction filter and every risk limit are the existing ones.
"""
from __future__ import annotations

from .breakout import ChannelBreakout4H


class FastBreakout4H(ChannelBreakout4H):
    id = "breakout_fast"
    instruments = tuple(f"{c}-USDT-SWAP" for c in ("BTC", "ETH", "SOL", "XRP", "DOGE", "BNB", "LINK", "ADA", "AVAX", "LTC"))
    risk_per_trade = 0.005
    max_positions = 4
    ENTRY_N, EMA_N, ATR_N, STOP_K, TRAIL_K = 20, 200, 14, 2.5, 4.0
