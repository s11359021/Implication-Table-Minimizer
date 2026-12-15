# AI Image-to-Digit Recognition & Table Input Evaluation

## 1. Executive Summary

This document audits the original image-to-FSM-table pipeline in `app.py`, evaluates candidate pre-trained OCR engines, cloud Vision-Language Models (VLMs), and lightweight trainable classifiers, reports empirical benchmarks from `scripts/evaluate_digit_pipeline.py`, and documents the chosen **Hybrid Local Pure-NumPy 11-Class MLP + Deterministic Segmentation + Lazy Gemini VLM** architecture.

---

## 2. Audit of Original `/scan` Implementation (`app.py`)

Review of the original `app.py` (lines 24 and 34–83) identified six critical reliability, correctness, and architectural defects:

1. **Module Import-Time Crash (`app.py:24`)**: `client = genai.Client()` executed unconditionally at import time. Starting the server, running WSGI workers, or importing the app in tests without `GEMINI_API_KEY` / `GOOGLE_API_KEY` crashed the process immediately before any route could be served.
2. **Invalid Hardcoded Model (`app.py:63`)**: `client.models.generate_content(model="gemini-3.5-flash", ...)` targeted a non-existent model ID (`gemini-3.5-flash`), guaranteeing upstream API failure on `/scan`.
3. **Fragile Response Parsing & Unvalidated JSON (`app.py:67–76`)**: Markdown stripping used fixed slicing (`text[7:-3]` / `text[3:-3]`), corrupting responses with leading prose, trailing whitespace, uppercase ```` ```JSON ```` fences, or un-fenced JSON. Parsed output was returned verbatim via `jsonify(data)` with zero schema validation on `detected_type`, `transitions`, or required fields (`state`, `next0`, `next1`, `out0`, `out1`).
4. **No Input or Stream Validation (`app.py:39–42`)**: `Image.open(file.stream)` lacked empty-payload checks, upload size caps (`413`), dimension bounds, corrupt-image error mapping (`400`), and RGBA/LA/P white-background compositing.
5. **Opaque HTTP 500 Error Masking (`app.py:79–82`)**: All failures (client bad images, upstream API errors, timeouts, malformed model output) were caught into a bare `except Exception` returning HTTP `500` with raw `str(e)`, making client recovery and UI feedback unreliable.
6. **Zero Offline Capability, Timeout Control, or Non-Digit Rejection**: Every digit or table input required cloud network access (1,000–4,000+ ms latency, external billing/quota dependency), had no request timeout, and provided no confidence score, Shannon entropy guard, or explicit rejection of non-digit inputs (blank canvases, noise, letters, geometric shapes).

---

## 3. Comparative Evaluation of Candidate Approaches

The table below compares candidate architectures across accuracy, CPU latency, deployment footprint, offline viability, training/maintenance overhead, and explicit non-digit rejection support, constrained by the project's runtime dependency budget (`flask`, `pillow`, `numpy`, `google-genai`, zero heavy native ML/OCR binaries required).

| Candidate Approach | Accuracy (Printed / Handwritten) | Inference Latency (CPU ms) | Deployment Footprint | Offline Capability | Training & Maintenance Effort | Non-Digit Rejection Support |
|---|---|---|---|---|---|---|
| **Original Cloud VLM (`gemini-3.5-flash`)** | N/A (broken model ID) | N/A (fails upstream) | ~5 MB (`google-genai`) | No (cloud-only) | Low (prompt only), breaks on SDK/model drift | None (unvalidated raw JSON) |
| **Fixed Cloud VLM (`gemini-2.5-flash`, lazy + schema-checked)** | Very High (~97–99% arbitrary tables, alphabetic labels, noisy photos) | 1,200 – 4,000 ms (network + VLM) | ~5 MB (`google-genai`) | No (requires API key & network) | Low (prompt + Pydantic/JSON schema check) | Prompt + strict JSON schema validation (`422` on non-table) |
| **Tesseract OCR (`pytesseract` + native binary)** | High (~95–98% printed text), Weak (~60–75% isolated handwritten digits) | 40 – 150 ms per crop | ~30–80 MB + external OS binary (`tesseract.exe`) | Yes (once binary installed) | Medium (OS-specific binary packaging, brittle on single isolated strokes) | Weak (often hallucinates punctuation/letters on strokes) |
| **EasyOCR (`torch` + CRNN)** | High (~96–98% printed, ~85–92% handwritten) | 120 – 450 ms (CPU) | ~500–900 MB (`torch` + weights) | Yes | High (heavy PyTorch runtime & CUDA/CPU build matrix) | Low without custom post-filtering |
| **TrOCR (`transformers` VisionEncoderDecoder)** | Very High (~97–99%) | 400 – 1,500 ms (CPU) | ~1,200+ MB (`torch` + `transformers` + ViT weights) | Yes | High (heavy transformer stack, slow cold start) | Poor on single-digit OOD inputs without threshold tuning |
| **PaddleOCR (`paddlepaddle`)** | High (~96–98% printed, ~85–90% handwritten) | 80 – 250 ms (CPU) | ~350–600 MB | Yes | High (native runtime ABI issues on Windows/Python 3.13) | Moderate |
| **Scikit-learn HOG + SVM** | High (~97–99% printed, ~92–96% stroke digits) | 3 – 10 ms | ~25–40 MB (`scikit-learn` + `scipy` + model) | Yes | Medium (requires `scikit-learn`/`scipy` install; pickle version sensitivity) | Good with calibrated probability + explicit `non_digit` class |
| **ONNX Tiny-CNN (`onnxruntime`)** | Very High (~99% printed & handwritten) | 2 – 8 ms | ~40–80 MB (`onnxruntime` + `.onnx`) | Yes | Medium (requires export pipeline + `onnxruntime` binary) | Good with explicit `non_digit` class + entropy gate |
| **Pure-NumPy 11-Class MLP (`784→128→64→11`, `digits_mlp.npz`)** | **100.0% printed, 99.5% perturbed/stroke** | **5.34 ms mean / 6.42 ms p95** | **0.40 MB weights (`400.35 KB`), 0 extra deps beyond `numpy`** | **Yes (100% offline)** | **Low (deterministic `train_digit_model.py`, pure `.npz` float32)** | **Strong (explicit class `10` + structural checks + conf `< 0.65` & entropy `> 1.4` gates)** |

---

## 4. Empirical Benchmark Results (`scripts/evaluate_digit_pipeline.py`)

Benchmarks were executed end-to-end through full PNG encoding, `validate_and_load_image`, RGBA/polarity normalization, Otsu thresholding, 8-connected component segmentation, `prepare_digit_patch` (`20×20` COM-centered in `28×28`), and `DigitClassifier` (`fsm_minimizer/vision/weights/digits_mlp.npz`) on Python 3.13 / NumPy 2.2.1 CPU:

| Evaluation Metric | Measured Result | Sample Count / Notes |
|---|---|---|
| Model Weights Footprint (`digits_mlp.npz`) | **400.35 KB** | Budget $\le 500\text{ KB}$ (`784 -> 128 -> 64 -> 11` float32) |
| Clean Printed Digit Accuracy (`0–9`) | **100.00%** | `50 / 50` across system TTF & PIL default fonts |
| Perturbed / Stroke / Inverted / Transparent Digit Accuracy | **99.50%** | `199 / 200` (rotations $\pm 12^\circ$, Gaussian noise, light-on-dark, RGBA alpha PNGs, synthetic stroke digits) |
| Multi-Digit String Accuracy (`"00"`..`"92"`) | **100.00%** | `56 / 56` left-to-right non-overlapping CCL segmentation |
| Non-Digit Rejection Rate / False-Positive Rate | **98.92% rejected (1.08% FPR)** | `92 / 93` rejected (blank white/black, solid fills, random noise, horizontal bars, `X`, `+`, `#`, printed letters `a–z`, `A–Z`, symbols) |
| Local Table Grid Scan Accuracy (Moore 4-col & Mealy 5-col) | **100.00%** | `6 / 6` tables with non-numeric header row auto-skip |
| Alphabetic State Table Rejection (`mode="local"`) | **100% Rejected (`422`)** | Advises `mode='gemini'` or manual entry cleanly |
| End-to-End CPU Inference Latency (Mean / p50 / p95) | **5.34 ms / 5.24 ms / 6.42 ms** | ~250–700× faster than cloud VLM round-trip |

---

## 5. Architectural Recommendation & Scope Boundaries

### Selected Architecture: Hybrid Local NumPy MLP + Lazy Gemini VLM

We recommend and implement a **two-tier hybrid vision pipeline** (`fsm_minimizer/vision/`):

1. **Tier 1 — Local Offline Engine (`recognize_digit` & `scan_table(..., mode="local")`)**:
   - Uses deterministic image validation (`EMPTY_IMAGE`, `IMAGE_TOO_LARGE`, `INVALID_IMAGE`), RGBA white-background compositing, border-based polarity normalization, Otsu thresholding, ink-ratio gating (`[0.005, 0.72]`), run-length 8-connected component segmentation, `prepare_digit_patch` (`28×28` COM-aligned), and the `400.35 KB` pure-NumPy 11-class MLP.
   - Enforces **zero silent guessing** via four independent defenses:
     1. Structural geometry guards (blank/solid ink ratio, flat horizontal bars, edge-to-edge divider lines, excessive component fragmentation).
     2. Explicit Class `10` (`non_digit`) trained on letters, arithmetic/logic symbols, geometric shapes, grids, and noise.
     3. Confidence floor (`< 0.65`) and Shannon entropy cap (`> 1.4` nats) raising `VisionError("LOW_CONFIDENCE", 422)`.
     4. Strict `allowed_digits` enforcement (e.g., `{0, 1}` for binary output cells) raising `VisionError("NON_DIGIT_INPUT", 422)` rather than snapping invalid digits into the subset.
   - **Explicit `mode="local"` scope**: Designed for single/multi-digit cell input (canvas draw-pad and cell crop uploads) and clean bordered/grid FSM transition tables with **numeric state IDs (`0..9+`)** and **4 columns (Moore)** or **5 columns (Mealy)**. Non-numeric alphabetic state labels (`a, b, c`, `S0`) or unbordered diagrams raise structured `422` errors advising `mode='gemini'` or manual entry.

2. **Tier 2 — Cloud VLM Scanner (`scan_table(..., mode="gemini")`)**:
   - Uses lazy `genai.Client(api_key=..., http_options=HttpOptions(timeout=...))` initialized only per request when `GEMINI_API_KEY` / `GOOGLE_API_KEY` is present (`503 MISSING_API_KEY` otherwise), targeting `gemini-2.5-flash` with `20.0s` default timeout, regex markdown fence cleanup, and strict schema validation (`422 TABLE_NOT_DETECTED` / `502 UPSTREAM_ERROR`).
   - **Explicit `mode="gemini"` scope**: Handles arbitrary table layouts, handwritten tables, and alphabetic/symbolic state names (`q0`, `IDLE`, `a..g`).

3. **Dispatch Policy (`mode="auto"`)**:
   - Selects `"gemini"` when `gemini_api_key` is configured and `"local"` otherwise, surfacing structured `VisionError` responses directly without silent fallback masking.
