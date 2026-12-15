"""End-to-end empirical evaluation script for the local AI digit & table pipeline.

Measures accuracy on printed digits, perturbed/inverted/transparent/stroke digits,
multi-digit strings, non-digit false-positive rate, local table scan accuracy,
and CPU inference latency (mean, p50, p95 in ms).
"""

from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fsm_minimizer.vision.digit_classifier import DigitClassifier
from fsm_minimizer.vision.models import VisionError
from fsm_minimizer.vision.pipeline import recognize_digit, scan_table
from scripts.train_digit_model import (
    _draw_polyline,
    _render_stroke_digit,
    discover_usable_fonts,
)


def _to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _load_eval_fonts() -> list[ImageFont.ImageFont | ImageFont.FreeTypeFont]:
    fonts: list[ImageFont.ImageFont | ImageFont.FreeTypeFont] = []
    for path in discover_usable_fonts(max_fonts=10):
        try:
            fonts.append(ImageFont.truetype(path, size=36))
        except Exception:
            continue
    try:
        fonts.append(ImageFont.load_default(size=32))
    except Exception:
        fonts.append(ImageFont.load_default())
    return fonts


def _render_printed_png(
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    *,
    size: tuple[int, int] = (72, 72),
    inverted: bool = False,
    transparent: bool = False,
    angle: float = 0.0,
    noise_std: float = 0.0,
    rng: np.random.Generator | None = None,
) -> bytes:
    bg = 0 if inverted else 255
    fg = 255 if inverted else 0
    if transparent:
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = max(1, bbox[2] - bbox[0])
        th = max(1, bbox[3] - bbox[1])
        x = (size[0] - tw) / 2.0 - bbox[0]
        y = (size[1] - th) / 2.0 - bbox[1]
        draw.text((x, y), text, fill=(0, 0, 0, 255), font=font)
        if angle != 0.0:
            img = img.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=(0, 0, 0, 0))
        return _to_png_bytes(img)

    img = Image.new("L", size, bg)
    draw = ImageDraw.Draw(img)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = max(1, bbox[2] - bbox[0])
    th = max(1, bbox[3] - bbox[1])
    x = (size[0] - tw) / 2.0 - bbox[0]
    y = (size[1] - th) / 2.0 - bbox[1]
    draw.text((x, y), text, fill=fg, font=font)

    if angle != 0.0:
        img = img.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=bg)

    if noise_std > 0.0 and rng is not None:
        arr = np.asarray(img, dtype=np.float32)
        arr = np.clip(arr + rng.normal(0.0, noise_std, size=arr.shape), 0, 255).astype(np.uint8)
        img = Image.fromarray(arr, mode="L")

    return _to_png_bytes(img)


def _render_table_png(
    headers: list[str] | None,
    rows: list[list[str]],
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
) -> bytes:
    all_rows = ([headers] if headers else []) + rows
    n_rows = len(all_rows)
    n_cols = len(all_rows[0])
    cell_w, cell_h = 90, 48
    pad = 12
    w = pad * 2 + n_cols * cell_w
    h = pad * 2 + n_rows * cell_h

    img = Image.new("L", (w, h), 255)
    draw = ImageDraw.Draw(img)

    for r in range(n_rows + 1):
        y = pad + r * cell_h
        draw.line([(pad, y), (w - pad, y)], fill=0, width=2)
    for c in range(n_cols + 1):
        x = pad + c * cell_w
        draw.line([(x, pad), (x, h - pad)], fill=0, width=2)

    for r, row in enumerate(all_rows):
        for c, val in enumerate(row):
            bbox = draw.textbbox((0, 0), val, font=font)
            tw = max(1, bbox[2] - bbox[0])
            th = max(1, bbox[3] - bbox[1])
            tx = pad + c * cell_w + (cell_w - tw) / 2.0 - bbox[0]
            ty = pad + r * cell_h + (cell_h - th) / 2.0 - bbox[1]
            draw.text((tx, ty), val, fill=0, font=font)

    return _to_png_bytes(img)


def run_evaluation() -> dict[str, object]:
    rng = np.random.default_rng(12345)
    fonts = _load_eval_fonts()
    clf = DigitClassifier()
    clf.ensure_loaded()

    latencies_ms: list[float] = []

    # 1. Clean printed digits 0..9
    printed_correct = 0
    printed_total = 0
    for font in fonts[:5]:
        for d in range(10):
            payload = _render_printed_png(str(d), font)
            t0 = time.perf_counter()
            try:
                pred = recognize_digit(payload, allow_multi=False, classifier=clf)
                if pred.value == str(d):
                    printed_correct += 1
            except VisionError:
                pass
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            printed_total += 1

    # 2. Perturbed digits (rotated, noisy, inverted, transparent RGBA, stroke-drawn)
    perturbed_correct = 0
    perturbed_total = 0
    for idx in range(200):
        d = idx % 10
        font = fonts[idx % len(fonts)]
        mode = idx % 4
        if mode == 0:
            payload = _render_printed_png(
                str(d),
                font,
                angle=float(rng.uniform(-12.0, 12.0)),
                noise_std=10.0,
                rng=rng,
            )
        elif mode == 1:
            payload = _render_printed_png(str(d), font, inverted=True)
        elif mode == 2:
            payload = _render_printed_png(str(d), font, transparent=True, angle=float(rng.uniform(-8.0, 8.0)))
        else:
            stroke_img = _render_stroke_digit(d, rng, canvas_size=64)
            payload = _to_png_bytes(stroke_img)

        t0 = time.perf_counter()
        try:
            pred = recognize_digit(payload, allow_multi=False, classifier=clf)
            if pred.value == str(d):
                perturbed_correct += 1
        except VisionError:
            pass
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        perturbed_total += 1

    # 3. Multi-digit recognition
    multi_cases = ["00", "01", "10", "12", "15", "20", "23", "37", "48", "59", "64", "71", "86", "92"]
    multi_correct = 0
    multi_total = 0
    for font in fonts[:4]:
        for s in multi_cases:
            payload = _render_printed_png(s, font, size=(120, 72))
            t0 = time.perf_counter()
            try:
                pred = recognize_digit(payload, allow_multi=True, classifier=clf)
                if pred.value == s:
                    multi_correct += 1
            except VisionError:
                pass
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            multi_total += 1

    # 4. Non-digit rejection (must reject via VisionError -> false positives == accepted as digit)
    non_digit_cases: list[bytes] = []
    # Blank white, blank black, solid black box
    non_digit_cases.append(_to_png_bytes(Image.new("L", (64, 64), 255)))
    non_digit_cases.append(_to_png_bytes(Image.new("L", (64, 64), 0)))
    solid_box = Image.new("L", (64, 64), 255)
    ImageDraw.Draw(solid_box).rectangle([4, 4, 60, 60], fill=0)
    non_digit_cases.append(_to_png_bytes(solid_box))

    # Random noise images
    for _ in range(15):
        arr = rng.integers(0, 256, size=(64, 64), dtype=np.uint8)
        non_digit_cases.append(_to_png_bytes(Image.fromarray(arr, mode="L")))

    # Horizontal & vertical bars, X, +, #
    for _ in range(6):
        hbar = Image.new("L", (80, 40), 255)
        ImageDraw.Draw(hbar).line([(6, 20), (74, 20)], fill=0, width=4)
        non_digit_cases.append(_to_png_bytes(hbar))

        ximg = Image.new("L", (64, 64), 255)
        xd = ImageDraw.Draw(ximg)
        _draw_polyline(xd, [(14, 14), (50, 50)], 4)
        _draw_polyline(xd, [(50, 14), (14, 50)], 4)
        non_digit_cases.append(_to_png_bytes(ximg))

        pimg = Image.new("L", (64, 64), 255)
        pd = ImageDraw.Draw(pimg)
        _draw_polyline(pd, [(32, 12), (32, 52)], 4)
        _draw_polyline(pd, [(12, 32), (52, 32)], 4)
        non_digit_cases.append(_to_png_bytes(pimg))

    # Printed non-digit letters & symbols
    for ch in ("a", "b", "c", "d", "q", "A", "B", "E", "G", "H", "M", "Q", "R", "S", "X", "+", "-", "#", "?"):
        for font in fonts[:3]:
            non_digit_cases.append(_render_printed_png(ch, font))

    non_digit_false_positives = 0
    for payload in non_digit_cases:
        try:
            recognize_digit(payload, allow_multi=True, classifier=clf)
            non_digit_false_positives += 1
        except VisionError:
            pass

    # 5. Local table scan evaluation (numeric 4-col Moore & 5-col Mealy + header + alphabetic rejection)
    table_correct = 0
    table_total = 0
    moore_rows = [["0", "1", "2", "0"], ["1", "2", "0", "1"], ["2", "0", "1", "0"]]
    mealy_rows = [
        ["0", "1", "2", "0", "1"],
        ["1", "2", "0", "1", "0"],
        ["2", "0", "1", "1", "1"],
    ]
    for font in fonts[:3]:
        t_moore = _render_table_png(["S", "N0", "N1", "Out"], moore_rows, font)
        table_total += 1
        try:
            res = scan_table(t_moore, mode="local", classifier=clf)
            if res.detected_type == "moore" and len(res.transitions) == 3:
                ok = all(
                    res.transitions[i]["state"] == moore_rows[i][0]
                    and res.transitions[i]["next0"] == moore_rows[i][1]
                    and res.transitions[i]["next1"] == moore_rows[i][2]
                    and res.transitions[i]["out0"] == moore_rows[i][3]
                    for i in range(3)
                )
                if ok:
                    table_correct += 1
        except VisionError:
            pass

        t_mealy = _render_table_png(["S", "N0", "N1", "Z0", "Z1"], mealy_rows, font)
        table_total += 1
        try:
            res = scan_table(t_mealy, mode="local", classifier=clf)
            if res.detected_type == "mealy" and len(res.transitions) == 3:
                ok = all(
                    res.transitions[i]["state"] == mealy_rows[i][0]
                    and res.transitions[i]["next0"] == mealy_rows[i][1]
                    and res.transitions[i]["next1"] == mealy_rows[i][2]
                    and res.transitions[i]["out0"] == mealy_rows[i][3]
                    and res.transitions[i]["out1"] == mealy_rows[i][4]
                    for i in range(3)
                )
                if ok:
                    table_correct += 1
        except VisionError:
            pass

    # Alphabetic table rejection check
    alpha_table = _render_table_png(
        ["State", "N0", "N1", "Z0", "Z1"],
        [["a", "b", "c", "0", "1"], ["b", "c", "a", "1", "0"]],
        fonts[0],
    )
    alpha_rejected = False
    try:
        scan_table(alpha_table, mode="local", classifier=clf)
    except VisionError:
        alpha_rejected = True

    lat_arr = np.asarray(latencies_ms, dtype=np.float64)
    results = {
        "weights_size_kb": round(clf.weights_path.stat().st_size / 1024.0, 2),
        "printed_digit_accuracy": round(printed_correct / max(1, printed_total), 4),
        "printed_digit_count": f"{printed_correct}/{printed_total}",
        "perturbed_digit_accuracy": round(perturbed_correct / max(1, perturbed_total), 4),
        "perturbed_digit_count": f"{perturbed_correct}/{perturbed_total}",
        "multi_digit_accuracy": round(multi_correct / max(1, multi_total), 4),
        "multi_digit_count": f"{multi_correct}/{multi_total}",
        "non_digit_false_positive_rate": round(non_digit_false_positives / max(1, len(non_digit_cases)), 4),
        "non_digit_rejected": f"{len(non_digit_cases) - non_digit_false_positives}/{len(non_digit_cases)}",
        "local_table_accuracy": round(table_correct / max(1, table_total), 4),
        "local_table_count": f"{table_correct}/{table_total}",
        "alphabetic_table_rejected": alpha_rejected,
        "latency_mean_ms": round(float(lat_arr.mean()), 3),
        "latency_p50_ms": round(float(np.percentile(lat_arr, 50)), 3),
        "latency_p95_ms": round(float(np.percentile(lat_arr, 95)), 3),
    }
    return results


def main() -> None:
    metrics = run_evaluation()
    print("=== Local AI Digit & Table Pipeline Evaluation ===")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
