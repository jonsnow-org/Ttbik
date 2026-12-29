"""Exchange layer. Callers use `router` exactly as they used `okx_client`: a call that names a user goes to that
user's exchange, everything else (errors, pure helpers) is the OKX client's own. Users are on OKX unless recorded
otherwise. A user of another exchange is never sent to OKX: an operation their connector lacks raises.

To add an exchange: write a connector module with the same operations and shapes as binance.py, and add it below."""
from __future__ import annotations

import inspect
import os

import okx_client

from exchanges import binance

DEFAULT = "okx"
ADAPTERS = {"binance": binance}
NAMES = {"okx": "OKX", "binance": "Binance"}
OKX_ONLY_METHODS = frozenset({"grid", "wgrid", "patient"})        # OKX's native grid bot; spot orders are not built elsewhere
USER_OPERATIONS = frozenset(
    name for name, fn in vars(okx_client).items()
    if inspect.isfunction(fn) and next(iter(inspect.signature(fn).parameters), None) == "tg_id")

_lookup = None


def set_lookup(lookup) -> None:
    """lookup(tg_id) -> exchange name or None."""
    global _lookup
    _lookup = lookup


def of(tg_id: int) -> str:
    return (_lookup(tg_id) if _lookup else None) or DEFAULT


def supports(tg_id: int, method: str) -> bool:
    return of(tg_id) == DEFAULT or method not in OKX_ONLY_METHODS


def max_amount(tg_id: int, amount: float) -> float:
    """A connector not yet proven on real accounts trades with at most this much (USDT) per user."""
    if of(tg_id) == DEFAULT:
        return amount
    return min(amount, float(os.getenv("NEW_EXCHANGE_MAX_AMOUNT", "100")))


async def instrument(tg_id: int, md, inst: str) -> dict:
    """Contract size, minimum and price tick on the user's own exchange."""
    if of(tg_id) == DEFAULT:
        return await md.instrument(inst)
    return await ADAPTERS[of(tg_id)].instrument(inst)


def is_rejected(exc: Exception) -> bool:
    """A connector's definitive refusal: nothing was created on the exchange."""
    return isinstance(exc, binance.Rejected)


class Router:
    def __getattr__(self, name: str):
        if name not in USER_OPERATIONS:
            return getattr(okx_client, name)

        def call(tg_id, *args, **kwargs):
            exchange = of(tg_id)
            if exchange == DEFAULT:
                return getattr(okx_client, name)(tg_id, *args, **kwargs)     # resolved now, so test patches apply
            fn = getattr(ADAPTERS.get(exchange), name, None)
            if fn is None:
                raise okx_client.OkxError(f"unsupported_on_{exchange}:{name}")
            return fn(tg_id, *args, **kwargs)

        return call


router = Router()
