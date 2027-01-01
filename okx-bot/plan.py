"""The paid plan (Telegram Stars): what it unlocks, and for whom it is free.

Paid, and only with real money: all three Auto modes, the copy-trading, 4H momentum, 4H breakout, meme breakout and Patient methods
and the automatic risk level; plus the analytics screen. Paper trading, manual mode, the Trend method and everything that protects money
(pause, close all, stops, managing open positions) are never paid. The owner (ADMIN_IDS) is never charged.
"""
from __future__ import annotations

import os

import config

STARS = int(os.getenv("QUANT_PRO_STARS", "350"))
PERIOD_SECONDS = 30 * 86_400                       # Telegram's only subscription period
# Free with real money: the Trend method, manual mode and the signal cards. Everything else automatic is paid.
PAID_METHODS = ("auto_smart", "auto1x", "auto", "copy", "momentum4h", "breakout4h", "volume4h", "lottery", "patient")
PAID_SLEEVES = ("wgrid", "deepdip", "copy", "momentum4h", "breakout4h", "breakout_alt", "breakout_fast", "volume4h", "momentum_x", "trend_x", "trend_x_wide", "momentum4h_wide", "breakout1h")


def enforced() -> bool:
    """Without an owner id nobody can be exempted or give payment support, so nothing is locked or sold."""
    return bool(config.ADMIN_IDS) and os.getenv("PAYWALL_ENABLED", "true").strip().lower() == "true"


def has_pro(store, uid: int) -> bool:
    return not enforced() or uid in config.ADMIN_IDS or store.subscription(uid) is not None


def locked(store, uid: int, live: bool) -> bool:
    """True when paid features must not open new real-money positions for this user."""
    return live and not has_pro(store, uid)
