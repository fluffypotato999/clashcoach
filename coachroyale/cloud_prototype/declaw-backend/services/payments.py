"""Lemon Squeezy payment service — pure functions for subscription management."""

import hashlib
import hmac
from typing import Final

import requests

from config import (
    LEMONSQUEEZY_API_BASE,
    LEMONSQUEEZY_API_KEY,
    LEMONSQUEEZY_STORE_ID,
    LEMONSQUEEZY_VARIANT_ID,
    LEMONSQUEEZY_WEBHOOK_SECRET,
)

# Subscription tiers
TIER_FREE: Final[str] = "free"
TIER_PRO: Final[str] = "pro"

# Daily usage limits per tier
USAGE_LIMITS: Final[dict[str, dict[str, int]]] = {
    TIER_FREE: {"quick_analysis": 5, "deep_analysis": 1},
    TIER_PRO: {"quick_analysis": 999, "deep_analysis": 999},
}


def verify_webhook_signature(payload: bytes, signature: str) -> bool:
    """Verify Lemon Squeezy webhook signature using HMAC-SHA256.

    Args:
        payload: Raw request body bytes.
        signature: X-Signature header value from Lemon Squeezy.

    Returns:
        True if signature is valid, False otherwise.
    """
    if not LEMONSQUEEZY_WEBHOOK_SECRET:
        return False
    expected = hmac.new(
        LEMONSQUEEZY_WEBHOOK_SECRET.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def create_checkout_url(
    user_email: str,
    user_id: str,
) -> tuple[dict, int]:
    """Create a Lemon Squeezy checkout session URL.

    Args:
        user_email: Customer email for the checkout.
        user_id: Supabase user ID to attach as custom data.

    Returns:
        Tuple of (response dict, HTTP status code).
    """
    if not LEMONSQUEEZY_API_KEY:
        return {"error": "Payment provider not configured"}, 503

    headers = {
        "Authorization": f"Bearer {LEMONSQUEEZY_API_KEY}",
        "Content-Type": "application/vnd.api+json",
        "Accept": "application/vnd.api+json",
    }

    payload = {
        "data": {
            "type": "checkouts",
            "attributes": {
                "checkout_data": {
                    "email": user_email,
                    "custom": {"user_id": user_id},
                },
                "product_options": {
                    "redirect_url": "https://app.declaw.fi?upgraded=true",
                    "receipt_button_text": "Return to CoachRoyale",
                    "receipt_thank_you_note": (
                        "Welcome to CoachRoyale Pro! Your AI coaching is now unlocked."
                    ),
                },
            },
            "relationships": {
                "store": {
                    "data": {"type": "stores", "id": LEMONSQUEEZY_STORE_ID},
                },
                "variant": {
                    "data": {"type": "variants", "id": LEMONSQUEEZY_VARIANT_ID},
                },
            },
        },
    }

    try:
        resp = requests.post(
            f"{LEMONSQUEEZY_API_BASE}/checkouts",
            headers=headers,
            json=payload,
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        checkout_url = data["data"]["attributes"]["url"]
        return {"checkout_url": checkout_url}, 200
    except requests.RequestException as exc:
        return {"error": f"Payment service error: {exc}"}, 502


def get_subscription_status(subscription_id: str) -> tuple[dict, int]:
    """Fetch subscription status from Lemon Squeezy API.

    Args:
        subscription_id: Lemon Squeezy subscription ID.

    Returns:
        Tuple of (subscription data dict, HTTP status code).
    """
    headers = {
        "Authorization": f"Bearer {LEMONSQUEEZY_API_KEY}",
        "Accept": "application/vnd.api+json",
    }

    try:
        resp = requests.get(
            f"{LEMONSQUEEZY_API_BASE}/subscriptions/{subscription_id}",
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        attrs = data["data"]["attributes"]
        return {
            "subscription_id": subscription_id,
            "status": attrs["status"],
            "renews_at": attrs.get("renews_at"),
            "ends_at": attrs.get("ends_at"),
            "variant_id": str(data["data"]["relationships"]["variant"]["data"]["id"]),
        }, 200
    except requests.RequestException as exc:
        return {"error": f"Payment service error: {exc}"}, 502


def parse_webhook_event(payload: dict) -> dict:
    """Extract relevant fields from a Lemon Squeezy webhook payload.

    Args:
        payload: Parsed JSON webhook body.

    Returns:
        Dict with event_name, user_id, subscription_id, status, variant_id.
    """
    meta = payload.get("meta", {})
    event_name = meta.get("event_name", "")
    custom_data = meta.get("custom_data", {})
    user_id = custom_data.get("user_id", "")

    attrs = payload.get("data", {}).get("attributes", {})
    subscription_id = str(payload.get("data", {}).get("id", ""))
    status = attrs.get("status", "")
    variant_id = str(
        payload.get("data", {})
        .get("relationships", {})
        .get("variant", {})
        .get("data", {})
        .get("id", "")
    )

    return {
        "event_name": event_name,
        "user_id": user_id,
        "subscription_id": subscription_id,
        "status": status,
        "variant_id": variant_id,
    }


def map_subscription_status_to_tier(status: str) -> str:
    """Map Lemon Squeezy subscription status to app tier.

    Args:
        status: Lemon Squeezy status string.

    Returns:
        App tier string ("free" or "pro").
    """
    active_statuses = ("active", "on_trial", "past_due")
    return TIER_PRO if status in active_statuses else TIER_FREE


def get_usage_limit(tier: str, usage_type: str) -> int:
    """Get the daily usage limit for a tier and usage type.

    Args:
        tier: Subscription tier ("free" or "pro").
        usage_type: Type of usage ("quick_analysis" or "deep_analysis").

    Returns:
        Daily limit as integer.
    """
    return USAGE_LIMITS.get(tier, USAGE_LIMITS[TIER_FREE]).get(usage_type, 0)
