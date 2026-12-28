"""Configuration, read only from environment variables. No secrets are stored in the repository."""
import os
import shutil
from pathlib import Path


def _ids(name: str) -> set[int]:
    raw = os.getenv(name, "").replace(" ", "")
    return {int(x) for x in raw.split(",") if x.isdigit()}


TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
ADMIN_IDS = _ids("ADMIN_IDS")

# New users start in PAPER mode and switch to real money themselves (consent + OKX link + confirm button).
# LIVE_ENABLED=false is the operator kill switch: it forces everyone back to paper.
ENGINE_INTERVAL = int(os.getenv("ENGINE_INTERVAL", "20"))      # seconds between engine ticks (signal scan + position management)
LIVE_ENABLED = os.getenv("LIVE_ENABLED", "true").strip().lower() == "true"
LIVE_ALLOWLIST = _ids("LIVE_ALLOWLIST") | ADMIN_IDS
# Demo (paper) trading is not offered. The flag only lets the test suite drive the engine without an exchange.
DEMO_ENABLED = os.getenv("DEMO_ENABLED", "false").strip().lower() == "true"
# Operator switch: when true, every user who linked their own OKX account, set an amount and confirmed live mode may trade live.
# Each user still has to opt in themselves; nothing is switched to live on their behalf.
LIVE_ALL_USERS = os.getenv("LIVE_ALL_USERS", "true").strip().lower() == "true"
# Owner-wide maintenance gate: existing positions remain managed; only new entries are paused.
NEW_ENTRIES_PAUSED = os.getenv("NEW_ENTRIES_PAUSED", "false").strip().lower() == "true"


def live_allowed(tg_id: int) -> bool:
    """Operator-level gate for real-money trading (the per-user gates are: linked account, amount, explicit confirmation)."""
    return LIVE_ENABLED and (LIVE_ALL_USERS or tg_id in LIVE_ALLOWLIST)

OKX_AUTH_BIN = os.getenv("OKX_AUTH_BIN") or shutil.which("okx-auth") or str(Path.home() / ".okx" / "bin" / "okx-auth")
OKX_BIN = os.getenv("OKX_BIN") or shutil.which("okx") or "okx"

PRESET_AMOUNTS = (10, 20, 50, 75, 100)
MIN_AMOUNT = 10.0
MAX_AMOUNT = float(os.getenv("MAX_AMOUNT", "1000"))

DISCLAIMER_VERSION = "2026-12-21-v2"
HEALTH_PORT = int(os.getenv("PORT", os.getenv("HEALTH_PORT", "0")) or 0)  # >0 => tiny HTTP health endpoint (Render keep-alive)
# Webhook mode (for hosts that sleep when idle, e.g. Ample): set WEBHOOK_URL (public https base) and WEBHOOK_SECRET.
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
LOGIN_POLL_SECONDS = 5
LOGIN_TIMEOUT_SECONDS = 600

# Monetisation hooks (all optional, nothing happens until the operator sets them):
#   OKX_AI_BUILDER_CODE - the operator's OKX AI Builder / broker code; when set, it is attached to every real order so OKX can
#                         attribute the trading fees to the operator (OKX pays a share of the fee; it is not charged to the user).
#   OKX_REFERRAL_URL    - the operator's OKX referral link, shown to users who do not have an OKX account yet.
OKX_AI_BUILDER_CODE = os.getenv("OKX_AI_BUILDER_CODE", "").strip()
OKX_REFERRAL_URL = os.getenv("OKX_REFERRAL_URL", "https://okx.com/join/EO3IMA66").strip()   # the owner's public referral link (set the env var to empty to disable)
