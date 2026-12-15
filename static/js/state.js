/**
 * state.js — Centralized state, general input alphabets (Σ), presets, undo/redo history,
 * localStorage draft auto-save/restore, and payload/CSV builders.
 * Classic script attaching to window.FSMApp.state.
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    var DRAFT_STORAGE_KEY = "fsm_minimizer_draft_v1";
    var MAX_HISTORY = 50;
    var MIN_SYMBOLS = 1;
    var MAX_SYMBOLS = 6;
    var MAX_STATES = 30;

    var PRESETS = {
        mealy_textbook: {
            id: "mealy_textbook",
            label: "7-State Mealy Textbook",
            description: "Classic 7-state Mealy machine (a..g) reducing to 5 states.",
            machineType: "mealy",
            inputSymbols: ["0", "1"],
            initialState: "a",
            pruneUnreachable: false,
            rows: [
                { state: "a", next0: "b", next1: "c", out0: "0", out1: "0" },
                { state: "b", next0: "d", next1: "f", out0: "0", out1: "1" },
                { state: "c", next0: "f", next1: "e", out0: "1", out1: "0" },
                { state: "d", next0: "b", next1: "e", out0: "0", out1: "0" },
                { state: "e", next0: "f", next1: "c", out0: "1", out1: "0" },
                { state: "f", next0: "g", next1: "a", out0: "1", out1: "1" },
                { state: "g", next0: "f", next1: "d", out0: "0", out1: "1" }
            ]
        },
        moore_sequence: {
            id: "moore_sequence",
            label: "4-State Moore Sequence Detector",
            description: "4-state Moore FSM (S0..S3) reducing to 3 states.",
            machineType: "moore",
            inputSymbols: ["0", "1"],
            initialState: "S0",
            pruneUnreachable: false,
            rows: [
                { state: "S0", next0: "S1", next1: "S2", out0: "0", out1: "0" },
                { state: "S1", next0: "S0", next1: "S3", out0: "0", out1: "0" },
                { state: "S2", next0: "S3", next1: "S2", out0: "1", out1: "1" },
                { state: "S3", next0: "S0", next1: "S3", out0: "0", out1: "0" }
            ]
        },
        unreachable_example: {
            id: "unreachable_example",
            label: "Unreachable-State Example",
            description: "4-state Mealy FSM where q2 and q3 are unreachable from q0.",
            machineType: "mealy",
            inputSymbols: ["0", "1"],
            initialState: "q0",
            pruneUnreachable: true,
            rows: [
                { state: "q0", next0: "q1", next1: "q0", out0: "0", out1: "1" },
                { state: "q1", next0: "q1", next1: "q0", out0: "0", out1: "1" },
                { state: "q2", next0: "q3", next1: "q2", out0: "1", out1: "0" },
                { state: "q3", next0: "q2", next1: "q3", out0: "1", out1: "0" }
            ]
        },
        minimal_single: {
            id: "minimal_single",
            label: "Minimal 1-State FSM",
            description: "Single-state Moore machine (N=1 fast path).",
            machineType: "moore",
            inputSymbols: ["0", "1"],
            initialState: "q0",
            pruneUnreachable: false,
            rows: [
                { state: "q0", next0: "q0", next1: "q0", out0: "0", out1: "0" }
            ]
        }
    };

    var store = {
        currentStep: 1,
        machineType: "mealy",
        inputSymbols: ["0", "1"],
        numStates: 4,
        initialState: "a",
        pruneUnreachable: false,
        rows: [],
        lastResult: null,
        selectedPass: 0,
        viewAllPasses: false,
        health: {
            gemini_configured: false,
            local_digit_model_ready: true
        }
    };

    var history = {
        undoStack: [],
        redoStack: [],
        listeners: []
    };

    function parseInputSymbols(rawValue) {
        if (Array.isArray(rawValue)) {
            return parseInputSymbols(rawValue.join(","));
        }
        var raw = String(rawValue || "").trim();
        if (!raw) {
            return { ok: false, error: "Enter at least 1 input symbol." };
        }
        var parts = raw.split(",").map(function (s) {
            return s.trim();
        });
        var symbols = [];
        var seen = {};
        for (var i = 0; i < parts.length; i++) {
            var sym = parts[i];
            if (!sym) {
                return { ok: false, error: "Input symbols cannot be empty." };
            }
            if (/\s/.test(sym)) {
                return { ok: false, error: 'Symbol "' + sym + '" cannot contain spaces.' };
            }
            if (Object.prototype.hasOwnProperty.call(seen, sym)) {
                return { ok: false, error: 'Duplicate input symbol "' + sym + '".' };
            }
            seen[sym] = true;
            symbols.push(sym);
        }
        if (symbols.length < MIN_SYMBOLS || symbols.length > MAX_SYMBOLS) {
            return {
                ok: false,
                error: "Input symbols must contain " + MIN_SYMBOLS + " to " + MAX_SYMBOLS + " entries."
            };
        }
        return { ok: true, symbols: symbols };
    }

    function normalizeRow(rawRow, symbols, machineType) {
        var syms = Array.isArray(symbols) && symbols.length > 0 ? symbols : ["0", "1"];
        var isMoore = machineType === "moore";
        var stateName = rawRow && rawRow.state !== undefined && rawRow.state !== null ? String(rawRow.state) : "";
        var nextStates = {};
        var outputs = {};

        var srcNexts = rawRow && rawRow.next_states ? rawRow.next_states : null;
        var srcOuts = rawRow && rawRow.outputs ? rawRow.outputs : null;

        syms.forEach(function (sym, idx) {
            var nv = "";
            if (srcNexts && Object.prototype.hasOwnProperty.call(srcNexts, sym)) {
                nv = srcNexts[sym];
            } else if (idx === 0 && rawRow && rawRow.next0 !== undefined) {
                nv = rawRow.next0;
            } else if (idx === 1 && rawRow && rawRow.next1 !== undefined) {
                nv = rawRow.next1;
            } else {
                nv = stateName;
            }
            nextStates[sym] = nv !== undefined && nv !== null ? String(nv) : "";

            var ov = "";
            if (srcOuts && Object.prototype.hasOwnProperty.call(srcOuts, sym)) {
                ov = srcOuts[sym];
            } else if (idx === 0 && rawRow && rawRow.out0 !== undefined) {
                ov = rawRow.out0;
            } else if (idx === 1 && rawRow && rawRow.out1 !== undefined) {
                ov = rawRow.out1;
            } else if (isMoore && syms.length > 0 && idx > 0) {
                ov = outputs[syms[0]];
            } else {
                ov = "0";
            }
            outputs[sym] = ov !== undefined && ov !== null ? String(ov) : "";
        });

        if (isMoore && syms.length > 0) {
            var firstOut = outputs[syms[0]];
            syms.forEach(function (sym) {
                outputs[sym] = firstOut;
            });
        }

        var row = {
            state: stateName,
            next_states: nextStates,
            outputs: outputs
        };
        syncLegacyFields(row, syms);
        return row;
    }

    function syncLegacyFields(row, symbols) {
        var syms = Array.isArray(symbols) && symbols.length > 0 ? symbols : store.inputSymbols;
        var s0 = syms[0];
        var s1 = syms[1];
        row.next0 = s0 !== undefined ? String(row.next_states[s0] !== undefined ? row.next_states[s0] : "") : "";
        row.next1 = s1 !== undefined ? String(row.next_states[s1] !== undefined ? row.next_states[s1] : "") : "";
        row.out0 = s0 !== undefined ? String(row.outputs[s0] !== undefined ? row.outputs[s0] : "") : "";
        row.out1 = s1 !== undefined ? String(row.outputs[s1] !== undefined ? row.outputs[s1] : "") : row.out0;
        return row;
    }

    function getRowFieldValue(row, fieldKey) {
        if (!row) {
            return "";
        }
        if (fieldKey === "state") {
            return row.state !== undefined && row.state !== null ? String(row.state) : "";
        }
        if (fieldKey.indexOf("next:") === 0) {
            var nSym = fieldKey.slice(5);
            return row.next_states && row.next_states[nSym] !== undefined ? String(row.next_states[nSym]) : "";
        }
        if (fieldKey.indexOf("out:") === 0) {
            var oSym = fieldKey.slice(4);
            return row.outputs && row.outputs[oSym] !== undefined ? String(row.outputs[oSym]) : "";
        }
        if (fieldKey === "next0") {
            var s0 = store.inputSymbols[0];
            return row.next_states && s0 !== undefined ? String(row.next_states[s0] || "") : String(row.next0 || "");
        }
        if (fieldKey === "next1") {
            var s1 = store.inputSymbols[1];
            return row.next_states && s1 !== undefined ? String(row.next_states[s1] || "") : String(row.next1 || "");
        }
        if (fieldKey === "out0") {
            var os0 = store.inputSymbols[0];
            return row.outputs && os0 !== undefined ? String(row.outputs[os0] || "") : String(row.out0 || "");
        }
        if (fieldKey === "out1") {
            var os1 = store.inputSymbols[1];
            return row.outputs && os1 !== undefined ? String(row.outputs[os1] || "") : String(row.out1 || "");
        }
        return "";
    }

    function setRowFieldValue(rowIndex, fieldKey, value) {
        var row = store.rows[rowIndex];
        if (!row) {
            return;
        }
        var strVal = value !== undefined && value !== null ? String(value) : "";
        var syms = store.inputSymbols;
        if (!row.next_states) {
            row.next_states = {};
        }
        if (!row.outputs) {
            row.outputs = {};
        }

        if (fieldKey === "state") {
            row.state = strVal;
        } else if (fieldKey.indexOf("next:") === 0) {
            row.next_states[fieldKey.slice(5)] = strVal;
        } else if (fieldKey.indexOf("out:") === 0) {
            var sym = fieldKey.slice(4);
            row.outputs[sym] = strVal;
            if (store.machineType === "moore") {
                syms.forEach(function (s) {
                    row.outputs[s] = strVal;
                });
            }
        } else if (fieldKey === "next0" && syms[0] !== undefined) {
            row.next_states[syms[0]] = strVal;
        } else if (fieldKey === "next1" && syms[1] !== undefined) {
            row.next_states[syms[1]] = strVal;
        } else if (fieldKey === "out0" && syms[0] !== undefined) {
            row.outputs[syms[0]] = strVal;
            if (store.machineType === "moore") {
                syms.forEach(function (s) {
                    row.outputs[s] = strVal;
                });
            }
        } else if (fieldKey === "out1" && syms[1] !== undefined) {
            row.outputs[syms[1]] = strVal;
        }
        syncLegacyFields(row, syms);
    }

    function cloneSnapshot() {
        return {
            machineType: store.machineType,
            inputSymbols: store.inputSymbols.slice(),
            initialState: store.initialState,
            pruneUnreachable: Boolean(store.pruneUnreachable),
            rows: store.rows.map(function (r) {
                return normalizeRow(r, store.inputSymbols, store.machineType);
            })
        };
    }

    function snapshotsEqual(a, b) {
        try {
            return JSON.stringify(a) === JSON.stringify(b);
        } catch (_e) {
            return false;
        }
    }

    function applySnapshot(snap) {
        if (!snap || !Array.isArray(snap.rows)) {
            return;
        }
        var symsRes = parseInputSymbols(snap.inputSymbols || ["0", "1"]);
        var symbols = symsRes.ok ? symsRes.symbols : ["0", "1"];
        var machineType = snap.machineType === "moore" ? "moore" : "mealy";

        store.machineType = machineType;
        store.inputSymbols = symbols;
        store.pruneUnreachable = Boolean(snap.pruneUnreachable);
        store.rows = snap.rows.map(function (r) {
            return normalizeRow(r, symbols, machineType);
        });
        store.numStates = Math.max(1, store.rows.length);

        var names = store.rows.map(function (r) {
            return r.state;
        });
        if (snap.initialState && names.indexOf(snap.initialState) !== -1) {
            store.initialState = snap.initialState;
        } else {
            store.initialState = names[0] || "";
        }
        saveDraft();
    }

    function notifyHistory() {
        history.listeners.forEach(function (fn) {
            try {
                fn();
            } catch (_e) {
                // Ignore listener error
            }
        });
    }

    function onHistoryChange(fn) {
        if (typeof fn === "function") {
            history.listeners.push(fn);
        }
    }

    function pushHistory(customSnap) {
        var snap = customSnap || cloneSnapshot();
        var top = history.undoStack[history.undoStack.length - 1];
        if (top && snapshotsEqual(top, snap)) {
            return;
        }
        history.undoStack.push(snap);
        if (history.undoStack.length > MAX_HISTORY) {
            history.undoStack.shift();
        }
        history.redoStack = [];
        notifyHistory();
    }

    function canUndo() {
        return history.undoStack.length > 0;
    }

    function canRedo() {
        return history.redoStack.length > 0;
    }

    function undo() {
        if (!canUndo()) {
            return false;
        }
        history.redoStack.push(cloneSnapshot());
        var prev = history.undoStack.pop();
        applySnapshot(prev);
        notifyHistory();
        return true;
    }

    function redo() {
        if (!canRedo()) {
            return false;
        }
        history.undoStack.push(cloneSnapshot());
        var next = history.redoStack.pop();
        applySnapshot(next);
        notifyHistory();
        return true;
    }

    function clearHistory() {
        history.undoStack = [];
        history.redoStack = [];
        notifyHistory();
    }

    function getStorage() {
        try {
            return global.localStorage || null;
        } catch (_e) {
            return null;
        }
    }

    function saveDraft() {
        var storage = getStorage();
        if (!storage) {
            return;
        }
        try {
            storage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(cloneSnapshot()));
        } catch (_e) {
            // Quota or privacy-mode storage restriction; ignore silently
        }
    }

    function loadDraft() {
        var storage = getStorage();
        if (!storage) {
            return false;
        }
        try {
            var raw = storage.getItem(DRAFT_STORAGE_KEY);
            if (!raw) {
                return false;
            }
            var parsed = JSON.parse(raw);
            if (!parsed || !Array.isArray(parsed.rows) || parsed.rows.length === 0) {
                return false;
            }
            if (parsed.rows.length > MAX_STATES) {
                return false;
            }
            applySnapshot(parsed);
            return true;
        } catch (_e) {
            return false;
        }
    }

    function clearDraft() {
        var storage = getStorage();
        if (!storage) {
            return;
        }
        try {
            storage.removeItem(DRAFT_STORAGE_KEY);
        } catch (_e) {
            // Ignore
        }
    }

    function defaultStateName(index, existingNames) {
        var used = existingNames || {};
        var candidate = index < 26 ? String.fromCharCode(97 + index) : "q" + index;
        if (!used[candidate]) {
            return candidate;
        }
        var suffix = index;
        while (used["q" + suffix]) {
            suffix += 1;
        }
        return "q" + suffix;
    }

    function createDefaultRow(index, existingNames, symbols, machineType) {
        var syms = Array.isArray(symbols) && symbols.length > 0 ? symbols : store.inputSymbols;
        var type = machineType || store.machineType;
        var name = defaultStateName(index, existingNames);
        var nextStates = {};
        var outputs = {};
        syms.forEach(function (sym) {
            nextStates[sym] = name;
            outputs[sym] = "0";
        });
        return normalizeRow(
            { state: name, next_states: nextStates, outputs: outputs },
            syms,
            type
        );
    }

    function setInputSymbols(newSymbols) {
        var res = parseInputSymbols(newSymbols);
        if (!res.ok) {
            return res;
        }
        var syms = res.symbols;
        store.inputSymbols = syms;
        store.rows = store.rows.map(function (r) {
            return normalizeRow(r, syms, store.machineType);
        });
        store.lastResult = null;
        saveDraft();
        return { ok: true, symbols: syms };
    }

    function reconcileRows(targetCount, targetMachineType, targetSymbols) {
        var count = Math.max(1, Math.min(MAX_STATES, parseInt(targetCount, 10) || 1));
        var type = targetMachineType === "moore" ? "moore" : "mealy";
        var syms = store.inputSymbols;
        if (targetSymbols !== undefined) {
            var parsed = parseInputSymbols(targetSymbols);
            if (parsed.ok) {
                syms = parsed.symbols;
            }
        }

        if (store.rows.length === 0) {
            var initialRows = [];
            var usedInit = {};
            for (var k = 0; k < count; k++) {
                var r = createDefaultRow(k, usedInit, syms, type);
                usedInit[r.state] = true;
                initialRows.push(r);
            }
            store.rows = initialRows;
        } else {
            store.rows = store.rows.map(function (existing) {
                return normalizeRow(existing, syms, type);
            });
            if (count > store.rows.length) {
                var used = {};
                for (var i = 0; i < store.rows.length; i++) {
                    if (store.rows[i].state) {
                        used[store.rows[i].state] = true;
                    }
                }
                while (store.rows.length < count) {
                    var newRow = createDefaultRow(store.rows.length, used, syms, type);
                    used[newRow.state] = true;
                    store.rows.push(newRow);
                }
            } else if (count < store.rows.length) {
                store.rows = store.rows.slice(0, count);
            }
        }

        store.numStates = count;
        store.machineType = type;
        store.inputSymbols = syms;

        var stateNames = store.rows.map(function (row) {
            return row.state;
        });
        if (!store.initialState || stateNames.indexOf(store.initialState) === -1) {
            store.initialState = stateNames[0] || "";
        }
        saveDraft();
    }

    function applyPreset(presetId) {
        var preset = PRESETS[presetId];
        if (!preset) {
            return null;
        }
        pushHistory();
        var syms = (preset.inputSymbols || ["0", "1"]).slice();
        store.machineType = preset.machineType;
        store.inputSymbols = syms;
        store.numStates = preset.rows.length;
        store.initialState = preset.initialState;
        store.pruneUnreachable = Boolean(preset.pruneUnreachable);
        store.rows = preset.rows.map(function (r) {
            return normalizeRow(r, syms, preset.machineType);
        });
        store.lastResult = null;
        store.selectedPass = 0;
        store.viewAllPasses = false;
        saveDraft();
        return preset;
    }

    function applyScanResult(scanData) {
        pushHistory();
        var detectedType = scanData.detected_type === "moore" ? "moore" : "mealy";
        var transitions = Array.isArray(scanData.transitions) ? scanData.transitions : [];
        var syms =
            Array.isArray(scanData.input_symbols) && scanData.input_symbols.length > 0
                ? scanData.input_symbols.slice()
                : ["0", "1"];
        store.machineType = detectedType;
        store.inputSymbols = syms;
        store.numStates = Math.max(1, transitions.length);
        store.rows = transitions.map(function (item) {
            return normalizeRow(item, syms, detectedType);
        });
        if (store.rows.length > 0) {
            store.initialState = store.rows[0].state;
        }
        store.lastResult = null;
        saveDraft();
    }

    function buildMinimizePayload() {
        var syms = store.inputSymbols.slice();
        var isMoore = store.machineType === "moore";
        var transitions = store.rows.map(function (row) {
            var nextStates = {};
            var outputs = {};
            var firstOut = syms.length > 0 ? String(getRowFieldValue(row, "out:" + syms[0]) || "").trim() : "";
            syms.forEach(function (sym) {
                nextStates[sym] = String(getRowFieldValue(row, "next:" + sym) || "").trim();
                outputs[sym] = isMoore
                    ? firstOut
                    : String(getRowFieldValue(row, "out:" + sym) || "").trim();
            });
            return {
                state: String(row.state || "").trim(),
                next_states: nextStates,
                outputs: outputs
            };
        });

        var payload = {
            machine_type: store.machineType,
            input_symbols: syms,
            transitions: transitions,
            prune_unreachable: Boolean(store.pruneUnreachable)
        };
        if (store.initialState && String(store.initialState).trim() !== "") {
            payload.initial_state = String(store.initialState).trim();
        }
        return payload;
    }

    function escapeCsvField(val) {
        var str = val === undefined || val === null ? "" : String(val);
        if (str.indexOf(",") !== -1 || str.indexOf('"') !== -1 || str.indexOf("\n") !== -1) {
            return '"' + str.replace(/"/g, '""') + '"';
        }
        return str;
    }

    function getResultSymbols(result) {
        if (result && Array.isArray(result.input_symbols) && result.input_symbols.length > 0) {
            return result.input_symbols;
        }
        return ["0", "1"];
    }

    function readResultNext(row, sym, idx) {
        if (row.next_states && row.next_states[sym] !== undefined) {
            return String(row.next_states[sym]);
        }
        if (idx === 0 && row.next0 !== undefined) {
            return String(row.next0);
        }
        if (idx === 1 && row.next1 !== undefined) {
            return String(row.next1);
        }
        return "";
    }

    function readResultOut(row, sym, idx) {
        if (row.outputs && row.outputs[sym] !== undefined) {
            return String(row.outputs[sym]);
        }
        if (idx === 0 && row.out0 !== undefined) {
            return String(row.out0);
        }
        if (idx === 1 && row.out1 !== undefined) {
            return String(row.out1);
        }
        return "";
    }

    function buildMinimizedCsv(result) {
        if (!result || !Array.isArray(result.minimized_rows)) {
            return "";
        }
        var isMealy = result.machine_type === "mealy";
        var syms = getResultSymbols(result);
        var headers = ["State"];
        syms.forEach(function (sym) {
            headers.push("Next(X=" + sym + ")");
        });
        if (isMealy) {
            syms.forEach(function (sym) {
                headers.push("Output(X=" + sym + ")");
            });
        } else {
            headers.push("Output");
        }

        var lines = [headers.map(escapeCsvField).join(",")];
        result.minimized_rows.forEach(function (row) {
            var cols = [escapeCsvField(row.state)];
            syms.forEach(function (sym, idx) {
                cols.push(escapeCsvField(readResultNext(row, sym, idx)));
            });
            if (isMealy) {
                syms.forEach(function (sym, idx) {
                    cols.push(escapeCsvField(readResultOut(row, sym, idx)));
                });
            } else {
                cols.push(escapeCsvField(readResultOut(row, syms[0], 0)));
            }
            lines.push(cols.join(","));
        });
        return lines.join("\n");
    }

    FSMApp.state = {
        PRESETS: PRESETS,
        store: store,
        MAX_STATES: MAX_STATES,
        MIN_SYMBOLS: MIN_SYMBOLS,
        MAX_SYMBOLS: MAX_SYMBOLS,
        parseInputSymbols: parseInputSymbols,
        normalizeRow: normalizeRow,
        syncLegacyFields: syncLegacyFields,
        getRowFieldValue: getRowFieldValue,
        setRowFieldValue: setRowFieldValue,
        cloneSnapshot: cloneSnapshot,
        applySnapshot: applySnapshot,
        pushHistory: pushHistory,
        undo: undo,
        redo: redo,
        canUndo: canUndo,
        canRedo: canRedo,
        clearHistory: clearHistory,
        onHistoryChange: onHistoryChange,
        saveDraft: saveDraft,
        loadDraft: loadDraft,
        clearDraft: clearDraft,
        defaultStateName: defaultStateName,
        createDefaultRow: createDefaultRow,
        setInputSymbols: setInputSymbols,
        reconcileRows: reconcileRows,
        applyPreset: applyPreset,
        applyScanResult: applyScanResult,
        buildMinimizePayload: buildMinimizePayload,
        buildMinimizedCsv: buildMinimizedCsv,
        getResultSymbols: getResultSymbols,
        readResultNext: readResultNext,
        readResultOut: readResultOut
    };
})(window);
