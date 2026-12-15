"""Lazy environment-backed configuration for the FSM Minimizer application."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_PACKAGE_ROOT = Path(__file__).resolve().parent
DEFAULT_DIGIT_WEIGHTS_PATH = _PACKAGE_ROOT / "vision" / "weights" / "digits_mlp.npz"


@dataclass(frozen=True)
class AppConfig:
    """Application runtime configuration.

    All fields have safe defaults so modules can be imported and tested without
    external credentials or side effects at import time.
    """

    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: float = 20.0
    max_upload_bytes: int = 5 * 1024 * 1024
    digit_confidence_threshold: float = 0.65
    digit_max_entropy: float = 1.4
    digit_weights_path: Path = DEFAULT_DIGIT_WEIGHTS_PATH
    cors_origins: str = "*"


def _clean_env_str(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped if stripped else None


def _env_float(name: str, default: float) -> float:
    raw = _clean_env_str(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be a valid float, got {raw!r}.") from exc
    return value


def _env_int(name: str, default: int) -> int:
    raw = _clean_env_str(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be a valid integer, got {raw!r}.") from exc
    return value


def load_config(*, load_env_file: bool = True) -> AppConfig:
    """Load application configuration lazily from environment variables.

    Never instantiates any external API client (e.g., ``genai.Client``).
    """
    if load_env_file:
        try:
            from dotenv import load_dotenv

            load_dotenv(override=False)
        except ImportError:
            pass

    gemini_api_key = _clean_env_str("GEMINI_API_KEY") or _clean_env_str("GOOGLE_API_KEY")
    gemini_model = _clean_env_str("GEMINI_MODEL") or "gemini-2.5-flash"
    gemini_timeout_seconds = _env_float("GEMINI_TIMEOUT_SECONDS", 20.0)
    max_upload_bytes = _env_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024)
    digit_confidence_threshold = _env_float("DIGIT_CONFIDENCE_THRESHOLD", 0.65)
    digit_max_entropy = _env_float("DIGIT_MAX_ENTROPY", 1.4)

    weights_override = _clean_env_str("DIGIT_WEIGHTS_PATH")
    digit_weights_path = Path(weights_override) if weights_override else DEFAULT_DIGIT_WEIGHTS_PATH
    cors_origins = _clean_env_str("CORS_ORIGINS") or "*"

    return AppConfig(
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        gemini_timeout_seconds=gemini_timeout_seconds,
        max_upload_bytes=max_upload_bytes,
        digit_confidence_threshold=digit_confidence_threshold,
        digit_max_entropy=digit_max_entropy,
        digit_weights_path=digit_weights_path,
        cors_origins=cors_origins,
    )
