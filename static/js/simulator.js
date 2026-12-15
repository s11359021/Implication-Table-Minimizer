/**
 * simulator.js — Input Sequence Simulator & Live Equivalence Verifier.
 * Runs a user-supplied input sequence simultaneously on the Original and Minimized FSMs,
 * highlights active states & edges on both SVG diagrams, and checks output equivalence.
 * Classic script attaching to window.FSMApp.simulator.
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    var dom = {};
    var sim = {
        result: null,
        originalRows: [],
        symbols: ["0", "1"],
        origInitial: "",
        minInitial: "",
        origMap: {},
        minMap: {},
        tokens: [],
        stepIndex: 0,
        origState: "",
        minState: "",
        origTrace: [],
        minTrace: [],
        lastOrigEdge: null,
        lastMinEdge: null,
        timerId: null
    };

    function init(elements) {
        dom = elements || {};

        if (dom.input) {
            dom.input.addEventListener("input", function () {
                clearError();
                stopPlay();
            });
            dom.input.addEventListener("keydown", function (ev) {
                if (ev.key === "Enter") {
                    ev.preventDefault();
                    stepForward();
                }
            });
        }
        if (dom.stepBtn) {
            dom.stepBtn.addEventListener("click", stepForward);
        }
        if (dom.playBtn) {
            dom.playBtn.addEventListener("click", togglePlay);
        }
        if (dom.resetBtn) {
            dom.resetBtn.addEventListener("click", reset);
        }
    }

    function clearError() {
        if (dom.errorBox) {
            dom.errorBox.textContent = "";
            dom.errorBox.classList.add("hidden");
        }
    }

    function showError(msg) {
        if (dom.errorBox) {
            dom.errorBox.textContent = msg;
            dom.errorBox.classList.remove("hidden");
        }
    }

    function buildRowMap(rows, symbols, isMealy) {
        var map = {};
        (rows || []).forEach(function (r) {
            var st = String(r.state || "").trim();
            var nexts = {};
            var outs = {};
            symbols.forEach(function (sym, idx) {
                nexts[sym] = FSMApp.state.readResultNext(r, sym, idx).trim();
                outs[sym] = isMealy
                    ? FSMApp.state.readResultOut(r, sym, idx).trim()
                    : FSMApp.state.readResultOut(r, symbols[0], 0).trim();
            });
            map[st] = { state: st, next_states: nexts, outputs: outs };
        });
        return map;
    }

    function parseSequence(rawText, symbols) {
        var text = String(rawText || "").trim();
        if (!text) {
            return { ok: false, error: "Enter an input sequence." };
        }
        var syms = Array.isArray(symbols) && symbols.length > 0 ? symbols : ["0", "1"];
        var validSet = {};
        var allSingleChar = true;
        syms.forEach(function (s) {
            validSet[s] = true;
            if (s.length !== 1) {
                allSingleChar = false;
            }
        });

        var tokens = [];
        if (allSingleChar && !/[\s,]/.test(text)) {
            for (var i = 0; i < text.length; i++) {
                tokens.push(text.charAt(i));
            }
        } else {
            tokens = text.split(/[\s,]+/).filter(Boolean);
        }

        for (var j = 0; j < tokens.length; j++) {
            if (!Object.prototype.hasOwnProperty.call(validSet, tokens[j])) {
                return {
                    ok: false,
                    error: 'Invalid symbol "' + tokens[j] + '". Allowed: ' + syms.join(", ") + "."
                };
            }
        }
        return { ok: true, tokens: tokens };
    }

    function configure(result, originalRows, initialState) {
        stopPlay();
        sim.result = result || null;
        sim.originalRows = Array.isArray(originalRows) ? originalRows : [];
        if (!result) {
            return;
        }
        var isMealy = result.machine_type === "mealy";
        sim.symbols = FSMApp.state.getResultSymbols(result);
        sim.origMap = buildRowMap(sim.originalRows, sim.symbols, isMealy);
        sim.minMap = buildRowMap(result.minimized_rows || [], sim.symbols, isMealy);

        var origInit = initialState || (result.original_states && result.original_states[0]) || "";
        var mapping = result.state_mapping || {};
        var minInit = mapping[origInit] || origInit;
        if (!Object.prototype.hasOwnProperty.call(sim.minMap, minInit)) {
            minInit = (result.minimized_rows && result.minimized_rows[0] && result.minimized_rows[0].state) || "";
        }
        sim.origInitial = origInit;
        sim.minInitial = minInit;

        if (dom.input) {
            var allSingle = sim.symbols.every(function (s) { return s.length === 1; });
            var sample = allSingle
                ? sim.symbols[0] + (sim.symbols[1] || sim.symbols[0]) + sim.symbols[0] + (sim.symbols[1] || sim.symbols[0])
                : sim.symbols.join(", ");
            dom.input.placeholder = sample;
            if (!dom.input.value.trim()) {
                dom.input.value = sample;
            }
        }
        resetStateOnly();
        renderTrace();
    }

    function resetStateOnly() {
        sim.tokens = [];
        sim.stepIndex = 0;
        sim.origState = sim.origInitial;
        sim.minState = sim.minInitial;
        sim.origTrace = [];
        sim.minTrace = [];
        sim.lastOrigEdge = null;
        sim.lastMinEdge = null;
    }

    function stopPlay() {
        if (sim.timerId !== null) {
            clearInterval(sim.timerId);
            sim.timerId = null;
        }
        if (dom.playBtn) {
            dom.playBtn.textContent = "Play";
        }
    }

    function ensureTokensLoaded() {
        if (!sim.result) {
            return false;
        }
        var raw = dom.input ? dom.input.value : "";
        var parsed = parseSequence(raw, sim.symbols);
        if (!parsed.ok) {
            showError(parsed.error);
            return false;
        }
        clearError();
        if (sim.stepIndex === 0 || sim.tokens.join("\u0000") !== parsed.tokens.join("\u0000")) {
            resetStateOnly();
            sim.tokens = parsed.tokens;
        }
        return true;
    }

    function stepForward() {
        if (!ensureTokensLoaded()) {
            return false;
        }
        if (sim.stepIndex >= sim.tokens.length) {
            stopPlay();
            return false;
        }
        var sym = sim.tokens[sim.stepIndex];
        var origRow = sim.origMap[sim.origState];
        var minRow = sim.minMap[sim.minState];
        if (!origRow || !minRow) {
            stopPlay();
            return false;
        }

        var nextOrig = origRow.next_states[sym];
        var nextMin = minRow.next_states[sym];
        var outOrig = origRow.outputs[sym];
        var outMin = minRow.outputs[sym];

        sim.lastOrigEdge = { from: sim.origState, to: nextOrig };
        sim.lastMinEdge = { from: sim.minState, to: nextMin };
        sim.origState = nextOrig;
        sim.minState = nextMin;
        sim.origTrace.push(outOrig);
        sim.minTrace.push(outMin);
        sim.stepIndex += 1;

        renderTrace();
        if (FSMApp.diagram && typeof FSMApp.diagram.applyTraceHighlight === "function") {
            FSMApp.diagram.applyTraceHighlight({
                origState: sim.origState,
                origEdge: sim.lastOrigEdge,
                minState: sim.minState,
                minEdge: sim.lastMinEdge
            });
        }
        if (sim.stepIndex >= sim.tokens.length) {
            stopPlay();
        }
        return true;
    }

    function togglePlay() {
        if (sim.timerId !== null) {
            stopPlay();
            return;
        }
        if (!ensureTokensLoaded()) {
            return;
        }
        if (sim.stepIndex >= sim.tokens.length) {
            resetStateOnly();
            sim.tokens = parseSequence(dom.input ? dom.input.value : "", sim.symbols).tokens || [];
            renderTrace();
        }
        if (dom.playBtn) {
            dom.playBtn.textContent = "Pause";
        }
        stepForward();
        if (sim.stepIndex < sim.tokens.length) {
            sim.timerId = setInterval(function () {
                if (!stepForward()) {
                    stopPlay();
                }
            }, 650);
        }
    }

    function reset() {
        stopPlay();
        clearError();
        resetStateOnly();
        renderTrace();
        if (FSMApp.diagram && typeof FSMApp.diagram.clearTraceHighlight === "function") {
            FSMApp.diagram.clearTraceHighlight();
        }
    }

    function clearEl(el) {
        if (!el) {
            return;
        }
        while (el.firstChild) {
            el.removeChild(el.firstChild);
        }
    }

    function renderTrace() {
        if (!dom.traceBox) {
            return;
        }
        clearEl(dom.traceBox);
        if (!sim.result || sim.stepIndex === 0) {
            dom.traceBox.classList.add("hidden");
            return;
        }
        dom.traceBox.classList.remove("hidden");

        var isMatch = sim.origTrace.join("\u0000") === sim.minTrace.join("\u0000");
        var metaRow = global.document.createElement("div");
        metaRow.className = "sim-trace-grid";

        var origCell = global.document.createElement("div");
        origCell.className = "sim-trace-item";
        var oLbl = global.document.createElement("span");
        oLbl.className = "sim-trace-label";
        oLbl.textContent = "Original (" + sim.origState + ")";
        var oVal = global.document.createElement("code");
        oVal.className = "sim-trace-val";
        oVal.textContent = sim.origTrace.join(" ");
        origCell.appendChild(oLbl);
        origCell.appendChild(oVal);

        var minCell = global.document.createElement("div");
        minCell.className = "sim-trace-item";
        var mLbl = global.document.createElement("span");
        mLbl.className = "sim-trace-label";
        mLbl.textContent = "Minimized (" + sim.minState + ")";
        var mVal = global.document.createElement("code");
        mVal.className = "sim-trace-val";
        mVal.textContent = sim.minTrace.join(" ");
        minCell.appendChild(mLbl);
        minCell.appendChild(mVal);

        var statusBadge = global.document.createElement("span");
        statusBadge.className = isMatch ? "sim-badge sim-badge-match" : "sim-badge sim-badge-mismatch";
        statusBadge.textContent = isMatch
            ? "Match \u2713 (" + sim.stepIndex + "/" + sim.tokens.length + ")"
            : "Mismatch \u2715";

        metaRow.appendChild(origCell);
        metaRow.appendChild(minCell);
        metaRow.appendChild(statusBadge);
        dom.traceBox.appendChild(metaRow);
    }

    function simulateAllForTest(rawSequence) {
        if (!ensureTokensLoaded() && rawSequence === undefined) {
            return null;
        }
        if (rawSequence !== undefined) {
            if (dom.input) {
                dom.input.value = rawSequence;
            }
            resetStateOnly();
            var parsed = parseSequence(rawSequence, sim.symbols);
            if (!parsed.ok) {
                return { ok: false, error: parsed.error };
            }
            sim.tokens = parsed.tokens;
        }
        while (sim.stepIndex < sim.tokens.length) {
            stepForward();
        }
        return {
            ok: true,
            origTrace: sim.origTrace.slice(),
            minTrace: sim.minTrace.slice(),
            match: sim.origTrace.join("\u0000") === sim.minTrace.join("\u0000")
        };
    }

    FSMApp.simulator = {
        init: init,
        configure: configure,
        parseSequence: parseSequence,
        stepForward: stepForward,
        togglePlay: togglePlay,
        reset: reset,
        stopPlay: stopPlay,
        simulateAll: simulateAllForTest
    };
})(window);
