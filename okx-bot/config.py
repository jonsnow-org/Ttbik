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

# Real-money trading is OFF by default. It is turned on only by the operator, per user (allowlist),
# and only after a strategy has passed validation + a forward paper test.
LIVE_ENABLED = os.getenv("LIVE_ENABLED", "false").strip().lower() == "true"
LIVE_ALLOWLIST = _ids("LIVE_ALLOWLIST") | ADMIN_IDS
# Operator switch: when true, every user who linked their own OKX account, set an amount and confirmed live mode may trade live.
# Each user still has to opt in themselves; nothing is switched to live on their behalf.
LIVE_ALL_USERS = os.getenv("LIVE_ALL_USERS", "false").strip().lower() == "true"


def live_allowed(tg_id: int) -> bool:
    """Operator-level gate for real-money trading (the per-user gates are: linked account, amount, explicit confirmation)."""
    return LIVE_ENABLED and (LIVE_ALL_USERS or tg_id in LIVE_ALLOWLIST)

OKX_AUTH_BIN = os.getenv("OKX_AUTH_BIN") or shutil.which("okx-auth") or str(Path.home() / ".okx" / "bin" / "okx-auth")
OKX_BIN = os.getenv("OKX_BIN") or shutil.which("okx") or "okx"

PRESET_AMOUNTS = (10, 20, 50, 75, 100)
MIN_AMOUNT = 10.0
MAX_AMOUNT = float(os.getenv("MAX_AMOUNT", "1000"))

DISCLAIMER_VERSION = "2026-12-19-v1"
HEALTH_PORT = int(os.getenv("PORT", os.getenv("HEALTH_PORT", "0")) or 0)  # >0 => tiny HTTP health endpoint (Render keep-alive)
# Webhook mode (for hosts that sleep when idle, e.g. Ample): set WEBHOOK_URL (public https base) and WEBHOOK_SECRET.
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
LOGIN_POLL_SECONDS = 5
LOGIN_TIMEOUT_SECONDS = 600
