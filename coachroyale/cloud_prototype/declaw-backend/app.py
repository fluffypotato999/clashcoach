"""Flask application factory and entry point."""

from flask import Flask, jsonify

from config import ALLOWED_ORIGINS, ANTHROPIC_API_KEY, CLASH_API_KEY, validate_config
from routes.analyze import analyze_bp
from routes.cards import cards_bp
from routes.clan import clan_bp
from routes.coach import coach_bp
from routes.gdpr import gdpr_bp
from routes.payments import payments_bp
from routes.player import player_bp
from utils.cors import add_cors_headers


def create_app() -> Flask:
    """Create and configure the Flask application.

    Returns:
        Configured Flask application instance with all blueprints
        registered and CORS middleware applied.
    """
    app = Flask(__name__)
    validate_config()
    app.config["CLASH_API_KEY"] = CLASH_API_KEY
    app.config["ANTHROPIC_API_KEY"] = ANTHROPIC_API_KEY
    app.config["ALLOWED_ORIGINS"] = ALLOWED_ORIGINS

    blueprints = (
        player_bp,
        clan_bp,
        analyze_bp,
        cards_bp,
        coach_bp,
        gdpr_bp,
        payments_bp,
    )
    for bp in blueprints:
        app.register_blueprint(bp)

    @app.after_request
    def after_request(response):
        """Apply CORS headers to every response."""
        return add_cors_headers(response)

    @app.route("/api/health")
    def health():
        """Return a simple health-check payload."""
        return jsonify({"status": "ok"})

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host="0.0.0.0", port=8000, debug=True)
