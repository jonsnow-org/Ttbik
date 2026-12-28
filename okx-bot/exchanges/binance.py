"""Binance USDS-M futures connector. It answers the engine's calls in the same shapes the OKX client returns, so the
engine's safeguards (exchange stop, watchdog, idempotent entry, reconciliation from the exchange) work unchanged.

Units: a "contract" is one Binance quantity unit; `ct_val` is how many coins it stands for (1, or 1000 for the 1000x
symbols). Prices given to and returned by this module are per coin, like OKX's.

Linking (no secret ever leaves the server): the bot creates an Ed25519 key pair, the user registers the PUBLIC key on
Binance and sends back the API key, which is useless without the private key. The private key is stored encrypted with
BOT_KEYS_SECRET (generated on the server by deploy.sh). Keys that can withdraw or move funds are refused.

One-way position mode only. Built from Binance's published API; not yet run against a real account."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import os
import time
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import config
import okx_client
from okx_client import OkxError, TransientOkxError, fmt_num

SPOT = "https://api.binance.com"
FUTURES = "https://fapi.binance.com"
FORBIDDEN = ("enableWithdrawals", "enableInternalTransfer", "permitsUniversalTransfer")
OWN_PREFIXES = ("bx", "sl")                 # client ids of the orders this bot places; anything else is the user's
HISTORY_WINDOWS = 13                        # 7-day windows: Binance serves at most 3 months of trades


class Rejected(OkxError):
    """Binance refused the request: nothing was created."""


class SymbolUnavailable(OkxError):
    pass


# ---------- key storage ----------

def _dir(tg_id: int) -> Path:
    return Path(config.DATA_DIR) / "users" / str(int(tg_id))


def _cipher() -> Fernet:
    secret = os.getenv("BOT_KEYS_SECRET", "")
    if len(secret) < 32:
        raise OkxError("binance_key_storage_not_configured")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def _write(path: Path, payload: dict) -> None:
    data = _cipher().encrypt(json.dumps(payload).encode())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _read(path: Path) -> dict:
    try:
        return json.loads(_cipher().decrypt(path.read_bytes()))
    except (OSError, ValueError, InvalidToken):
        raise OkxError("binance not logged in") from None


def storage_ready() -> bool:
    return len(os.getenv("BOT_KEYS_SECRET", "")) >= 32


def begin_key(tg_id: int) -> str:
    """A fresh pending key pair; returns the public key (PEM) the user registers on Binance."""
    private = Ed25519PrivateKey.generate()
    pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    _write(_dir(tg_id) / "binance.pending", {"private": pem})
    return private.public_key().public_bytes(serialization.Encoding.PEM,
                                             serialization.PublicFormat.SubjectPublicKeyInfo).decode().strip()


async def finish_key(tg_id: int, api_key: str) -> None:
    """Verify the API key against the pending private key; store it only if it is safe and can trade."""
    creds = {"api_key": api_key.strip(), "private": _read(_dir(tg_id) / "binance.pending")["private"]}
    check_permissions(await _signed(creds, "GET", SPOT, "/sapi/v1/account/apiRestrictions"))
    if (await _signed(creds, "GET", FUTURES, "/fapi/v1/positionSide/dual")).get("dualSidePosition") is not False:
        raise OkxError("binance_hedge_mode")
    _write(_dir(tg_id) / "binance.json", creds)
    (_dir(tg_id) / "binance.pending").unlink(missing_ok=True)


def check_permissions(restrictions: dict) -> None:
    """Refuse a key that can take money out, one that cannot be judged, and one that cannot trade futures."""
    if any(restrictions.get(name) is not False for name in FORBIDDEN):
        raise OkxError("binance_key_can_move_funds")
    if restrictions.get("enableFutures") is not True:
        raise OkxError("binance_key_cannot_trade")


def api_key_configured(tg_id: int) -> bool:
    return (_dir(tg_id) / "binance.json").is_file()


def remove_api_key(tg_id: int) -> None:
    for name in ("binance.json", "binance.pending"):
        (_dir(tg_id) / name).unlink(missing_ok=True)


async def login_status(tg_id: int) -> str:
    return "logged_in" if api_key_configured(tg_id) else "logged_out"


async def logout(tg_id: int) -> None:
    remove_api_key(tg_id)


def _credentials(tg_id: int) -> dict:
    return _read(_dir(tg_id) / "binance.json")


# ---------- HTTP ----------

def signature(private_pem: str, query: str) -> str:
    key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    return base64.b64encode(key.sign(query.encode())).decode()


async def _http(method: str, url: str, headers: dict) -> tuple[int, object]:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(method, url, headers=headers)
        return response.status_code, response.json()
    except (httpx.HTTPError, ValueError):
        raise TransientOkxError("binance network error") from None          # the URL carries the signature: never log it


def _fail(status: int, data: object) -> None:
    code = data.get("code") if isinstance(data, dict) else None
    if code == -4046:                       # margin type already set
        return
    if status == 451:
        raise OkxError("binance_restricted_location")
    if code == -2013:
        raise OkxError("binance order does not exist")
    if code in (-2014, -2015, -1022):
        raise OkxError("binance invalid api key, signature or IP")
    if status in (408, 418, 429) or status >= 500 or code in (-1001, -1003, -1007, -1008, -1021):
        raise TransientOkxError(f"binance network or rate limit (code {code})")          # outcome unknown
    message = str(data.get("msg") or "")[:80] if isinstance(data, dict) else ""
    raise Rejected(f"binance refused (code {code}): {message}")


async def _signed(creds: dict, method: str, base: str, path: str, params: dict | None = None) -> object:
    query = urlencode({**(params or {}), "recvWindow": 5000, "timestamp": int(time.time() * 1000)})
    url = f"{base}{path}?{query}&signature={quote(signature(creds['private'], query), safe='')}"
    status, data = await _http(method, url, {"X-MBX-APIKEY": creds["api_key"]})
    if status != 200:
        _fail(status, data)
    return data


async def _call(tg_id: int, method: str, path: str, params: dict | None = None) -> object:
    return await _signed(_credentials(tg_id), method, FUTURES, path, params)


# ---------- instruments (public data) ----------

_symbols: dict = {"at": 0.0, "rows": {}}


async def _exchange_symbols() -> dict:
    if time.time() - _symbols["at"] > 3600 or not _symbols["rows"]:
        status, data = await _http("GET", f"{FUTURES}/fapi/v1/exchangeInfo", {})
        if status != 200:
            _fail(status, data)
        _symbols.update(at=time.time(), rows={s["symbol"]: s for s in data.get("symbols", [])
                                              if s.get("status") == "TRADING" and s.get("contractType") == "PERPETUAL"})
    return _symbols["rows"]


async def symbol(inst: str) -> tuple[str, int]:
    """'BTC-USDT-SWAP' -> ('BTCUSDT', coins per quantity unit)."""
    coin = inst.split("-")[0]
    rows = await _exchange_symbols()
    for name, mult in ((f"{coin}USDT", 1), (f"1000{coin}USDT", 1000)):
        if name in rows:
            return name, mult
    raise SymbolUnavailable(f"binance has no {coin} perpetual")


async def instrument(inst: str) -> dict:
    """Same keys as marketdata.instrument. minSz also satisfies Binance's minimum order value."""
    name, mult = await symbol(inst)
    filters = {f["filterType"]: f for f in (await _exchange_symbols())[name]["filters"]}
    lot = filters.get("MARKET_LOT_SIZE") or filters["LOT_SIZE"]
    step, minimum = Decimal(lot["stepSize"]), Decimal(lot["minQty"])
    notional = Decimal(str((filters.get("MIN_NOTIONAL") or {}).get("notional") or 0))
    if notional > 0:
        status, data = await _http("GET", f"{FUTURES}/fapi/v1/premiumIndex?symbol={name}", {})
        if status != 200:
            _fail(status, data)
        needed = notional * Decimal("1.02") / Decimal(str(data["markPrice"]))     # 2% room for the price to move
        minimum = max(minimum, (needed / step).to_integral_value(rounding=ROUND_CEILING) * step)
    tick = Decimal(filters["PRICE_FILTER"]["tickSize"]) / mult
    return {"ctVal": float(mult), "minSz": float(minimum), "lotSz": float(step), "tickSz": float(tick)}


def _inst(symbol_name: str) -> tuple[str, int]:
    base, mult = symbol_name[:-4], 1
    if base.startswith("1000") and len(base) > 4:
        base, mult = base[4:], 1000
    return f"{base}-USDT-SWAP", mult


async def _price(inst: str, value: float) -> tuple[str, str]:
    """(symbol, price in Binance units rounded to its tick)."""
    name, mult = await symbol(inst)
    filters = {f["filterType"]: f for f in (await _exchange_symbols())[name]["filters"]}
    tick = float(filters["PRICE_FILTER"]["tickSize"])
    return name, fmt_num(okx_client.round_to_step(float(Decimal(str(value)) * mult), tick))


# ---------- account ----------

async def usdt_balance(tg_id: int) -> dict:
    for row in await _call(tg_id, "GET", "/fapi/v3/balance"):
        if row.get("asset") == "USDT":
            return {"available": float(row.get("availableBalance") or 0),
                    "equity": float(row.get("balance") or 0) + float(row.get("crossUnPnl") or 0)}
    return {"available": 0.0, "equity": 0.0}


async def open_positions(tg_id: int) -> list[dict]:
    out = []
    for row in await _call(tg_id, "GET", "/fapi/v3/positionRisk"):
        amount, name = float(row.get("positionAmt") or 0), str(row.get("symbol") or "")
        if not amount or not name.endswith("USDT"):
            continue
        if str(row.get("positionSide") or "BOTH") != "BOTH":
            raise OkxError("binance_hedge_mode")
        inst, mult = _inst(name)
        out.append({"instId": inst, "pos": str(amount), "posSide": "net", "mgnMode": "isolated", "posId": "",
                    "avgPx": str(float(row.get("entryPrice") or 0) / mult)})
    return out


async def pos_mode(tg_id: int) -> str:
    if (await _call(tg_id, "GET", "/fapi/v1/positionSide/dual")).get("dualSidePosition") is not False:
        raise OkxError("binance_hedge_mode")
    return "net_mode"


async def set_leverage(tg_id: int, inst: str, lever: int, mode: str) -> None:
    name, _ = await symbol(inst)
    await _call(tg_id, "POST", "/fapi/v1/marginType", {"symbol": name, "marginType": "ISOLATED"})
    await _call(tg_id, "POST", "/fapi/v1/leverage", {"symbol": name, "leverage": int(lever)})


# ---------- orders ----------

def _order_row(row: dict, mult: int) -> dict:
    state = {"NEW": "live", "PARTIALLY_FILLED": "partially_filled", "FILLED": "filled"}.get(row.get("status"), "canceled")
    return {"ordId": str(row.get("orderId") or ""), "clOrdId": row.get("clientOrderId"), "state": state,
            "accFillSz": str(row.get("executedQty") or 0), "avgPx": str(float(row.get("avgPrice") or 0) / mult)}


async def order_details(tg_id: int, inst: str, *, ord_id: str | None = None, cl_ord_id: str | None = None) -> dict:
    name, mult = await symbol(inst)
    if not ord_id and not cl_ord_id:
        raise OkxError("order_identifier_required")
    key = {"orderId": ord_id} if ord_id else {"origClientOrderId": cl_ord_id}
    return _order_row(await _call(tg_id, "GET", "/fapi/v1/order", {"symbol": name, **key}), mult)


async def cancel_order(tg_id: int, inst: str, *, ord_id: str | None = None, cl_ord_id: str | None = None) -> dict:
    name, mult = await symbol(inst)
    if not ord_id and not cl_ord_id:
        raise OkxError("order_identifier_required")
    key = {"orderId": ord_id} if ord_id else {"origClientOrderId": cl_ord_id}
    return _order_row(await _call(tg_id, "DELETE", "/fapi/v1/order", {"symbol": name, **key}), mult)


async def _open_algos(tg_id: int, inst: str) -> list[dict]:
    name, _ = await symbol(inst)
    data = await _call(tg_id, "GET", "/fapi/v1/openAlgoOrders", {"symbol": name})
    if not isinstance(data, list):
        raise OkxError("algo_orders_bad_payload")
    return data


def _own(row: dict) -> bool:
    return str(row.get("clientAlgoId") or "").startswith(OWN_PREFIXES)


async def _cancel_algo(tg_id: int, algo_id) -> None:
    await _call(tg_id, "DELETE", "/fapi/v1/algoOrder", {"algoId": algo_id})


async def _cancel_own_stops(tg_id: int, inst: str) -> None:
    for row in await _open_algos(tg_id, inst):
        if _own(row):
            await _cancel_algo(tg_id, row["algoId"])


async def _protect(tg_id: int, inst: str, side: str, contracts: float, trigger: float, kind: str, client_id: str) -> str:
    """A reduce-only stop or take-profit: it can only shrink the position, never open one."""
    name, price = await _price(inst, trigger)
    row = await _call(tg_id, "POST", "/fapi/v1/algoOrder", {
        "algoType": "CONDITIONAL", "symbol": name, "side": "SELL" if side == "long" else "BUY", "type": kind,
        "quantity": fmt_num(contracts), "reduceOnly": "true", "triggerPrice": price, "workingType": "MARK_PRICE",
        "clientAlgoId": client_id[:36]})
    if not row.get("algoId"):
        raise OkxError("stop_place_rejected")
    return str(row["algoId"])


async def place_stop(tg_id: int, inst: str, side: str, contracts: float, stop: float, pos_mode_: str, td_mode: str,
                     cl_ord_id: str) -> str:
    return await _protect(tg_id, inst, side, contracts, stop, "STOP_MARKET", cl_ord_id)


async def place_market(tg_id: int, inst: str, side: str, contracts: float, stop: float, tp: float | None, tick: float,
                       mode: str, cl_ord_id: str | None = None) -> dict:
    """Market entry, then its stop on the exchange. If the stop cannot be placed, the engine's watchdog sees an
    unprotected position on its next cycle and places one or closes."""
    name, mult = await symbol(inst)
    await _cancel_own_stops(tg_id, inst)          # left over from an earlier position: it must not act on this one
    client_id = (cl_ord_id or hashlib.sha256(f"{tg_id}{inst}{time.time()}".encode()).hexdigest())[:32]
    row = await _call(tg_id, "POST", "/fapi/v1/order", {
        "symbol": name, "side": "BUY" if side == "long" else "SELL", "type": "MARKET", "quantity": fmt_num(contracts),
        "newClientOrderId": client_id, "newOrderRespType": "RESULT"})
    filled = float(row.get("executedQty") or 0)
    if filled > 0:
        orders = [("STOP_MARKET", stop, "bx" + client_id[:30])]
        if tp:
            orders.append(("TAKE_PROFIT_MARKET", tp, "bxt" + client_id[:30]))
        for kind, level, algo_client_id in orders:
            for attempt in range(3):
                try:
                    await _protect(tg_id, inst, side, filled, level, kind, algo_client_id)
                    break
                except Rejected:
                    break
                except OkxError:
                    await asyncio.sleep(1 + attempt)
    return _order_row(row, mult)


async def pending_algo_orders(tg_id: int, inst: str) -> list[dict]:
    out = []
    for row in await _open_algos(tg_id, inst):
        _, mult = _inst(str(row.get("symbol") or ""))
        kind = str(row.get("orderType") or row.get("type") or "")
        stop = kind in ("STOP_MARKET", "STOP")
        out.append({"instId": inst, "side": str(row.get("side") or "").lower(), "algoId": str(row.get("algoId") or ""),
                    "slTriggerPx": str(float(row.get("triggerPrice") or 0) / mult) if stop else "0",
                    "state": "live", "sz": str(row.get("quantity") or 0), "posSide": "net", "ordType": "conditional",
                    "closeFraction": "1" if str(row.get("closePosition")).lower() == "true" else "",
                    "own": _own(row)})
    return out


algo_orders = pending_algo_orders


async def tighten_stop(tg_id: int, inst: str, side: str, contracts: float, new_stop: float, pos_mode_: str) -> float:
    """Binance cannot amend these orders: place the tighter stop first, then cancel the old ones, so the position is
    never without one. Never loosens. Only this bot's own stops are touched."""
    closing = "sell" if side == "long" else "buy"
    mine = [r for r in await pending_algo_orders(tg_id, inst)
            if r["own"] and r["side"] == closing and float(r["slTriggerPx"]) > 0]
    if not mine:
        raise OkxError("stop_order_missing")
    best = (max if side == "long" else min)(mine, key=lambda r: float(r["slTriggerPx"]))
    old = float(best["slTriggerPx"])
    if (side == "long" and new_stop <= old) or (side == "short" and new_stop >= old):
        return old
    client_id = "bx" + hashlib.sha256(f"{tg_id}:{inst}:{new_stop}:{time.time()}".encode()).hexdigest()[:30]
    await _protect(tg_id, inst, side, contracts, new_stop, "STOP_MARKET", client_id)
    for row in mine:
        try:
            await _cancel_algo(tg_id, row["algoId"])
        except OkxError:
            pass                                  # a looser extra reduce-only stop is harmless; next tighten removes it
    return new_stop


async def close_position(tg_id: int, inst: str, mode: str, side: str, expected_contracts: float | None = None,
                         expected_position_id: str | None = None) -> dict:
    """Close with a reduce-only market order, only while the position still matches what the bot opened."""
    name, _ = await symbol(inst)
    matching = [p for p in await open_positions(tg_id) if p["instId"] == inst]
    if not matching:
        await _cancel_own_stops(tg_id, inst)
        return {"already_closed": True}
    signed = float(matching[0]["pos"])
    if ("long" if signed > 0 else "short") != side:
        raise OkxError("manual_position_side_mismatch; refusing_to_close_unrelated_exposure")
    if expected_contracts is not None and abs(abs(signed) - abs(float(expected_contracts))) > max(
            abs(float(expected_contracts)) * 0.005, 1e-8):
        raise OkxError("manual_position_size_mismatch; refusing_to_close_unrelated_exposure")
    result = await _call(tg_id, "POST", "/fapi/v1/order", {
        "symbol": name, "side": "SELL" if side == "long" else "BUY", "type": "MARKET",
        "quantity": fmt_num(abs(signed)), "reduceOnly": "true", "newOrderRespType": "RESULT"})
    if float(result.get("executedQty") or 0) >= abs(signed) * 0.995:
        await _cancel_own_stops(tg_id, inst)      # only once flat: until then the stop keeps protecting
    return result


async def close_managed(tg_id: int, managed: list[dict]) -> tuple[int, int]:
    closed = skipped = 0
    for p in managed:
        if str(p.get("reason_open") or "").startswith("grid:"):
            skipped += 1
            continue
        try:
            await close_position(tg_id, p["inst"], "net_mode", p["side"], expected_contracts=p.get("contracts"))
            closed += 1
        except OkxError:
            skipped += 1
    return closed, skipped


# ---------- closed positions, rebuilt from the account's fills ----------

def lifetimes(trades: list[dict], current: float) -> list[list[dict]]:
    """Closed position lifetimes, newest first, walking back from the current size."""
    out, open_group, after = [], None, Decimal(str(current))
    for trade in sorted(trades, key=lambda r: (r["time"], r["id"]), reverse=True):
        qty = Decimal(str(trade["qty"])) * (1 if trade["side"] == "BUY" else -1)
        before = after - qty
        if after == 0:
            open_group = []
        if open_group is not None:
            if before * after < 0:                 # one fill closed one side and opened the other: not the bot's doing
                open_group = None
            else:
                open_group.append(trade)
                if before == 0:
                    out.append(open_group[::-1])
                    open_group = None
        after = before
    return out


def history_row(inst: str, mult: int, group: list[dict], funding: float) -> dict:
    direction = "long" if group[0]["side"] == "BUY" else "short"
    entries = [t for t in group if (t["side"] == "BUY") == (direction == "long")]
    exits = [t for t in group if t not in entries]

    def average(rows):
        return sum(float(t["price"]) * float(t["qty"]) for t in rows) / sum(float(t["qty"]) for t in rows) / mult

    size = fmt_num(float(sum(Decimal(str(t["qty"])) for t in entries)))
    fees = sum(float(t.get("commission") or 0) for t in group if t.get("commissionAsset") == "USDT")
    return {"instId": inst, "posId": f"bn{group[0]['orderId']}", "direction": direction,
            "cTime": str(group[0]["time"]), "uTime": str(group[-1]["time"]), "openOrdId": str(group[0]["orderId"]),
            "openAvgPx": str(average(entries)), "closeAvgPx": str(average(exits)), "openMaxPos": size,
            "closeTotalPos": size, "type": "",
            "realizedPnl": str(sum(float(t.get("realizedPnl") or 0) for t in group) - fees + funding)}


async def position_history(tg_id: int, inst: str, limit: int = 100) -> list[dict]:
    """Closed positions of this symbol, with realised profit after USDT fees and funding."""
    name, mult = await symbol(inst)
    current = sum(float(p["pos"]) for p in await open_positions(tg_id) if p["instId"] == inst)
    trades, end, groups = [], int(time.time() * 1000), []
    week = 7 * 86_400_000
    for _ in range(HISTORY_WINDOWS):
        rows = await _call(tg_id, "GET", "/fapi/v1/userTrades",
                           {"symbol": name, "startTime": end - week + 1, "endTime": end, "limit": 1000})
        trades += rows
        end -= week
        groups = lifetimes(trades, current)
        if groups:                                 # the newest closed position is complete: enough to reconcile
            break
    if not current:
        await _cancel_own_stops(tg_id, inst)       # the position is gone: its leftover stop or take profit goes too
    out = []
    for group in groups[:max(1, limit)]:
        income = await _call(tg_id, "GET", "/fapi/v1/income",
                             {"symbol": name, "incomeType": "FUNDING_FEE", "startTime": group[0]["time"],
                              "endTime": group[-1]["time"], "limit": 1000})
        out.append(history_row(inst, mult, group, sum(float(r.get("income") or 0) for r in income)))
    return out


# ---------- OKX-only features: nothing to report on Binance ----------

async def grid_orders(tg_id: int) -> list[dict]:
    return []


async def stop_all_grids(tg_id: int) -> int:
    return 0
