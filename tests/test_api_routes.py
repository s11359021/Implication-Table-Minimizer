"""Integration tests for Flask Web API routes and JSON error handlers."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app import create_app
from fsm_minimizer.config import AppConfig, DEFAULT_DIGIT_WEIGHTS_PATH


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


def _render_digit_png(text: str, canvas_size: tuple[int, int] = (72, 72)) -> bytes:
    font = _load_font(size=38)
    img = Image.new("L", canvas_size, 255)
    draw = ImageDraw.Draw(img)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = max(1, bbox[2] - bbox[0])
    th = max(1, bbox[3] - bbox[1])
    x = (canvas_size[0] - tw) / 2.0 - bbox[0]
    y = (canvas_size[1] - th) / 2.0 - bbox[1]
    draw.text((x, y), text, fill=0, font=font)
    return _png_bytes(img)


def _render_grid_table_png(headers: list[str] | None, rows: list[list[str]]) -> bytes:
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


class TestApiRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.default_config = AppConfig(
            gemini_api_key=None,
            digit_weights_path=DEFAULT_DIGIT_WEIGHTS_PATH,
        )
        self.app = create_app(self.default_config)
        self.client = self.app.test_client()

    def test_create_app_works_without_gemini_key_in_env(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            flask_app = create_app()
            client = flask_app.test_client()
            resp = client.get("/health")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertEqual(data["status"], "ok")
            self.assertFalse(data["gemini_configured"])

    def test_index_and_health_endpoints(self) -> None:
        index_resp = self.client.get("/")
        self.assertEqual(index_resp.status_code, 200)
        self.assertIn("text/html", index_resp.content_type)
        self.assertIn(b"FSM", index_resp.data)

        health_resp = self.client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(
            health_resp.get_json(),
            {
                "status": "ok",
                "gemini_configured": False,
                "local_digit_model_ready": True,
            },
        )

        # With Gemini configured and missing weights path
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_weights = Path(tmpdir) / "missing.npz"
            alt_app = create_app(
                AppConfig(gemini_api_key="test-key", digit_weights_path=missing_weights)
            )
            alt_resp = alt_app.test_client().get("/health")
            self.assertEqual(alt_resp.status_code, 200)
            self.assertEqual(
                alt_resp.get_json(),
                {
                    "status": "ok",
                    "gemini_configured": True,
                    "local_digit_model_ready": False,
                },
            )

    def test_minimize_mealy_moore_and_prune_unreachable(self) -> None:
        mealy_payload = {
            "machine_type": "mealy",
            "transitions": [
                {"state": "a", "next0": "f", "next1": "b", "out0": "0", "out1": "0"},
                {"state": "b", "next0": "d", "next1": "c", "out0": "0", "out1": "0"},
                {"state": "c", "next0": "f", "next1": "e", "out0": "0", "out1": "0"},
                {"state": "d", "next0": "g", "next1": "a", "out0": "1", "out1": "0"},
                {"state": "e", "next0": "d", "next1": "c", "out0": "0", "out1": "0"},
                {"state": "f", "next0": "f", "next1": "b", "out0": "1", "out1": "1"},
                {"state": "g", "next0": "g", "next1": "h", "out0": "0", "out1": "1"},
            ],
        }
        # Fix undefined 'h' -> 'd' for valid 7-state textbook FSM -> 5 states
        mealy_payload["transitions"][6]["next1"] = "d"
        mealy_payload["transitions"][3]["out0"] = "0"
        mealy_payload["transitions"][5]["out0"] = "0"
        mealy_payload["transitions"][5]["out1"] = "0"

        resp = self.client.post("/api/minimize", json=mealy_payload)
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["machine_type"], "mealy")
        self.assertEqual(body["original_states"], ["a", "b", "c", "d", "e", "f", "g"])
        self.assertIn("equivalence_classes", body)
        self.assertIn("state_mapping", body)
        self.assertIn("minimized_rows", body)
        self.assertIn("passes", body)
        self.assertIn("final_table", body)
        self.assertIn("stats", body)
        self.assertEqual(body["stats"]["original_count"], 7)

        # Moore with out1 omitted + unreachable state pruning
        moore_payload = {
            "machine_type": "moore",
            "initial_state": "s0",
            "prune_unreachable": True,
            "transitions": [
                {"state": "s0", "next0": "s1", "next1": "s0", "out0": "0"},
                {"state": "s1", "next0": "s1", "next1": "s0", "out0": "0"},
                {"state": "u0", "next0": "u0", "next1": "u0", "out0": "1"},
            ],
        }
        moore_resp = self.client.post("/api/minimize", json=moore_payload)
        self.assertEqual(moore_resp.status_code, 200)
        moore_body = moore_resp.get_json()
        self.assertEqual(moore_body["machine_type"], "moore")
        self.assertEqual(moore_body["unreachable_states"], ["u0"])
        self.assertEqual(moore_body["active_states"], ["s0", "s1"])
        self.assertEqual(moore_body["equivalence_classes"], [["s0", "s1"]])
        self.assertEqual(len(moore_body["warnings"]), 1)

    def test_minimize_validation_and_bad_json_errors(self) -> None:
        # Non-JSON body
        resp_text = self.client.post("/api/minimize", data="not json", content_type="text/plain")
        self.assertEqual(resp_text.status_code, 400)
        self.assertEqual(resp_text.get_json()["code"], "INVALID_JSON")

        # Malformed JSON body
        resp_bad = self.client.post(
            "/api/minimize", data="{bad json", content_type="application/json"
        )
        self.assertEqual(resp_bad.status_code, 400)
        self.assertEqual(resp_bad.get_json()["code"], "INVALID_JSON")

        # JSON list instead of object
        resp_list = self.client.post("/api/minimize", json=[1, 2, 3])
        self.assertEqual(resp_list.status_code, 400)
        self.assertEqual(resp_list.get_json()["code"], "INVALID_JSON")

        # Undefined next state
        resp_undef = self.client.post(
            "/api/minimize",
            json={
                "machine_type": "mealy",
                "transitions": [
                    {"state": "a", "next0": "missing", "next1": "a", "out0": "0", "out1": "1"}
                ],
            },
        )
        self.assertEqual(resp_undef.status_code, 400)
        undef_json = resp_undef.get_json()
        self.assertEqual(undef_json["code"], "UNDEFINED_NEXT_STATE")
        self.assertIn("details", undef_json)

        # Don't-care '-' rejected
        resp_dc = self.client.post(
            "/api/minimize",
            json={
                "machine_type": "mealy",
                "transitions": [
                    {"state": "a", "next0": "a", "next1": "a", "out0": "-", "out1": "1"}
                ],
            },
        )
        self.assertEqual(resp_dc.status_code, 400)
        self.assertEqual(resp_dc.get_json()["code"], "INCOMPLETE_SPEC_NOT_SUPPORTED")

        # Moore output mismatch
        resp_moore = self.client.post(
            "/api/minimize",
            json={
                "machine_type": "moore",
                "transitions": [
                    {"state": "a", "next0": "a", "next1": "a", "out0": "0", "out1": "1"}
                ],
            },
        )
        self.assertEqual(resp_moore.status_code, 400)
        self.assertEqual(resp_moore.get_json()["code"], "MOORE_OUTPUT_MISMATCH")

    def test_recognize_digit_valid_single_multi_and_allowed_digits(self) -> None:
        # Single digit
        png_5 = _render_digit_png("5")
        resp = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(png_5), "digit.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["digit"], "5")
        self.assertEqual(body["digits"], [5])
        self.assertTrue(body["is_digit"])
        self.assertGreaterEqual(body["confidence"], 0.65)
        self.assertEqual(len(body["per_digit_confidences"]), 1)
        self.assertIsInstance(body["warnings"], list)

        # Multi-digit
        png_10 = _render_digit_png("10", canvas_size=(120, 72))
        resp_multi = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(png_10), "multi.png"), "allow_multi": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_multi.status_code, 200)
        multi_body = resp_multi.get_json()
        self.assertEqual(multi_body["digit"], "10")
        self.assertEqual(multi_body["digits"], [1, 0])

        # Multi-digit rejected when allow_multi=false
        resp_no_multi = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(png_10), "multi.png"), "allow_multi": "false"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_no_multi.status_code, 422)
        self.assertFalse(resp_no_multi.get_json()["is_digit"])

        # allowed_digits="0,1" pass and reject
        png_1 = _render_digit_png("1")
        resp_allowed_ok = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(png_1), "one.png"), "allowed_digits": "0,1"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_allowed_ok.status_code, 200)
        self.assertEqual(resp_allowed_ok.get_json()["digit"], "1")

        png_2 = _render_digit_png("2")
        resp_allowed_reject = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(png_2), "two.png"), "allowed_digits": "0,1"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_allowed_reject.status_code, 422)
        reject_body = resp_allowed_reject.get_json()
        self.assertEqual(reject_body["code"], "NON_DIGIT_INPUT")
        self.assertFalse(reject_body["is_digit"])

    def test_recognize_digit_error_cases(self) -> None:
        # Missing image
        resp_missing = self.client.post(
            "/api/recognize-digit", data={}, content_type="multipart/form-data"
        )
        self.assertEqual(resp_missing.status_code, 400)
        self.assertEqual(resp_missing.get_json()["code"], "NO_IMAGE")
        self.assertFalse(resp_missing.get_json()["is_digit"])

        # Empty image
        resp_empty = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(b""), "empty.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_empty.status_code, 400)
        self.assertEqual(resp_empty.get_json()["code"], "EMPTY_IMAGE")

        # Corrupt image
        resp_corrupt = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(b"not-a-valid-png"), "bad.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_corrupt.status_code, 400)
        self.assertEqual(resp_corrupt.get_json()["code"], "INVALID_IMAGE")
        self.assertFalse(resp_corrupt.get_json()["is_digit"])

        # Invalid allow_multi / allowed_digits query params
        png_0 = _render_digit_png("0")
        resp_bad_multi = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(png_0), "d.png"), "allow_multi": "maybe"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_bad_multi.status_code, 400)

        resp_bad_allowed = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(png_0), "d.png"), "allowed_digits": "0,a"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_bad_allowed.status_code, 400)

        # Non-digit blank white image -> 422
        blank_png = _png_bytes(Image.new("L", (64, 64), 255))
        resp_blank = self.client.post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(blank_png), "blank.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_blank.status_code, 422)
        blank_body = resp_blank.get_json()
        self.assertIn(blank_body["code"], ("NON_DIGIT_INPUT", "LOW_CONFIDENCE"))
        self.assertFalse(blank_body["is_digit"])
        self.assertEqual(blank_body["confidence"], 0.0)

        # 413 Oversized payload JSON error handler
        tiny_app = create_app(
            AppConfig(max_upload_bytes=150, digit_weights_path=DEFAULT_DIGIT_WEIGHTS_PATH)
        )
        resp_413 = tiny_app.test_client().post(
            "/api/recognize-digit",
            data={"image": (io.BytesIO(b"x" * 600), "huge.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_413.status_code, 413)
        self.assertIn("application/json", resp_413.content_type)
        self.assertEqual(resp_413.get_json()["code"], "IMAGE_TOO_LARGE")
        self.assertFalse(resp_413.get_json()["is_digit"])

        # 503 Missing weights
        with tempfile.TemporaryDirectory() as tmpdir:
            no_model_app = create_app(
                AppConfig(digit_weights_path=Path(tmpdir) / "missing.npz")
            )
            resp_503 = no_model_app.test_client().post(
                "/api/recognize-digit",
                data={"image": (io.BytesIO(png_0), "d.png")},
                content_type="multipart/form-data",
            )
            self.assertEqual(resp_503.status_code, 503)
            body_503 = resp_503.get_json()
            self.assertEqual(body_503["code"], "MODEL_NOT_READY")
            self.assertFalse(body_503["is_digit"])
            self.assertEqual(body_503["confidence"], 0.0)

    def test_scan_local_and_invalid_inputs(self) -> None:
        # Valid 5-col numeric Mealy table
        mealy_png = _render_grid_table_png(
            headers=["State", "N0", "N1", "Z0", "Z1"],
            rows=[
                ["0", "1", "0", "0", "1"],
                ["1", "1", "2", "0", "0"],
                ["2", "0", "2", "1", "0"],
            ],
        )
        resp = self.client.post(
            "/scan",
            data={"image": (io.BytesIO(mealy_png), "table.png"), "mode": "local"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["detected_type"], "mealy")
        self.assertEqual(body["backend_used"], "local")
        self.assertEqual(
            body["transitions"],
            [
                {"state": "0", "next0": "1", "next1": "0", "out0": "0", "out1": "1"},
                {"state": "1", "next0": "1", "next1": "2", "out0": "0", "out1": "0"},
                {"state": "2", "next0": "0", "next1": "2", "out0": "1", "out1": "0"},
            ],
        )
        self.assertGreaterEqual(body["confidence"], 0.65)
        self.assertIn("warnings", body)

        # mode=auto without API key uses local backend
        resp_auto = self.client.post(
            "/scan",
            data={"image": (io.BytesIO(mealy_png), "table.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_auto.status_code, 200)
        self.assertEqual(resp_auto.get_json()["backend_used"], "local")

        # Alphabetic table rejected in local mode -> 422
        alpha_png = _render_grid_table_png(
            headers=["State", "N0", "N1", "Out"],
            rows=[
                ["A", "B", "A", "0"],
                ["B", "A", "B", "1"],
            ],
        )
        resp_alpha = self.client.post(
            "/scan",
            data={"image": (io.BytesIO(alpha_png), "alpha.png"), "mode": "local"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_alpha.status_code, 422)
        self.assertIn(resp_alpha.get_json()["code"], ("NON_DIGIT_INPUT", "TABLE_NOT_DETECTED"))

        # Non-table image -> 422
        blank_png = _png_bytes(Image.new("L", (120, 80), 255))
        resp_blank = self.client.post(
            "/scan",
            data={"image": (io.BytesIO(blank_png), "blank.png"), "mode": "local"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_blank.status_code, 422)
        self.assertEqual(resp_blank.get_json()["code"], "TABLE_NOT_DETECTED")

        # Invalid mode -> 400
        resp_bad_mode = self.client.post(
            "/scan",
            data={"image": (io.BytesIO(mealy_png), "table.png"), "mode": "tesseract"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_bad_mode.status_code, 400)
        self.assertEqual(resp_bad_mode.get_json()["code"], "INVALID_MODE")

    def test_scan_gemini_missing_key_mocked_success_and_failures(self) -> None:
        sample_png = _render_digit_png("1")

        # Missing API key -> 503
        resp_no_key = self.client.post(
            "/scan",
            data={"image": (io.BytesIO(sample_png), "t.png"), "mode": "gemini"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_no_key.status_code, 503)
        self.assertEqual(resp_no_key.get_json()["code"], "MISSING_API_KEY")

        gemini_app = create_app(
            AppConfig(gemini_api_key="fake-gemini-key", digit_weights_path=DEFAULT_DIGIT_WEIGHTS_PATH)
        )
        gemini_client = gemini_app.test_client()

        # Mocked success with fenced JSON
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(
            text='```json\n{"detected_type":"mealy","transitions":[{"state":"a","next0":"b","next1":"a","out0":"0","out1":"1"}]}\n```'
        )
        with patch("google.genai.Client", return_value=mock_client):
            resp_ok = gemini_client.post(
                "/scan",
                data={"image": (io.BytesIO(sample_png), "t.png"), "mode": "gemini"},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp_ok.status_code, 200)
        ok_body = resp_ok.get_json()
        self.assertEqual(ok_body["backend_used"], "gemini")
        self.assertEqual(ok_body["detected_type"], "mealy")
        self.assertEqual(
            ok_body["transitions"],
            [{"state": "a", "next0": "b", "next1": "a", "out0": "0", "out1": "1"}],
        )

        # Mocked malformed JSON -> 422 TABLE_NOT_DETECTED
        mock_client.models.generate_content.return_value = SimpleNamespace(text="not json at all")
        with patch("google.genai.Client", return_value=mock_client):
            resp_malformed = gemini_client.post(
                "/scan",
                data={"image": (io.BytesIO(sample_png), "t.png"), "mode": "gemini"},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp_malformed.status_code, 422)
        self.assertEqual(resp_malformed.get_json()["code"], "TABLE_NOT_DETECTED")

        # Mocked upstream error -> 502 UPSTREAM_ERROR
        mock_client.models.generate_content.side_effect = RuntimeError("Network timeout")
        with patch("google.genai.Client", return_value=mock_client):
            resp_upstream = gemini_client.post(
                "/scan",
                data={"image": (io.BytesIO(sample_png), "t.png"), "mode": "gemini"},
                content_type="multipart/form-data",
            )
        self.assertEqual(resp_upstream.status_code, 502)
        self.assertEqual(resp_upstream.get_json()["code"], "UPSTREAM_ERROR")

    def test_json_error_handlers_for_404_and_405(self) -> None:
        resp_405_min = self.client.get("/api/minimize")
        self.assertEqual(resp_405_min.status_code, 405)
        self.assertIn("application/json", resp_405_min.content_type)
        self.assertEqual(resp_405_min.get_json()["code"], "METHOD_NOT_ALLOWED")

        resp_405_scan = self.client.get("/scan")
        self.assertEqual(resp_405_scan.status_code, 405)
        self.assertIn("application/json", resp_405_scan.content_type)
        self.assertEqual(resp_405_scan.get_json()["code"], "METHOD_NOT_ALLOWED")

        resp_404 = self.client.get("/api/does-not-exist")
        self.assertEqual(resp_404.status_code, 404)
        self.assertIn("application/json", resp_404.content_type)
        self.assertEqual(resp_404.get_json()["code"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main(verbosity=2)
