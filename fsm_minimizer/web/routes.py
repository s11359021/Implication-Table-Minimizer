"""Flask Blueprint defining web page and JSON API routes."""

from __future__ import annotations

import logging
import os
from typing import Any, cast

from flask import Blueprint, current_app, jsonify, render_template, request
from flask.wrappers import Response

from fsm_minimizer.config import AppConfig, load_config
from fsm_minimizer.core import FSMValidationError, minimize_fsm
from fsm_minimizer.vision import DigitClassifier, VisionError, recognize_digit, scan_table
from fsm_minimizer.vision.models import ScanMode

logger = logging.getLogger(__name__)

web_bp = Blueprint("web", __name__)

_VALID_DIGITS = frozenset("0123456789")
_TRUE_VALUES = frozenset({"true", "1", "yes"})
_FALSE_VALUES = frozenset({"false", "0", "no"})
_VALID_SCAN_MODES = frozenset({"auto", "local", "gemini"})


def _get_config() -> AppConfig:
    cfg = current_app.config.get("APP_CONFIG")
    if isinstance(cfg, AppConfig):
        return cfg
    return load_config()


def _get_classifier(cfg: AppConfig) -> DigitClassifier:
    """Return a per-app cached DigitClassifier invalidated if weights file metadata changes."""
    cache = current_app.extensions.setdefault("digit_classifier_cache", {})
    weights_path = cfg.digit_weights_path
    try:
        st = os.stat(weights_path)
        file_sig: tuple[int, int] | None = (st.st_mtime_ns, st.st_size)
    except OSError:
        file_sig = None

    key = (
        str(weights_path),
        float(cfg.digit_confidence_threshold),
        float(cfg.digit_max_entropy),
        file_sig,
    )
    cached = cache.get(key)
    if isinstance(cached, DigitClassifier):
        return cached

    cache.clear()
    clf = DigitClassifier(config=cfg)
    cache[key] = clf
    return clf


def _parse_allow_multi(raw_value: str | None) -> bool:
    if raw_value is None:
        return True
    normalized = raw_value.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ValueError("Invalid 'allow_multi' parameter; expected 'true' or 'false'.")


def _parse_allowed_digits(raw_value: str | None) -> set[int] | None:
    if raw_value is None or raw_value.strip() == "":
        return None
    parts = [part.strip() for part in raw_value.split(",")]
    if any(not part or part not in _VALID_DIGITS for part in parts):
        raise ValueError(
            "Invalid 'allowed_digits' parameter; expected comma-separated digits in 0..9 (e.g. '0,1')."
        )
    return {int(part) for part in parts}


def _vision_error_response(exc: VisionError, *, include_digit_fields: bool) -> tuple[Response, int]:
    payload = exc.to_dict()
    if include_digit_fields:
        payload["is_digit"] = False
        payload.setdefault("confidence", 0.0)
    else:
        payload.pop("is_digit", None)
    return jsonify(payload), exc.http_status


@web_bp.get("/")
def index() -> str:
    """Render the main FSM minimizer application shell."""
    return render_template("index.html")


@web_bp.get("/health")
def health() -> tuple[Response, int]:
    """Return service health and AI/vision backend readiness."""
    cfg = _get_config()
    gemini_configured = bool(cfg.gemini_api_key and cfg.gemini_api_key.strip())
    try:
        local_digit_model_ready = _get_classifier(cfg).is_ready()
    except Exception:
        logger.exception("Unexpected error checking local digit model readiness.")
        local_digit_model_ready = False

    return (
        jsonify(
            {
                "status": "ok",
                "gemini_configured": gemini_configured,
                "local_digit_model_ready": local_digit_model_ready,
            }
        ),
        200,
    )


@web_bp.post("/api/minimize")
def api_minimize() -> tuple[Response, int]:
    """Minimize a completely specified Mealy or Moore FSM."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify(
                {
                    "error": "Request body must be a valid JSON object.",
                    "code": "INVALID_JSON",
                    "details": {},
                }
            ),
            400,
        )

    try:
        result = minimize_fsm(payload)
        return jsonify(result.to_dict()), 200
    except FSMValidationError as exc:
        return jsonify(exc.to_dict()), 400
    except Exception:
        logger.exception("Unhandled error in /api/minimize.")
        return (
            jsonify(
                {
                    "error": "Internal server error during FSM minimization.",
                    "code": "INTERNAL_ERROR",
                    "details": {},
                }
            ),
            500,
        )


@web_bp.post("/api/recognize-digit")
def api_recognize_digit() -> tuple[Response, int]:
    """Recognize a single- or multi-digit integer image locally with strict OOD rejection."""
    cfg = _get_config()

    if "image" not in request.files:
        return (
            jsonify(
                {
                    "error": "No image file provided in 'image' field.",
                    "code": "NO_IMAGE",
                    "is_digit": False,
                    "confidence": 0.0,
                }
            ),
            400,
        )

    file_storage = request.files["image"]
    raw_bytes = file_storage.read()
    if len(raw_bytes) == 0:
        return (
            jsonify(
                {
                    "error": "Uploaded image is empty.",
                    "code": "EMPTY_IMAGE",
                    "is_digit": False,
                    "confidence": 0.0,
                }
            ),
            400,
        )
    if len(raw_bytes) > cfg.max_upload_bytes:
        return (
            jsonify(
                {
                    "error": f"Image size ({len(raw_bytes)} bytes) exceeds limit of {cfg.max_upload_bytes} bytes.",
                    "code": "IMAGE_TOO_LARGE",
                    "is_digit": False,
                    "confidence": 0.0,
                }
            ),
            413,
        )

    try:
        allow_multi = _parse_allow_multi(request.form.get("allow_multi"))
        allowed_digits = _parse_allowed_digits(request.form.get("allowed_digits"))
    except ValueError as exc:
        return (
            jsonify(
                {
                    "error": str(exc),
                    "code": "BAD_REQUEST",
                    "is_digit": False,
                    "confidence": 0.0,
                }
            ),
            400,
        )

    try:
        prediction = recognize_digit(
            raw_bytes,
            allow_multi=allow_multi,
            allowed_digits=allowed_digits,
            config=cfg,
            classifier=_get_classifier(cfg),
        )
        return jsonify(prediction.to_dict()), 200
    except VisionError as exc:
        return _vision_error_response(exc, include_digit_fields=True)
    except Exception:
        logger.exception("Unhandled error in /api/recognize-digit.")
        return (
            jsonify(
                {
                    "error": "Internal server error during digit recognition.",
                    "code": "INTERNAL_ERROR",
                    "is_digit": False,
                    "confidence": 0.0,
                }
            ),
            500,
        )


@web_bp.post("/scan")
def scan_image() -> tuple[Response, int]:
    """Scan an FSM transition table image via 'auto', 'local', or 'gemini' backend."""
    cfg = _get_config()

    if "image" not in request.files:
        return (
            jsonify(
                {
                    "error": "No image file provided in 'image' field.",
                    "code": "NO_IMAGE",
                }
            ),
            400,
        )

    file_storage = request.files["image"]
    raw_bytes = file_storage.read()
    if len(raw_bytes) == 0:
        return (
            jsonify(
                {
                    "error": "Uploaded image is empty.",
                    "code": "EMPTY_IMAGE",
                }
            ),
            400,
        )
    if len(raw_bytes) > cfg.max_upload_bytes:
        return (
            jsonify(
                {
                    "error": f"Image size ({len(raw_bytes)} bytes) exceeds limit of {cfg.max_upload_bytes} bytes.",
                    "code": "IMAGE_TOO_LARGE",
                }
            ),
            413,
        )

    raw_mode = request.form.get("mode", "auto")
    mode_norm = raw_mode.strip().lower()
    if mode_norm not in _VALID_SCAN_MODES:
        return (
            jsonify(
                {
                    "error": f"Invalid scan mode {raw_mode!r}; expected 'auto', 'local', or 'gemini'.",
                    "code": "INVALID_MODE",
                }
            ),
            400,
        )

    try:
        result = scan_table(
            raw_bytes,
            mode=cast(ScanMode, mode_norm),
            config=cfg,
            classifier=_get_classifier(cfg),
        )
        return jsonify(result.to_dict()), 200
    except VisionError as exc:
        return _vision_error_response(exc, include_digit_fields=False)
    except Exception:
        logger.exception("Unhandled error in /scan.")
        return (
            jsonify(
                {
                    "error": "Internal server error during table scan.",
                    "code": "INTERNAL_ERROR",
                }
            ),
            500,
        )
