from .base import Signal, Strategy
from .fast import FastMomentum
from .lottery import BreakoutLottery
from .trend import TrendDonchian

REGISTRY: dict[str, Strategy] = {s.id: s for s in (TrendDonchian(), BreakoutLottery(), FastMomentum())}
ALL_INSTRUMENTS = frozenset(i for s in REGISTRY.values() for i in s.instruments)
__all__ = ["Signal", "Strategy", "REGISTRY", "ALL_INSTRUMENTS", "TrendDonchian", "BreakoutLottery", "FastMomentum"]
