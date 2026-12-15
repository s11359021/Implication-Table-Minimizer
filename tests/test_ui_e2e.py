"""End-to-end UI, static asset, and optional headless browser tests for the FSM Minimizer."""

from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFont
from werkzeug.serving import make_server

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app import create_app
from fsm_minimizer.config import AppConfig, DEFAULT_DIGIT_WEIGHTS_PATH

JS_LOAD_ORDER = [
    "api.js",
    "state.js",
    "exporters.js",
    "table_editor.js",
    "digit_pad.js",
    "diagram.js",
    "simulator.js",
    "renderer.js",
    "main.js",
]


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


def _render_digit_png_bytes(text: str, canvas_size: tuple[int, int] = (72, 72)) -> bytes:
    font = _load_font(size=38)
    img = Image.new("L", canvas_size, 255)
    draw = ImageDraw.Draw(img)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = max(1, bbox[2] - bbox[0])
    th = max(1, bbox[3] - bbox[1])
    x = (canvas_size[0] - tw) / 2.0 - bbox[0]
    y = (canvas_size[1] - th) / 2.0 - bbox[1]
    draw.text((x, y), text, fill=0, font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _render_blank_png_bytes(size: tuple[int, int] = (72, 72)) -> bytes:
    img = Image.new("L", size, 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _render_grid_table_png_bytes(headers: list[str], rows: list[list[str]]) -> bytes:
    font = _load_font(size=28)
    all_rows = [headers] + rows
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

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _try_launch_webdriver() -> tuple[Any | None, list[str]]:
    """Resolve Selenium WebDriver in SPEC.md §6.2 order, returning (driver, diagnostics)."""
    diagnostics: list[str] = []
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options as ChromeOptions
        from selenium.webdriver.chrome.service import Service as ChromeService
        from selenium.webdriver.edge.options import Options as EdgeOptions
        from selenium.webdriver.edge.service import Service as EdgeService
    except Exception as exc:
        return None, [f"Selenium import failed: {exc}"]

    def _chrome_options() -> Any:
        opts = ChromeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--disable-gpu")
        opts.add_argument("--window-size=1280,960")
        return opts

    def _edge_options() -> Any:
        opts = EdgeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--disable-gpu")
        opts.add_argument("--window-size=1280,960")
        return opts

    # 1. Explicit CHROMEDRIVER_PATH / EDGEDRIVER_PATH
    chrome_env = os.environ.get("CHROMEDRIVER_PATH", "").strip()
    if chrome_env:
        if os.path.exists(chrome_env):
            try:
                driver = webdriver.Chrome(
                    service=ChromeService(executable_path=chrome_env),
                    options=_chrome_options(),
                )
                return driver, diagnostics
            except Exception as exc:
                diagnostics.append(f"CHROMEDRIVER_PATH ({chrome_env}) failed: {exc}")
        else:
            diagnostics.append(f"CHROMEDRIVER_PATH does not exist: {chrome_env}")

    edge_env = os.environ.get("EDGEDRIVER_PATH", "").strip()
    if edge_env:
        if os.path.exists(edge_env):
            try:
                driver = webdriver.Edge(
                    service=EdgeService(executable_path=edge_env),
                    options=_edge_options(),
                )
                return driver, diagnostics
            except Exception as exc:
                diagnostics.append(f"EDGEDRIVER_PATH ({edge_env}) failed: {exc}")
        else:
            diagnostics.append(f"EDGEDRIVER_PATH does not exist: {edge_env}")

    # 2. Selenium Manager Chrome
    try:
        driver = webdriver.Chrome(options=_chrome_options())
        return driver, diagnostics
    except Exception as exc:
        diagnostics.append(f"Selenium Manager Chrome failed: {exc}")

    # 3. Selenium Manager Edge fallback
    try:
        driver = webdriver.Edge(options=_edge_options())
        return driver, diagnostics
    except Exception as exc:
        diagnostics.append(f"Selenium Manager Edge failed: {exc}")

    return None, diagnostics


class LiveServerTestCase(unittest.TestCase):
    server: Any = None
    server_thread: threading.Thread | None = None
    base_url: str = ""

    @classmethod
    def setUpClass(cls) -> None:
        app = create_app(
            AppConfig(
                gemini_api_key=None,
                digit_weights_path=DEFAULT_DIGIT_WEIGHTS_PATH,
            )
        )
        cls.server = make_server("127.0.0.1", 0, app)
        port = cls.server.server_port
        cls.base_url = f"http://127.0.0.1:{port}"
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.server is not None:
            cls.server.shutdown()
            cls.server.server_close()
        if cls.server_thread is not None:
            cls.server_thread.join(timeout=3.0)


class TestFrontendAssetsAndLiveContracts(LiveServerTestCase):
    """Always-run tests verifying served HTML, modular static JS/CSS, security invariants, and live HTTP APIs."""

    def test_index_html_structure_and_script_order(self) -> None:
        resp = requests.get(f"{self.base_url}/", timeout=5)
        self.assertEqual(resp.status_code, 200)
        html = resp.text

        self.assertIn('href="/static/css/styles.css"', html)
        self.assertIn('id="stepNav1"', html)
        self.assertIn('id="stepNav2"', html)
        self.assertIn('id="stepNav3"', html)
        self.assertIn('id="digitModalBackdrop"', html)
        self.assertIn('id="inputError"', html)
        self.assertIn('role="alert"', html)
        self.assertIn('aria-live="polite"', html)

        # Verify exact <script defer src="/static/js/..."> load order
        script_matches = re.findall(
            r'<script\s+defer\s+src="/static/js/([^"]+)"', html
        )
        self.assertEqual(script_matches, JS_LOAD_ORDER)

    def test_static_assets_served_and_hygienic(self) -> None:
        css_resp = requests.get(f"{self.base_url}/static/css/styles.css", timeout=5)
        self.assertEqual(css_resp.status_code, 200)
        self.assertGreater(len(css_resp.text), 500)

        for js_file in JS_LOAD_ORDER:
            js_resp = requests.get(f"{self.base_url}/static/js/{js_file}", timeout=5)
            self.assertEqual(js_resp.status_code, 200, msg=f"Failed serving {js_file}")
            content = js_resp.text
            self.assertIn("FSMApp", content, msg=f"{js_file} must attach to window.FSMApp")
            self.assertNotIn("alert(", content, msg=f"Forbidden alert() found in {js_file}")
            self.assertNotIn("innerHTML", content, msg=f"Forbidden innerHTML found in {js_file}")
            self.assertNotRegex(
                content,
                r"^\s*(import|export)\s+",
                msg=f"Top-level ES module syntax found in {js_file}",
            )

        html_text = (REPO_ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("alert(", html_text)
        self.assertNotIn("onclick=", html_text)

    def test_live_http_api_roundtrips(self) -> None:
        health = requests.get(f"{self.base_url}/health", timeout=5)
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["local_digit_model_ready"])

        # Minimize 7-state Mealy textbook machine
        min_resp = requests.post(
            f"{self.base_url}/api/minimize",
            json={
                "machine_type": "mealy",
                "initial_state": "a",
                "prune_unreachable": False,
                "transitions": [
                    {"state": "a", "next0": "b", "next1": "c", "out0": "0", "out1": "0"},
                    {"state": "b", "next0": "d", "next1": "f", "out0": "0", "out1": "1"},
                    {"state": "c", "next0": "f", "next1": "e", "out0": "1", "out1": "0"},
                    {"state": "d", "next0": "b", "next1": "e", "out0": "0", "out1": "0"},
                    {"state": "e", "next0": "f", "next1": "c", "out0": "1", "out1": "0"},
                    {"state": "f", "next0": "g", "next1": "a", "out0": "1", "out1": "1"},
                    {"state": "g", "next0": "f", "next1": "d", "out0": "0", "out1": "1"},
                ],
            },
            timeout=5,
        )
        self.assertEqual(min_resp.status_code, 200)
        body = min_resp.json()
        self.assertEqual(body["stats"]["minimized_count"], 5)
        self.assertEqual(body["equivalence_classes"], [["a", "d"], ["b"], ["c", "e"], ["f"], ["g"]])

        # Digit recognition valid & 422 non-digit
        digit_ok = requests.post(
            f"{self.base_url}/api/recognize-digit",
            files={"image": ("one.png", _render_digit_png_bytes("1"), "image/png")},
            data={"allowed_digits": "0,1", "allow_multi": "false"},
            timeout=5,
        )
        self.assertEqual(digit_ok.status_code, 200)
        self.assertEqual(digit_ok.json()["digit"], "1")
        self.assertIn("candidates", digit_ok.json())
        self.assertGreaterEqual(len(digit_ok.json()["candidates"]), 1)
        self.assertEqual(digit_ok.json()["candidates"][0]["digit"], "1")

        digit_blank = requests.post(
            f"{self.base_url}/api/recognize-digit",
            files={"image": ("blank.png", _render_blank_png_bytes(), "image/png")},
            timeout=5,
        )
        self.assertEqual(digit_blank.status_code, 422)
        self.assertFalse(digit_blank.json()["is_digit"])

        # Table scan local mode
        table_png = _render_grid_table_png_bytes(
            headers=["State", "N0", "N1", "Out"],
            rows=[["0", "1", "0", "0"], ["1", "1", "0", "1"]],
        )
        scan_resp = requests.post(
            f"{self.base_url}/scan",
            files={"image": ("table.png", table_png, "image/png")},
            data={"mode": "local"},
            timeout=5,
        )
        self.assertEqual(scan_resp.status_code, 200)
        self.assertEqual(scan_resp.json()["detected_type"], "moore")
        self.assertEqual(len(scan_resp.json()["transitions"]), 2)


class TestBrowserE2EWorkflows(LiveServerTestCase):
    """Interactive headless browser E2E suite (skips cleanly if local WebDriver is mismatched offline)."""

    driver: Any = None

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        driver, diagnostics = _try_launch_webdriver()
        if driver is None:
            raise unittest.SkipTest(
                "Headless WebDriver unavailable in this environment; skipping browser E2E. "
                f"Diagnostics: {' | '.join(diagnostics)}"
            )
        cls.driver = driver
        cls.driver.implicitly_wait(3)

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.driver is not None:
            try:
                cls.driver.quit()
            except Exception:
                pass
        super().tearDownClass()

    def setUp(self) -> None:
        self.driver.get(self.base_url)

    def test_back_navigation_preserves_edits_and_toggles(self) -> None:
        from selenium.webdriver.common.by import By

        # Step 1: configure N=3 Mealy -> proceed to Step 2
        num_input = self.driver.find_element(By.ID, "numStates")
        num_input.clear()
        num_input.send_keys("3")
        self.driver.find_element(By.ID, "step1NextBtn").click()

        # Edit row 0 state and out0
        state0 = self.driver.find_element(
            By.CSS_SELECTOR, 'tr[data-row-index="0"] input[data-field="state"]'
        )
        state0.clear()
        state0.send_keys("Q0")
        out0 = self.driver.find_element(
            By.CSS_SELECTOR, 'tr[data-row-index="0"] input[data-field="out0"]'
        )
        out0.clear()
        out0.send_keys("1")

        # Go back to Step 1, keep N=3 and toggle to Moore, proceed to Step 2
        self.driver.find_element(By.ID, "backToStep1Btn").click()
        self.driver.find_element(By.CSS_SELECTOR, '#machineType option[value="moore"]').click()
        self.driver.find_element(By.ID, "step1NextBtn").click()

        # Verify edited row 0 state and out0 preserved while out1 is hidden
        state0_after = self.driver.find_element(
            By.CSS_SELECTOR, 'tr[data-row-index="0"] input[data-field="state"]'
        )
        out0_after = self.driver.find_element(
            By.CSS_SELECTOR, 'tr[data-row-index="0"] input[data-field="out0"]'
        )
        self.assertEqual(state0_after.get_attribute("value"), "Q0")
        self.assertEqual(out0_after.get_attribute("value"), "1")
        self.assertIn(
            "hidden-col",
            self.driver.find_element(By.ID, "out1Header").get_attribute("class"),
        )

    def test_validation_banner_and_preset_minimization_with_pass_slider(self) -> None:
        from selenium.webdriver.common.by import By

        # Load 7-state Mealy textbook preset
        self.driver.find_element(
            By.CSS_SELECTOR, '[data-preset-id="mealy_textbook"]'
        ).click()

        # Enter an invalid next0 -> expect inline #inputError (never alert)
        next0_row0 = self.driver.find_element(
            By.CSS_SELECTOR, 'tr[data-row-index="0"] input[data-field="next0"]'
        )
        orig_val = next0_row0.get_attribute("value")
        next0_row0.clear()
        next0_row0.send_keys("NO_SUCH_STATE")
        self.driver.find_element(By.ID, "minimizeBtn").click()

        err_box = self.driver.find_element(By.ID, "inputError")
        self.assertNotIn("hidden", err_box.get_attribute("class"))
        self.assertIn("NO_SUCH_STATE", err_box.text)

        # Fix value and minimize
        next0_row0.clear()
        next0_row0.send_keys(orig_val)
        self.driver.find_element(By.ID, "minimizeBtn").click()

        # Wait briefly for Step 3 visibility
        for _ in range(30):
            if "hidden" not in self.driver.find_element(By.ID, "step3").get_attribute("class"):
                break
            time.sleep(0.1)

        self.assertNotIn(
            "hidden", self.driver.find_element(By.ID, "step3").get_attribute("class")
        )
        partitions_text = self.driver.find_element(By.ID, "partitionsContainer").text
        self.assertIn("{a, d}", partitions_text)
        self.assertIn("{c, e}", partitions_text)

        min_rows = self.driver.find_elements(By.CSS_SELECTOR, "#minimizedTableWrap tbody tr")
        self.assertEqual(len(min_rows), 5)

        # Verify pass slider & Prev button work
        prev_btn = self.driver.find_element(By.ID, "prevPassBtn")
        if prev_btn.is_enabled():
            prev_btn.click()
            self.assertIn("Pass", self.driver.find_element(By.ID, "passLabel").text)

    def test_n_equals_1_preset_locks_pass_slider(self) -> None:
        from selenium.webdriver.common.by import By

        self.driver.find_element(
            By.CSS_SELECTOR, '[data-preset-id="minimal_single"]'
        ).click()
        self.driver.find_element(By.ID, "minimizeBtn").click()

        for _ in range(30):
            if "hidden" not in self.driver.find_element(By.ID, "step3").get_attribute("class"):
                break
            time.sleep(0.1)

        slider = self.driver.find_element(By.ID, "passSlider")
        self.assertFalse(slider.is_enabled())
        self.assertEqual(slider.get_attribute("value"), "0")

    def test_digit_pad_upload_and_ai_table_scan(self) -> None:
        from selenium.webdriver.common.by import By

        self.driver.find_element(By.ID, "step1NextBtn").click()

        with tempfile.TemporaryDirectory() as tmpdir:
            digit_path = Path(tmpdir) / "digit1.png"
            digit_path.write_bytes(_render_digit_png_bytes("1"))
            blank_path = Path(tmpdir) / "blank.png"
            blank_path.write_bytes(_render_blank_png_bytes())
            table_path = Path(tmpdir) / "table.png"
            table_path.write_bytes(
                _render_grid_table_png_bytes(
                    headers=["State", "N0", "N1", "Out"],
                    rows=[["0", "1", "0", "0"], ["1", "1", "0", "1"]],
                )
            )

            # Open digit pad on row 0 out0
            self.driver.find_element(
                By.CSS_SELECTOR, 'tr[data-row-index="0"] .cell-digit-btn'
            ).click()
            self.driver.find_element(By.ID, "digitTabUpload").click()
            self.driver.find_element(By.ID, "digitFileInput").send_keys(str(blank_path))
            self.driver.find_element(By.ID, "digitRecognizeBtn").click()

            for _ in range(30):
                cls_attr = self.driver.find_element(By.ID, "digitErrorMsg").get_attribute("class")
                if "hidden" not in cls_attr:
                    break
                time.sleep(0.1)
            self.assertNotIn(
                "hidden", self.driver.find_element(By.ID, "digitErrorMsg").get_attribute("class")
            )

            # Upload valid digit "1" and insert
            self.driver.find_element(By.ID, "digitFileInput").send_keys(str(digit_path))
            self.driver.find_element(By.ID, "digitRecognizeInsertBtn").click()

            for _ in range(30):
                if "hidden" in self.driver.find_element(By.ID, "digitModalBackdrop").get_attribute("class"):
                    break
                time.sleep(0.1)
            self.assertIn(
                "hidden", self.driver.find_element(By.ID, "digitModalBackdrop").get_attribute("class")
            )

            # AI Table Scan in Local mode
            self.driver.find_element(
                By.CSS_SELECTOR, '#scanModeSelect option[value="local"]'
            ).click()
            self.driver.find_element(By.ID, "imageInput").send_keys(str(table_path))
            self.driver.find_element(By.ID, "scanBtn").click()

            for _ in range(40):
                status_text = self.driver.find_element(By.ID, "scanStatus").text
                if "Scan complete" in status_text:
                    break
                time.sleep(0.1)
            self.assertIn("Scan complete", self.driver.find_element(By.ID, "scanStatus").text)
            rows = self.driver.find_elements(By.CSS_SELECTOR, "#fsmInputBody tr")
            self.assertEqual(len(rows), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
