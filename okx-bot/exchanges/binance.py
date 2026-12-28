"""Binance connector, first stage: API-key connection and account reading. No order can be placed with it yet and the
bot does not offer it to users; it has not been run against a real Binance account.

A user enters the key inside the trading bot. It is stored encrypted in a private per-user file; the encryption secret is
the BOT_KEYS_SECRET setting, kept outside the data directory, and without it no key is accepted. The server's owner can
still decrypt (the bot has to use the key); a copy of the data alone cannot. A key that can withdraw or move funds is refused."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

import config
import okx_client

SPOT = "https://api.binance.com"
FUTURES = "https://fapi.binance.com"
FORBIDDEN = ("enableWithdrawals", "enableInternalTransfer", "permitsUniversalTransfer")


def _path(tg_id: int) -> Path:
    return Path(config.DATA_DIR) / "users" / str(int(tg_id)) / "binance.json"


def _cipher() -> Fernet:
    secret = os.getenv("BOT_KEYS_SECRET", "")
    if len(secret) < 32:
        raise okx_client.OkxError("binance_key_storage_not_configured")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def sign(secret: str, params: dict) -> str:
    query = urlencode(params)
    return query + "&signature=" + hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()


async def _get(key: str, secret: str, base: str, path: str) -> object:
    query = sign(secret, {"recvWindow": 5000, "timestamp": int(time.time() * 1000)})
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(f"{base}{path}?{query}", headers={"X-MBX-APIKEY": key})
        data = response.json()
    except (httpx.HTTPError, ValueError):
        raise okx_client.OkxError("binance_unreachable") from None          # the URL carries the signature: never log it
    if response.status_code == 451:
        raise okx_client.OkxError("binance_restricted_location")
    if response.status_code != 200:
        code = data.get("code") if isinstance(data, dict) else None
        raise okx_client.OkxError(f"binance_error:{response.status_code}:{code}")
    return data


def check_permissions(restrictions: dict) -> None:
    """Refuse a key that can take money out, one that cannot be judged, and one that cannot trade."""
    if any(restrictions.get(name) is not False for name in FORBIDDEN):
        raise okx_client.OkxError("binance_key_can_move_funds")
    if not (restrictions.get("enableFutures") or restrictions.get("enableSpotAndMarginTrading")):
        raise okx_client.OkxError("binance_key_cannot_trade")


async def connect(tg_id: int, api_key: str, secret: str) -> None:
    """Verify first, store only a key that passed, encrypted."""
    cipher = _cipher()
    check_permissions(await _get(api_key, secret, SPOT, "/sapi/v1/account/apiRestrictions"))
    path = _path(tg_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(cipher.encrypt(json.dumps({"api_key": api_key, "secret": secret}).encode()))
    os.replace(tmp, path)


def api_key_configured(tg_id: int) -> bool:
    return _path(tg_id).is_file()


def remove_api_key(tg_id: int) -> None:
    _path(tg_id).unlink(missing_ok=True)


def _credentials(tg_id: int) -> tuple[str, str]:
    try:
        saved = json.loads(_cipher().decrypt(_path(tg_id).read_bytes()))
        return saved["api_key"], saved["secret"]
    except (OSError, ValueError, KeyError, InvalidToken):
        raise okx_client.OkxError("binance_not_connected") from None


async def usdt_balance(tg_id: int) -> dict:
    """USDT of the USDS-M futures wallet, in the same shape the OKX client returns."""
    rows = await _get(*_credentials(tg_id), FUTURES, "/fapi/v3/balance")
    for row in rows:
        if row.get("asset") == "USDT":
            return {"available": float(row.get("availableBalance") or 0),
                    "equity": float(row.get("balance") or 0) + float(row.get("crossUnPnl") or 0)}
    return {"available": 0.0, "equity": 0.0}


async def open_positions(tg_id: int) -> list[dict]:
    rows = await _get(*_credentials(tg_id), FUTURES, "/fapi/v3/positionRisk")
    out = []
    for row in rows:
        amount, symbol = float(row.get("positionAmt") or 0), str(row.get("symbol") or "")
        if amount and symbol.endswith("USDT"):
            out.append({"instId": f"{symbol[:-4]}-USDT-SWAP", "pos": str(amount), "avgPx": row.get("entryPrice"),
                        "posSide": str(row.get("positionSide") or "BOTH").lower().replace("both", "net")})
    return out
