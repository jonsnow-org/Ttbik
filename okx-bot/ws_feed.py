"""Live OKX public order book (books5) and trades over WebSocket: rolling microstructure features in bounded memory.

Uses tornado's asyncio WebSocket client, already installed by python-telegram-bot[webhooks] (no new dependency).
Public market data only, no credentials. Everything here is optional: when the feed is down or older than STALE_S the
caller gets None and keeps using REST.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections import deque

log = logging.getLogger("ws_feed")

URL = "wss://ws.okx.com:8443/ws/v5/public"
STALE_S = 10.0                 # a book older than this is not "live"
WINDOW_S = 900                 # longest rolling window (15 minutes) = hard bound of each ring buffer
WINDOWS = {"1m": 60, "5m": 300, "15m": 900}
IDLE_PING_S = 20.0             # OKX closes a silent connection after 30 s: send its text "ping" before that
IDLE_DEAD_S = 28.0
BACKOFF_MAX_S = 60.0
MAX_INSTRUMENTS = 40
RECORD_EVERY_S = 300
MIN_FLOW_HISTORY_S = 60
MIN_FLOW_TRADES = 50


def book_features(bids: list, asks: list) -> dict | None:
    """Order book imbalance over the pushed levels, micro-price and spread from [[price, size, ...], ...] rows."""
    try:
        bid, bid_sz = float(bids[0][0]), float(bids[0][1])
        ask, ask_sz = float(asks[0][0]), float(asks[0][1])
        total_bid = sum(float(x[1]) for x in bids)
        total_ask = sum(float(x[1]) for x in asks)
    except (IndexError, TypeError, ValueError):
        return None
    if not (bid > 0 and ask >= bid and bid_sz > 0 and ask_sz > 0 and math.isfinite(total_bid + total_ask)):
        return None
    mid = (bid + ask) / 2
    return {"bid": bid, "ask": ask, "bid_sz": bid_sz, "ask_sz": ask_sz, "mid": mid,
            "obi": (total_bid - total_ask) / (total_bid + total_ask),
            "microprice": (bid * ask_sz + ask * bid_sz) / (bid_sz + ask_sz),   # leans towards the thinner side
            "spread_bps": (ask - bid) / mid * 10_000}


def ofi_event(prev: dict, cur: dict) -> float:
    """Cont-Kukanov-Stoikov order flow of one top-of-book change."""
    return ((cur["bid_sz"] if cur["bid"] >= prev["bid"] else 0.0) - (prev["bid_sz"] if cur["bid"] <= prev["bid"] else 0.0)
            - (cur["ask_sz"] if cur["ask"] <= prev["ask"] else 0.0) + (prev["ask_sz"] if cur["ask"] >= prev["ask"] else 0.0))


class _Instrument:
    __slots__ = ("book", "book_at", "buckets", "since")

    def __init__(self):
        self.book: dict | None = None
        self.book_at = 0.0
        self.since: float | None = None
        # one row per second: [second, buy_size, sell_size, trades, ofi_sum, ofi_gross]
        self.buckets: deque = deque(maxlen=WINDOW_S)

    def bucket(self, now: float) -> list:
        second = int(now)
        if not self.buckets or self.buckets[-1][0] != second:
            self.buckets.append([second, 0.0, 0.0, 0, 0.0, 0.0])
        if self.since is None:
            self.since = now
        return self.buckets[-1]


class Feed:
    def __init__(self, instruments, trade_instruments=None, *, connect=None, clock=time.time, url: str = URL):
        self.instruments = list(dict.fromkeys(instruments))[:MAX_INSTRUMENTS]
        wanted = set(self.instruments if trade_instruments is None else trade_instruments)
        self.trade_instruments = [i for i in self.instruments if i in wanted]
        self.data = {i: _Instrument() for i in self.instruments}
        self.url, self.clock = url, clock
        self._connect = connect
        self.connected = False
        self.reconnects = 0
        self._stop = False
        self._recorded = 0.0

    # ---- parsing ----
    def handle(self, message: str) -> str | None:
        """Apply one frame. Returns the channel name for data frames; anything malformed is ignored."""
        if message == "pong":
            return None
        try:
            body = json.loads(message)
            arg, rows = body["arg"], body.get("data")
            item = self.data.get(arg["instId"])
            channel = arg["channel"]
        except (ValueError, KeyError, TypeError):
            return None
        if item is None or not isinstance(rows, list) or not rows:
            return None
        now = self.clock()
        if channel == "books5":
            feat = book_features(rows[-1].get("bids"), rows[-1].get("asks")) if isinstance(rows[-1], dict) else None
            if not feat:
                return None
            if item.book is not None and now - item.book_at <= STALE_S:    # never difference across a gap
                e = ofi_event(item.book, feat)
                row = item.bucket(now)
                row[4] += e
                row[5] += abs(e)
            item.book, item.book_at = feat, now
            return channel
        if channel == "trades":
            for trade in rows:
                try:
                    size, side = float(trade["sz"]), trade["side"]
                except (KeyError, TypeError, ValueError):
                    continue
                if not (size > 0 and math.isfinite(size)) or side not in ("buy", "sell"):
                    continue
                row = item.bucket(now)
                row[1 if side == "buy" else 2] += size
                row[3] += 1
            return channel
        return None

    # ---- features ----
    def snapshot(self, inst: str) -> dict | None:
        """Current features, or None when the feed is not fresh for this instrument."""
        item = self.data.get(inst)
        now = self.clock()
        if not self.connected or item is None or item.book is None or now - item.book_at > STALE_S:
            return None
        out = {k: item.book[k] for k in ("bid", "ask", "mid", "microprice", "spread_bps", "obi")}
        out["age_s"] = now - item.book_at
        out["history_s"] = min(float(WINDOW_S), now - item.since) if item.since is not None else 0.0
        for label, span in WINDOWS.items():
            buy = sell = flow = gross = 0.0
            count = 0
            floor = int(now) - span
            for second, b, s, n, f, g in reversed(item.buckets):
                if second <= floor:
                    break
                buy, sell, count, flow, gross = buy + b, sell + s, count + n, flow + f, gross + g
            out[f"cvd_{label}"] = buy - sell
            out[f"taker_buy_ratio_{label}"] = buy / (buy + sell) if buy + sell > 0 else None
            out[f"trades_{label}"] = count
            out[f"ofi_{label}"] = flow / gross if gross > 0 else None
        return out

    # ---- connection ----
    def subscriptions(self) -> list[dict]:
        args = [{"channel": "books5", "instId": i} for i in self.instruments]
        return args + [{"channel": "trades", "instId": i} for i in self.trade_instruments]

    async def _open(self):
        if self._connect:
            return await self._connect(self.url)
        from tornado.websocket import websocket_connect    # lazy: tests and tools do not need it
        return await websocket_connect(self.url, connect_timeout=15, max_message_size=1 << 20)

    async def session(self) -> int:
        """One connection from subscribe to drop. Returns the number of data frames received."""
        conn = await self._open()
        received = 0
        pending = None
        try:
            args = self.subscriptions()
            for start in range(0, len(args), 20):
                await conn.write_message(json.dumps({"op": "subscribe", "args": args[start:start + 20]}))
            for item in self.data.values():                  # no stale books or flow from before the gap
                item.book, item.since = None, None
                item.buckets.clear()
            self.connected = True
            last, pinged = self.clock(), False
            while not self._stop:
                if pending is None:
                    pending = asyncio.ensure_future(conn.read_message())
                done, _ = await asyncio.wait({pending}, timeout=5.0)
                now = self.clock()
                if done:
                    message = pending.result()
                    pending = None
                    if message is None:
                        break
                    last, pinged = now, False
                    if self.handle(message):
                        received += 1
                        self._note_recovered()
                elif now - last >= IDLE_DEAD_S:
                    break
                elif now - last >= IDLE_PING_S and not pinged:
                    await conn.write_message("ping")          # OKX protocol heartbeat on our own socket
                    pinged = True
        finally:
            self.connected = False
            if pending is not None:
                pending.cancel()
            try:
                conn.close()
            except Exception:                                 # noqa: BLE001
                pass
        return received

    # An outage repeats the same error on every reconnect: log it once, log a different one, summarise on recovery.
    _last_error: str | None = None
    _error_count = 0

    def _note_error(self, message: str) -> None:
        self._error_count += 1
        if message != self._last_error:
            self._last_error = message
            log.warning("OKX websocket error: %s", message)
        else:
            log.debug("OKX websocket error: %s", message)

    def _note_recovered(self) -> None:
        if self._error_count:
            log.info("OKX websocket recovered after %d failed connection(s); last error: %s",
                     self._error_count, self._last_error)
            self._last_error, self._error_count = None, 0

    async def run(self, sleep=asyncio.sleep) -> None:
        """Keep a session alive for ever with exponential backoff. Never raises except on cancellation."""
        delay = 1.0
        while not self._stop:
            try:
                if await self.session():
                    delay = 1.0
            except asyncio.CancelledError:
                self.connected = False
                raise
            except Exception as exc:                          # noqa: BLE001
                self._note_error(f"{type(exc).__name__}: {exc}")
            if self._stop:
                break
            self.reconnects += 1
            await sleep(delay)
            delay = min(delay * 2, BACKOFF_MAX_S)

    def stop(self) -> None:
        self._stop = True

    # ---- history for future research ----
    def record(self, store, now_ms: int) -> int:
        """Every RECORD_EVERY_S write one compact row per fresh instrument (point-in-time L2 / flow history)."""
        if now_ms / 1000 - self._recorded < RECORD_EVERY_S:
            return 0
        saved = 0
        for inst in self.instruments:
            snap = self.snapshot(inst)
            if not snap:
                continue
            payload = {k: (float(f"{v:.10g}") if isinstance(v, float) else v) for k, v in snap.items() if k != "age_s"}
            try:
                store.record_research_snapshot(now_ms, "microstructure", inst, str(now_ms // (RECORD_EVERY_S * 1000)), payload)
                saved += 1
            except Exception:                                 # noqa: BLE001
                log.warning("microstructure snapshot write failed for %s", inst)
        if saved:
            self._recorded = now_ms / 1000
        return saved


# ---- the process-wide feed (None until bot.py starts it) ----
ACTIVE: Feed | None = None


def snapshot(inst: str) -> dict | None:
    try:
        return ACTIVE.snapshot(inst) if ACTIVE else None
    except Exception:                                         # noqa: BLE001 - the REST path must always remain
        log.exception("websocket snapshot failed")
        return None
