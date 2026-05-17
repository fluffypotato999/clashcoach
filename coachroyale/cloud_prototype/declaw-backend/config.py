"""Application configuration loaded from environment variables."""

import logging
import os
from typing import Final

_logger = logging.getLogger(__name__)

CLASH_API_KEY: Final[str] = os.environ.get("CLASH_API_KEY", "")
ANTHROPIC_API_KEY: Final[str] = os.environ.get("ANTHROPIC_API_KEY", "")
_origins_env = os.environ.get("ALLOWED_ORIGINS", "")
ALLOWED_ORIGINS: Final[tuple[str, ...]] = (
    tuple(o.strip() for o in _origins_env.split(",") if o.strip())
    if _origins_env
    else (
        "https://app.declaw.fi",
        "https://declaw-fi.pages.dev",
        "https://coachroyale.gg",
        "http://localhost:5173",
        "http://localhost:3000",
    )
)

# Lemon Squeezy payment provider settings
LEMONSQUEEZY_API_KEY: Final[str] = os.environ.get("LEMONSQUEEZY_API_KEY", "")
LEMONSQUEEZY_WEBHOOK_SECRET: Final[str] = os.environ.get(
    "LEMONSQUEEZY_WEBHOOK_SECRET", ""
)
LEMONSQUEEZY_STORE_ID: Final[str] = os.environ.get("LEMONSQUEEZY_STORE_ID", "")
LEMONSQUEEZY_VARIANT_ID: Final[str] = os.environ.get("LEMONSQUEEZY_VARIANT_ID", "")
LEMONSQUEEZY_API_BASE: Final[str] = "https://api.lemonsqueezy.com/v1"

# Keys that should usually be set in deployed environments (non-fatal if missing).
_CONFIG_WARN_KEYS: Final[tuple[str, ...]] = (
    "CLASH_API_KEY",
    "ANTHROPIC_API_KEY",
    "LEMONSQUEEZY_API_KEY",
    "LEMONSQUEEZY_WEBHOOK_SECRET",
    "LEMONSQUEEZY_STORE_ID",
    "LEMONSQUEEZY_VARIANT_ID",
)


def validate_config() -> None:
    """Log a one-line warning for each important env var that is unset (non-fatal)."""
    for key in _CONFIG_WARN_KEYS:
        if not os.environ.get(key, "").strip():
            _logger.warning("config: %s is unset or empty", key)
    if not _origins_env.strip():
        _logger.warning(
            "config: ALLOWED_ORIGINS is unset; using built-in browser dev + "
            "production defaults",
        )
