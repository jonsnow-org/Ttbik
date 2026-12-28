from .base import Signal, Strategy
from .breakout import ChannelBreakout4H
from .copy import CopyLeaders
from .grid import ShortGrid
from .indicators import DailyIndicators
from .lottery import BreakoutLottery
from .momentum import TimeSeriesMomentum4H
from .trend import TrendDonchian

# Only strategies that passed the walk-forward rule are offered (mean reversion failed and is research-only).
REGISTRY: dict[str, Strategy] = {s.id: s for s in (TrendDonchian(), BreakoutLottery(), TimeSeriesMomentum4H(), ChannelBreakout4H(), CopyLeaders(), ShortGrid(), DailyIndicators())}
ALL_INSTRUMENTS = frozenset(i for s in REGISTRY.values() for i in s.instruments)
__all__ = ["Signal", "Strategy", "REGISTRY", "ALL_INSTRUMENTS", "TrendDonchian", "BreakoutLottery", "TimeSeriesMomentum4H", "ChannelBreakout4H", "CopyLeaders", "ShortGrid", "DailyIndicators"]
