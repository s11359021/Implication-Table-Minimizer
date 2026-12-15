"""Thin Flask/WSGI application entrypoint for the FSM Implication Table Minimizer."""

from __future__ import annotations

import os
from typing import Any

from dotenv import load_dotenv
from flask import Flask, jsonify
from flask.wrappers import Response
from flask_cors import CORS

from fsm_minimizer.config import AppConfig, load_config
from fsm_minimizer.web import web_bp


def _parse_cors_origins(raw_origins: str) -> str | list[str]:
    cleaned = raw_origins.strip()
    if not cleaned or cleaned == "*":
        return "*"
    parts = [part.strip() for part in cleaned.split(",") if part.strip()]
    return parts if parts else "*"


def _register_error_handlers(flask_app: Flask) -> None:
    @flask_app.errorhandler(400)
    def handle_bad_request(_error: Any) -> tuple[Response, int]:
        return jsonify({"error": "Bad request.", "code": "BAD_REQUEST"}), 400

    @flask_app.errorhandler(404)
    def handle_not_found(_error: Any) -> tuple[Response, int]:
        return jsonify({"error": "Resource not found.", "code": "NOT_FOUND"}), 404

    @flask_app.errorhandler(405)
    def handle_method_not_allowed(_error: Any) -> tuple[Response, int]:
        return jsonify({"error": "Method not allowed.", "code": "METHOD_NOT_ALLOWED"}), 405

    @flask_app.errorhandler(413)
    def handle_payload_too_large(_error: Any) -> tuple[Response, int]:
        return (
            jsonify(
                {
                    "error": "Uploaded payload exceeds maximum allowed size.",
                    "code": "IMAGE_TOO_LARGE",
                    "is_digit": False,
                    "confidence": 0.0,
                }
            ),
            413,
        )

    @flask_app.errorhandler(500)
    def handle_internal_error(_error: Any) -> tuple[Response, int]:
        return jsonify({"error": "Internal server error.", "code": "INTERNAL_ERROR"}), 500


def create_app(config: AppConfig | None = None) -> Flask:
    """Create and configure a Flask application instance without side-effectful global clients."""
    load_dotenv(override=False)
    resolved_config = config if config is not None else load_config(load_env_file=False)

    flask_app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    flask_app.config["APP_CONFIG"] = resolved_config
    flask_app.config["MAX_CONTENT_LENGTH"] = resolved_config.max_upload_bytes

    origins = _parse_cors_origins(resolved_config.cors_origins)
    CORS(flask_app, resources={r"/*": {"origins": origins}})

    flask_app.register_blueprint(web_bp)
    _register_error_handlers(flask_app)

    return flask_app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
