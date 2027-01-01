"""Offline tests for the OKX bot's risk logic (no network, no credentials, no orders).

The bot's modules are imported read-only. Every check runs in a temporary
SQLite database under this analysis folder; nothing in okx-bot/ is changed.
Run: python3 analysis/okx-bot/test_risk_logic.py
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOT = HERE.parent.parent / "okx-bot"
sys.path.insert(0, str(BOT))

import engine                                      # noqa: E402
import okx_client                                  # noqa: E402
import patient                                     # noqa: E402
import protections                                 # noqa: E402
import regime                                      # noqa: E402
import risk                                        # noqa: E402
from marketdata import Candle                      # noqa: E402
from store import Store                            # noqa: E402

HOUR_MS = 3_600_000
NOW = 1_800_000_000_000                            # fixed ms timestamp for deterministic tests
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(condition), detail))
    print(("PASS" if condition else "FAIL"), "-", name, ("| " + detail) if detail else "")


def closed(inst: str, pnl: float, hours_ago: float, reason: str = "stop loss", notional: float = 100.0) -> dict:
    return {"inst": inst, "pnl": pnl, "exit_ts": int(NOW - hours_ago * HOUR_MS), "reason_close": reason, "notional": notional}


def test_position_sizing() -> None:
    notional, why = risk.size_trade(100.0, 100.0, 95.0, 0.015, 3.0, 0.0)
    expected = (100.0 * 0.015) / (0.05 + risk.ESTIMATED_ROUND_TRIP_COST)
    check("size_trade uses 1.5% risk budget and includes round-trip cost",
          why == "ok" and abs(notional - expected) < 0.01,
          f"notional={notional:.4f} expected={expected:.4f} why={why}")

    notional_hi, _ = risk.size_trade(100.0, 100.0, 95.0, 0.015, 10.0, 0.0)
    check("size_trade clamps leverage above 3x to 3x", abs(notional_hi - notional) < 1e-9,
          f"lev10 notional={notional_hi:.4f}")

    tiny, why_tiny = risk.size_trade(10.0, 100.0, 95.0, 0.015, 3.0, 50.0)
    check("minimum exchange contract above the risk budget is refused (fail closed)",
          tiny == 0.0 and why_tiny in ("min_contract_too_big", "min_contract_too_risky"),
          f"notional={tiny} why={why_tiny}")

    _, why_zero = risk.size_trade(100.0, 100.0, 100.0, 0.015, 3.0, 0.0)
    check("zero stop distance is rejected", why_zero == "bad_inputs", why_zero)

    check("order_allowed rejects leverage above 3x",
          risk.order_allowed("BTC-USDT-SWAP", 4.0, 0, True) == (False, "leverage_too_high"))
    check("order_allowed rejects an order without a stop loss",
          risk.order_allowed("BTC-USDT-SWAP", 3.0, 0, False) == (False, "stop_loss_required"))
    check("order_allowed rejects an instrument outside the allowlist",
          risk.order_allowed("FAKE-USDT-SWAP", 3.0, 0, True) == (False, "instrument_not_allowed"))
    check("order_allowed rejects too many open positions",
          risk.order_allowed("BTC-USDT-SWAP", 3.0, risk.MAX_OPEN_POSITIONS, True) == (False, "too_many_positions"))


def test_loss_limits() -> None:
    check("daily loss cap trips at 5% of the allocation",
          risk.daily_loss_exceeded(100.0, 95.0, 100.0) and not risk.daily_loss_exceeded(100.0, 95.01, 100.0))
    check("peak drawdown kill switch trips at 15%",
          risk.kill_switch(120.0, 102.0) and not risk.kill_switch(120.0, 102.01))
    # Portfolio stop risk: open positions already risking 3% leave zero room.
    open_pos = [{"notional": 100.0, "entry": 100.0, "stop": 97.0}]   # risk ~3.14% incl. costs
    check("portfolio risk ceiling (3%) leaves no room for another position",
          risk.remaining_portfolio_risk(100.0, open_pos) == 0.0,
          f"used={risk.portfolio_risk_used(open_pos):.4f}")
    # Same-side count guard and max open positions
    check("Auto same-side cap is 10 positions", risk.MAX_SAME_SIDE_POSITIONS == 10)


def test_protections() -> None:
    # 2 stop-outs within 12h -> pause
    rows = [closed("BTC-USDT-SWAP", -5.0, 6), closed("ETH-USDT-SWAP", -5.0, 2)]
    ok, why = protections.check(rows, 0, "SOL-USDT-SWAP", 100.0, NOW, "slow")
    check("two stop-outs inside 12h block new entries for 12h", not ok and why == "prot_stoploss", why)
    # one old stop-out alone does not block
    ok, why = protections.check([closed("BTC-USDT-SWAP", -5.0, 30)], 0, "SOL-USDT-SWAP", 100.0, NOW, "slow")
    check("one old stop-out alone does not block a new instrument", ok, why)
    # realized drawdown > 8% in 48h
    dd = [closed("BTC-USDT-SWAP", -9.0, 20, "exit"), closed("ETH-USDT-SWAP", -2.0, 10, "exit")]
    ok, why = protections.check(dd, 0, "SOL-USDT-SWAP", 100.0, NOW, "slow")
    check("8%+ realized loss in 48h blocks entries", not ok and why == "prot_drawdown", why)
    # same-instrument cooldown after a losing close
    ok, why = protections.check([closed("BTC-USDT-SWAP", -5.0, 5)], 0, "BTC-USDT-SWAP", 100.0, NOW, "slow")
    check("24h re-entry cooldown after a losing close on the same instrument",
          not ok and why == "prot_cooldown", why)
    # winning close only keeps 2h cooldown
    ok, why = protections.check([closed("BTC-USDT-SWAP", 5.0, 5)], 0, "BTC-USDT-SWAP", 100.0, NOW, "slow")
    check("profitable close shortens cooldown to 2h", ok, why)
    # frequency cap
    ok, why = protections.check([], protections.MAX_TRADES_PER_DAY, "SOL-USDT-SWAP", 100.0, NOW, "slow")
    check("daily trade-frequency cap blocks extra entries", not ok and why == "prot_frequency", why)
    # low-profit instrument
    lp = [closed("BTC-USDT-SWAP", -1.0, 100), closed("BTC-USDT-SWAP", -1.0, 80, "exit"),
          closed("BTC-USDT-SWAP", -1.0, 10, "exit")]
    ok, why = protections.check(lp, 0, "BTC-USDT-SWAP", 100.0, NOW, "slow")
    check("instrument with 3 net-losing trades in 7 days is locked", not ok and why in ("prot_cooldown", "prot_lowprofit"), why)


def test_paper_stop_and_costs() -> None:
    pos = {"side": "long", "entry": 100.0, "stop": 95.0, "tp": None, "notional": 100.0,
           "opened_ts": NOW, "last_check_ts": NOW}
    hourly = [Candle(NOW, 93.0, 101.0, 92.0, 96.0, 1.0)]              # opens after entry, gaps below stop
    px, reason, _ = engine.paper_stop_check(pos, hourly)
    check("paper long stop at gap fills at the open, not at the stop",
          reason == "stop loss" and px == 93.0, f"px={px} reason={reason}")
    pos_s = {**pos, "side": "short", "stop": 105.0}
    hourly_s = [Candle(NOW + HOUR_MS, 104.0, 106.0, 103.0, 104.0, 1.0)]
    px, reason, _ = engine.paper_stop_check(pos_s, hourly_s)
    check("paper short stop triggers when the hourly high reaches the stop",
          reason == "stop loss" and px == 105.0, f"px={px} reason={reason}")
    pos_tp = {**pos, "tp": 110.0}
    hourly_tp = [Candle(NOW, 100.0, 111.0, 99.0, 109.0, 1.0)]
    px, reason, _ = engine.paper_stop_check(pos_tp, hourly_tp)
    check("paper take-profit triggers when the hourly high reaches the target",
          reason == "take profit" and px == 110.0, f"px={px} reason={reason}")
    pos_ok = {**pos, "stop": 90.0}
    px, reason, _ = engine.paper_stop_check(pos_ok, hourly)
    check("paper position with no stop/target hit stays open", px is None and reason == "", f"px={px}")

    pnl = engine.pnl_of(pos, 100.0)
    check("paper P&L subtracts the 0.14% round-trip cost",
          abs(pnl - (-0.14)) < 1e-9, f"flat price pnl={pnl}")


def test_precision_and_guards() -> None:
    check("round_to_step floors to tick/lot step", okx_client.round_to_step(1.239, 0.01) == 1.23)
    check("minimum_contracts respects minSz/lotSz", okx_client.minimum_contracts(0.05, 0.01) == 0.05)
    contracts = okx_client.contracts_for(notional=100.0, price=30000.0, ct_val=0.01, lot_sz=0.01, min_sz=0.01)
    check("contracts_for floors notional to the exchange lot size", contracts == 0.33, f"contracts={contracts}")
    args = okx_client.build_place_args("BTC-USDT-SWAP", "long", 1, 95.123, 110.987, 0.1, "net_mode", "abc123")
    check("market order carries exchange-side stop, take profit and clOrdId",
          "--slTriggerPx" in args and "--slOrdPx=-1" in args and "--tpTriggerPx" in args and "--clOrdId" in args)
    try:
        asyncio.run(okx_client.run_okx(1, "asset", "transfer"))
        blocked = False
    except okx_client.OkxError as exc:
        blocked = str(exc) == "command_not_allowed"
    check("withdraw/transfer commands are blocked by the allowlist (no network call made)", blocked)
    try:
        asyncio.run(okx_client.run_okx(1, "swap", "algo", "cancel"))
        blocked2 = False
    except okx_client.OkxError as exc:
        blocked2 = str(exc) == "command_not_allowed"
    check("algo cancel sub-command is blocked (watchdog can only place/amend/read)", blocked2)


def test_persistence_and_restart() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "bot.sqlite3"
        st = Store(db)
        uid = 424242
        st.set(uid, mode="paper", amount=100.0, strategy="trend", consent_ver="test")
        # Idempotent order id: a repeated insert returns the same row.
        a = st.add_position(uid, strategy="trend", inst="BTC-USDT-SWAP", side="long", mode="paper",
                            notional=50.0, contracts=None, entry=100.0, stop=95.0, tp=None,
                            reason="test", entry_order_id="order-1")
        b = st.add_position(uid, strategy="trend", inst="BTC-USDT-SWAP", side="long", mode="paper",
                            notional=50.0, contracts=None, entry=100.0, stop=95.0, tp=None,
                            reason="test", entry_order_id="order-1")
        check("same entry_order_id cannot create a duplicate position row", a == b, f"{a} == {b}")
        st.mark_seen(uid, "trend", "BTC-USDT-SWAP", NOW)
        st.log(uid, "opened", "test position")

        # Simulate a process restart: new Store object on the same database.
        st2 = Store(db)
        check("open positions survive a restart", len(st2.open_positions(uid)) == 1)
        check("already-acted signal bars survive a restart (no re-entry on the same bar)",
              st2.seen(uid, "trend", "BTC-USDT-SWAP", NOW) and not st2.seen(uid, "trend", "BTC-USDT-SWAP", NOW + 1))
        check("audit trail survives a restart", len(st2.recent_audit(uid)) == 1)

        # Crash-style duplicate: two Store objects (e.g. old and new process) insert the same order id.
        c = st.add_position(uid, strategy="trend", inst="ETH-USDT-SWAP", side="long", mode="paper",
                            notional=10.0, contracts=None, entry=10.0, stop=9.0, tp=None,
                            reason="test", entry_order_id="order-2")
        d = st2.add_position(uid, strategy="trend", inst="ETH-USDT-SWAP", side="long", mode="paper",
                             notional=10.0, contracts=None, entry=10.0, stop=9.0, tp=None,
                             reason="test", entry_order_id="order-2")
        check("duplicate protection also holds across two Store connections", c == d and len(st2.open_positions(uid)) == 2)

        # Pending-order marker persists in meta.
        st2.meta_set(f"pending_order:{uid}", '{"inst":"BTC-USDT-SWAP","cl_ord_id":"x"}')
        st3 = Store(db)
        check("pending order marker survives a restart and would block new entries",
              bool(st3.meta_get(f"pending_order:{uid}")) and uid in [u["tg_id"] for u in st3.users_with_pending_orders()])

        # Allocation change rebases baselines, not P&L.
        import time as _time
        today = _time.strftime("%Y-%m-%d", _time.gmtime(1_800_000_000))
        st3.set(uid, day_ts=today, day_start_equity=100.0, peak_equity=100.0)
        st3.adjust_allocation(uid, 150.0, now_ts=1_800_000_000)
        u = st3.user(uid)
        check("changing allocation rebases equity baselines by the same delta",
              u["peak_equity"] == 150.0 and u["day_start_equity"] == 150.0)

        # Closed positions drive protections after a restart.
        st3.close_position(a, 94.0, -3.1, "stop loss", exit_ts_ms=NOW)
        st4 = Store(db)
        rows = st4.closed_positions(uid, mode="paper")
        ok, why = protections.check(rows, 0, "SOL-USDT-SWAP", 150.0, NOW + HOUR_MS, "slow")
        check("closed trade history is readable after restart and used by protections", len(rows) == 1 and ok, why)


def test_patient_and_regime() -> None:
    st = {"lots": [], "last_buy": {}, "closed": [], "realized": 0.0, "next_id": 1}
    ok, why = patient.should_buy("BTC-USDT", 98.0, [100.0] * 24, st, 100.0, NOW, 0.0)
    check("Patient buys only on a dip below its 24h average", ok and why == "ok", why)
    ok, why = patient.should_buy("BTC-USDT", 100.5, [100.0] * 24, st, 100.0, NOW, 0.0)
    check("Patient refuses to buy above its dip threshold", not ok and why == "no_dip", why)
    ok, why = patient.should_buy("BTC-USDT", 90.0, [100.0] * 24, st, 100.0, NOW, -11.0)
    check("Patient stops buying after unrealised loss exceeds 10%", not ok and why == "brake", why)
    check("Patient target is +4% above the buy price, rounded up",
          patient.target_price(100.0, 0.01) >= 104.0)

    # Regime risk scale is a known no-op: MIN_RISK_SCALE = 1.0 forces max(..., 1.0).
    assets_btc = [Candle(1_700_000_000_000 + i * 86_400_000, 100, 101, 99, 100 + (i % 2), 1_000_000) for i in range(150)]
    state = regime.classify_market(assets_btc)
    check("regime risk_scale never drops below 1.0 (MIN_RISK_SCALE=1.0), so regime does not shrink trades",
          state.risk_scale >= 1.0, f"state={state.name} risk_scale={state.risk_scale}")


def main() -> int:
    test_position_sizing()
    test_loss_limits()
    test_protections()
    test_paper_stop_and_costs()
    test_precision_and_guards()
    test_persistence_and_restart()
    test_patient_and_regime()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
