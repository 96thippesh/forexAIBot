"""
Application configuration.

Copy `.env.example` to `.env` and set secrets, or export variables in your shell.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

_BASE = Path(__file__).resolve().parent
load_dotenv(_BASE.parent / ".env")

# Telegram (from https://my.telegram.org)
TELEGRAM_API_ID: int = int(os.getenv("TELEGRAM_API_ID", "0"))
TELEGRAM_API_HASH: str = os.getenv("TELEGRAM_API_HASH", "")
CHANNEL_USERNAME: str = os.getenv("CHANNEL_USERNAME", "")

# Trading
ENABLE_REAL_TRADING: bool = os.getenv("ENABLE_REAL_TRADING", "false").lower() in (
    "1",
    "true",
    "yes",
)
LOT_SIZE: float = float(os.getenv("LOT_SIZE", "0.01"))
RISK_PERCENT: float = float(os.getenv("RISK_PERCENT", "1.0"))
MIN_RISK_REWARD: float = float(os.getenv("MIN_RISK_REWARD", "1.5"))
MAX_SPREAD_POINTS: int = int(os.getenv("MAX_SPREAD_POINTS", "50"))

# Paper simulation
SPREAD_BUFFER_MULTIPLIER: float = float(os.getenv("SPREAD_BUFFER_MULTIPLIER", "1.5"))
PRICE_POLL_INTERVAL_SEC: float = float(os.getenv("PRICE_POLL_INTERVAL_SEC", "1.0"))
ENTRY_TOUCH_TOLERANCE: float = float(os.getenv("ENTRY_TOUCH_TOLERANCE", "0.0"))

# Paths
DB_PATH: Path = Path(os.getenv("DB_PATH", str(_BASE / "data" / "trading.db"))).expanduser()
LOG_DIR: Path = Path(os.getenv("LOG_DIR", str(_BASE / "logs"))).expanduser()

# Session file for Telethon (created on first login)
TELEGRAM_SESSION_NAME: str = os.getenv("TELEGRAM_SESSION_NAME", "forex_bot_session")


def validate_config() -> list[str]:
    """Return list of configuration errors (empty if OK)."""
    errors: list[str] = []
    if TELEGRAM_API_ID <= 0:
        errors.append("TELEGRAM_API_ID must be set to a positive integer")
    if not TELEGRAM_API_HASH:
        errors.append("TELEGRAM_API_HASH is required")
    if not CHANNEL_USERNAME:
        errors.append("CHANNEL_USERNAME is required (e.g. mysignals or @mysignals)")
    return errors
