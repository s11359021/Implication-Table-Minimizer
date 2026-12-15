"""Unit and integration tests for the AI Vision & Digit Recognition pipeline."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fsm_minimizer.vision.digit_classifier import DigitClassifier
from fsm_minimizer.vision.models import DigitPrediction, TableScanResult, VisionError
from fsm_minimizer.vision.pipeline import recognize_digit, scan_table
from fsm_minimizer.vision.preprocessing import prepare_digit_patch


@dataclass(frozen=True)
class _DummyConfig:
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: float = 20.0
    max_upload_bytes: int = 5 * 1024 * 1024
    digit_confidence_threshold: float = 0.65
    digit_max_entropy: float = 1.4
    digit_weights_path: Path = REPO_ROOT / "fsm_minimizer" / "vision" / "weights" / "digits_mlp.npz"


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _load_font(size: int = 38) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in (
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        r"C:\Windows\Fonts\consola.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _render_text_png(
    text: str,
    *,
    canvas_size: tuple[int, int] = (72, 72),
    font_size: int = 38,
    inverted: bool = False,
    transparent_rgba: bool = False,
    angle: float = 0.0,
    shift: tuple[float, float] = (0.0, 0.0),
    noise_std: float = 0.0,
    seed: int = 0,
) -> bytes:
    font = _load_font(size=font_size)
    if transparent_rgba:
        img = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = max(1, bbox[2] - bbox[0])
        th = max(1, bbox[3] - bbox[1])
        x = (canvas_size[0] - tw) / 2.0 - bbox[0] + shift[0]
        y = (canvas_size[1] - th) / 2.0 - bbox[1] + shift[1]
        draw.text((x, y), text, fill=(0, 0, 0, 255), font=font)
        if angle != 0.0:
            img = img.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=(0, 0, 0, 0))
        return _png_bytes(img)

    bg = 0 if inverted else 255
    fg = 255 if inverted else 0
    img = Image.new("L", canvas_size, bg)
    draw = ImageDraw.Draw(img)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = max(1, bbox[2] - bbox[0])
    th = max(1, bbox[3] - bbox[1])
    x = (canvas_size[0] - tw) / 2.0 - bbox[0] + shift[0]
    y = (canvas_size[1] - th) / 2.0 - bbox[1] + shift[1]
    draw.text((x, y), text, fill=fg, font=font)

    if angle != 0.0:
        img = img.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=bg)

    if noise_std > 0.0:
        rng = np.random.default_rng(seed)
        arr = np.asarray(img, dtype=np.float32)
        arr = np.clip(arr + rng.normal(0.0, noise_std, size=arr.shape), 0, 255).astype(np.uint8)
        img = Image.fromarray(arr, mode="L")

    return _png_bytes(img)


def _render_grid_table_png(
    headers: list[str] | None,
    rows: list[list[str]],
) -> bytes:
    font = _load_font(size=28)
    all_rows = ([headers] if headers else []) + rows
    n_rows = len(all_rows)
    n_cols = len(all_rows[0])
    cell_w, cell_h = 88, 46
    pad = 10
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

    return _png_bytes(img)


class TestDigitRecognitionPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = _DummyConfig()
        cls.classifier = DigitClassifier(config=cls.cfg)
        cls.classifier.ensure_loaded()

    def test_valid_printed_digits_0_through_9(self) -> None:
        for d in range(10):
            payload = _render_text_png(str(d))
            pred = recognize_digit(payload, allow_multi=False, config=self.cfg, classifier=self.classifier)
            self.assertIsInstance(pred, DigitPrediction)
            self.assertTrue(pred.is_digit)
            self.assertEqual(pred.value, str(d))
            self.assertEqual(pred.digits, [d])
            self.assertGreaterEqual(pred.confidence, self.cfg.digit_confidence_threshold)

    def test_perturbed_inverted_and_transparent_digits(self) -> None:
        # Shifted, rotated, noisy
        for d, ang, sh in [(2, 10.0, (4.0, -3.0)), (5, -9.0, (-3.0, 4.0)), (7, 8.0, (2.0, 2.0))]:
            payload = _render_text_png(str(d), angle=ang, shift=sh, noise_std=10.0, seed=d + 1)
            pred = recognize_digit(payload, allow_multi=False, config=self.cfg, classifier=self.classifier)
            self.assertEqual(pred.value, str(d))

        # Light-on-dark inverted image
        for d in (0, 1, 4, 8):
            payload = _render_text_png(str(d), inverted=True)
            pred = recognize_digit(payload, allow_multi=False, config=self.cfg, classifier=self.classifier)
            self.assertEqual(pred.value, str(d))

        # Transparent RGBA PNG (like HTML5 canvas export)
        for d in (1, 3, 6, 9):
            payload = _render_text_png(str(d), transparent_rgba=True)
            pred = recognize_digit(payload, allow_multi=False, config=self.cfg, classifier=self.classifier)
            self.assertEqual(pred.value, str(d))

    def test_multi_digit_recognition_and_allow_multi_false(self) -> None:
        for text, expected_digits in [("10", [1, 0]), ("01", [0, 1]), ("24", [2, 4])]:
            payload = _render_text_png(text, canvas_size=(120, 72))
            pred = recognize_digit(payload, allow_multi=True, config=self.cfg, classifier=self.classifier)
            self.assertEqual(pred.value, text)
            self.assertEqual(pred.digits, expected_digits)
            self.assertEqual(len(pred.per_digit_confidences), 2)

        payload_10 = _render_text_png("10", canvas_size=(120, 72))
        with self.assertRaises(VisionError) as ctx:
            recognize_digit(payload_10, allow_multi=False, config=self.cfg, classifier=self.classifier)
        self.assertEqual(ctx.exception.code, "NON_DIGIT_INPUT")
        self.assertEqual(ctx.exception.http_status, 422)

    def test_allowed_digits_enforces_strict_rejection(self) -> None:
        payload_0 = _render_text_png("0")
        pred_0 = recognize_digit(
            payload_0,
            allow_multi=False,
            allowed_digits={0, 1},
            config=self.cfg,
            classifier=self.classifier,
        )
        self.assertEqual(pred_0.value, "0")

        payload_2 = _render_text_png("2")
        with self.assertRaises(VisionError) as ctx:
            recognize_digit(
                payload_2,
                allow_multi=False,
                allowed_digits={0, 1},
                config=self.cfg,
                classifier=self.classifier,
            )
        self.assertEqual(ctx.exception.code, "NON_DIGIT_INPUT")
        self.assertEqual(ctx.exception.http_status, 422)

    def test_non_digit_inputs_rejected(self) -> None:
        # 1. Blank white and blank black
        for bg in (255, 0):
            blank = _png_bytes(Image.new("L", (64, 64), bg))
            with self.assertRaises(VisionError) as ctx:
                recognize_digit(blank, config=self.cfg, classifier=self.classifier)
            self.assertIn(ctx.exception.code, ("NON_DIGIT_INPUT", "LOW_CONFIDENCE"))
            self.assertEqual(ctx.exception.http_status, 422)

        # 2. Solid filled box (ink ratio > 0.72)
        solid = Image.new("L", (64, 64), 255)
        ImageDraw.Draw(solid).rectangle([3, 3, 61, 61], fill=0)
        with self.assertRaises(VisionError) as ctx:
            recognize_digit(_png_bytes(solid), config=self.cfg, classifier=self.classifier)
        self.assertEqual(ctx.exception.code, "NON_DIGIT_INPUT")

        # 3. Random noise
        rng = np.random.default_rng(99)
        noise = rng.integers(0, 256, size=(64, 64), dtype=np.uint8)
        with self.assertRaises(VisionError) as ctx:
            recognize_digit(_png_bytes(Image.fromarray(noise, mode="L")), config=self.cfg, classifier=self.classifier)
        self.assertIn(ctx.exception.code, ("NON_DIGIT_INPUT", "LOW_CONFIDENCE"))
        self.assertEqual(ctx.exception.http_status, 422)

        # 4. Horizontal bar
        hbar = Image.new("L", (90, 40), 255)
        ImageDraw.Draw(hbar).line([(6, 20), (84, 20)], fill=0, width=4)
        with self.assertRaises(VisionError) as ctx:
            recognize_digit(_png_bytes(hbar), config=self.cfg, classifier=self.classifier)
        self.assertEqual(ctx.exception.code, "NON_DIGIT_INPUT")

        # 5. X-letter pattern and alphabetic symbols
        for sym in ("X", "a", "b", "q", "+"):
            with self.assertRaises(VisionError) as ctx:
                recognize_digit(_render_text_png(sym), config=self.cfg, classifier=self.classifier)
            self.assertIn(ctx.exception.code, ("NON_DIGIT_INPUT", "LOW_CONFIDENCE"))
            self.assertEqual(ctx.exception.http_status, 422)

    def test_invalid_empty_oversized_and_extreme_dimension_images(self) -> None:
        with self.assertRaises(VisionError) as ctx_empty:
            recognize_digit(b"", config=self.cfg, classifier=self.classifier)
        self.assertEqual(ctx_empty.exception.code, "EMPTY_IMAGE")
        self.assertEqual(ctx_empty.exception.http_status, 400)

        with self.assertRaises(VisionError) as ctx_corrupt:
            recognize_digit(b"not-a-valid-image-stream", config=self.cfg, classifier=self.classifier)
        self.assertEqual(ctx_corrupt.exception.code, "INVALID_IMAGE")
        self.assertEqual(ctx_corrupt.exception.http_status, 400)

        tiny_cfg = _DummyConfig(max_upload_bytes=16)
        valid_png = _render_text_png("1")
        with self.assertRaises(VisionError) as ctx_large:
            recognize_digit(valid_png, config=tiny_cfg, classifier=self.classifier)
        self.assertEqual(ctx_large.exception.code, "IMAGE_TOO_LARGE")
        self.assertEqual(ctx_large.exception.http_status, 413)

        too_small = _png_bytes(Image.new("L", (2, 2), 255))
        with self.assertRaises(VisionError) as ctx_dim:
            recognize_digit(too_small, config=self.cfg, classifier=self.classifier)
        self.assertEqual(ctx_dim.exception.code, "INVALID_IMAGE")
        self.assertEqual(ctx_dim.exception.http_status, 400)

    def test_model_not_ready_when_weights_missing_or_corrupt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_path = Path(tmp) / "does_not_exist.npz"
            clf_missing = DigitClassifier(weights_path=missing_path)
            self.assertFalse(clf_missing.is_ready())
            with self.assertRaises(VisionError) as ctx:
                recognize_digit(_render_text_png("3"), config=self.cfg, classifier=clf_missing)
            self.assertEqual(ctx.exception.code, "MODEL_NOT_READY")
            self.assertEqual(ctx.exception.http_status, 503)

            corrupt_path = Path(tmp) / "corrupt.npz"
            corrupt_path.write_bytes(b"corrupt-npz-data")
            clf_corrupt = DigitClassifier(weights_path=corrupt_path)
            with self.assertRaises(VisionError) as ctx2:
                clf_corrupt.ensure_loaded()
            self.assertEqual(ctx2.exception.code, "MODEL_NOT_READY")
            self.assertEqual(ctx2.exception.http_status, 503)

    def test_prepare_digit_patch_parity(self) -> None:
        arr = np.zeros((40, 40), dtype=np.float32)
        arr[8:32, 16:24] = 1.0
        patch = prepare_digit_patch(arr)
        self.assertEqual(patch.shape, (28, 28))
        self.assertEqual(patch.dtype, np.float32)
        self.assertGreater(float(patch.max()), 0.9)

    def test_top3_candidates_on_success_and_low_confidence(self) -> None:
        pred = recognize_digit(_render_text_png("7"), allow_multi=False, config=self.cfg, classifier=self.classifier)
        self.assertEqual(pred.value, "7")
        self.assertEqual(len(pred.candidates), 3)
        self.assertEqual(pred.candidates[0]["digit"], "7")
        self.assertIn("candidates", pred.to_dict())

        # Simulate ambiguous probability distribution triggering LOW_CONFIDENCE
        fake_probs = np.array([0.02, 0.02, 0.02, 0.42, 0.02, 0.02, 0.02, 0.02, 0.36, 0.04, 0.04], dtype=np.float32)
        with patch.object(self.classifier, "predict_proba", return_value=fake_probs):
            with self.assertRaises(VisionError) as ctx:
                self.classifier.classify_patch(np.zeros((28, 28), dtype=np.float32))
        self.assertEqual(ctx.exception.code, "LOW_CONFIDENCE")
        payload = ctx.exception.to_dict()
        self.assertIn("candidates", payload)
        self.assertEqual([c["digit"] for c in payload["candidates"]], ["3", "8", "9"])

    def test_local_table_scan_moore_and_mealy(self) -> None:
        moore_img = _render_grid_table_png(
            ["State", "N0", "N1", "Out"],
            [["0", "1", "2", "0"], ["1", "2", "0", "1"], ["2", "0", "1", "0"]],
        )
        res_moore = scan_table(moore_img, mode="local", config=self.cfg, classifier=self.classifier)
        self.assertIsInstance(res_moore, TableScanResult)
        self.assertEqual(res_moore.backend_used, "local")
        self.assertEqual(res_moore.detected_type, "moore")
        self.assertEqual(len(res_moore.transitions), 3)
        self.assertEqual(res_moore.transitions[0]["state"], "0")
        self.assertEqual(res_moore.transitions[1]["out0"], "1")

        mealy_img = _render_grid_table_png(
            None,
            [["0", "1", "0", "0", "1"], ["1", "0", "1", "1", "0"]],
        )
        res_mealy = scan_table(mealy_img, mode="auto", config=self.cfg, classifier=self.classifier)
        self.assertEqual(res_mealy.backend_used, "local")
        self.assertEqual(res_mealy.detected_type, "mealy")
        self.assertEqual(len(res_mealy.transitions), 2)
        self.assertEqual(res_mealy.transitions[0]["out1"], "1")

    def test_local_table_scan_rejects_alphabetic_and_non_table_inputs(self) -> None:
        alpha_img = _render_grid_table_png(
            ["State", "N0", "N1", "Out0", "Out1"],
            [["a", "b", "c", "0", "1"], ["b", "c", "a", "1", "0"]],
        )
        with self.assertRaises(VisionError) as ctx_alpha:
            scan_table(alpha_img, mode="local", config=self.cfg, classifier=self.classifier)
        self.assertEqual(ctx_alpha.exception.code, "NON_DIGIT_INPUT")
        self.assertEqual(ctx_alpha.exception.http_status, 422)
        self.assertIn("mode='gemini'", ctx_alpha.exception.message)

        not_a_table = _render_text_png("5")
        with self.assertRaises(VisionError) as ctx_no_table:
            scan_table(not_a_table, mode="local", config=self.cfg, classifier=self.classifier)
        self.assertEqual(ctx_no_table.exception.code, "TABLE_NOT_DETECTED")
        self.assertEqual(ctx_no_table.exception.http_status, 422)

    def test_gemini_scanner_missing_key_and_mocked_responses(self) -> None:
        sample_img = _render_text_png("1")

        # Missing API key -> 503 MISSING_API_KEY
        with self.assertRaises(VisionError) as ctx_key:
            scan_table(sample_img, mode="gemini", config=self.cfg)
        self.assertEqual(ctx_key.exception.code, "MISSING_API_KEY")
        self.assertEqual(ctx_key.exception.http_status, 503)

        gemini_cfg = _DummyConfig(gemini_api_key="test-secret-key")

        # Mocked valid JSON wrapped in markdown fences
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(
            text='```json\n{"detected_type": "mealy", "transitions": [{"state": "a", "next0": "b", "next1": "a", "out0": "0", "out1": "1"}]}\n```'
        )
        with patch("google.genai.Client", return_value=mock_client):
            res = scan_table(sample_img, mode="auto", config=gemini_cfg)
            self.assertEqual(res.backend_used, "gemini")
            self.assertEqual(res.detected_type, "mealy")
            self.assertEqual(res.transitions[0]["state"], "a")

        # Mocked malformed JSON -> 422 TABLE_NOT_DETECTED (and auto does NOT silently fallback)
        mock_client.models.generate_content.return_value = SimpleNamespace(text="Not JSON at all")
        with patch("google.genai.Client", return_value=mock_client):
            with self.assertRaises(VisionError) as ctx_bad_json:
                scan_table(sample_img, mode="auto", config=gemini_cfg)
            self.assertEqual(ctx_bad_json.exception.code, "TABLE_NOT_DETECTED")
            self.assertEqual(ctx_bad_json.exception.http_status, 422)

        # Mocked upstream API / timeout exception -> 502 UPSTREAM_ERROR
        mock_client.models.generate_content.side_effect = TimeoutError("Request timed out")
        with patch("google.genai.Client", return_value=mock_client):
            with self.assertRaises(VisionError) as ctx_up:
                scan_table(sample_img, mode="gemini", config=gemini_cfg)
            self.assertEqual(ctx_up.exception.code, "UPSTREAM_ERROR")
            self.assertEqual(ctx_up.exception.http_status, 502)


if __name__ == "__main__":
    unittest.main(verbosity=2)
