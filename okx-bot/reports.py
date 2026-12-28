"""Weekly and monthly account reports, sent by themselves at the start of the next period (UTC).

"Bot capital" comes from the bot's own ledger (allocated amount plus closed results). "Account balance" is the USDT equity
on OKX, snapshotted when each period starts, so the next report can show where the account stood before.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import exchanges
import patient
import prefs
from i18n import t

SEND_HOUR_UTC = 6
KINDS = ("week", "month")


def period_start(kind: str, moment: datetime) -> datetime:
    day = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday()) if kind == "week" else day.replace(day=1)


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def results(store, uid: int, mode: str) -> list[tuple[int, float]]:
    """Every closed result of one ledger as (closing time ms, profit)."""
    out = [(int(p["exit_ts"] or 0), float(p["pnl"] or 0.0)) for p in store.closed_positions(uid, None, mode=mode)]
    out += [(int(s.get("sell_ts") or 0), float(s.get("profit") or 0.0)) for s in patient.load(store, int(uid), mode).get("closed", [])]
    return out


def summary(rows: list[tuple[int, float]], amount: float, start_ms: int, end_ms: int) -> dict:
    inside = [pnl for ts, pnl in rows if start_ms <= ts < end_ms]
    before = amount + sum(pnl for ts, pnl in rows if ts < start_ms)
    gains, losses = [x for x in inside if x > 0], [x for x in inside if x < 0]
    return {"before": before, "after": before + sum(inside), "gain": sum(gains), "loss": sum(losses),
            "wins": len(gains), "losses": len(losses), "n": len(inside), "net": sum(inside)}


def render(L: str, kind: str, s: dict, start: datetime, end: datetime, account_before: str, account_now: str) -> str:
    pct = f"{s['net'] / s['before']:+.2%}" if s["before"] > 0 else "-"
    return t(L, "report_" + kind, start=start.strftime("%d/%m"), end=(end - timedelta(seconds=1)).strftime("%d/%m"),
             acc_before=account_before, acc_now=account_now, before=f"{s['before']:.2f}", after=f"{s['after']:.2f}",
             gain=f"{s['gain']:+.2f}", wins=s["wins"], loss=f"{s['loss']:.2f}", losses=s["losses"],
             net=f"{s['net']:+.2f}", pct=pct, n=s["n"])


async def account_equity(u: dict) -> float | None:
    if u["mode"] != "live" or not u.get("connected"):
        return None
    try:
        value = (await exchanges.router.usdt_balance(u["tg_id"]))["equity"]
    except Exception:
        return None
    return value if value > 0 else None


async def send_due(store, notify, users: list[dict], now_ms: int) -> None:
    now = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc)
    for kind in KINDS:
        start = period_start(kind, now)
        if now < start + timedelta(hours=SEND_HOUR_UTC):
            continue
        period = start.strftime("%Y-%m-%d")
        for u in users:
            uid = u["tg_id"]
            key = f"report:{kind}:{int(uid)}"
            stored, _, saved = str(store.meta_get(key) or "").partition("|")
            if stored == period:
                continue
            user = store.user(uid)
            equity = await account_equity(user)
            store.meta_set(key, f"{period}|{'' if equity is None else f'{equity:.4f}'}")
            if prefs.muted(store, uid, "reports"):
                continue
            previous = period_start(kind, start - timedelta(days=1))
            rows = results(store, uid, user["mode"])
            opened_before = any(p["opened_ts"] < _ms(start) for p in store.open_positions(uid))
            if not opened_before and not any(ts < _ms(start) for ts, _ in rows):
                continue                                              # nothing to report about yet
            s = summary(rows, float(user["amount"] or 0.0), _ms(previous), _ms(start))
            money = lambda v: f"{v:.2f} USDT"
            await notify(uid, render(user["lang"], kind, s, previous, start,
                                     money(float(saved)) if saved else "—", money(equity) if equity is not None else "—"))


def so_far(store, u: dict, now_ms: int) -> str:
    """This week and this month up to now, for the on-demand report screen."""
    now = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc)
    rows = results(store, u["tg_id"], u["mode"])
    lines = []
    for kind in KINDS:
        s = summary(rows, float(u["amount"] or 0.0), _ms(period_start(kind, now)), now_ms + 1)
        lines.append(t(u["lang"], "so_far_" + kind, gain=f"{s['gain']:+.2f}", loss=f"{s['loss']:.2f}", net=f"{s['net']:+.2f}", n=s["n"]))
    return "\n".join(lines)
