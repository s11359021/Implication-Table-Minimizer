"""Typed data models and exceptions for the AI Vision & Digit Recognition pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

MachineType = Literal["mealy", "moore"]
ScanMode = Literal["auto", "local", "gemini"]

VISION_ERROR_HTTP_STATUS: dict[str, int] = {
    "EMPTY_IMAGE": 400,
    "INVALID_IMAGE": 400,
    "IMAGE_TOO_LARGE": 413,
    "NON_DIGIT_INPUT": 422,
    "LOW_CONFIDENCE": 422,
    "TABLE_NOT_DETECTED": 422,
    "UPSTREAM_ERROR": 502,
    "MISSING_API_KEY": 503,
    "MODEL_NOT_READY": 503,
}


class VisionError(Exception):
    """Structured exception raised by vision preprocessing, classification, or table scanning."""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = (
            http_status if http_status is not None else VISION_ERROR_HTTP_STATUS.get(code, 400)
        )
        self.details: dict[str, Any] = dict(details) if details else {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": self.message,
            "code": self.code,
            "is_digit": False,
        }
        if "confidence" in self.details:
            payload["confidence"] = self.details["confidence"]
        if "candidates" in self.details:
            payload["candidates"] = self.details["candidates"]
        if self.details:
            payload["details"] = self.details
        return payload


@dataclass(frozen=True)
class DigitPrediction:
    """Result of local single- or multi-digit recognition."""

    value: str
    digits: list[int]
    confidence: float
    per_digit_confidences: list[float]
    is_digit: bool = True
    warnings: list[str] = field(default_factory=list)
    candidates: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "digit": self.value,
            "digits": list(self.digits),
            "confidence": round(float(self.confidence), 6),
            "per_digit_confidences": [round(float(c), 6) for c in self.per_digit_confidences],
            "is_digit": self.is_digit,
            "warnings": list(self.warnings),
            "candidates": [dict(c) for c in self.candidates],
        }


@dataclass(frozen=True)
class TableScanResult:
    """Result of scanning an FSM transition table image via local or Gemini backend."""

    detected_type: MachineType
    transitions: list[dict[str, str]]
    backend_used: Literal["local", "gemini"]
    confidence: float
    cell_confidences: list[dict[str, float]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "detected_type": self.detected_type,
            "transitions": [dict(row) for row in self.transitions],
            "backend_used": self.backend_used,
            "confidence": round(float(self.confidence), 6),
            "cell_confidences": [dict(row) for row in self.cell_confidences],
            "warnings": list(self.warnings),
        }
