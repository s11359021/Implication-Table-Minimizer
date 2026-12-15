"""Deterministic image validation, normalization, component segmentation, and grid extraction."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Sequence

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from fsm_minimizer.vision.models import VisionError

MIN_IMAGE_DIM = 4
MAX_IMAGE_DIM = 4096
DEFAULT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MIN_INK_RATIO = 0.005
MAX_INK_RATIO = 0.72


@dataclass(frozen=True)
class ConnectedComponent:
    """8-connected foreground component with slice bounding box [y0:y1, x0:x1]."""

    label: int
    area: int
    y0: int
    y1: int
    x0: int
    x1: int

    @property
    def height(self) -> int:
        return self.y1 - self.y0

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        return (self.y0, self.y1, self.x0, self.x1)


def validate_and_load_image(
    image_bytes: bytes,
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> Image.Image:
    """Strictly validate raw image bytes and decode into a verified PIL Image."""
    if image_bytes is None or not isinstance(image_bytes, (bytes, bytearray, memoryview)):
        raise VisionError("INVALID_IMAGE", "Image payload must be raw bytes.", 400)

    raw = bytes(image_bytes)
    if len(raw) == 0:
        raise VisionError("EMPTY_IMAGE", "Uploaded image is empty.", 400)

    if len(raw) > max_upload_bytes:
        raise VisionError(
            "IMAGE_TOO_LARGE",
            f"Image size ({len(raw)} bytes) exceeds limit of {max_upload_bytes} bytes.",
            413,
            {"size_bytes": len(raw), "max_bytes": max_upload_bytes},
        )

    try:
        with Image.open(BytesIO(raw)) as probe:
            probe.verify()
        img = Image.open(BytesIO(raw))
        img.load()
        img = ImageOps.exif_transpose(img)
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise VisionError("INVALID_IMAGE", f"Invalid or corrupted image file: {exc}", 400) from exc

    width, height = img.size
    if (
        width < MIN_IMAGE_DIM
        or height < MIN_IMAGE_DIM
        or width > MAX_IMAGE_DIM
        or height > MAX_IMAGE_DIM
    ):
        raise VisionError(
            "INVALID_IMAGE",
            f"Image dimensions {width}x{height} are outside allowed range "
            f"[{MIN_IMAGE_DIM}, {MAX_IMAGE_DIM}].",
            400,
            {"width": width, "height": height},
        )

    return img


def composite_to_rgb_white(img: Image.Image) -> Image.Image:
    """Composite transparent RGBA/LA/P images onto a solid white background."""
    mode = img.mode
    if mode == "P":
        if "transparency" in img.info:
            rgba = img.convert("RGBA")
        else:
            return img.convert("RGB")
    elif mode in ("RGBA", "LA", "PA"):
        rgba = img.convert("RGBA")
    else:
        return img.convert("RGB")

    white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    composited = Image.alpha_composite(white_bg, rgba)
    return composited.convert("RGB")


def to_normalized_ink_gray(img: Image.Image) -> np.ndarray:
    """Convert PIL image to float32 grayscale [0, 1] where 1.0 is ink and 0.0 is background."""
    rgb = composite_to_rgb_white(img)
    gray = np.asarray(rgb.convert("L"), dtype=np.float32) / 255.0
    h, w = gray.shape

    if float(gray.std()) < 0.015:
        return np.zeros_like(gray, dtype=np.float32)

    border_thickness = 2 if min(h, w) >= 8 else 1
    top = gray[:border_thickness, :].ravel()
    bottom = gray[-border_thickness:, :].ravel()
    left = gray[:, :border_thickness].ravel()
    right = gray[:, -border_thickness:].ravel()
    border_pixels = np.concatenate([top, bottom, left, right])
    border_median = float(np.median(border_pixels))

    inset = min(max(3, min(h, w) // 16), max(1, min(h, w) // 4))
    if h > 2 * inset and w > 2 * inset:
        interior = gray[inset:-inset, inset:-inset]
    else:
        interior = gray
    interior_median = float(np.median(interior))

    border_is_light = border_median >= 0.5
    interior_is_light = interior_median >= 0.5

    if border_is_light == interior_is_light:
        is_light_bg = border_is_light
    elif float(interior.std()) < 0.08:
        # Uniform solid interior (e.g. solid filled blob inside a contrasting margin):
        # keep the outer margin as background so ink_ratio > 0.72 catches solid blobs.
        is_light_bg = border_is_light
    else:
        # Contrasting outer border is a flush-cropped frame around a structured interior:
        # follow the dominant interior background polarity.
        is_light_bg = interior_is_light

    ink = (1.0 - gray) if is_light_bg else gray

    bg_candidates = ink[ink < 0.5]
    bg_level = float(np.percentile(bg_candidates, 75)) if bg_candidates.size > 0 else 0.0
    if 0.0 < bg_level < 0.45:
        ink = np.clip((ink - bg_level) / max(1.0 - bg_level, 1e-3), 0.0, 1.0)
    else:
        ink = np.clip(ink, 0.0, 1.0)

    return ink.astype(np.float32)


def otsu_threshold(ink_gray: np.ndarray) -> tuple[np.ndarray, float]:
    """Segment foreground ink from background via Otsu's method."""
    span = float(ink_gray.max() - ink_gray.min())
    if span < 0.08:
        return np.zeros(ink_gray.shape, dtype=bool), 1.0

    quantized = np.clip(np.rint(ink_gray * 255.0), 0, 255).astype(np.uint8)
    hist = np.bincount(quantized.ravel(), minlength=256).astype(np.float64)
    total = float(quantized.size)
    if total <= 0:
        return np.zeros(ink_gray.shape, dtype=bool), 1.0

    prob = hist / total
    bins = np.arange(256, dtype=np.float64)
    cum_prob = np.cumsum(prob)
    cum_mean = np.cumsum(prob * bins)
    global_mean = cum_mean[-1]

    denom = cum_prob * (1.0 - cum_prob)
    with np.errstate(divide="ignore", invalid="ignore"):
        between_var = ((global_mean * cum_prob - cum_mean) ** 2) / np.where(denom > 1e-12, denom, 1.0)
    between_var = np.where(denom > 1e-12, between_var, -1.0)

    best_bin = int(np.argmax(between_var))
    thresh = max(best_bin / 255.0, 0.12)
    mask = ink_gray > thresh
    return mask, float(thresh)


def check_ink_ratio(binary_mask: np.ndarray) -> float:
    """Validate foreground ink ratio is neither blank nor solidly filled."""
    ink_ratio = float(binary_mask.mean()) if binary_mask.size else 0.0
    if ink_ratio < MIN_INK_RATIO or ink_ratio > MAX_INK_RATIO:
        raise VisionError(
            "NON_DIGIT_INPUT",
            f"Foreground ink ratio ({ink_ratio:.4f}) is outside valid range [{MIN_INK_RATIO}, {MAX_INK_RATIO}].",
            422,
            {"ink_ratio": round(ink_ratio, 6)},
        )
    return ink_ratio


def connected_components_8(binary_mask: np.ndarray) -> list[ConnectedComponent]:
    """Compute 8-connected components via run-length scanline Union-Find."""
    h, w = binary_mask.shape
    if h == 0 or w == 0 or not np.any(binary_mask):
        return []

    parent: list[int] = []
    areas: list[int] = []
    y0s: list[int] = []
    y1s: list[int] = []
    x0s: list[int] = []
    x1s: list[int] = []

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a: int, b: int) -> int:
        ra, rb = find(a), find(b)
        if ra == rb:
            return ra
        if ra > rb:
            ra, rb = rb, ra
        parent[rb] = ra
        areas[ra] += areas[rb]
        y0s[ra] = min(y0s[ra], y0s[rb])
        y1s[ra] = max(y1s[ra], y1s[rb])
        x0s[ra] = min(x0s[ra], x0s[rb])
        x1s[ra] = max(x1s[ra], x1s[rb])
        return ra

    prev_runs: list[tuple[int, int, int]] = []
    for y in range(h):
        row = binary_mask[y]
        if not np.any(row):
            prev_runs = []
            continue
        padded = np.empty(w + 2, dtype=np.uint8)
        padded[0] = 0
        padded[1:-1] = row.view(np.uint8)
        padded[-1] = 0
        diffs = np.diff(padded.astype(np.int8))
        starts = np.flatnonzero(diffs == 1)
        ends = np.flatnonzero(diffs == -1)

        curr_runs: list[tuple[int, int, int]] = []
        p_idx = 0
        n_prev = len(prev_runs)
        for s_np, e_np in zip(starts, ends):
            s = int(s_np)
            e = int(e_np)
            while p_idx < n_prev and prev_runs[p_idx][1] < s:
                p_idx += 1

            matched_root = -1
            scan = p_idx
            while scan < n_prev and prev_runs[scan][0] <= e:
                p_lbl = prev_runs[scan][2]
                if matched_root == -1:
                    matched_root = find(p_lbl)
                else:
                    matched_root = union(matched_root, p_lbl)
                scan += 1

            if matched_root == -1:
                matched_root = len(parent)
                parent.append(matched_root)
                areas.append(e - s)
                y0s.append(y)
                y1s.append(y + 1)
                x0s.append(s)
                x1s.append(e)
            else:
                areas[matched_root] += e - s
                y0s[matched_root] = min(y0s[matched_root], y)
                y1s[matched_root] = max(y1s[matched_root], y + 1)
                x0s[matched_root] = min(x0s[matched_root], s)
                x1s[matched_root] = max(x1s[matched_root], e)

            curr_runs.append((s, e, matched_root))
        prev_runs = curr_runs

    roots_seen: set[int] = set()
    components: list[ConnectedComponent] = []
    for idx in range(len(parent)):
        root = find(idx)
        if root in roots_seen:
            continue
        roots_seen.add(root)
        components.append(
            ConnectedComponent(
                label=root,
                area=areas[root],
                y0=y0s[root],
                y1=y1s[root],
                x0=x0s[root],
                x1=x1s[root],
            )
        )
    components.sort(key=lambda c: (c.x0, c.y0))
    return components


def filter_specks(components: Sequence[ConnectedComponent]) -> list[ConnectedComponent]:
    """Filter tiny noise specks (< 1% of max component area)."""
    if not components:
        return []
    max_area = max(c.area for c in components)
    min_area = max(1, int(0.01 * max_area))
    if max_area >= 30:
        min_area = max(min_area, 2)
    return [c for c in components if c.area >= min_area]


def merge_horizontally_overlapping_boxes(
    components: Sequence[ConnectedComponent],
    overlap_ratio_threshold: float = 0.25,
) -> list[tuple[tuple[int, int, int, int], int]]:
    """Group horizontally overlapping components into character bounding boxes left-to-right.

    Returns list of ((y0, y1, x0, x1), component_count_in_cluster).
    """
    if not components:
        return []
    ordered = sorted(components, key=lambda c: (c.x0, c.y0))
    clusters: list[list[ConnectedComponent]] = [[ordered[0]]]

    for comp in ordered[1:]:
        cur = clusters[-1]
        cur_x0 = min(c.x0 for c in cur)
        cur_x1 = max(c.x1 for c in cur)
        cur_w = cur_x1 - cur_x0
        overlap = min(cur_x1, comp.x1) - max(cur_x0, comp.x0)
        min_w = max(1, min(cur_w, comp.width))
        if overlap > overlap_ratio_threshold * min_w:
            cur.append(comp)
        else:
            clusters.append([comp])

    merged: list[tuple[tuple[int, int, int, int], int]] = []
    for cluster in clusters:
        y0 = min(c.y0 for c in cluster)
        y1 = max(c.y1 for c in cluster)
        x0 = min(c.x0 for c in cluster)
        x1 = max(c.x1 for c in cluster)
        merged.append(((y0, y1, x0, x1), len(cluster)))
    return merged


def check_character_structural_sanity(
    binary_mask: np.ndarray,
    bbox: tuple[int, int, int, int],
    component_count: int,
) -> None:
    """Reject non-digit geometric anomalies such as horizontal bars, edge lines, or noise fragmentation."""
    if component_count > 4:
        raise VisionError(
            "NON_DIGIT_INPUT",
            f"Character region is excessively fragmented ({component_count} components).",
            422,
            {"component_count": component_count},
        )

    img_h, img_w = binary_mask.shape
    y0, y1, x0, x1 = bbox
    crop = binary_mask[y0:y1, x0:x1]
    bh, bw = crop.shape
    if bh == 0 or bw == 0:
        raise VisionError("NON_DIGIT_INPUT", "Empty foreground region.", 422)

    # Flat horizontal line / bar with minimal vertical curvature
    if bw / max(bh, 1) >= 3.5:
        ys = np.arange(bh, dtype=np.float32)[:, None]
        col_sums = crop.sum(axis=0)
        valid_cols = col_sums > 0
        if np.any(valid_cols):
            col_centroids = (crop[:, valid_cols] * ys).sum(axis=0) / col_sums[valid_cols]
            if float(np.std(col_centroids)) < max(1.0, 0.08 * bw):
                raise VisionError(
                    "NON_DIGIT_INPUT",
                    "Detected flat horizontal bar instead of a digit.",
                    422,
                    {"bbox_width": bw, "bbox_height": bh},
                )

    # Full-height edge-to-edge straight vertical divider line
    if img_h >= 24 and bh >= img_h - 1 and bw <= max(2, int(0.05 * img_h)):
        xs = np.arange(bw, dtype=np.float32)[None, :]
        row_sums = crop.sum(axis=1)
        valid_rows = row_sums > 0
        if np.any(valid_rows):
            row_centroids = (crop[valid_rows, :] * xs).sum(axis=1) / row_sums[valid_rows]
            if float(np.std(row_centroids)) < 0.35:
                raise VisionError(
                    "NON_DIGIT_INPUT",
                    "Detected edge-to-edge vertical line instead of a digit.",
                    422,
                    {"bbox_width": bw, "bbox_height": bh},
                )


def prepare_digit_patch(
    ink_gray: np.ndarray,
    bbox: tuple[int, int, int, int] | None = None,
) -> np.ndarray:
    """Normalize a foreground ink image/bbox into an MNIST-aligned 28x28 float32 patch.

    Steps:
    1. Crop to bbox (or tight active ink pixels).
    2. Normalize foreground intensity to [0.0, 1.0].
    3. Pad to square preserving aspect ratio.
    4. Resize to 20x20 using bilinear resampling.
    5. Place inside 28x28 canvas centered by center-of-mass.
    """
    arr = np.asarray(ink_gray, dtype=np.float32)
    if arr.ndim != 2 or arr.size == 0:
        raise VisionError("INVALID_IMAGE", "Expected 2D grayscale array for digit patch.", 400)

    if bbox is not None:
        y0, y1, x0, x1 = bbox
        y0 = max(0, y0)
        x0 = max(0, x0)
        y1 = min(arr.shape[0], y1)
        x1 = min(arr.shape[1], x1)
        crop = arr[y0:y1, x0:x1]
    else:
        crop = arr

    if crop.size == 0 or float(crop.max()) <= 0.0:
        return np.zeros((28, 28), dtype=np.float32)

    peak = float(crop.max())
    norm_crop = np.where(crop > 0.08 * peak, crop / max(peak, 1e-6), 0.0).astype(np.float32)

    active = norm_crop > 0.05
    if not np.any(active):
        active = norm_crop > 0.0
        if not np.any(active):
            return np.zeros((28, 28), dtype=np.float32)

    ys, xs = np.nonzero(active)
    cy0, cy1 = int(ys.min()), int(ys.max()) + 1
    cx0, cx1 = int(xs.min()), int(xs.max()) + 1
    tight = norm_crop[cy0:cy1, cx0:cx1]

    th, tw = tight.shape
    side = max(th, tw)
    square = np.zeros((side, side), dtype=np.float32)
    off_y = (side - th) // 2
    off_x = (side - tw) // 2
    square[off_y : off_y + th, off_x : off_x + tw] = tight

    pil_sq = Image.fromarray(np.clip(np.rint(square * 255.0), 0, 255).astype(np.uint8), mode="L")
    resized = pil_sq.resize((20, 20), Image.Resampling.BILINEAR)
    core = np.asarray(resized, dtype=np.float32) / 255.0

    canvas = np.zeros((28, 28), dtype=np.float32)
    canvas[4:24, 4:24] = core

    mass = float(canvas.sum())
    if mass > 1e-6:
        gy, gx = np.indices((28, 28), dtype=np.float32)
        com_y = float((gy * canvas).sum() / mass)
        com_x = float((gx * canvas).sum() / mass)
        shift_y = int(np.clip(round(13.5 - com_y), -4, 4))
        shift_x = int(np.clip(round(13.5 - com_x), -4, 4))
        if shift_y != 0 or shift_x != 0:
            shifted = np.zeros((28, 28), dtype=np.float32)
            src_y0 = max(0, -shift_y)
            src_y1 = min(28, 28 - shift_y)
            dst_y0 = max(0, shift_y)
            dst_y1 = min(28, 28 + shift_y)

            src_x0 = max(0, -shift_x)
            src_x1 = min(28, 28 - shift_x)
            dst_x0 = max(0, shift_x)
            dst_x1 = min(28, 28 + shift_x)

            shifted[dst_y0:dst_y1, dst_x0:dst_x1] = canvas[src_y0:src_y1, src_x0:src_x1]
            canvas = shifted

    max_val = float(canvas.max())
    if max_val > 1e-6:
        canvas = np.clip(canvas / max_val, 0.0, 1.0)
    return canvas.astype(np.float32)


def _find_line_intervals(projection: np.ndarray, threshold: float) -> list[tuple[int, int]]:
    """Find contiguous [start, end) intervals where 1D projection exceeds threshold."""
    active = projection > threshold
    if not np.any(active):
        return []
    padded = np.empty(active.size + 2, dtype=np.uint8)
    padded[0] = 0
    padded[1:-1] = active.view(np.uint8)
    padded[-1] = 0
    diffs = np.diff(padded.astype(np.int8))
    starts = np.flatnonzero(diffs == 1)
    ends = np.flatnonzero(diffs == -1)
    return [(int(s), int(e)) for s, e in zip(starts, ends)]


def _intervals_to_bands(
    lines: list[tuple[int, int]],
    total_len: int,
    mask_1d_presence: np.ndarray,
    min_band_len: int = 8,
) -> list[tuple[int, int]]:
    """Convert grid-line intervals into interior cell bands [start, end)."""
    bands: list[tuple[int, int]] = []
    if not lines:
        return bands

    # Optional outer band before first line (for borderless-outer tables with inner gridlines)
    if lines[0][0] >= min_band_len and float(mask_1d_presence[: lines[0][0]].max()) > 0.01:
        bands.append((0, lines[0][0]))

    for idx in range(len(lines) - 1):
        start = lines[idx][1]
        end = lines[idx + 1][0]
        if end - start >= min_band_len:
            bands.append((start, end))

    # Optional outer band after last line
    if total_len - lines[-1][1] >= min_band_len and float(mask_1d_presence[lines[-1][1] :].max()) > 0.01:
        bands.append((lines[-1][1], total_len))

    return bands


def segment_table_grid(
    ink_gray: np.ndarray,
    binary_mask: np.ndarray,
) -> list[list[np.ndarray]]:
    """Segment a bordered/grid FSM transition table image into (rows x cols) cell crops.

    Requires 4 columns (Moore) or 5 columns (Mealy) and at least 1 row.
    """
    if not np.any(binary_mask):
        raise VisionError(
            "TABLE_NOT_DETECTED",
            "Image contains no foreground table lines or text.",
            422,
        )

    ys, xs = np.nonzero(binary_mask)
    ty0, ty1 = int(ys.min()), int(ys.max()) + 1
    tx0, tx1 = int(xs.min()), int(xs.max()) + 1

    table_gray = ink_gray[ty0:ty1, tx0:tx1]
    table_mask = binary_mask[ty0:ty1, tx0:tx1]
    th, tw = table_mask.shape
    if th < 20 or tw < 40:
        raise VisionError(
            "TABLE_NOT_DETECTED",
            "Detected region is too small to represent a transition table.",
            422,
        )

    row_proj = table_mask.mean(axis=1)
    col_proj = table_mask.mean(axis=0)

    h_lines = _find_line_intervals(row_proj, threshold=0.75)
    if len(h_lines) < 2:
        h_lines = _find_line_intervals(row_proj, threshold=0.55)
    v_lines = _find_line_intervals(col_proj, threshold=0.75)
    if len(v_lines) < 4:
        v_lines = _find_line_intervals(col_proj, threshold=0.55)

    row_bands = _intervals_to_bands(h_lines, th, row_proj, min_band_len=8)
    col_bands = _intervals_to_bands(v_lines, tw, col_proj, min_band_len=8)

    # Filter completely empty outer margin bands
    row_bands = [
        (r0, r1) for (r0, r1) in row_bands if float(table_mask[r0:r1, :].mean()) > 0.002
    ]
    col_bands = [
        (c0, c1) for (c0, c1) in col_bands if float(table_mask[:, c0:c1].mean()) > 0.002
    ]

    num_rows = len(row_bands)
    num_cols = len(col_bands)
    if num_rows < 1 or num_cols not in (4, 5):
        raise VisionError(
            "TABLE_NOT_DETECTED",
            f"Could not detect a 4-column (Moore) or 5-column (Mealy) grid table "
            f"(detected {num_rows} rows x {num_cols} cols). Local mode supports bordered numeric tables; "
            f"use mode='gemini' or manual entry for unbordered or alphabetic tables.",
            422,
            {"detected_rows": num_rows, "detected_cols": num_cols},
        )

    cells: list[list[np.ndarray]] = []
    for r0, r1 in row_bands:
        row_cells: list[np.ndarray] = []
        pad_y = 2 if (r1 - r0) >= 16 else 1
        for c0, c1 in col_bands:
            pad_x = 2 if (c1 - c0) >= 16 else 1
            cy0 = r0 + pad_y
            cy1 = r1 - pad_y
            cx0 = c0 + pad_x
            cx1 = c1 - pad_x
            if cy1 <= cy0 or cx1 <= cx0:
                cy0, cy1, cx0, cx1 = r0, r1, c0, c1
            row_cells.append(table_gray[cy0:cy1, cx0:cx1].copy())
        cells.append(row_cells)

    return cells
