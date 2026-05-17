"""Payment routes for Lemon Squeezy subscription management."""

from flask import Blueprint, jsonify, request

from services.payments import (
    create_checkout_url,
    get_usage_limit,
    map_subscription_status_to_tier,
    parse_webhook_event,
    verify_webhook_signature,
)

payments_bp = Blueprint("payments", __name__)


@payments_bp.route("/api/payments/checkout", methods=["POST"])
def create_checkout():
    """Create a Lemon Squeezy checkout session.

    Expects JSON body with user_email and user_id.

    Returns:
        JSON with checkout_url for redirecting the user.
    """
    data = request.get_json()
    if not data:
        return jsonify({"error": "Request body required"}), 400

    user_email = data.get("user_email", "")
    user_id = data.get("user_id", "")

    if not user_email or not user_id:
        return jsonify({"error": "user_email and user_id required"}), 400

    result, status = create_checkout_url(user_email, user_id)
    return jsonify(result), status


@payments_bp.route("/api/payments/webhook", methods=["POST"])
def handle_webhook():
    """Handle Lemon Squeezy webhook events.

    Verifies signature, parses event, and updates subscription tier.

    Returns:
        JSON acknowledgment.
    """
    signature = request.headers.get("X-Signature", "")
    raw_body = request.get_data()

    if not verify_webhook_signature(raw_body, signature):
        return jsonify({"error": "Invalid signature"}), 401

    payload = request.get_json()
    if not payload:
        return jsonify({"error": "Empty payload"}), 400

    event = parse_webhook_event(payload)

    # Events that affect subscription status
    tier_events = (
        "subscription_created",
        "subscription_updated",
        "subscription_cancelled",
        "subscription_resumed",
        "subscription_expired",
        "subscription_payment_success",
        "subscription_payment_failed",
    )

    if event["event_name"] in tier_events and event["user_id"]:
        new_tier = map_subscription_status_to_tier(event["status"])
        # TODO(payments): Update Supabase profiles table with new tier
        # supabase.from_('profiles').update({
        #     'subscription_tier': new_tier,
        #     'subscription_id': event['subscription_id'],
        # }).eq('id', event['user_id']).execute()
        return jsonify(
            {
                "status": "processed",
                "user_id": event["user_id"],
                "tier": new_tier,
                "event": event["event_name"],
            }
        ), 200

    return jsonify({"status": "ignored", "event": event["event_name"]}), 200


@payments_bp.route("/api/payments/subscription/<user_id>", methods=["GET"])
def check_subscription(user_id: str):
    """Check a user's subscription status.

    Args:
        user_id: Supabase user ID.

    Returns:
        JSON with tier and usage limits.
    """
    # TODO(payments): Look up subscription_id from Supabase profiles table
    # For now, return free tier
    tier = "free"
    return jsonify(
        {
            "user_id": user_id,
            "tier": tier,
            "limits": {
                "quick_analysis": get_usage_limit(tier, "quick_analysis"),
                "deep_analysis": get_usage_limit(tier, "deep_analysis"),
            },
        }
    ), 200
