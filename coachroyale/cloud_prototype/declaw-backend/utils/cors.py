"""CORS middleware for restricting origins to the allowed list."""

from flask import request

from config import ALLOWED_ORIGINS


def add_cors_headers(response):
    """Add CORS headers if the request Origin is in the allowed list.

    Args:
        response: The Flask response object to modify.

    Returns:
        The response with CORS headers applied when the origin is
        permitted.
    """
    origin = request.headers.get("Origin", "")

    if origin in ALLOWED_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        response.headers["Access-Control-Max-Age"] = "86400"

    if request.method == "OPTIONS" and origin in ALLOWED_ORIGINS:
        response.status_code = 204

    return response
