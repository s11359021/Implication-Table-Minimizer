"""Gate 2 challenger regression tests for boundary, differential, vision, and API edge cases."""

from __future__ import annotations

import io
import json
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app import create_app
from fsm_minimizer.core import minimize_fsm
from fsm_minimizer.vision.pipeline import recognize_digit, scan_table
from fsm_minimizer.vision.preprocessing import to_normalized_ink_gray


def _to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _load_font(size: int = 28) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype("arial.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _render_flush_bordered_table(
    rows: list[list[str]],
    *,
    bg: int = 255,
    fg: int = 0,
    border_width: int = 2,
) -> Image.Image:
    """Render a clean bordered grid table cropped flush to its outer border (0px outer margin)."""
    font = _load_font(28)
    n_rows = len(rows)
    n_cols = len(rows[0])
    cell_w, cell_h = 80, 44
    w = n_cols * cell_w + border_width
    h = n_rows * cell_h + border_width

    img = Image.new("L", (w, h), bg)
    draw = ImageDraw.Draw(img)

    for r in range(n_rows + 1):
        y = min(h - 1, r * cell_h + border_width // 2)
        draw.line([(0, y), (w - 1, y)], fill=fg, width=border_width)
    for c in range(n_cols + 1):
        x = min(w - 1, c * cell_w + border_width // 2)
        draw.line([(x, 0), (x, h - 1)], fill=fg, width=border_width)

    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            bb = draw.textbbox((0, 0), val, font=font)
            tw = max(1, bb[2] - bb[0])
            th = max(1, bb[3] - bb[1])
            tx = c * cell_w + (cell_w - tw) / 2.0 - bb[0]
            ty = r * cell_h + (cell_h - th) / 2.0 - bb[1]
            draw.text((tx, ty), val, fill=fg, font=font)

    return img


class TestChallengerRegressions(unittest.TestCase):
    """Regression tests authored from empirical Gate 2 probes."""

    def test_tightly_cropped_bordered_table_local_scan_light_bg(self) -> None:
        """Bug repro: 0px-margin bordered table must not invert polarity in to_normalized_ink_gray."""
        rows = [
            ["0", "1", "2", "0", "1"],
            ["1", "2", "0", "1", "0"],
            ["2", "0", "1", "0", "0"],
        ]
        img = _render_flush_bordered_table(rows, bg=255, fg=0, border_width=2)

        ink = to_normalized_ink_gray(img)
        # Interior cell background should be ~0.0 (not inverted to 1.0)
        self.assertLess(float(ink[22, 40]), 0.2)

        result = scan_table(_to_png_bytes(img), mode="local")
        self.assertEqual(result.detected_type, "mealy")
        self.assertEqual(len(result.transitions), 3)
        for idx, expected in enumerate(rows):
            row = result.transitions[idx]
            self.assertEqual(
                [row["state"], row["next0"], row["next1"], row["out0"], row["out1"]],
                expected,
            )

    def test_tightly_cropped_bordered_table_local_scan_dark_bg(self) -> None:
        """Dark-mode 0px-margin bordered table (white lines/text on black bg) must preserve dark polarity."""
        rows = [
            ["0", "1", "0", "0"],
            ["1", "0", "1", "1"],
        ]
        img = _render_flush_bordered_table(rows, bg=0, fg=255, border_width=2)

        ink = to_normalized_ink_gray(img)
        # Interior cell background should be ~0.0 (not inverted to 1.0)
        self.assertLess(float(ink[22, 40]), 0.2)

        result = scan_table(_to_png_bytes(img), mode="local")
        self.assertEqual(result.detected_type, "moore")
        self.assertEqual(len(result.transitions), 2)
        for idx, expected in enumerate(rows):
            row = result.transitions[idx]
            self.assertEqual(
                [row["state"], row["next0"], row["next1"], row["out0"]],
                expected,
            )

    def test_core_cyclic_chain_and_mid_initial_state_pruning(self) -> None:
        """Verify cyclic implication chains and pruning when initial_state is not row 0."""
        res = minimize_fsm(
            {
                "machine_type": "moore",
                "initial_state": "s2",
                "prune_unreachable": True,
                "transitions": [
                    {"state": "s0", "next0": "s1", "next1": "s0", "out0": "1"},
                    {"state": "s1", "next0": "s0", "next1": "s1", "out0": "1"},
                    {"state": "s2", "next0": "s3", "next1": "s2", "out0": "0"},
                    {"state": "s3", "next0": "s2", "next1": "s3", "out0": "0"},
                ],
            }
        )
        self.assertEqual(res.unreachable_states, ["s0", "s1"])
        self.assertEqual(res.active_states, ["s2", "s3"])
        self.assertEqual(res.equivalence_classes, [["s2", "s3"]])

    def test_api_oversized_payload_returns_json_413_not_html(self) -> None:
        """Verify >5 MiB payloads return structured JSON 413 across all POST endpoints."""
        app = create_app()
        app.config["TESTING"] = True
        client = app.test_client()
        oversize = b"X" * (5 * 1024 * 1024 + 128)

        for path, kwargs in [
            (
                "/scan",
                {
                    "data": {"image": (io.BytesIO(oversize), "big.png"), "mode": "local"},
                    "content_type": "multipart/form-data",
                },
            ),
            (
                "/api/recognize-digit",
                {
                    "data": {"image": (io.BytesIO(oversize), "big.png")},
                    "content_type": "multipart/form-data",
                },
            ),
            (
                "/api/minimize",
                {"data": oversize, "content_type": "application/json"},
            ),
        ]:
            resp = client.post(path, **kwargs)
            self.assertEqual(resp.status_code, 413, msg=f"Path {path} returned {resp.status_code}")
            self.assertTrue(resp.is_json, msg=f"Path {path} 413 response was not JSON")
            self.assertEqual(resp.get_json()["code"], "IMAGE_TOO_LARGE")

    def test_vision_ood_checker_and_rgba_alpha_only_digits(self) -> None:
        """Verify checker OOD rejection and RGBA transparent-background alpha-only digits."""
        chk = np.zeros((64, 64), dtype=np.uint8)
        for y in range(64):
            for x in range(64):
                chk[y, x] = 0 if ((x // 4 + y // 4) % 2 == 0) else 255
        with self.assertRaises(Exception) as ctx:
            recognize_digit(_to_png_bytes(Image.fromarray(chk, mode="L")), allow_multi=True)
        self.assertEqual(getattr(ctx.exception, "code", None), "NON_DIGIT_INPUT")

        # Alpha-only RGBA digit '3'
        rgba = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        d = ImageDraw.Draw(rgba)
        d.text((32, 22), "3", fill=(0, 0, 0, 255), font=_load_font(42))
        pred = recognize_digit(_to_png_bytes(rgba), allow_multi=False)
        self.assertEqual(pred.value, "3")


if __name__ == "__main__":
    unittest.main()
