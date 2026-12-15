"""Lazy-initialized Gemini Vision table scanner with strict schema validation."""

from __future__ import annotations

import json
import re
from typing import Any

from fsm_minimizer.vision.models import MachineType, TableScanResult, VisionError
from fsm_minimizer.vision.preprocessing import composite_to_rgb_white, validate_and_load_image

try:
    from fsm_minimizer.config import load_config
except ImportError:  # pragma: no cover - fallback when M1 config is absent
    load_config = None  # type: ignore[assignment]

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_GEMINI_TIMEOUT_SECONDS = 20.0
DEFAULT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", flags=re.IGNORECASE)

_TABLE_PROMPT = """Analyze this Finite State Machine (FSM) transition table image.
Perform 2 tasks:
1. Determine whether it is a 'mealy' or 'moore' machine.
2. Extract all transition rows in order.

Return ONLY a raw JSON object matching exactly this schema:
{
  "detected_type": "mealy",
  "transitions": [
    {"state": "a", "next0": "b", "next1": "c", "out0": "0", "out1": "1"}
  ]
}
For Moore machines, set "detected_type": "moore" and include "out0" (and optionally "out1" equal to "out0").
Do not wrap the JSON in markdown fences or add commentary."""


def _clean_json_text(raw_text: str) -> str:
    cleaned = _FENCE_RE.sub("", raw_text.strip()).strip()
    if cleaned.startswith("{") and cleaned.endswith("}"):
        return cleaned
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _validate_and_normalize_payload(payload: Any) -> tuple[MachineType, list[dict[str, str]]]:
    if not isinstance(payload, dict):
        raise VisionError(
            "TABLE_NOT_DETECTED",
            "Gemini response JSON must be an object containing 'detected_type' and 'transitions'.",
            422,
        )

    raw_type = str(payload.get("detected_type", "")).strip().lower()
    if raw_type not in ("mealy", "moore"):
        raise VisionError(
            "TABLE_NOT_DETECTED",
            f"Gemini returned invalid detected_type: {raw_type!r}.",
            422,
        )
    detected_type: MachineType = "mealy" if raw_type == "mealy" else "moore"

    raw_transitions = payload.get("transitions")
    if not isinstance(raw_transitions, list) or len(raw_transitions) == 0:
        raise VisionError(
            "TABLE_NOT_DETECTED",
            "No FSM transition rows were detected in the image.",
            422,
        )

    normalized: list[dict[str, str]] = []
    for idx, row in enumerate(raw_transitions):
        if not isinstance(row, dict):
            raise VisionError(
                "TABLE_NOT_DETECTED",
                f"Transition row {idx} is not a JSON object.",
                422,
            )

        required_fields = ("state", "next0", "next1", "out0")
        row_out: dict[str, str] = {}
        for field in required_fields:
            val = row.get(field)
            text_val = "" if val is None else str(val).strip()
            if not text_val:
                raise VisionError(
                    "TABLE_NOT_DETECTED",
                    f"Transition row {idx} is missing required field '{field}'.",
                    422,
                    {"row_index": idx, "missing_field": field},
                )
            row_out[field] = text_val

        raw_out1 = row.get("out1")
        out1_val = "" if raw_out1 is None else str(raw_out1).strip()
        if detected_type == "mealy":
            if not out1_val:
                raise VisionError(
                    "TABLE_NOT_DETECTED",
                    f"Mealy transition row {idx} is missing required field 'out1'.",
                    422,
                    {"row_index": idx, "missing_field": "out1"},
                )
            row_out["out1"] = out1_val
        else:
            row_out["out1"] = out1_val if out1_val else row_out["out0"]

        normalized.append(row_out)

    return detected_type, normalized


def scan_table_with_gemini(
    image_bytes: bytes,
    *,
    config: Any = None,
) -> TableScanResult:
    """Scan an FSM transition table image using Gemini Vision API (lazy client init)."""
    cfg = config
    if cfg is None and load_config is not None:
        cfg = load_config()

    max_bytes = int(getattr(cfg, "max_upload_bytes", DEFAULT_MAX_UPLOAD_BYTES))
    img = validate_and_load_image(image_bytes, max_upload_bytes=max_bytes)
    rgb_img = composite_to_rgb_white(img)

    api_key = getattr(cfg, "gemini_api_key", None)
    if not api_key or not str(api_key).strip():
        raise VisionError(
            "MISSING_API_KEY",
            "GEMINI_API_KEY is not configured. Use mode='local' for numeric grid tables or set GEMINI_API_KEY.",
            503,
        )

    model_name = str(getattr(cfg, "gemini_model", DEFAULT_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL)
    timeout_sec = float(getattr(cfg, "gemini_timeout_seconds", DEFAULT_GEMINI_TIMEOUT_SECONDS))
    timeout_ms = max(1000, int(timeout_sec * 1000))

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:  # pragma: no cover
        raise VisionError(
            "UPSTREAM_ERROR",
            f"google-genai SDK is not installed: {exc}",
            502,
        ) from exc

    try:
        http_opts = types.HttpOptions(timeout=timeout_ms)
        try:
            client = genai.Client(api_key=str(api_key).strip(), http_options=http_opts)
        except TypeError:
            client = genai.Client(api_key=str(api_key).strip())

        gen_config = types.GenerateContentConfig(
            temperature=0.0,
            response_mime_type="application/json",
            http_options=http_opts,
        )
        response = client.models.generate_content(
            model=model_name,
            contents=[_TABLE_PROMPT, rgb_img],
            config=gen_config,
        )
    except VisionError:
        raise
    except Exception as exc:
        raise VisionError(
            "UPSTREAM_ERROR",
            f"Gemini Vision request failed: {exc}",
            502,
            {"model": model_name},
        ) from exc

    raw_text = getattr(response, "text", None)
    if not raw_text or not str(raw_text).strip():
        raise VisionError(
            "TABLE_NOT_DETECTED",
            "Gemini Vision returned an empty response.",
            422,
        )

    cleaned = _clean_json_text(str(raw_text))
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise VisionError(
            "TABLE_NOT_DETECTED",
            f"Gemini Vision returned invalid JSON: {exc}",
            422,
        ) from exc

    detected_type, transitions = _validate_and_normalize_payload(parsed)
    return TableScanResult(
        detected_type=detected_type,
        transitions=transitions,
        backend_used="gemini",
        confidence=1.0,
        cell_confidences=[],
        warnings=[],
    )
