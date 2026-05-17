"""Application configuration loaded from environment variables."""

import os
from typing import Final

CLASH_API_KEY: Final[str] = os.environ.get("CLASH_API_KEY", "")
ANTHROPIC_API_KEY: Final[str] = os.environ.get("ANTHROPIC_API_KEY", "")
_origins_env = os.environ.get("ALLOWED_ORIGINS", "")
ALLOWED_ORIGINS: Final[tuple[str, ...]] = (
    tuple(o.strip() for o in _origins_env.split(",") if o.strip())
    if _origins_env
    else (
        "https://app.declaw.fi",
        "https://declaw-fi.pages.dev",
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
