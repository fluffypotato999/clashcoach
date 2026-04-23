"""Tests for CORS middleware (utils/cors.py)."""

import pytest


def test_cors_allowed_origin(client):
    """Adds CORS headers when the origin is in the allowed list."""
    response = client.get(
        "/api/health",
        headers={"Origin": "http://localhost:3000"},
    )

    assert (
        response.headers.get("Access-Control-Allow-Origin") == "http://localhost:3000"
    )
    assert "GET" in response.headers.get("Access-Control-Allow-Methods", "")
    assert "Content-Type" in response.headers.get("Access-Control-Allow-Headers", "")


def test_cors_disallowed_origin(client):
    """Does not add CORS headers for origins not in the allowed list."""
    response = client.get(
        "/api/health",
        headers={"Origin": "https://evil.example.com"},
    )

    assert response.headers.get("Access-Control-Allow-Origin") is None


def test_cors_no_origin(client):
    """Does not add CORS headers when no Origin header is sent."""
    response = client.get("/api/health")

    assert response.headers.get("Access-Control-Allow-Origin") is None


def test_cors_preflight_allowed(client):
    """OPTIONS preflight request returns 204 for allowed origins."""
    response = client.options(
        "/api/health",
        headers={"Origin": "https://app.declaw.fi"},
    )

    assert response.status_code == 204
    assert (
        response.headers.get("Access-Control-Allow-Origin") == "https://app.declaw.fi"
    )


def test_cors_preflight_disallowed(client):
    """OPTIONS preflight request does not set CORS for disallowed origins."""
    response = client.options(
        "/api/health",
        headers={"Origin": "https://evil.example.com"},
    )

    assert response.headers.get("Access-Control-Allow-Origin") is None


@pytest.mark.parametrize(
    "origin",
    [
        "https://app.declaw.fi",
        "https://declaw-fi.pages.dev",
        "https://coachroyale.gg",
        "http://localhost:5173",
        "http://localhost:3000",
    ],
)
def test_cors_all_allowed_origins(client, origin):
    """All configured allowed origins receive CORS headers."""
    response = client.get(
        "/api/health",
        headers={"Origin": origin},
    )

    assert response.headers.get("Access-Control-Allow-Origin") == origin
