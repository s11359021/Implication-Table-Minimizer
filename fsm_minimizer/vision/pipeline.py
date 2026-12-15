"""Unified AI Vision & Digit Recognition pipeline orchestrating local and Gemini backends."""

from __future__ import annotations

from typing import Any

import numpy as np

from fsm_minimizer.vision.digit_classifier import DigitClassifier
from fsm_minimizer.vision.gemini_scanner import scan_table_with_gemini
from fsm_minimizer.vision.models import (
    DigitPrediction,
    MachineType,
    ScanMode,
    TableScanResult,
    VisionError,
)
from fsm_minimizer.vision.preprocessing import (
    DEFAULT_MAX_UPLOAD_BYTES,
    check_character_structural_sanity,
    check_ink_ratio,
    connected_components_8,
    filter_specks,
    merge_horizontally_overlapping_boxes,
    otsu_threshold,
    prepare_digit_patch,
    segment_table_grid,
    to_normalized_ink_gray,
    validate_and_load_image,
)

try:
    from fsm_minimizer.config import load_config
except ImportError:  # pragma: no cover - fallback when M1 config is absent
    load_config = None  # type: ignore[assignment]


def _resolve_config(config: Any = None) -> Any:
    if config is not None:
        return config
    if load_config is not None:
        return load_config()
    return None


def _recognize_ink_array(
    ink_gray: np.ndarray,
    *,
    classifier: DigitClassifier,
    allow_multi: bool = True,
    allowed_digits: set[int] | None = None,
) -> DigitPrediction:
    binary_mask, _ = otsu_threshold(ink_gray)
    check_ink_ratio(binary_mask)

    raw_components = connected_components_8(binary_mask)
    filtered = filter_specks(raw_components)
    if not filtered:
        raise VisionError(
            "NON_DIGIT_INPUT",
            "No valid foreground character components were found.",
            422,
        )

    char_clusters = merge_horizontally_overlapping_boxes(filtered)
    if not allow_multi:
        if len(filtered) > 4:
            raise VisionError(
                "NON_DIGIT_INPUT",
                f"Input is overly fragmented ({len(filtered)} components) for a single digit.",
                422,
                {"component_count": len(filtered)},
            )
        if len(char_clusters) > 1:
            raise VisionError(
                "NON_DIGIT_INPUT",
                f"Detected {len(char_clusters)} separated characters when single-digit mode is active.",
                422,
                {"character_count": len(char_clusters)},
            )
    elif len(char_clusters) > 8:
        raise VisionError(
            "NON_DIGIT_INPUT",
            f"Detected too many disjoint regions ({len(char_clusters)}) for a digit input.",
            422,
            {"character_count": len(char_clusters)},
        )

    digits: list[int] = []
    confidences: list[float] = []
    warnings: list[str] = []
    candidates: list[dict[str, Any]] = []

    for bbox, cluster_comp_count in char_clusters:
        check_character_structural_sanity(binary_mask, bbox, cluster_comp_count)
        patch = prepare_digit_patch(ink_gray, bbox=bbox)
        digit_val, conf, _ = classifier.classify_patch(patch, allowed_digits=allowed_digits)
        digits.append(digit_val)
        confidences.append(conf)
        if len(char_clusters) == 1:
            candidates = classifier.top_digit_candidates(
                patch, top_k=3, allowed_digits=allowed_digits
            )

    overall_conf = float(min(confidences))
    if overall_conf < 0.80:
        warnings.append("Moderate recognition confidence; please verify the recognized value.")

    return DigitPrediction(
        value="".join(str(d) for d in digits),
        digits=digits,
        confidence=overall_conf,
        per_digit_confidences=confidences,
        is_digit=True,
        warnings=warnings,
        candidates=candidates,
    )


def recognize_digit(
    image_bytes: bytes,
    *,
    allow_multi: bool = True,
    allowed_digits: set[int] | None = None,
    config: Any = None,
    classifier: DigitClassifier | None = None,
) -> DigitPrediction:
    """Recognize a single- or multi-digit integer image locally with strict non-digit rejection."""
    cfg = _resolve_config(config)
    max_bytes = int(getattr(cfg, "max_upload_bytes", DEFAULT_MAX_UPLOAD_BYTES))
    img = validate_and_load_image(image_bytes, max_upload_bytes=max_bytes)

    clf = classifier if classifier is not None else DigitClassifier(config=cfg)
    clf.ensure_loaded()

    ink_gray = to_normalized_ink_gray(img)
    return _recognize_ink_array(
        ink_gray,
        classifier=clf,
        allow_multi=allow_multi,
        allowed_digits=allowed_digits,
    )


def _parse_local_row(
    row_cells: list[np.ndarray],
    *,
    classifier: DigitClassifier,
) -> tuple[list[str], list[float]]:
    values: list[str] = []
    confs: list[float] = []
    for cell_ink in row_cells:
        pred = _recognize_ink_array(cell_ink, classifier=classifier, allow_multi=True)
        values.append(pred.value)
        confs.append(pred.confidence)
    return values, confs


def _scan_table_local(
    image_bytes: bytes,
    *,
    config: Any = None,
    classifier: DigitClassifier | None = None,
) -> TableScanResult:
    max_bytes = int(getattr(config, "max_upload_bytes", DEFAULT_MAX_UPLOAD_BYTES))
    img = validate_and_load_image(image_bytes, max_upload_bytes=max_bytes)

    clf = classifier if classifier is not None else DigitClassifier(config=config)
    clf.ensure_loaded()

    ink_gray = to_normalized_ink_gray(img)
    binary_mask, _ = otsu_threshold(ink_gray)
    cells = segment_table_grid(ink_gray, binary_mask)

    num_cols = len(cells[0])
    detected_type: MachineType = "moore" if num_cols == 4 else "mealy"
    warnings: list[str] = []

    parsed_rows: list[tuple[list[str], list[float]]] = []
    start_row = 0

    try:
        row0_vals, row0_confs = _parse_local_row(cells[0], classifier=clf)
        parsed_rows.append((row0_vals, row0_confs))
        start_row = 1
    except VisionError:
        if len(cells) < 2:
            raise VisionError(
                "NON_DIGIT_INPUT",
                "Could not extract numeric data rows from table. Local mode supports numeric state tables; "
                "use mode='gemini' or manual entry for alphabetic state labels.",
                422,
            )
        warnings.append("Skipped non-numeric header row 0.")
        start_row = 1

    for r_idx in range(start_row, len(cells)):
        row_cells = cells[r_idx]
        row_vals: list[str] = []
        row_confs: list[float] = []
        for c_idx, cell_ink in enumerate(row_cells):
            try:
                pred = _recognize_ink_array(cell_ink, classifier=clf, allow_multi=True)
            except VisionError as exc:
                raise VisionError(
                    "NON_DIGIT_INPUT",
                    f"Non-numeric or low-confidence cell at row {r_idx}, column {c_idx} ({exc.message}). "
                    f"Local mode supports numeric state tables; use mode='gemini' or manual entry for alphabetic state labels.",
                    422,
                    {"row_index": r_idx, "col_index": c_idx, "cause": exc.code},
                ) from exc
            row_vals.append(pred.value)
            row_confs.append(pred.confidence)
        parsed_rows.append((row_vals, row_confs))

    if not parsed_rows:
        raise VisionError(
            "TABLE_NOT_DETECTED",
            "No valid transition rows were extracted from the table.",
            422,
        )

    transitions: list[dict[str, str]] = []
    cell_confidences: list[dict[str, float]] = []
    all_confs: list[float] = []

    for vals, confs in parsed_rows:
        if detected_type == "moore":
            transitions.append(
                {
                    "state": vals[0],
                    "next0": vals[1],
                    "next1": vals[2],
                    "out0": vals[3],
                    "out1": vals[3],
                }
            )
            cell_confidences.append(
                {
                    "state": confs[0],
                    "next0": confs[1],
                    "next1": confs[2],
                    "out0": confs[3],
                }
            )
        else:
            transitions.append(
                {
                    "state": vals[0],
                    "next0": vals[1],
                    "next1": vals[2],
                    "out0": vals[3],
                    "out1": vals[4],
                }
            )
            cell_confidences.append(
                {
                    "state": confs[0],
                    "next0": confs[1],
                    "next1": confs[2],
                    "out0": confs[3],
                    "out1": confs[4],
                }
            )
        all_confs.extend(confs)

    overall_conf = float(min(all_confs)) if all_confs else 0.0
    if overall_conf < 0.80:
        warnings.append("One or more table cells had moderate confidence; please verify extracted values.")

    return TableScanResult(
        detected_type=detected_type,
        transitions=transitions,
        backend_used="local",
        confidence=overall_conf,
        cell_confidences=cell_confidences,
        warnings=warnings,
    )


def scan_table(
    image_bytes: bytes,
    mode: ScanMode = "auto",
    *,
    config: Any = None,
    classifier: DigitClassifier | None = None,
) -> TableScanResult:
    """Scan an FSM transition table image using 'auto', 'local', or 'gemini' mode."""
    cfg = _resolve_config(config)
    normalized_mode = str(mode).strip().lower()
    if normalized_mode not in ("auto", "local", "gemini"):
        raise VisionError(
            "INVALID_IMAGE",
            f"Unsupported scan mode {mode!r}. Expected 'auto', 'local', or 'gemini'.",
            400,
            {"mode": mode},
        )

    if normalized_mode == "auto":
        has_key = bool(getattr(cfg, "gemini_api_key", None) and str(getattr(cfg, "gemini_api_key")).strip())
        selected = "gemini" if has_key else "local"
    else:
        selected = normalized_mode

    if selected == "gemini":
        return scan_table_with_gemini(image_bytes, config=cfg)
    return _scan_table_local(image_bytes, config=cfg, classifier=classifier)
