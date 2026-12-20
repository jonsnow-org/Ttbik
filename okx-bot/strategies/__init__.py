from .base import Signal, Strategy
from .copy import CopyLeaders
from .grid import ShortGrid
from .lottery import BreakoutLottery
from .trend import TrendDonchian

REGISTRY: dict[str, Strategy] = {s.id: s for s in (TrendDonchian(), BreakoutLottery(), CopyLeaders(), ShortGrid())}
ALL_INSTRUMENTS = frozenset(i for s in REGISTRY.values() for i in s.instruments)
__all__ = ["Signal", "Strategy", "REGISTRY", "ALL_INSTRUMENTS", "TrendDonchian", "BreakoutLottery", "CopyLeaders", "ShortGrid"]
