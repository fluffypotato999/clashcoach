"""Tests for the payment service (services/payments.py)."""

import hashlib
import hmac
from unittest.mock import patch

import pytest

from services.payments import (
    TIER_FREE,
    TIER_PRO,
    get_usage_limit,
    map_subscription_status_to_tier,
    parse_webhook_event,
    verify_webhook_signature,
)

# -- verify_webhook_signature --------------------------------------------------


def test_verify_webhook_signature_valid(webhook_secret):
    """Correct HMAC-SHA256 signature passes verification."""
    payload = b'{"event": "subscription_created"}'
    signature = hmac.new(
        webhook_secret.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()

    with patch("services.payments.LEMONSQUEEZY_WEBHOOK_SECRET", webhook_secret):
        assert verify_webhook_signature(payload, signature) is True


def test_verify_webhook_signature_invalid(webhook_secret):
    """Wrong signature is rejected."""
    payload = b'{"event": "subscription_created"}'
    bad_signature = "deadbeef" * 8

    with patch("services.payments.LEMONSQUEEZY_WEBHOOK_SECRET", webhook_secret):
        assert verify_webhook_signature(payload, bad_signature) is False


def test_verify_webhook_signature_empty_secret():
    """Returns False when the webhook secret is not configured."""
    payload = b'{"event": "subscription_created"}'

    with patch("services.payments.LEMONSQUEEZY_WEBHOOK_SECRET", ""):
        assert verify_webhook_signature(payload, "any_sig") is False


# -- parse_webhook_event -------------------------------------------------------


def test_parse_webhook_event_subscription_created():
    """Extracts all fields from a well-formed subscription_created payload."""
    payload = {
        "meta": {
            "event_name": "subscription_created",
            "custom_data": {"user_id": "user_abc123"},
        },
        "data": {
            "id": "sub_42",
            "attributes": {"status": "active"},
            "relationships": {
                "variant": {"data": {"id": "variant_99"}},
            },
        },
    }
    result = parse_webhook_event(payload)

    assert result["event_name"] == "subscription_created"
    assert result["user_id"] == "user_abc123"
    assert result["subscription_id"] == "sub_42"
    assert result["status"] == "active"
    assert result["variant_id"] == "variant_99"


def test_parse_webhook_event_empty_payload():
    """Handles an empty payload gracefully without raising."""
    result = parse_webhook_event({})

    assert result["event_name"] == ""
    assert result["user_id"] == ""
    assert result["subscription_id"] == ""
    assert result["status"] == ""
    assert result["variant_id"] == ""


def test_parse_webhook_event_partial_payload():
    """Handles a payload with missing nested keys."""
    payload = {
        "meta": {"event_name": "subscription_updated"},
        "data": {"id": "sub_1", "attributes": {"status": "on_trial"}},
    }
    result = parse_webhook_event(payload)

    assert result["event_name"] == "subscription_updated"
    assert result["user_id"] == ""
    assert result["subscription_id"] == "sub_1"
    assert result["status"] == "on_trial"
    assert result["variant_id"] == ""


# -- map_subscription_status_to_tier -------------------------------------------


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("active", TIER_PRO),
        ("on_trial", TIER_PRO),
        ("past_due", TIER_PRO),
        ("cancelled", TIER_FREE),
        ("expired", TIER_FREE),
        ("paused", TIER_FREE),
        ("unpaid", TIER_FREE),
        ("", TIER_FREE),
    ],
)
def test_map_subscription_status(status, expected):
    """Maps Lemon Squeezy statuses to the correct app tier."""
    assert map_subscription_status_to_tier(status) == expected


# -- get_usage_limit -----------------------------------------------------------


@pytest.mark.parametrize(
    ("tier", "usage_type", "expected"),
    [
        (TIER_FREE, "quick_analysis", 5),
        (TIER_FREE, "deep_analysis", 1),
        (TIER_PRO, "quick_analysis", 999),
        (TIER_PRO, "deep_analysis", 999),
    ],
)
def test_get_usage_limit(tier, usage_type, expected):
    """Returns the correct daily limit for each tier and usage type."""
    assert get_usage_limit(tier, usage_type) == expected


def test_get_usage_limit_unknown_tier():
    """Falls back to free tier limits for an unrecognized tier."""
    assert get_usage_limit("platinum", "quick_analysis") == 5
    assert get_usage_limit("platinum", "deep_analysis") == 1


def test_get_usage_limit_unknown_type():
    """Returns 0 for an unrecognized usage type."""
    assert get_usage_limit(TIER_FREE, "nonexistent_feature") == 0
    assert get_usage_limit(TIER_PRO, "nonexistent_feature") == 0
