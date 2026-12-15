"""Pure-NumPy 11-class MLP digit classifier with non-digit and uncertainty rejection."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from fsm_minimizer.vision.models import VisionError

try:
    from fsm_minimizer.config import AppConfig, load_config
except ImportError:  # pragma: no cover - fallback when M1 config is absent
    AppConfig = None  # type: ignore[assignment,misc]
    load_config = None  # type: ignore[assignment]

DEFAULT_WEIGHTS_PATH = Path(__file__).resolve().parent / "weights" / "digits_mlp.npz"
DEFAULT_CONFIDENCE_THRESHOLD = 0.65
DEFAULT_MAX_ENTROPY = 1.4
NON_DIGIT_CLASS = 10


@dataclass(frozen=True)
class _ResolvedVisionSettings:
    weights_path: Path
    confidence_threshold: float
    max_entropy: float


def _resolve_settings(config: Any = None, weights_path: Path | str | None = None) -> _ResolvedVisionSettings:
    cfg = config
    if cfg is None and load_config is not None:
        cfg = load_config()

    resolved_path = Path(weights_path) if weights_path is not None else Path(
        getattr(cfg, "digit_weights_path", DEFAULT_WEIGHTS_PATH)
    )
    conf_thresh = float(getattr(cfg, "digit_confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD))
    max_ent = float(getattr(cfg, "digit_max_entropy", DEFAULT_MAX_ENTROPY))
    return _ResolvedVisionSettings(
        weights_path=resolved_path,
        confidence_threshold=conf_thresh,
        max_entropy=max_ent,
    )


class DigitClassifier:
    """Pure-NumPy 784 -> 128 -> 64 -> 11 MLP classifier (classes 0..9 + non-digit class 10)."""

    EXPECTED_SHAPES: dict[str, tuple[int, ...]] = {
        "W1": (784, 128),
        "b1": (128,),
        "W2": (128, 64),
        "b2": (64,),
        "W3": (64, 11),
        "b3": (11,),
    }

    def __init__(
        self,
        config: Any = None,
        *,
        weights_path: Path | str | None = None,
    ) -> None:
        self._settings = _resolve_settings(config, weights_path=weights_path)
        self._weights: dict[str, np.ndarray] | None = None

    @property
    def weights_path(self) -> Path:
        return self._settings.weights_path

    def load_weights(self) -> dict[str, np.ndarray]:
        """Load and validate float32 MLP weights from disk."""
        path = self._settings.weights_path
        if not path.is_file():
            raise VisionError(
                "MODEL_NOT_READY",
                f"Digit model weights not found at '{path}'. Run scripts/train_digit_model.py first.",
                503,
                {"weights_path": str(path)},
            )

        try:
            with np.load(path, allow_pickle=False) as data:
                loaded: dict[str, np.ndarray] = {}
                for key, expected_shape in self.EXPECTED_SHAPES.items():
                    if key not in data:
                        raise ValueError(f"Missing weight array '{key}'.")
                    arr = np.asarray(data[key], dtype=np.float32)
                    if arr.shape != expected_shape:
                        raise ValueError(
                            f"Weight '{key}' shape {arr.shape} does not match expected {expected_shape}."
                        )
                    if not np.all(np.isfinite(arr)):
                        raise ValueError(f"Weight '{key}' contains non-finite values.")
                    loaded[key] = arr
        except VisionError:
            raise
        except Exception as exc:
            raise VisionError(
                "MODEL_NOT_READY",
                f"Failed to load digit model weights from '{path}': {exc}",
                503,
                {"weights_path": str(path)},
            ) from exc

        self._weights = loaded
        return loaded

    def ensure_loaded(self) -> dict[str, np.ndarray]:
        if self._weights is None:
            return self.load_weights()
        return self._weights

    def is_ready(self) -> bool:
        """Return True if weights load cleanly without raising MODEL_NOT_READY."""
        try:
            self.ensure_loaded()
            return True
        except VisionError:
            return False

    def predict_proba(self, patch_28x28: np.ndarray) -> np.ndarray:
        """Run forward pass on a normalized 28x28 patch and return 11-class probability vector."""
        weights = self.ensure_loaded()
        arr = np.asarray(patch_28x28, dtype=np.float32)
        if arr.shape != (28, 28):
            raise VisionError(
                "INVALID_IMAGE",
                f"Expected 28x28 digit patch, got shape {arr.shape}.",
                400,
            )

        x = arr.reshape(1, 784)
        h1 = np.maximum(0.0, x @ weights["W1"] + weights["b1"])
        h2 = np.maximum(0.0, h1 @ weights["W2"] + weights["b2"])
        logits = h2 @ weights["W3"] + weights["b3"]

        shifted = logits - np.max(logits, axis=1, keepdims=True)
        exp_vals = np.exp(shifted)
        probs = (exp_vals / np.sum(exp_vals, axis=1, keepdims=True))[0]
        return probs.astype(np.float32)

    @staticmethod
    def _extract_top_candidates(
        probs: np.ndarray,
        *,
        top_k: int = 3,
        allowed_digits: set[int] | None = None,
    ) -> list[dict[str, float | str]]:
        digit_indices = [
            d for d in range(NON_DIGIT_CLASS) if allowed_digits is None or d in allowed_digits
        ]
        ranked = sorted(digit_indices, key=lambda d: float(probs[d]), reverse=True)[:top_k]
        return [
            {"digit": str(d), "confidence": round(float(probs[d]), 6)}
            for d in ranked
        ]

    def top_digit_candidates(
        self,
        patch_28x28: np.ndarray,
        *,
        top_k: int = 3,
        allowed_digits: set[int] | None = None,
    ) -> list[dict[str, float | str]]:
        """Return top-k numeric digit candidates (excluding non_digit class)."""
        probs = self.predict_proba(patch_28x28)
        return self._extract_top_candidates(
            probs, top_k=top_k, allowed_digits=allowed_digits
        )

    def classify_patch(
        self,
        patch_28x28: np.ndarray,
        *,
        allowed_digits: set[int] | None = None,
    ) -> tuple[int, float, float]:
        """Classify a 28x28 patch, rejecting non-digits, low confidence, and disallowed digits.

        Returns (digit_int, confidence, entropy).
        """
        probs = self.predict_proba(patch_28x28)
        pred_class = int(np.argmax(probs))
        entropy = float(-np.sum(probs * np.log(np.clip(probs, 1e-12, 1.0))))
        max_prob = float(probs[pred_class])

        if pred_class == NON_DIGIT_CLASS:
            raise VisionError(
                "NON_DIGIT_INPUT",
                "Input was rejected as a non-digit pattern.",
                422,
                {
                    "predicted_class": "non_digit",
                    "confidence": round(max_prob, 6),
                    "entropy": round(entropy, 6),
                },
            )

        if (
            max_prob < self._settings.confidence_threshold
            or entropy > self._settings.max_entropy
        ):
            top_candidates = self._extract_top_candidates(
                probs, top_k=3, allowed_digits=allowed_digits
            )
            raise VisionError(
                "LOW_CONFIDENCE",
                f"Digit recognition confidence is too low (confidence={max_prob:.2f}, entropy={entropy:.2f}).",
                422,
                {
                    "candidate_digit": pred_class,
                    "confidence": round(max_prob, 6),
                    "entropy": round(entropy, 6),
                    "candidates": top_candidates,
                },
            )

        if allowed_digits is not None and pred_class not in allowed_digits:
            raise VisionError(
                "NON_DIGIT_INPUT",
                f"Recognized digit '{pred_class}' is not in allowed digits {sorted(allowed_digits)}.",
                422,
                {
                    "detected_digit": pred_class,
                    "allowed_digits": sorted(allowed_digits),
                    "confidence": round(max_prob, 6),
                },
            )

        return pred_class, max_prob, entropy
