from .base import Signal, Strategy
from .breakout import AltBreakout4H, ChannelBreakout4H
from .breakout_fast import FastBreakout4H
from .copy import CopyLeaders
from .deepdip import DeepDip
from .expansion import HourlyBreakout, WideFilteredTrend4H, WideMomentum4H
from .extra import FilteredTrend4H, StrongMomentum4H
from .grid import ShortGrid
from .indicators import DailyIndicators
from .lottery import BreakoutLottery
from .momentum import TimeSeriesMomentum4H
from .trend import TrendDonchian
from .volume import VolumeBreakout4H
from .weekend import WeekendGrid

# Only strategies that passed the walk-forward rule are offered (mean reversion failed and is research-only).
REGISTRY: dict[str, Strategy] = {s.id: s for s in (TrendDonchian(), BreakoutLottery(), TimeSeriesMomentum4H(), ChannelBreakout4H(), AltBreakout4H(), FastBreakout4H(), VolumeBreakout4H(), StrongMomentum4H(), FilteredTrend4H(), CopyLeaders(), ShortGrid(), DailyIndicators(), DeepDip(), WeekendGrid(), WideFilteredTrend4H(), WideMomentum4H(), HourlyBreakout())}
ALL_INSTRUMENTS = frozenset(i for s in REGISTRY.values() for i in s.instruments)
__all__ = ["Signal", "Strategy", "REGISTRY", "ALL_INSTRUMENTS", "TrendDonchian", "BreakoutLottery", "TimeSeriesMomentum4H", "ChannelBreakout4H", "AltBreakout4H", "FastBreakout4H", "VolumeBreakout4H", "StrongMomentum4H", "FilteredTrend4H", "CopyLeaders", "ShortGrid", "DailyIndicators", "DeepDip", "WeekendGrid", "WideFilteredTrend4H", "WideMomentum4H", "HourlyBreakout"]
