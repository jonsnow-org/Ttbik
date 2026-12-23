"""Small SQLite store: user settings, consent, positions, signals already acted on, and an audit log. No tokens are kept here."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

_FIELDS = {"lang", "consent_ts", "consent_ver", "mode", "amount", "paused", "connected",
           "strategy", "last_decision", "day_ts", "day_start_equity", "peak_equity", "digest_day",
           "feed_on", "feed_last_ts", "feed_day", "feed_count", "feed_last_inst", "equity_mode"}
_NEW_COLUMNS = {"strategy": "TEXT", "last_decision": "TEXT", "day_ts": "TEXT", "day_start_equity": "REAL", "peak_equity": "REAL", "digest_day": "TEXT", "feed_on": "INTEGER", "feed_last_ts": "INTEGER", "feed_day": "TEXT", "feed_count": "INTEGER", "feed_last_inst": "TEXT", "equity_mode": "TEXT"}


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._path = path
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=10000"):   # crash-safe, fewer fsyncs, no instant 'database is locked'
            try:
                self._db.execute(f"PRAGMA {pragma}")
            except sqlite3.DatabaseError:
                pass
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users(
                    tg_id INTEGER PRIMARY KEY,
                    lang TEXT NOT NULL DEFAULT 'ar',
                    consent_ts INTEGER, consent_ver TEXT,
                    mode TEXT NOT NULL DEFAULT 'paper',
                    amount REAL, paused INTEGER NOT NULL DEFAULT 1,
                    connected INTEGER NOT NULL DEFAULT 0,
                    created_ts INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL, tg_id INTEGER, event TEXT NOT NULL, detail TEXT
                );
                CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
                CREATE TABLE IF NOT EXISTS positions(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tg_id INTEGER NOT NULL, strategy TEXT NOT NULL, inst TEXT NOT NULL, side TEXT NOT NULL,
                    mode TEXT NOT NULL, notional REAL NOT NULL, contracts REAL, entry REAL NOT NULL,
                    stop REAL NOT NULL, tp REAL, opened_ts INTEGER NOT NULL, last_check_ts INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open', exit_price REAL, exit_ts INTEGER, pnl REAL,
                    reason_open TEXT, reason_close TEXT,
                    entry_order_id TEXT, reconcile_status TEXT NOT NULL DEFAULT 'ok', reconcile_note TEXT
                );
                CREATE TABLE IF NOT EXISTS subscriptions(
                    tg_id INTEGER PRIMARY KEY, plan TEXT NOT NULL, started_ts INTEGER NOT NULL,
                    expires_ts INTEGER NOT NULL, stars INTEGER NOT NULL, last_charge_id TEXT NOT NULL,
                    updated_ts INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS payment_charges(
                    charge_id TEXT PRIMARY KEY, tg_id INTEGER NOT NULL, payload TEXT NOT NULL,
                    currency TEXT NOT NULL, amount INTEGER NOT NULL, paid_ts INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'paid', refunded_ts INTEGER
                );
                CREATE INDEX IF NOT EXISTS pos_user ON positions(tg_id, status);
                CREATE TABLE IF NOT EXISTS seen(
                    tg_id INTEGER NOT NULL, strategy TEXT NOT NULL, inst TEXT NOT NULL, bar_ts INTEGER NOT NULL,
                    PRIMARY KEY(tg_id, strategy, inst, bar_ts)
                );
                CREATE TABLE IF NOT EXISTS research_snapshots(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    inst TEXT NOT NULL DEFAULT '',
                    snapshot_key TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    UNIQUE(kind, inst, snapshot_key)
                );
                CREATE INDEX IF NOT EXISTS research_snapshot_ts ON research_snapshots(ts);
                -- delta-neutral funding pairs (long spot + short perpetual); id is the arb_pair_id
                CREATE TABLE IF NOT EXISTS arb_pairs(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER NOT NULL, mode TEXT NOT NULL,
                    inst TEXT NOT NULL, spot_inst TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'opening',
                    contracts REAL NOT NULL, ct_val REAL NOT NULL, base_qty REAL, spot_qty REAL,
                    spot_entry REAL, swap_entry REAL, funding REAL NOT NULL DEFAULT 0, fees REAL NOT NULL DEFAULT 0,
                    pnl REAL, entry_annual REAL, opened_ts INTEGER NOT NULL, closed_ts INTEGER,
                    last_funding_ts INTEGER NOT NULL, reason TEXT,
                    sell_id TEXT              -- spot sell in flight: checked before any retry
                );
                CREATE INDEX IF NOT EXISTS arb_user ON arb_pairs(tg_id, status);
                
                """
            )
            cols = {r["name"] for r in self._db.execute("PRAGMA table_info(users)")}
            for name, typ in _NEW_COLUMNS.items():
                if name not in cols:
                    self._db.execute(f"ALTER TABLE users ADD COLUMN {name} {typ}")
            payment_cols = {r["name"] for r in self._db.execute("PRAGMA table_info(payment_charges)")}
            for name, typ in {"status": "TEXT NOT NULL DEFAULT 'paid'", "refunded_ts": "INTEGER"}.items():
                if name not in payment_cols:
                    self._db.execute(f"ALTER TABLE payment_charges ADD COLUMN {name} {typ}")
            pos_cols = {r["name"] for r in self._db.execute("PRAGMA table_info(positions)")}
            for name, typ in {"entry_order_id": "TEXT", "exchange_pos_id": "TEXT",
                              "reconcile_status": "TEXT NOT NULL DEFAULT 'ok'", "reconcile_note": "TEXT",
                              "trail_stop": "REAL"}.items():
                if name not in pos_cols:
                    self._db.execute(f"ALTER TABLE positions ADD COLUMN {name} {typ}")
            self._db.commit()

    # ---- users ----
    def user(self, tg_id: int) -> dict:
        with self._lock:
            row = self._db.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()
            if row is None:
                self._db.execute("INSERT INTO users(tg_id, created_ts) VALUES(?,?)", (tg_id, int(time.time())))
                self._db.commit()
                row = self._db.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()
            return dict(row)

    def set(self, tg_id: int, **fields) -> None:
        bad = set(fields) - _FIELDS
        if bad:
            raise ValueError(f"unknown fields: {bad}")
        self.user(tg_id)
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._db.execute(f"UPDATE users SET {cols} WHERE tg_id=?", (*fields.values(), tg_id))
            self._db.commit()

    def adjust_allocation(self, tg_id: int, new_amount: float, now_ts: int | None = None) -> tuple[float | None, float, float]:
        """Change the trading budget without treating added/removed capital as trading P&L.

        Rebase today's loss baseline and the historic equity peak by the same delta.
        Existing positions are deliberately untouched; the new budget affects future entries.
        """
        self.user(tg_id)
        now_ts = int(time.time()) if now_ts is None else int(now_ts)
        today = time.strftime("%Y-%m-%d", time.gmtime(now_ts))
        new_amount = float(new_amount)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT amount, day_ts, day_start_equity, peak_equity FROM users WHERE tg_id=?",
                    (tg_id,),
                ).fetchone()
                old_amount = float(row["amount"]) if row and row["amount"] is not None else None
                delta = new_amount - old_amount if old_amount is not None else 0.0
                if old_amount is None:
                    self._db.execute("UPDATE users SET amount=? WHERE tg_id=?", (new_amount, tg_id))
                else:
                    self._db.execute(
                        "UPDATE users SET amount=?, "
                        "day_start_equity=CASE WHEN day_ts=? AND day_start_equity IS NOT NULL "
                        "THEN day_start_equity+? ELSE day_start_equity END, "
                        "peak_equity=CASE WHEN peak_equity IS NOT NULL THEN peak_equity+? ELSE peak_equity END "
                        "WHERE tg_id=?",
                        (new_amount, today, delta, delta, tg_id),
                    )
                    # the stashed loss baselines of the other mode move with the budget too
                    for mode in ("paper", "live"):
                        key = f"equity_baseline:{tg_id}:{mode}"
                        stash = self._db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
                        if not stash or not stash["v"]:
                            continue
                        base = json.loads(stash["v"])
                        if base.get("peak_equity") is not None:
                            base["peak_equity"] += delta
                        if base.get("day_ts") == today and base.get("day_start_equity") is not None:
                            base["day_start_equity"] += delta
                        self._db.execute("UPDATE meta SET v=? WHERE k=?", (json.dumps(base), key))
                self._db.commit()
                return old_amount, new_amount, delta
            except Exception:
                self._db.rollback()
                raise

    def active_users(self, consent_ver: str) -> list[dict]:
        """Users the engine may act for: consent given, amount and strategy chosen, not paused."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM users WHERE paused=0 AND amount IS NOT NULL AND strategy IS NOT NULL AND consent_ver=?", (consent_ver,)
            ).fetchall()
        return [dict(r) for r in rows]

    def meta_set(self, key: str, value) -> None:
        with self._lock:
            self._db.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, str(value)))
            self._db.commit()

    def meta_get(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return row["v"] if row else default

    def meta_delete(self, key: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM meta WHERE k=?", (key,))
            self._db.commit()

    def feed_users(self, consent_ver: str) -> list[dict]:
        """Consented users who did not switch the signal alerts off."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM users WHERE consent_ver=? AND COALESCE(feed_on,0)=1", (consent_ver,)).fetchall()
        return [dict(r) for r in rows]

    def users_with_pending_orders(self, consent_ver: str | None = None) -> list[dict]:
        """Users with an uncertain order: reconciliation is safety work, not a new-entry permission."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM users WHERE tg_id IN "
                "(SELECT CAST(substr(k, 15) AS INTEGER) FROM meta WHERE k LIKE 'pending_order:%')"
            ).fetchall()
        return [dict(r) for r in rows]

    def users_with_open_positions(self, consent_ver: str | None = None) -> list[dict]:
        """Users with existing positions: keep managing them even after a disclaimer version changes."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM users WHERE tg_id IN (SELECT tg_id FROM positions WHERE status='open' UNION SELECT tg_id FROM arb_pairs WHERE status!='closed')"
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_user(self, tg_id: int) -> None:
        with self._lock:
            for table in ("users", "positions", "seen", "arb_pairs"):
                self._db.execute(f"DELETE FROM {table} WHERE tg_id=?", (tg_id,))
            self._db.commit()

    # ---- audit ----
    def log(self, tg_id: int | None, event: str, detail: str = "") -> None:
        with self._lock:
            self._db.execute("INSERT INTO audit(ts, tg_id, event, detail) VALUES(?,?,?,?)", (int(time.time()), tg_id, event, detail[:500]))
            self._db.commit()

    def recent_audit(self, tg_id: int, limit: int = 10) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT ts, event, detail FROM audit WHERE tg_id=? ORDER BY id DESC LIMIT ?", (tg_id, limit)).fetchall()
        return [dict(r) for r in rows]

    # ---- daily maintenance: retention + online backup ----
    AUDIT_KEEP_DAYS = 90
    SNAPSHOT_KEEP_DAYS = 365
    MICRO_KEEP_DAYS = 120          # live L2/flow snapshots are far denser than the other research rows

    def maintenance(self, now_ms: int) -> bool:
        """Once per UTC day: prune old audit rows and research snapshots, and write a consistent backup next to the database.
        Returns True when it ran. Never raises: housekeeping must not stop trading."""
        day = time.strftime("%Y-%m-%d", time.gmtime(now_ms / 1000))
        if self.meta_get("maintenance_day") == day:
            return False
        self.meta_set("maintenance_day", day)
        try:
            with self._lock:
                self._db.execute("DELETE FROM audit WHERE ts < ?", (int(now_ms / 1000) - self.AUDIT_KEEP_DAYS * 86_400,))
                self._db.execute("DELETE FROM research_snapshots WHERE ts < ?", (int(now_ms) - self.SNAPSHOT_KEEP_DAYS * 86_400_000,))
                self._db.execute("DELETE FROM research_snapshots WHERE kind='microstructure' AND ts < ?",
                                 (int(now_ms) - self.MICRO_KEEP_DAYS * 86_400_000,))
                self._db.commit()
            backup = self._path.with_name(self._path.name + ".bak")
            tmp = self._path.with_name(self._path.name + ".bak.tmp")
            dst = sqlite3.connect(str(tmp))
            try:
                with self._lock:
                    self._db.backup(dst)
            finally:
                dst.close()
            tmp.replace(backup)
            try:
                backup.chmod(0o600)
            except OSError:
                pass
        except Exception:                                       # noqa: BLE001
            return False
        return True

    # ---- forward quantitative research snapshots ----
    def record_research_snapshot(self, ts: int, kind: str, inst: str, snapshot_key: str, payload: dict) -> None:
        """Persist a point-in-time market/signal observation once; never store account credentials."""
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        with self._lock:
            self._db.execute(
                "INSERT INTO research_snapshots(ts,kind,inst,snapshot_key,payload) VALUES(?,?,?,?,?) "
                "ON CONFLICT(kind,inst,snapshot_key) DO UPDATE SET ts=excluded.ts,payload=excluded.payload",
                (int(ts), str(kind)[:48], str(inst or "")[:80], str(snapshot_key)[:160], body[:12000]),
            )
            self._db.commit()   # retention is handled once a day by maintenance()

    def research_snapshots(self, kind: str | None = None, *, since_ts: int = 0,
                           limit: int = 1000) -> list[dict]:
        with self._lock:
            if kind:
                rows = self._db.execute(
                    "SELECT ts,kind,inst,snapshot_key,payload FROM research_snapshots "
                    "WHERE kind=? AND ts>=? ORDER BY ts DESC LIMIT ?",
                    (str(kind), int(since_ts), max(1, min(10000, int(limit)))),
                ).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT ts,kind,inst,snapshot_key,payload FROM research_snapshots "
                    "WHERE ts>=? ORDER BY ts DESC LIMIT ?",
                    (int(since_ts), max(1, min(10000, int(limit)))),
                ).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]

    # ---- positions ----
    def add_position(self, tg_id: int, *, strategy: str, inst: str, side: str, mode: str, notional: float, contracts: float | None,
                     entry: float, stop: float, tp: float | None, reason: str, entry_order_id: str | None = None,
                     exchange_pos_id: str | None = None, opened_ts_ms: int | None = None) -> int:
        now = int(opened_ts_ms or time.time() * 1000)
        with self._lock:
            if entry_order_id:
                existing = self._db.execute(
                    "SELECT id FROM positions WHERE tg_id=? AND entry_order_id=? ORDER BY id LIMIT 1",
                    (tg_id, str(entry_order_id))).fetchone()
                if existing:
                    return int(existing["id"])
            cur = self._db.execute(
                "INSERT INTO positions(tg_id,strategy,inst,side,mode,notional,contracts,entry,stop,tp,opened_ts,last_check_ts,reason_open,entry_order_id,exchange_pos_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tg_id, strategy, inst, side, mode, notional, contracts, entry, stop, tp, now, now, reason, entry_order_id, exchange_pos_id))
            self._db.commit()
            return int(cur.lastrowid)

    def position_by_order_id(self, tg_id: int, entry_order_id: str) -> dict | None:
        """Find an already-persisted position for an exchange order, open or closed."""
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM positions WHERE tg_id=? AND entry_order_id=? ORDER BY id LIMIT 1",
                (tg_id, str(entry_order_id))).fetchone()
        return dict(row) if row else None

    def open_positions(self, tg_id: int) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM positions WHERE tg_id=? AND status='open' ORDER BY id", (tg_id,)).fetchall()
        return [dict(r) for r in rows]

    def closed_positions(self, tg_id: int, limit: int | None = 1000, mode: str | None = None) -> list[dict]:
        """Closed positions; pass None for the complete ledger (reports/equity/paid analytics).
        `mode` ('paper' | 'live') keeps the two ledgers apart for every risk calculation."""
        if mode not in (None, "paper", "live"):
            raise ValueError("invalid ledger mode")
        sql, args = "SELECT * FROM positions WHERE tg_id=? AND status='closed'", [tg_id]
        if mode:
            sql += " AND mode=?"
            args.append(mode)
        sql += " ORDER BY id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            args.append(max(0, int(limit)))
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def has_positions(self, tg_id: int, mode: str) -> bool:
        with self._lock:
            return self._db.execute(
                "SELECT 1 FROM positions WHERE tg_id=? AND mode=? UNION ALL SELECT 1 FROM arb_pairs WHERE tg_id=? AND mode=? LIMIT 1",
                (tg_id, mode, tg_id, mode)).fetchone() is not None

    # ---- delta-neutral funding pairs ----
    _ARB_FIELDS = {"status", "contracts", "base_qty", "spot_qty", "spot_entry", "swap_entry", "funding", "fees", "pnl",
                   "entry_annual", "closed_ts", "last_funding_ts", "reason", "sell_id"}

    def arb_create(self, tg_id: int, *, mode: str, inst: str, spot_inst: str, contracts: float, ct_val: float, now_ms: int) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO arb_pairs(tg_id,mode,inst,spot_inst,contracts,ct_val,opened_ts,last_funding_ts) VALUES(?,?,?,?,?,?,?,?)",
                (tg_id, mode, inst, spot_inst, float(contracts), float(ct_val), int(now_ms), int(now_ms)))
            self._db.commit()
            return int(cur.lastrowid)

    def arb_update(self, pair_id: int, **fields) -> None:
        if not fields or set(fields) - self._ARB_FIELDS:
            raise ValueError("unknown arb_pairs field")
        with self._lock:
            self._db.execute(f"UPDATE arb_pairs SET {','.join(k + '=?' for k in fields)} WHERE id=?",
                             (*fields.values(), pair_id))
            self._db.commit()

    def arb_add_funding(self, pair_id: int, amount: float, last_funding_ts: int) -> None:
        with self._lock:
            self._db.execute("UPDATE arb_pairs SET funding=funding+?, last_funding_ts=? WHERE id=?",
                             (float(amount), int(last_funding_ts), pair_id))
            self._db.commit()

    def arb_get(self, pair_id: int) -> dict:
        with self._lock:
            row = self._db.execute("SELECT * FROM arb_pairs WHERE id=?", (pair_id,)).fetchone()
        return dict(row) if row else {}

    def arb_pairs(self, tg_id: int, mode: str | None = None) -> list[dict]:
        """Every pair that is not closed (opening, open, closing, broken)."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM arb_pairs WHERE tg_id=? AND status!='closed' ORDER BY id", (tg_id,)).fetchall()
        return [dict(r) for r in rows if mode is None or r["mode"] == mode]

    def arb_closed(self, tg_id: int, mode: str | None = None) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM arb_pairs WHERE tg_id=? AND status='closed' ORDER BY closed_ts, id",
                                    (tg_id,)).fetchall()
        return [dict(r) for r in rows if mode is None or r["mode"] == mode]

    def set_trail_stop(self, pos_id: int, stop: float) -> None:
        """The tightened protective stop. `stop` keeps the initial one, which risk budgeting uses."""
        with self._lock:
            self._db.execute("UPDATE positions SET trail_stop=? WHERE id=?", (float(stop), pos_id))
            self._db.commit()

    def touch_position(self, pos_id: int, last_check_ts: int) -> None:
        with self._lock:
            self._db.execute("UPDATE positions SET last_check_ts=? WHERE id=?", (last_check_ts, pos_id))
            self._db.commit()

    def set_position_exchange_id(self, pos_id: int, exchange_pos_id: str) -> None:
        with self._lock:
            self._db.execute("UPDATE positions SET exchange_pos_id=? WHERE id=?",
                             (str(exchange_pos_id)[:80], pos_id))
            self._db.commit()

    def set_position_reconcile(self, pos_id: int, status: str, note: str = "") -> None:
        if status not in {"ok", "pending", "closing"}:
            raise ValueError("invalid reconciliation status")
        with self._lock:
            self._db.execute("UPDATE positions SET reconcile_status=?, reconcile_note=? WHERE id=?",
                             (status, note[:300], pos_id))
            self._db.commit()

    def close_position(self, pos_id: int, exit_price: float, pnl: float, reason: str,
                       exit_ts_ms: int | None = None) -> None:
        with self._lock:
            self._db.execute("UPDATE positions SET status='closed', exit_price=?, exit_ts=?, pnl=?, reason_close=?, "
                             "reconcile_status='ok', reconcile_note=NULL WHERE id=?",
                             (exit_price, int(exit_ts_ms or time.time() * 1000), pnl, reason, pos_id))
            self._db.commit()

    # ---- paid analytics entitlement (Telegram Stars) ----
    def subscription(self, tg_id: int, now_ts: int | None = None) -> dict | None:
        now_ts = int(time.time()) if now_ts is None else int(now_ts)
        with self._lock:
            row = self._db.execute("SELECT * FROM subscriptions WHERE tg_id=? AND expires_ts>?",
                                   (tg_id, now_ts)).fetchone()
        return dict(row) if row else None

    def payment_charge(self, tg_id: int, charge_id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM payment_charges WHERE tg_id=? AND charge_id=?",
                                   (tg_id, charge_id)).fetchone()
        return dict(row) if row else None

    def latest_payment_charge(self, tg_id: int) -> dict | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM payment_charges WHERE tg_id=? ORDER BY paid_ts DESC, rowid DESC LIMIT 1",
                (tg_id,)).fetchone()
        return dict(row) if row else None

    def mark_payment_refunded(self, tg_id: int, charge_id: str, now_ts: int | None = None) -> bool:
        """Mark only the latest paid Stars charge refunded and cancel that user's active plan."""
        now_ts = int(time.time()) if now_ts is None else int(now_ts)
        with self._lock:
            try:
                self._db.execute("BEGIN IMMEDIATE")
                row = self._db.execute("SELECT status FROM payment_charges WHERE tg_id=? AND charge_id=?",
                                       (tg_id, charge_id)).fetchone()
                latest = self._db.execute(
                    "SELECT charge_id, status FROM payment_charges WHERE tg_id=? ORDER BY paid_ts DESC, rowid DESC LIMIT 1",
                    (tg_id,)).fetchone()
                if not row or row["status"] != "paid" or not latest or latest["charge_id"] != charge_id or latest["status"] != "paid":
                    self._db.rollback()
                    return False
                self._db.execute("UPDATE payment_charges SET status='refunded', refunded_ts=? WHERE charge_id=?",
                                 (now_ts, charge_id))
                self._db.execute("UPDATE subscriptions SET expires_ts=?, updated_ts=? WHERE tg_id=?",
                                 (now_ts, now_ts, tg_id))
                self._db.commit()
                return True
            except Exception:
                self._db.rollback()
                raise

    def has_payment_charge(self, charge_id: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM payment_charges WHERE charge_id=?", (charge_id,)).fetchone() is not None

    def activate_star_subscription(self, tg_id: int, charge_id: str, payload: str,
                                    currency: str, amount: int, days: int = 30,
                                    now_ts: int | None = None) -> bool:
        """Idempotently record a successful Stars charge and extend the user's analytics plan."""
        now_ts = int(time.time()) if now_ts is None else int(now_ts)
        if not charge_id or currency != "XTR" or amount <= 0 or days <= 0:
            return False
        with self._lock:
            try:
                self._db.execute("BEGIN IMMEDIATE")
                cur = self._db.execute(
                    "INSERT OR IGNORE INTO payment_charges(charge_id,tg_id,payload,currency,amount,paid_ts) VALUES(?,?,?,?,?,?)",
                    (charge_id, tg_id, payload[:128], currency, int(amount), now_ts))
                if cur.rowcount != 1:
                    self._db.rollback()
                    return False
                row = self._db.execute("SELECT expires_ts FROM subscriptions WHERE tg_id=?", (tg_id,)).fetchone()
                started = max(now_ts, int(row["expires_ts"]) if row else now_ts)
                expires = started + int(days) * 86_400
                self._db.execute(
                    "INSERT INTO subscriptions(tg_id,plan,started_ts,expires_ts,stars,last_charge_id,updated_ts) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(tg_id) DO UPDATE SET plan=excluded.plan, "
                    "expires_ts=excluded.expires_ts, stars=excluded.stars, last_charge_id=excluded.last_charge_id, updated_ts=excluded.updated_ts",
                    (tg_id, "quant_pro", started, expires, int(amount), charge_id, now_ts))
                self._db.commit()
                return True
            except Exception:
                self._db.rollback()
                raise

    # ---- signals already acted on (one entry per bar per instrument) ----
    def seen(self, tg_id: int, strategy: str, inst: str, bar_ts: int) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM seen WHERE tg_id=? AND strategy=? AND inst=? AND bar_ts=?",
                                    (tg_id, strategy, inst, bar_ts)).fetchone() is not None

    def mark_seen(self, tg_id: int, strategy: str, inst: str, bar_ts: int) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO seen(tg_id,strategy,inst,bar_ts) VALUES(?,?,?,?)", (tg_id, strategy, inst, bar_ts))
            self._db.commit()
