"""Exchange layer. Callers use `router` exactly as they used `okx_client`: a call that names a user goes to that
user's exchange, everything else (errors, pure helpers) is the OKX client's own. Users are on OKX unless recorded
otherwise. A user of another exchange is never sent to OKX: an operation their connector lacks raises."""
from __future__ import annotations

import inspect

import okx_client

from exchanges import binance

DEFAULT = "okx"
ADAPTERS = {"binance": binance}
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
