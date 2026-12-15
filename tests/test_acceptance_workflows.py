"""Black-box acceptance and regression workflow tests (HTTP E2E + Node.js UI DOM integration)."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import threading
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


_NODE_UI_HARNESS = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
const baseUrl = cfg.baseUrl;
const jsDir = cfg.jsDir;
const jsFiles = cfg.jsFiles;
const digit1B64 = cfg.digit1B64;
const blankB64 = cfg.blankB64;
const tableB64 = cfg.tableB64;

function makeClassList(el) {
    const set = new Set();
    const syncFromStr = (str) => {
        set.clear();
        String(str || "").split(/\s+/).filter(Boolean).forEach((c) => set.add(c));
    };
    return {
        _syncFromStr: syncFromStr,
        add(...cls) { cls.forEach((c) => c && set.add(c)); },
        remove(...cls) { cls.forEach((c) => set.delete(c)); },
        toggle(c, force) {
            if (force === undefined) {
                if (set.has(c)) { set.delete(c); return false; }
                set.add(c); return true;
            }
            if (force) { set.add(c); return true; }
            set.delete(c); return false;
        },
        contains(c) { return set.has(c); },
        toString() { return Array.from(set).join(" "); }
    };
}

class FakeElement {
    constructor(tagName, id) {
        this.tagName = String(tagName || "div").toUpperCase();
        this.id = id || "";
        this.children = [];
        this.parentNode = null;
        this.attributes = {};
        this.listeners = {};
        this.style = {};
        this.classList = makeClassList(this);
        this.value = "";
        this.checked = false;
        this.disabled = false;
        this.textContent = "";
        this.src = "";
        this.href = "";
        this.download = "";
        this.type = "";
        this.files = [];
        this.width = 220;
        this.height = 220;
        this.min = "0";
        this.max = "0";
        this._canvasBytes = Buffer.from(blankB64, "base64");
        if (id) {
            elementsById[id] = this;
        }
    }
    get firstChild() { return this.children[0] || null; }
    set className(val) { this.classList._syncFromStr(val); }
    get className() { return this.classList.toString(); }
    appendChild(child) {
        child.parentNode = this;
        this.children.push(child);
        return child;
    }
    removeChild(child) {
        const idx = this.children.indexOf(child);
        if (idx !== -1) {
            this.children.splice(idx, 1);
            child.parentNode = null;
        }
        return child;
    }
    setAttribute(k, v) {
        this.attributes[k] = String(v);
        if (k === "id") {
            this.id = String(v);
            elementsById[this.id] = this;
        }
    }
    getAttribute(k) {
        if (k === "class") return this.className;
        if (k === "value") return this.value;
        return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null;
    }
    removeAttribute(k) { delete this.attributes[k]; }
    addEventListener(type, fn) {
        if (!this.listeners[type]) this.listeners[type] = [];
        this.listeners[type].push(fn);
    }
    async dispatch(type, ev) {
        const event = Object.assign({
            type,
            target: this,
            preventDefault() {},
            stopPropagation() {}
        }, ev || {});
        const list = this.listeners[type] || [];
        for (const fn of list) {
            await fn.call(this, event);
        }
    }
    click() {
        if (this.disabled) return Promise.resolve();
        if (this.tagName === "A" && this.download) {
            downloadedFiles.push({
                filename: this.download,
                href: this.href,
                blob: blobsByUrl[this.href] || null
            });
        }
        return this.dispatch("click");
    }
    focus() { fakeDocument.activeElement = this; }
    getContext() {
        return {
            fillStyle: "#ffffff",
            strokeStyle: "#0f172a",
            lineWidth: 1,
            lineCap: "round",
            lineJoin: "round",
            fillRect() {},
            beginPath() {},
            arc() {},
            fill() {},
            moveTo() {},
            lineTo() {},
            stroke() {}
        };
    }
    getBoundingClientRect() { return { left: 0, top: 0, width: this.width, height: this.height }; }
    toBlob(cb, mime) {
        cb(new Blob([this._canvasBytes], { type: mime || "image/png" }));
    }
    querySelectorAll(selector) {
        const out = [];
        const walk = (node) => {
            for (const ch of node.children) {
                if (matchesSelector(ch, selector)) out.push(ch);
                walk(ch);
            }
        };
        walk(this);
        return out;
    }
    querySelector(selector) {
        return this.querySelectorAll(selector)[0] || null;
    }
}

function matchesSelector(el, selector) {
    if (selector === "*") return true;
    if (selector === ".cell-invalid") return el.classList.contains("cell-invalid");
    if (selector === "[data-preset-id]") return Object.prototype.hasOwnProperty.call(el.attributes, "data-preset-id");
    const m = selector.match(/^tr\[data-row-index="(\d+)"\]\s+input\[data-field="([^"]+)"\]$/);
    if (m) {
        if (el.tagName !== "INPUT" || el.getAttribute("data-field") !== m[2]) return false;
        let cur = el.parentNode;
        while (cur) {
            if (cur.tagName === "TR" && cur.getAttribute("data-row-index") === m[1]) return true;
            cur = cur.parentNode;
        }
        return false;
    }
    return false;
}

const elementsById = {};
const presetButtons = [];
const diagramModeButtons = [];
const exportFormatButtons = [];
const downloadedFiles = [];
const blobsByUrl = {};
let blobCounter = 0;

function makeEl(tag, id, classes, attrs) {
    const el = new FakeElement(tag, id);
    if (classes) el.className = classes;
    if (attrs) {
        for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    }
    return el;
}

const body = makeEl("body", "");
const documentElement = makeEl("html", "");
const fakeDocument = {
    readyState: "complete",
    documentElement,
    body,
    activeElement: null,
    listeners: {},
    createElement(tag) { return new FakeElement(tag, ""); },
    createElementNS(_ns, tag) { return new FakeElement(tag, ""); },
    getElementById(id) { return elementsById[id] || null; },
    querySelectorAll(sel) {
        if (sel === "[data-preset-id]") return presetButtons;
        if (sel === "[data-diagram-mode]") return diagramModeButtons;
        if (sel === "[data-export-format]") return exportFormatButtons;
        return body.querySelectorAll(sel);
    },
    addEventListener(type, fn) {
        if (!this.listeners[type]) this.listeners[type] = [];
        this.listeners[type].push(fn);
    }
};

// Build required DOM elements matching templates/index.html IDs
[
    ["span", "stepperIndicator", "stepper-indicator"],
    ["button", "stepNav1", "step-btn active"],
    ["button", "stepNav2", "step-btn"],
    ["button", "stepNav3", "step-btn"],
    ["section", "step1", "card step-panel"],
    ["section", "step2", "card step-panel hidden"],
    ["section", "step3", "card step-panel hidden"],
    ["div", "healthBadge", "health-badge"],
    ["button", "themeToggleBtn", "btn-icon-theme"],
    ["select", "machineType", ""],
    ["input", "numStates", ""],
    ["input", "inputSymbolsStep1", ""],
    ["select", "initialStateStep1", ""],
    ["input", "pruneUnreachableStep1", ""],
    ["div", "step1Error", "alert-error hidden"],
    ["button", "step1NextBtn", "btn"],
    ["span", "step2MachineBadge", ""],
    ["span", "rowCountBadge", ""],
    ["select", "initialStateStep2", ""],
    ["input", "inputSymbolsStep2", ""],
    ["input", "pruneUnreachableStep2", ""],
    ["button", "undoBtn", "btn-icon-tool"],
    ["button", "redoBtn", "btn-icon-tool"],
    ["button", "addRowBtn", ""],
    ["button", "backToStep1Btn", ""],
    ["button", "resetBtn", ""],
    ["button", "minimizeBtn", ""],
    ["span", "minimizeSpinner", "spinner hidden"],
    ["div", "inputError", "alert-error hidden"],
    ["tr", "fsmInputHeadRow", ""],
    ["tbody", "fsmInputBody", ""],
    ["th", "out0Header", ""],
    ["th", "out1Header", ""],
    ["div", "scanDropZone", ""],
    ["input", "imageInput", ""],
    ["img", "scanPreview", "hidden"],
    ["select", "scanModeSelect", ""],
    ["button", "scanBtn", ""],
    ["div", "scanStatus", ""],
    ["div", "kpiStrip", ""],
    ["div", "reachabilityBanner", "alert-warning hidden"],
    ["div", "partitionsContainer", ""],
    ["div", "stateDiagramContainer", "diagram-grid diagram-grid-compare"],
    ["input", "simInput", "sim-input"],
    ["button", "simStepBtn", "btn"],
    ["button", "simPlayBtn", "btn"],
    ["button", "simResetBtn", "btn"],
    ["div", "simError", "alert-error hidden"],
    ["div", "simTraceBox", "sim-trace-box hidden"],
    ["button", "exportSvgBtn", ""],
    ["input", "passSlider", ""],
    ["button", "prevPassBtn", ""],
    ["button", "nextPassBtn", ""],
    ["span", "passLabel", ""],
    ["input", "viewAllPassesToggle", ""],
    ["div", "implicationViewer", ""],
    ["div", "minimizedTableWrap", ""],
    ["button", "exportJsonBtn", ""],
    ["button", "exportCsvBtn", ""],
    ["button", "exportMoreBtn", ""],
    ["div", "exportMenu", "dropdown-menu hidden"],
    ["div", "exportModalBackdrop", "modal-backdrop hidden"],
    ["h2", "exportModalTitle", "modal-title"],
    ["button", "exportModalClose", "btn-icon-close"],
    ["code", "exportPreviewCode", ""],
    ["button", "exportCopyBtn", ""],
    ["button", "exportDownloadBtn", ""],
    ["button", "backToStep2Btn", ""],
    ["button", "startOverBtn", ""],
    ["div", "digitModalBackdrop", "modal-backdrop hidden"],
    ["button", "digitModalClose", ""],
    ["p", "digitTargetLabel", ""],
    ["button", "digitTabDraw", "tab-btn active"],
    ["button", "digitTabUpload", "tab-btn"],
    ["div", "digitDrawPanel", "tab-panel"],
    ["div", "digitUploadPanel", "tab-panel hidden"],
    ["canvas", "digitCanvas", ""],
    ["button", "digitClearBtn", ""],
    ["input", "digitFileInput", ""],
    ["img", "digitUploadPreview", "hidden"],
    ["input", "digitBinaryOnly", ""],
    ["input", "digitAllowMulti", ""],
    ["button", "digitRecognizeBtn", ""],
    ["button", "digitRecognizeInsertBtn", ""],
    ["button", "digitInsertBtn", ""],
    ["div", "digitErrorMsg", "alert-error hidden"],
    ["div", "digitResultBox", "hidden"],
    ["strong", "digitResultValue", ""],
    ["span", "digitConfidenceValue", ""],
    ["div", "digitConfidenceBar", ""],
    ["p", "digitResultWarnings", ""],
    ["div", "digitCandidates", "candidates-row hidden"]
].forEach(([tag, id, cls]) => makeEl(tag, id, cls));

elementsById.machineType.value = "mealy";
elementsById.numStates.value = "4";
elementsById.inputSymbolsStep1.value = "0, 1";
elementsById.inputSymbolsStep2.value = "0, 1";
elementsById.scanModeSelect.value = "auto";
elementsById.digitAllowMulti.checked = true;
elementsById.stepNav3.disabled = true;

for (const pid of ["mealy_textbook", "moore_sequence", "unreachable_example", "minimal_single"]) {
    presetButtons.push(makeEl("button", "", "preset-card", { "data-preset-id": pid }));
}
for (const dm of ["compare", "original", "minimized"]) {
    diagramModeButtons.push(makeEl("button", "", dm === "compare" ? "seg-btn active" : "seg-btn", { "data-diagram-mode": dm }));
}
for (const fmt of ["verilog", "markdown", "latex"]) {
    exportFormatButtons.push(makeEl("button", "", "dropdown-item", { "data-export-format": fmt }));
}

const memStorage = {};
const fakeLocalStorage = {
    getItem(k) { return Object.prototype.hasOwnProperty.call(memStorage, k) ? memStorage[k] : null; },
    setItem(k, v) { memStorage[k] = String(v); },
    removeItem(k) { delete memStorage[k]; }
};

let alertCalled = false;
class FakeFileReader {
    readAsDataURL() {
        if (typeof this.onload === "function") {
            this.onload({ target: { result: "data:image/png;base64," } });
        }
    }
}

const sandbox = {
    document: fakeDocument,
    localStorage: fakeLocalStorage,
    fetch: (url, opts) => global.fetch(url.startsWith("/") ? baseUrl + url : url, opts),
    FormData: global.FormData,
    Blob: global.Blob,
    FileReader: FakeFileReader,
    URL: {
        createObjectURL(blob) {
            const url = "blob:test/" + (++blobCounter);
            blobsByUrl[url] = blob;
            return url;
        },
        revokeObjectURL() {}
    },
    alert() { alertCalled = true; },
    console,
    setTimeout,
    clearTimeout
};
sandbox.window = sandbox;
vm.createContext(sandbox);

for (const f of jsFiles) {
    const code = fs.readFileSync(path.join(jsDir, f), "utf8");
    vm.runInContext(code, sandbox, { filename: f });
}

const flush = () => new Promise((r) => setTimeout(r, 60));

(async () => {
    const FSMApp = sandbox.FSMApp;
    assert(FSMApp && FSMApp.state && FSMApp.main, "FSMApp namespace must bootstrap");
    await flush();

    // 1. Health badge populated from live GET /health (concise visual label + full accessible label)
    assert(elementsById.healthBadge.classList.contains("badge-ready"), "Health badge must have badge-ready class");
    assert.strictEqual(elementsById.healthBadge.textContent, "AI", "Health badge must render concise 'AI' label");
    assert((elementsById.healthBadge.getAttribute("aria-label") || "").includes("Local AI ready"), "Health badge aria-label missing Local AI ready");

    // 2. Step 1 -> Step 2 -> edit -> Step 1 -> toggle Moore + increase N=5 -> Step 2 preserves edits
    elementsById.numStates.value = "3";
    await elementsById.step1NextBtn.click();
    assert(!elementsById.step2.classList.contains("hidden"), "Step 2 should be visible");
    const row0State = elementsById.fsmInputBody.querySelector('tr[data-row-index="0"] input[data-field="state"]');
    row0State.value = "Q_CUSTOM";
    await row0State.dispatch("input");
    const row0Out0 = elementsById.fsmInputBody.querySelector('tr[data-row-index="0"] input[data-field="out0"]');
    row0Out0.value = "1";
    await row0Out0.dispatch("input");

    await elementsById.backToStep1Btn.click();
    elementsById.machineType.value = "moore";
    elementsById.numStates.value = "5";
    await elementsById.step1NextBtn.click();
    assert.strictEqual(FSMApp.state.store.rows.length, 5);
    assert.strictEqual(FSMApp.state.store.rows[0].state, "Q_CUSTOM");
    assert.strictEqual(FSMApp.state.store.rows[0].out0, "1");
    assert(elementsById.out1Header.classList.contains("hidden-col"), "Moore mode must hide out1 column");

    // 3. XSS safety check on state name rendering in Step 3 (via real DOM input events)
    await elementsById.backToStep1Btn.click();
    elementsById.machineType.value = "moore";
    elementsById.numStates.value = "1";
    await elementsById.step1NextBtn.click();
    const xssName = "<img src=x onerror=alert(1)>";
    for (const [field, val] of [["state", xssName], ["next0", xssName], ["next1", xssName], ["out0", "0"]]) {
        const inp = elementsById.fsmInputBody.querySelector('tr[data-row-index="0"] input[data-field="' + field + '"]');
        inp.value = val;
        await inp.dispatch("input");
    }
    await elementsById.minimizeBtn.click();
    await flush();
    assert(!elementsById.step3.classList.contains("hidden"), "Step 3 should render for XSS test");
    const minTableText = elementsById.minimizedTableWrap.querySelectorAll("*").map((e) => e.textContent).join(" ");
    assert(minTableText.includes(xssName), "State name must be preserved safely via textContent");

    // 4. Preset minimal_single (N=1) locks passSlider at 0
    await presetButtons.find((b) => b.getAttribute("data-preset-id") === "minimal_single").click();
    await elementsById.minimizeBtn.click();
    await flush();
    assert.strictEqual(elementsById.passSlider.disabled, true, "N=1 must disable passSlider");
    assert.strictEqual(elementsById.passSlider.value, "0");

    // 5. Preset mealy_textbook -> invalid next state triggers #inputError -> fix -> minimize -> pass slider -> export CSV & JSON
    await presetButtons.find((b) => b.getAttribute("data-preset-id") === "mealy_textbook").click();
    const row0Next0 = elementsById.fsmInputBody.querySelector('tr[data-row-index="0"] input[data-field="next0"]');
    row0Next0.value = "BAD_STATE";
    await row0Next0.dispatch("input");
    await elementsById.minimizeBtn.click();
    assert(!elementsById.inputError.classList.contains("hidden"), "Invalid next state must show #inputError");
    assert(elementsById.inputError.textContent.includes("BAD_STATE"));
    assert.strictEqual(alertCalled, false, "alert() must never be called");

    row0Next0.value = "b";
    await row0Next0.dispatch("input");
    await elementsById.minimizeBtn.click();
    await flush();
    assert(!elementsById.step3.classList.contains("hidden"), "Step 3 must be visible after valid minimization");
    assert.strictEqual(FSMApp.state.store.lastResult.stats.minimized_count, 5);
    assert(elementsById.passSlider.disabled === false && Number(elementsById.passSlider.max) >= 1, "Multi-pass slider must be enabled");
    await elementsById.prevPassBtn.click();
    assert(elementsById.passLabel.textContent.includes("Pass "), "Prev pass button must update passLabel");
    elementsById.viewAllPassesToggle.checked = true;
    await elementsById.viewAllPassesToggle.dispatch("change");
    assert(elementsById.passLabel.textContent.includes("All passes"), "View All toggle must update passLabel");

    // Exports (CSV, JSON, and standalone SVG compare/minimized diagrams)
    await elementsById.exportCsvBtn.click();
    await elementsById.exportJsonBtn.click();
    await elementsById.exportSvgBtn.click();
    const csvExport = downloadedFiles.find((d) => d.filename === "minimized_fsm.csv");
    const jsonExport = downloadedFiles.find((d) => d.filename === "minimized_fsm.json");
    const svgCompareExport = downloadedFiles.find((d) => d.filename === "fsm_compare.svg");
    assert(csvExport && csvExport.blob, "CSV export must trigger download");
    assert(jsonExport && jsonExport.blob, "JSON export must trigger download");
    assert(svgCompareExport && svgCompareExport.blob, "Compare SVG export must trigger download");
    const svgCompareText = await svgCompareExport.blob.text();
    assert(svgCompareText.includes("<svg") && svgCompareText.includes("Original (7)") && svgCompareText.includes("Minimized (5)"), "Compare SVG must include both diagrams");

    // Toggle diagram mode to Minimized and confirm directional transition + SVG export
    await diagramModeButtons.find((b) => b.getAttribute("data-diagram-mode") === "minimized").click();
    await elementsById.exportSvgBtn.click();
    const svgMinExport = downloadedFiles.find((d) => d.filename === "fsm_minimized.svg");
    assert(svgMinExport && svgMinExport.blob, "Minimized SVG export must trigger download");
    assert.strictEqual(elementsById.stateDiagramContainer.classList.contains("diagram-grid-single"), true, "Single diagram mode must apply single grid class");

    // Input Sequence Simulator verifies equivalence on 7-state Mealy
    const simRes = FSMApp.simulator.simulateAll("010110");
    assert.strictEqual(simRes.ok, true, "Simulator must parse binary sequence");
    assert.strictEqual(simRes.match, true, "Original and minimized Mealy FSM outputs must match");
    assert.strictEqual(simRes.origTrace.length, 6);
    assert(!elementsById.simTraceBox.classList.contains("hidden"), "Simulator trace box must display");

    // Advanced exports (Verilog-2001, Markdown, LaTeX)
    await exportFormatButtons.find((b) => b.getAttribute("data-export-format") === "verilog").click();
    assert(!elementsById.exportModalBackdrop.classList.contains("hidden"), "Export modal must open for Verilog");
    assert(elementsById.exportPreviewCode.textContent.includes("module minimized_fsm"), "Verilog preview must contain module header");
    await elementsById.exportDownloadBtn.click();
    const verilogExport = downloadedFiles.find((d) => d.filename === "minimized_fsm.v");
    assert(verilogExport && verilogExport.blob, "Verilog export must trigger download");

    const mdText = FSMApp.exporters.buildMarkdown(FSMApp.state.store.lastResult);
    assert(mdText.includes("| State | Next (X=0) |"), "Markdown table export must include header");
    const texText = FSMApp.exporters.buildLatex(FSMApp.state.store.lastResult);
    assert(texText.includes("\\begin{tabular}"), "LaTeX table export must include tabular env");

    // Dark Mode toggle + persistence
    await elementsById.themeToggleBtn.click();
    assert.strictEqual(documentElement.getAttribute("data-theme"), "dark", "Theme toggle must activate dark mode");
    assert.strictEqual(fakeLocalStorage.getItem("fsm_minimizer_theme_v1"), "dark", "Theme must persist to localStorage");

    // Undo / Redo + TSV paste + localStorage draft persistence
    assert(fakeLocalStorage.getItem("fsm_minimizer_draft_v1") !== null, "Draft must auto-save to localStorage");
    FSMApp.tableEditor.setCellValue(0, "out0", "1");
    assert.strictEqual(FSMApp.state.store.rows[0].out0, "1");
    assert.strictEqual(FSMApp.state.undo(), true, "Undo must revert cell change");
    assert.strictEqual(FSMApp.state.store.rows[0].out0, "0");
    assert.strictEqual(FSMApp.state.redo(), true, "Redo must reapply cell change");
    assert.strictEqual(FSMApp.state.store.rows[0].out0, "1");

    // Multi-cell TSV paste expands table cleanly
    const tsvMatrix = FSMApp.tableEditor.parseTabularPaste("sA\tsB\tsA\t0\t1\nsB\tsA\tsB\t1\t0");
    assert.strictEqual(tsvMatrix.length, 2);
    FSMApp.tableEditor.applyTabularPaste(0, 0, tsvMatrix);
    assert.strictEqual(FSMApp.state.store.rows[0].state, "sA");
    assert.strictEqual(FSMApp.state.store.rows[1].out0, "1");

    // Custom 3-symbol alphabet (0,1,2) end-to-end minimization + simulation
    await elementsById.backToStep1Btn.click();
    elementsById.machineType.value = "mealy";
    elementsById.numStates.value = "2";
    elementsById.inputSymbolsStep1.value = "0, 1, 2";
    await elementsById.step1NextBtn.click();
    assert.deepStrictEqual(Array.from(FSMApp.state.store.inputSymbols), ["0", "1", "2"]);
    FSMApp.tableEditor.setCellValue(0, "state", "p");
    FSMApp.tableEditor.setCellValue(1, "state", "q");
    for (const sym of ["0", "1", "2"]) {
        FSMApp.tableEditor.setCellValue(0, "next:" + sym, "q");
        FSMApp.tableEditor.setCellValue(1, "next:" + sym, "p");
        FSMApp.tableEditor.setCellValue(0, "out:" + sym, sym === "2" ? "1" : "0");
        FSMApp.tableEditor.setCellValue(1, "out:" + sym, sym === "2" ? "1" : "0");
    }
    await elementsById.minimizeBtn.click();
    await flush();
    assert.strictEqual(FSMApp.state.store.lastResult.stats.minimized_count, 1, "3-symbol equivalent states must minimize to 1");
    const sim3 = FSMApp.simulator.simulateAll("01201");
    assert(sim3.ok && sim3.match, "3-symbol simulation must match");

    // Re-load textbook Mealy before final digit/scan workflow
    await presetButtons.find((b) => b.getAttribute("data-preset-id") === "mealy_textbook").click();
    await elementsById.minimizeBtn.click();
    await flush();
    const csvText = await csvExport.blob.text();
    const jsonText = await jsonExport.blob.text();
    assert(csvText.includes("State,Next(X=0),Next(X=1),Output(X=0),Output(X=1)"), "CSV headers must match Mealy export");
    assert.strictEqual(JSON.parse(jsonText).stats.minimized_count, 5);

    // 6. Digit Input Assistant (blank 422 error -> valid digit "1" insert) + AI Table Scan (local mode) -> minimize
    await elementsById.backToStep2Btn.click();
    assert(elementsById.step2.classList.contains("enter-prev"), "Back navigation from Step 3 to Step 2 must apply enter-prev");
    const firstDigitBtn = elementsById.fsmInputBody.querySelectorAll("*").find((e) => e.classList.contains("cell-digit-btn"));
    await firstDigitBtn.click();
    assert(!elementsById.digitModalBackdrop.classList.contains("hidden"), "Digit modal must open");

    // Blank canvas should reject with 422 inline modal error
    elementsById.digitCanvas._canvasBytes = Buffer.from(blankB64, "base64");
    await elementsById.digitRecognizeBtn.click();
    await flush();
    assert(!elementsById.digitErrorMsg.classList.contains("hidden"), "Blank digit must show modal error");

    // Upload valid digit "1" via upload tab and insert into row 0 state
    await elementsById.digitTabUpload.click();
    const digitFile = new Blob([Buffer.from(digit1B64, "base64")], { type: "image/png" });
    digitFile.name = "digit1.png";
    elementsById.digitFileInput.files = [digitFile];
    await elementsById.digitFileInput.dispatch("change");
    await elementsById.digitRecognizeInsertBtn.click();
    await flush();
    assert(elementsById.digitModalBackdrop.classList.contains("hidden"), "Modal must close after Recognize & Insert");
    assert.strictEqual(FSMApp.state.store.rows[0].state, "1", "Recognized digit '1' must be inserted into target cell");

    // AI Table Scan (local mode) populates 3-state Mealy table and minimizes cleanly
    elementsById.scanModeSelect.value = "local";
    const tableFile = new Blob([Buffer.from(tableB64, "base64")], { type: "image/png" });
    tableFile.name = "table.png";
    elementsById.imageInput.files = [tableFile];
    await elementsById.imageInput.dispatch("change");
    await elementsById.scanBtn.click();
    await flush();
    assert(elementsById.scanStatus.textContent.includes("Scan complete"), "Scan status must report completion");
    assert.strictEqual(FSMApp.state.store.rows.length, 3, "Scanned table must populate 3 rows");
    await elementsById.minimizeBtn.click();
    await flush();
    assert.strictEqual(FSMApp.state.store.lastResult.stats.minimized_count, 2, "Scanned 3-state table with equivalent states 0 & 1 should minimize to 2");

    console.log(JSON.stringify({ ok: true, exports: downloadedFiles.length, alertCalled }));
})().catch((err) => {
    console.error(err);
    process.exit(1);
});
"""


class TestBlackBoxAcceptanceWorkflows(unittest.TestCase):
    """Zero-skip black-box acceptance tests across HTTP workflows and live Node.js UI DOM integration."""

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
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.server is not None:
            cls.server.shutdown()
            cls.server.server_close()
        if cls.server_thread is not None:
            cls.server_thread.join(timeout=3.0)

    def test_end_to_end_http_table_scan_digit_edit_minimize_workflow(self) -> None:
        # 1. Scan a 3-state Moore table where states 0 and 1 are equivalent
        table_png = _render_grid_table_png_bytes(
            headers=["State", "N0", "N1", "Out"],
            rows=[
                ["0", "1", "2", "0"],
                ["1", "0", "2", "0"],
                ["2", "2", "2", "1"],
            ],
        )
        scan_resp = requests.post(
            f"{self.base_url}/scan",
            files={"image": ("moore.png", table_png, "image/png")},
            data={"mode": "local"},
            timeout=5,
        )
        self.assertEqual(scan_resp.status_code, 200)
        scan_data = scan_resp.json()
        self.assertEqual(scan_data["detected_type"], "moore")
        self.assertEqual(len(scan_data["transitions"]), 3)

        # 2. Recognize a binary digit cell image and patch a transition field
        digit_1_png = _render_digit_png_bytes("1")
        digit_resp = requests.post(
            f"{self.base_url}/api/recognize-digit",
            files={"image": ("cell.png", digit_1_png, "image/png")},
            data={"allowed_digits": "0,1", "allow_multi": "false"},
            timeout=5,
        )
        self.assertEqual(digit_resp.status_code, 200)
        recognized = digit_resp.json()["digit"]
        self.assertEqual(recognized, "1")

        # Non-digit/out-of-range digit rejected explicitly without silent fallback
        digit_5_png = _render_digit_png_bytes("5")
        bad_digit_resp = requests.post(
            f"{self.base_url}/api/recognize-digit",
            files={"image": ("five.png", digit_5_png, "image/png")},
            data={"allowed_digits": "0,1", "allow_multi": "false"},
            timeout=5,
        )
        self.assertEqual(bad_digit_resp.status_code, 422)
        self.assertFalse(bad_digit_resp.json()["is_digit"])

        # 3. Run minimization on the scanned + digit-updated transitions
        transitions = scan_data["transitions"]
        transitions[0]["next0"] = recognized
        min_resp = requests.post(
            f"{self.base_url}/api/minimize",
            json={"machine_type": scan_data["detected_type"], "transitions": transitions},
            timeout=5,
        )
        self.assertEqual(min_resp.status_code, 200)
        result = min_resp.json()
        self.assertEqual(result["equivalence_classes"], [["0", "1"], ["2"]])
        self.assertEqual(result["stats"]["minimized_count"], 2)

    def test_nodejs_modular_ui_workflows_against_live_server(self) -> None:
        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin, "Node.js is required for JS UI integration tests")

        import base64

        digit1_b64 = base64.b64encode(_render_digit_png_bytes("1")).decode("ascii")
        blank_b64 = base64.b64encode(_render_blank_png_bytes()).decode("ascii")
        table_b64 = base64.b64encode(
            _render_grid_table_png_bytes(
                headers=["State", "N0", "N1", "Out0", "Out1"],
                rows=[
                    ["0", "1", "2", "0", "1"],
                    ["1", "0", "2", "0", "1"],
                    ["2", "2", "2", "1", "0"],
                ],
            )
        ).decode("ascii")

        payload = json.dumps(
            {
                "baseUrl": self.base_url,
                "jsDir": str(REPO_ROOT / "static" / "js"),
                "jsFiles": JS_LOAD_ORDER,
                "digit1B64": digit1_b64,
                "blankB64": blank_b64,
                "tableB64": table_b64,
            }
        )

        proc = subprocess.run(
            [node_bin, "-e", _NODE_UI_HARNESS],
            input=payload,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(
            proc.returncode,
            0,
            msg=f"Node UI acceptance harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["exports"], 5)
        self.assertFalse(summary["alertCalled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
