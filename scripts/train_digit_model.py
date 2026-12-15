"""Deterministic training script for the local 11-class pure-NumPy digit MLP.

Trains a 784 -> 128 (ReLU) -> 64 (ReLU) -> 11 (Softmax) MLP where:
- Classes 0..9 represent digits '0'..'9'
- Class 10 represents explicit non-digit patterns (letters, symbols, grids, shapes, noise)

All training samples are normalized through fsm_minimizer.vision.preprocessing.prepare_digit_patch
to guarantee exact train/inference preprocessing parity.
"""

from __future__ import annotations

import math
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fsm_minimizer.vision.preprocessing import prepare_digit_patch

DEFAULT_OUTPUT_PATH = REPO_ROOT / "fsm_minimizer" / "vision" / "weights" / "digits_mlp.npz"

NON_DIGIT_TEXT_CHARS = list(
    "ABCDEFGHJKLMNPQRSTUVWXYZ"
    "abcdefghijkmnpqrstuvwxyz"
    "+-/\\|=*#?%@&^~<>"
)

PREFERRED_FONT_KEYWORDS = (
    "arial",
    "calibri",
    "cambria",
    "consola",
    "cour",
    "dejavu",
    "georgia",
    "liberation",
    "lucida",
    "noto",
    "roboto",
    "segoe",
    "tahoma",
    "times",
    "trebuc",
    "verdana",
)


def discover_usable_fonts(max_fonts: int = 24) -> list[str]:
    """Discover system TTF/OTF fonts suitable for Latin digit & symbol rendering."""
    candidates: list[str] = []
    try:
        import matplotlib.font_manager as fm

        for font_path in sorted(fm.findSystemFonts()):
            lower = os.path.basename(font_path).lower()
            if any(kw in lower for kw in PREFERRED_FONT_KEYWORDS) and lower.endswith((".ttf", ".otf")):
                candidates.append(font_path)
    except Exception:
        pass

    usable: list[str] = []
    for path in candidates:
        try:
            font = ImageFont.truetype(path, size=32)
            # Verify '0' and '8' render distinct non-empty bitmaps
            samples = []
            for ch in ("0", "1", "8", "A"):
                img = Image.new("L", (48, 48), 255)
                draw = ImageDraw.Draw(img)
                draw.text((8, 6), ch, fill=0, font=font)
                arr = np.asarray(img, dtype=np.uint8)
                if np.all(arr == 255):
                    raise ValueError("blank glyph")
                samples.append(arr)
            if np.array_equal(samples[0], samples[1]) or np.array_equal(samples[0], samples[2]):
                continue
            usable.append(path)
            if len(usable) >= max_fonts:
                break
        except Exception:
            continue

    return usable


def _draw_polyline(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    width: int,
) -> None:
    for i in range(len(pts) - 1):
        draw.line([pts[i], pts[i + 1]], fill=0, width=width, joint="curve")
    r = max(1, width // 2)
    for x, y in pts:
        draw.ellipse([x - r, y - r, x + r, y + r], fill=0)


def _render_stroke_digit(digit: int, rng: np.random.Generator, canvas_size: int = 64) -> Image.Image:
    """Render synthetic stroke-drawn digits simulating mouse/canvas handwriting."""
    img = Image.new("L", (canvas_size, canvas_size), 255)
    draw = ImageDraw.Draw(img)
    w = int(rng.integers(3, 7))
    jx = lambda scale=2.5: float(rng.normal(0.0, scale))
    jy = lambda scale=2.5: float(rng.normal(0.0, scale))

    top = 12.0 + jy(1.5)
    bot = 52.0 + jy(1.5)
    mid_y = 32.0 + jy(1.5)
    left = 18.0 + jx(1.5)
    right = 46.0 + jx(1.5)
    mid_x = 32.0 + jx(1.5)

    if digit == 0:
        draw.ellipse([left, top, right, bot], outline=0, width=w)
    elif digit == 1:
        style = int(rng.integers(0, 3))
        cx = mid_x
        _draw_polyline(draw, [(cx + jx(1.0), top), (cx + jx(1.0), bot)], w)
        if style >= 1:
            _draw_polyline(draw, [(cx - 7 + jx(1.0), top + 7 + jy(1.0)), (cx, top)], w)
        if style == 2:
            _draw_polyline(draw, [(cx - 7, bot), (cx + 7, bot)], w)
    elif digit == 2:
        pts = [
            (left + 2, top + 6),
            (mid_x, top),
            (right, top + 7),
            (right - 2, mid_y - 2),
            (left, bot),
            (right + 1, bot),
        ]
        _draw_polyline(draw, [(x + jx(1.2), y + jy(1.2)) for x, y in pts], w)
    elif digit == 3:
        pts = [
            (left + 2, top + 4),
            (mid_x + 2, top),
            (right, top + 7),
            (mid_x + 2, mid_y),
            (right, bot - 8),
            (mid_x, bot),
            (left + 2, bot - 4),
        ]
        _draw_polyline(draw, [(x + jx(1.2), y + jy(1.2)) for x, y in pts], w)
    elif digit == 4:
        style = int(rng.integers(0, 2))
        cross_y = mid_y + 4 + jy(1.5)
        if style == 0:
            _draw_polyline(draw, [(right - 4, top), (left, cross_y), (right + 2, cross_y)], w)
            _draw_polyline(draw, [(right - 4, top), (right - 4, bot)], w)
        else:
            _draw_polyline(draw, [(left + 2, top), (left + 2, cross_y), (right + 2, cross_y)], w)
            _draw_polyline(draw, [(right - 3, top), (right - 3, bot)], w)
    elif digit == 5:
        pts = [
            (right, top),
            (left + 2, top),
            (left + 2, mid_y - 2),
            (mid_x + 4, mid_y - 2),
            (right, mid_y + 5),
            (right - 2, bot - 5),
            (mid_x, bot),
            (left + 1, bot - 3),
        ]
        _draw_polyline(draw, [(x + jx(1.2), y + jy(1.2)) for x, y in pts], w)
    elif digit == 6:
        pts = [
            (right - 2, top + 3),
            (mid_x, top),
            (left + 1, mid_y),
            (left + 1, bot - 6),
            (mid_x, bot),
            (right, bot - 6),
            (right - 1, mid_y + 2),
            (left + 2, mid_y + 2),
        ]
        _draw_polyline(draw, [(x + jx(1.2), y + jy(1.2)) for x, y in pts], w)
    elif digit == 7:
        _draw_polyline(draw, [(left, top), (right, top), (mid_x - 4, bot)], w)
        if rng.random() < 0.35:
            _draw_polyline(draw, [(mid_x - 6, mid_y), (right - 3, mid_y)], max(2, w - 1))
    elif digit == 8:
        draw.ellipse([left + 2, top, right - 2, mid_y + 2], outline=0, width=w)
        draw.ellipse([left, mid_y - 2, right, bot], outline=0, width=w)
    elif digit == 9:
        draw.ellipse([left + 1, top, right - 1, mid_y + 3], outline=0, width=w)
        _draw_polyline(draw, [(right - 1, top + 8), (right - 2, bot)], w)

    return img


def _render_printed_char(
    char: str,
    fonts: list[ImageFont.ImageFont | ImageFont.FreeTypeFont],
    rng: np.random.Generator,
    canvas_size: int = 64,
) -> Image.Image:
    font = fonts[int(rng.integers(0, len(fonts)))]
    img = Image.new("L", (canvas_size, canvas_size), 255)
    draw = ImageDraw.Draw(img)
    bbox = draw.textbbox((0, 0), char, font=font)
    tw = max(1, bbox[2] - bbox[0])
    th = max(1, bbox[3] - bbox[1])
    x = (canvas_size - tw) / 2.0 - bbox[0] + float(rng.normal(0.0, 2.0))
    y = (canvas_size - th) / 2.0 - bbox[1] + float(rng.normal(0.0, 2.0))
    draw.text((x, y), char, fill=0, font=font)
    return img


def _render_non_digit_pattern(
    fonts: list[ImageFont.ImageFont | ImageFont.FreeTypeFont],
    rng: np.random.Generator,
    canvas_size: int = 64,
) -> Image.Image:
    """Render diverse non-digit negative patterns (letters, symbols, shapes, grids, noise)."""
    mode = int(rng.integers(0, 6))
    img = Image.new("L", (canvas_size, canvas_size), 255)
    draw = ImageDraw.Draw(img)
    w = int(rng.integers(2, 6))

    if mode in (0, 1):
        # Printed letters and symbols
        ch = NON_DIGIT_TEXT_CHARS[int(rng.integers(0, len(NON_DIGIT_TEXT_CHARS)))]
        return _render_printed_char(ch, fonts, rng, canvas_size=canvas_size)
    elif mode == 2:
        # Crosses / X / + / # grids
        variant = int(rng.integers(0, 3))
        if variant == 0:
            _draw_polyline(draw, [(14, 14), (50, 50)], w)
            _draw_polyline(draw, [(50, 14), (14, 50)], w)
        elif variant == 1:
            _draw_polyline(draw, [(32, 12), (32, 52)], w)
            _draw_polyline(draw, [(12, 32), (52, 32)], w)
        else:
            for pos in (22, 42):
                _draw_polyline(draw, [(pos, 10), (pos, 54)], max(2, w - 1))
                _draw_polyline(draw, [(10, pos), (54, pos)], max(2, w - 1))
    elif mode == 3:
        # Geometric shapes: triangle, box, arrow, diamond
        variant = int(rng.integers(0, 4))
        if variant == 0:
            draw.polygon([(32, 12), (12, 50), (52, 50)], outline=0, width=w)
        elif variant == 1:
            draw.rectangle([14, 14, 50, 50], outline=0, width=w)
        elif variant == 2:
            _draw_polyline(draw, [(12, 32), (50, 32)], w)
            _draw_polyline(draw, [(36, 18), (50, 32), (36, 46)], w)
        else:
            draw.polygon([(32, 10), (52, 32), (32, 54), (12, 32)], outline=0, width=w)
    elif mode == 4:
        # Bars, slashes, double lines, zigzags
        variant = int(rng.integers(0, 4))
        if variant == 0:
            _draw_polyline(draw, [(8, 32), (56, 32)], w)
        elif variant == 1:
            _draw_polyline(draw, [(12, 24), (52, 24)], w)
            _draw_polyline(draw, [(12, 40), (52, 40)], w)
        elif variant == 2:
            _draw_polyline(draw, [(16, 52), (48, 12)], w)
        else:
            pts = [(12, 44), (24, 20), (36, 44), (48, 20)]
            _draw_polyline(draw, pts, w)
    else:
        # Random multi-stroke scribbles or structured noise blobs
        if rng.random() < 0.6:
            n_pts = int(rng.integers(4, 8))
            pts = [(float(rng.integers(10, 54)), float(rng.integers(10, 54))) for _ in range(n_pts)]
            _draw_polyline(draw, pts, max(2, w - 1))
        else:
            arr = np.full((canvas_size, canvas_size), 255, dtype=np.uint8)
            noise_mask = rng.random((canvas_size, canvas_size)) < rng.uniform(0.15, 0.45)
            arr[noise_mask] = rng.integers(0, 110, size=int(noise_mask.sum()), dtype=np.uint8)
            img = Image.fromarray(arr, mode="L")

    return img


def _augment_and_extract_patch(
    img: Image.Image,
    rng: np.random.Generator,
) -> np.ndarray:
    """Apply realistic geometric/photometric jitter and normalize via prepare_digit_patch."""
    angle = float(rng.uniform(-14.0, 14.0))
    shear_x = float(rng.uniform(-0.12, 0.12))
    scale_x = float(rng.uniform(0.88, 1.12))
    scale_y = float(rng.uniform(0.88, 1.12))

    # Rotate around center on white background
    aug = img.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)

    # Mild shear + scale via affine transform
    cx, cy = aug.width / 2.0, aug.height / 2.0
    a = 1.0 / scale_x
    b = shear_x
    c = cx - a * cx - b * cy
    d = 0.0
    e = 1.0 / scale_y
    f = cy - e * cy
    aug = aug.transform(
        aug.size,
        Image.Transform.AFFINE,
        (a, b, c, d, e, f),
        resample=Image.Resampling.BILINEAR,
        fillcolor=255,
    )

    # Random morphological thickness variation
    morph_roll = float(rng.random())
    if morph_roll < 0.22:
        aug = aug.filter(ImageFilter.MinFilter(3))  # thicken black stroke on white bg
    elif morph_roll < 0.36:
        aug = aug.filter(ImageFilter.MaxFilter(3))  # thin black stroke on white bg

    if rng.random() < 0.35:
        aug = aug.filter(ImageFilter.GaussianBlur(radius=float(rng.uniform(0.3, 0.8))))

    ink = 1.0 - (np.asarray(aug, dtype=np.float32) / 255.0)
    if rng.random() < 0.3:
        noise = rng.normal(0.0, 0.04, size=ink.shape).astype(np.float32)
        ink = np.clip(ink + noise, 0.0, 1.0)

    return prepare_digit_patch(ink)


def build_dataset(seed: int = 42) -> tuple[np.ndarray, np.ndarray]:
    """Generate deterministic balanced dataset for classes 0..9 + non-digit class 10."""
    rng = np.random.default_rng(seed)
    font_paths = discover_usable_fonts(max_fonts=24)

    fonts: list[ImageFont.ImageFont | ImageFont.FreeTypeFont] = []
    for path in font_paths:
        for sz in (30, 38, 44):
            try:
                fonts.append(ImageFont.truetype(path, size=sz))
            except Exception:
                continue
    for sz in (28, 36):
        try:
            fonts.append(ImageFont.load_default(size=sz))
        except Exception:
            pass
    if not fonts:
        fonts.append(ImageFont.load_default())

    x_list: list[np.ndarray] = []
    y_list: list[int] = []

    samples_per_digit = 2000  # 20,000 digit samples
    for digit in range(10):
        ch = str(digit)
        n_printed = int(samples_per_digit * 0.55)
        for idx in range(samples_per_digit):
            if idx < n_printed:
                img = _render_printed_char(ch, fonts, rng)
            else:
                img = _render_stroke_digit(digit, rng)
            patch = _augment_and_extract_patch(img, rng)
            if float(patch.max()) <= 0.05:
                continue
            x_list.append(patch.reshape(784))
            y_list.append(digit)

    # Class 10: non-digit negative patterns
    non_digit_samples = 6500
    for _ in range(non_digit_samples):
        img = _render_non_digit_pattern(fonts, rng)
        patch = _augment_and_extract_patch(img, rng)
        if float(patch.max()) <= 0.05:
            continue
        x_list.append(patch.reshape(784))
        y_list.append(10)

    X = np.vstack(x_list).astype(np.float32)
    y = np.asarray(y_list, dtype=np.int64)

    perm = rng.permutation(len(y))
    return X[perm], y[perm]


def train_mlp(
    X: np.ndarray,
    y: np.ndarray,
    *,
    epochs: int = 35,
    batch_size: int = 128,
    lr: float = 1.5e-3,
    weight_decay: float = 1e-4,
    seed: int = 42,
) -> tuple[dict[str, np.ndarray], dict[str, float]]:
    """Train 784 -> 128 -> 64 -> 11 MLP with Adam + cosine LR decay in pure NumPy."""
    rng = np.random.default_rng(seed)
    n_total = len(y)
    n_val = max(1000, int(0.15 * n_total))
    X_val, y_val = X[:n_val], y[:n_val]
    X_train, y_train = X[n_val:], y[n_val:]

    # He initialization
    W1 = (rng.normal(0.0, math.sqrt(2.0 / 784.0), size=(784, 128))).astype(np.float32)
    b1 = np.zeros(128, dtype=np.float32)
    W2 = (rng.normal(0.0, math.sqrt(2.0 / 128.0), size=(128, 64))).astype(np.float32)
    b2 = np.zeros(64, dtype=np.float32)
    W3 = (rng.normal(0.0, math.sqrt(2.0 / 64.0), size=(64, 11))).astype(np.float32)
    b3 = np.zeros(11, dtype=np.float32)

    params = [W1, b1, W2, b2, W3, b3]
    m_states = [np.zeros_like(p) for p in params]
    v_states = [np.zeros_like(p) for p in params]
    beta1, beta2, eps = 0.9, 0.999, 1e-8
    step = 0

    best_val_acc = -1.0
    best_weights: dict[str, np.ndarray] = {}

    n_train = len(y_train)
    for epoch in range(1, epochs + 1):
        perm = rng.permutation(n_train)
        cos_lr = lr * 0.5 * (1.0 + math.cos(math.pi * (epoch - 1) / epochs))
        cur_lr = max(cos_lr, 1e-4)

        for start in range(0, n_train, batch_size):
            idx = perm[start : start + batch_size]
            xb = X_train[idx]
            yb = y_train[idx]
            bsz = float(len(yb))

            # Forward
            z1 = xb @ W1 + b1
            a1 = np.maximum(0.0, z1)
            z2 = a1 @ W2 + b2
            a2 = np.maximum(0.0, z2)
            logits = a2 @ W3 + b3

            shifted = logits - np.max(logits, axis=1, keepdims=True)
            exp_vals = np.exp(shifted)
            probs = exp_vals / np.sum(exp_vals, axis=1, keepdims=True)

            # Cross-entropy gradient with mild label smoothing (0.02)
            targets = np.full_like(probs, 0.02 / 11.0)
            targets[np.arange(len(yb)), yb] += 0.98
            dlogits = (probs - targets) / bsz

            # Backward
            dW3 = a2.T @ dlogits + weight_decay * W3
            db3 = np.sum(dlogits, axis=0)

            da2 = dlogits @ W3.T
            dz2 = da2 * (z2 > 0.0)
            dW2 = a1.T @ dz2 + weight_decay * W2
            db2 = np.sum(dz2, axis=0)

            da1 = dz2 @ W2.T
            dz1 = da1 * (z1 > 0.0)
            dW1 = xb.T @ dz1 + weight_decay * W1
            db1 = np.sum(dz1, axis=0)

            grads = [dW1, db1, dW2, db2, dW3, db3]
            step += 1
            b1_corr = 1.0 - (beta1 ** step)
            b2_corr = 1.0 - (beta2 ** step)

            for p, g, m, v in zip(params, grads, m_states, v_states):
                m *= beta1
                m += (1.0 - beta1) * g
                v *= beta2
                v += (1.0 - beta2) * (g * g)
                m_hat = m / b1_corr
                v_hat = v / b2_corr
                p -= cur_lr * (m_hat / (np.sqrt(v_hat) + eps))

        # Validation evaluation
        vh1 = np.maximum(0.0, X_val @ W1 + b1)
        vh2 = np.maximum(0.0, vh1 @ W2 + b2)
        vlogits = vh2 @ W3 + b3
        vpreds = np.argmax(vlogits, axis=1)
        val_acc = float(np.mean(vpreds == y_val))
        digit_mask = y_val < 10
        val_digit_acc = float(np.mean(vpreds[digit_mask] == y_val[digit_mask]))
        nondigit_mask = y_val == 10
        val_nondigit_acc = float(np.mean(vpreds[nondigit_mask] == 10))

        if val_acc > best_val_acc:
            best_val_acc = val_acc
            best_weights = {
                "W1": W1.copy(),
                "b1": b1.copy(),
                "W2": W2.copy(),
                "b2": b2.copy(),
                "W3": W3.copy(),
                "b3": b3.copy(),
            }

        if epoch in (1, 10, 20, 30, epochs):
            print(
                f"Epoch {epoch:2d}/{epochs}: val_acc={val_acc:.4f} "
                f"(digits={val_digit_acc:.4f}, non_digit={val_nondigit_acc:.4f})"
            )

    metrics = {
        "best_val_acc": best_val_acc,
        "train_samples": float(n_train),
        "val_samples": float(n_val),
    }
    return best_weights, metrics


def main() -> None:
    t0 = time.perf_counter()
    print("Building deterministic digit + non-digit dataset...")
    X, y = build_dataset(seed=42)
    print(f"Dataset built: X={X.shape}, y={y.shape} in {time.perf_counter() - t0:.2f}s")

    t1 = time.perf_counter()
    weights, metrics = train_mlp(X, y, epochs=35, seed=42)
    print(
        f"Training complete in {time.perf_counter() - t1:.2f}s; "
        f"best_val_acc={metrics['best_val_acc']:.4f}"
    )

    DEFAULT_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        DEFAULT_OUTPUT_PATH,
        W1=weights["W1"],
        b1=weights["b1"],
        W2=weights["W2"],
        b2=weights["b2"],
        W3=weights["W3"],
        b3=weights["b3"],
    )
    size_kb = DEFAULT_OUTPUT_PATH.stat().st_size / 1024.0
    print(f"Saved weights to {DEFAULT_OUTPUT_PATH} ({size_kb:.1f} KB)")
    if size_kb > 500.0:
        raise RuntimeError(f"Weight file {size_kb:.1f} KB exceeds 500 KB budget.")


if __name__ == "__main__":
    main()
