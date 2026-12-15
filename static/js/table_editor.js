/**
 * table_editor.js — Dynamic-alphabet XSS-safe transition table editor,
 * inline validation, Undo/Redo snapshot hooks, draft auto-save, and TSV/CSV multi-cell paste.
 * Classic script attaching to window.FSMApp.tableEditor.
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    var refs = {
        theadRow: null,
        tbody: null,
        out0Header: null,
        out1Header: null,
        errorBox: null,
        initialStateSelects: [],
        numStatesInput: null,
        rowCountBadge: null,
        onOpenDigitPad: null
    };

    var focusSnapshot = null;

    function isLegacyBinary() {
        var syms = FSMApp.state.store.inputSymbols || ["0", "1"];
        return syms.length === 2 && syms[0] === "0" && syms[1] === "1";
    }

    function getActiveColumns() {
        var store = FSMApp.state.store;
        var syms = store.inputSymbols || ["0", "1"];
        var isMealy = store.machineType === "mealy";
        var binary = isLegacyBinary();

        var cols = [{ field: "state", label: "State", kind: "state", symbol: null }];
        syms.forEach(function (sym, idx) {
            cols.push({
                field: binary ? "next" + idx : "next:" + sym,
                label: "Next (X=" + sym + ")",
                kind: "next",
                symbol: sym
            });
        });

        if (isMealy) {
            syms.forEach(function (sym, idx) {
                cols.push({
                    field: binary ? "out" + idx : "out:" + sym,
                    label: "Out (X=" + sym + ")",
                    kind: "out",
                    symbol: sym
                });
            });
        } else {
            var firstSym = syms[0] !== undefined ? syms[0] : "0";
            cols.push({
                field: binary ? "out0" : "out:" + firstSym,
                label: "Output",
                kind: "out",
                symbol: firstSym
            });
        }
        return cols;
    }

    function getFieldLabel(fieldName) {
        var cols = getActiveColumns();
        for (var i = 0; i < cols.length; i++) {
            if (cols[i].field === fieldName) {
                return cols[i].label;
            }
        }
        return fieldName;
    }

    function init(elements) {
        refs.theadRow = elements.theadRow || null;
        refs.tbody = elements.tbody;
        refs.out0Header = elements.out0Header || null;
        refs.out1Header = elements.out1Header || null;
        refs.errorBox = elements.errorBox;
        refs.initialStateSelects = elements.initialStateSelects || [];
        refs.numStatesInput = elements.numStatesInput || null;
        refs.rowCountBadge = elements.rowCountBadge || null;
        refs.onOpenDigitPad = elements.onOpenDigitPad || null;
    }

    function clearErrors() {
        if (refs.errorBox) {
            refs.errorBox.textContent = "";
            refs.errorBox.classList.add("hidden");
        }
        if (refs.tbody) {
            var invalidInputs = refs.tbody.querySelectorAll(".cell-invalid");
            for (var i = 0; i < invalidInputs.length; i++) {
                invalidInputs[i].classList.remove("cell-invalid");
                invalidInputs[i].removeAttribute("aria-invalid");
            }
        }
    }

    function showValidationError(message, targets) {
        if (refs.errorBox) {
            refs.errorBox.textContent = message;
            refs.errorBox.classList.remove("hidden");
        }
        if (refs.tbody && Array.isArray(targets)) {
            targets.forEach(function (target) {
                var selector =
                    'tr[data-row-index="' +
                    target.rowIndex +
                    '"] input[data-field="' +
                    target.field +
                    '"]';
                var input = refs.tbody.querySelector(selector);
                if (input) {
                    input.classList.add("cell-invalid");
                    input.setAttribute("aria-invalid", "true");
                }
            });
        }
    }

    function syncInitialStateSelectors() {
        var store = FSMApp.state.store;
        var names = store.rows
            .map(function (r) {
                return String(r.state || "").trim();
            })
            .filter(function (name) {
                return name !== "";
            });

        if (names.length > 0 && names.indexOf(store.initialState) === -1) {
            store.initialState = names[0];
        }

        refs.initialStateSelects.forEach(function (selectEl) {
            if (!selectEl) {
                return;
            }
            while (selectEl.firstChild) {
                selectEl.removeChild(selectEl.firstChild);
            }
            if (names.length === 0) {
                var emptyOpt = document.createElement("option");
                emptyOpt.value = "";
                emptyOpt.textContent = "\u2014";
                selectEl.appendChild(emptyOpt);
                return;
            }
            names.forEach(function (name) {
                var opt = document.createElement("option");
                opt.value = name;
                opt.textContent = name;
                if (name === store.initialState) {
                    opt.selected = true;
                }
                selectEl.appendChild(opt);
            });
            selectEl.value = store.initialState;
        });
    }

    function syncHeaderVisibility() {
        var store = FSMApp.state.store;
        var isMealy = store.machineType === "mealy";
        var binary = isLegacyBinary();

        if (refs.theadRow) {
            while (refs.theadRow.firstChild) {
                refs.theadRow.removeChild(refs.theadRow.firstChild);
            }
            var cols = getActiveColumns();
            cols.forEach(function (col) {
                var th = document.createElement("th");
                th.scope = "col";
                th.textContent = col.label;
                if (binary && col.field === "out0") {
                    th.setAttribute("id", "out0Header");
                } else if (binary && col.field === "out1") {
                    th.setAttribute("id", "out1Header");
                }
                refs.theadRow.appendChild(th);
            });
            if (binary && !isMealy) {
                var hiddenTh = document.createElement("th");
                hiddenTh.scope = "col";
                hiddenTh.setAttribute("id", "out1Header");
                hiddenTh.className = "hidden-col";
                hiddenTh.textContent = "Out (X=1)";
                refs.theadRow.appendChild(hiddenTh);
            }
            var actionTh = document.createElement("th");
            actionTh.scope = "col";
            actionTh.className = "col-actions";
            var srSpan = document.createElement("span");
            srSpan.className = "sr-only";
            srSpan.textContent = "Actions";
            actionTh.appendChild(srSpan);
            refs.theadRow.appendChild(actionTh);
        } else {
            // Fallback for minimal test harnesses providing only out0Header / out1Header
            if (refs.out0Header) {
                refs.out0Header.textContent = isMealy ? "Out (X=0)" : "Output";
            }
            if (refs.out1Header) {
                if (isMealy && binary) {
                    refs.out1Header.classList.remove("hidden-col");
                } else {
                    refs.out1Header.classList.add("hidden-col");
                }
            }
        }

        if (refs.numStatesInput) {
            refs.numStatesInput.value = String(store.rows.length);
        }
        if (refs.rowCountBadge) {
            refs.rowCountBadge.textContent =
                store.rows.length + (store.rows.length === 1 ? " state" : " states");
        }
    }

    function parseTabularPaste(text) {
        if (!text || typeof text !== "string") {
            return null;
        }
        // Only treat as multi-cell paste if it has tabs, multiple lines, or multiple CSV fields
        var normalized = text.replace(/\r\n/g, "\n").replace(/\r/g, "\n").replace(/\n+$/, "");
        var hasTab = normalized.indexOf("\t") !== -1;
        var hasNewline = normalized.indexOf("\n") !== -1;
        if (!hasTab && !hasNewline) {
            return null;
        }
        var lines = normalized.split("\n");
        var delimiter = hasTab ? "\t" : ",";
        return lines.map(function (line) {
            return line.split(delimiter).map(function (cell) {
                return cell.trim().replace(/^"(.*)"$/, "$1");
            });
        });
    }

    function applyTabularPaste(startRow, startCol, matrix) {
        var store = FSMApp.state.store;
        var cols = getActiveColumns();
        if (!matrix || matrix.length === 0) {
            return;
        }
        FSMApp.state.pushHistory();
        clearErrors();

        var neededRows = Math.min(FSMApp.state.MAX_STATES || 30, startRow + matrix.length);
        if (neededRows > store.rows.length) {
            var used = {};
            store.rows.forEach(function (r) {
                if (r.state) {
                    used[r.state.trim()] = true;
                }
            });
            while (store.rows.length < neededRows) {
                var newRow = FSMApp.state.createDefaultRow(store.rows.length, used);
                used[newRow.state] = true;
                store.rows.push(newRow);
            }
            store.numStates = store.rows.length;
        }

        for (var r = 0; r < matrix.length; r++) {
            var targetRowIdx = startRow + r;
            if (targetRowIdx >= store.rows.length) {
                break;
            }
            var rowData = matrix[r];
            for (var c = 0; c < rowData.length; c++) {
                var targetColIdx = startCol + c;
                if (targetColIdx >= cols.length) {
                    break;
                }
                FSMApp.state.setRowFieldValue(
                    targetRowIdx,
                    cols[targetColIdx].field,
                    rowData[c]
                );
            }
        }
        store.lastResult = null;
        FSMApp.state.saveDraft();
        render();
    }

    function buildCellTd(rowIndex, colDef, colIndex, value, isHiddenCol) {
        var fieldName = colDef.field;
        var td = document.createElement("td");
        td.className = "table-cell";
        if (isHiddenCol) {
            td.classList.add("hidden-col");
        }

        var wrapper = document.createElement("div");
        wrapper.className = "cell-input-group";

        var input = document.createElement("input");
        input.type = "text";
        input.className = "cell-input field-" + colDef.kind + " field-" + fieldName.replace(/:/g, "-");
        input.value = value !== undefined && value !== null ? String(value) : "";
        input.setAttribute("data-row-index", String(rowIndex));
        input.setAttribute("data-field", fieldName);
        input.setAttribute(
            "aria-label",
            "Row " + (rowIndex + 1) + " " + colDef.label
        );
        input.autocomplete = "off";
        input.spellcheck = false;

        input.addEventListener("focus", function () {
            focusSnapshot = FSMApp.state.cloneSnapshot();
        });

        input.addEventListener("input", function () {
            if (focusSnapshot) {
                FSMApp.state.pushHistory(focusSnapshot);
                focusSnapshot = null;
            }
            FSMApp.state.setRowFieldValue(rowIndex, fieldName, input.value);
            FSMApp.state.store.lastResult = null;
            FSMApp.state.saveDraft();
            input.classList.remove("cell-invalid");
            input.removeAttribute("aria-invalid");
            if (fieldName === "state") {
                syncInitialStateSelectors();
            }
        });

        input.addEventListener("paste", function (ev) {
            var cd = ev.clipboardData;
            if (!cd) {
                return;
            }
            // Let image pastes bubble to global image paste handler
            if (cd.items) {
                for (var i = 0; i < cd.items.length; i++) {
                    if (cd.items[i].type && cd.items[i].type.indexOf("image/") === 0) {
                        return;
                    }
                }
            }
            var rawText = cd.getData ? cd.getData("text/plain") : "";
            var matrix = parseTabularPaste(rawText);
            if (matrix && matrix.length > 0) {
                ev.preventDefault();
                focusSnapshot = null;
                applyTabularPaste(rowIndex, colIndex, matrix);
            }
        });

        var digitBtn = document.createElement("button");
        digitBtn.type = "button";
        digitBtn.className = "cell-digit-btn";
        digitBtn.title = "Draw or upload digit for " + colDef.label;
        digitBtn.setAttribute(
            "aria-label",
            "Digit input assistant for row " + (rowIndex + 1) + " " + colDef.label
        );
        var penIcon = document.createElement("span");
        penIcon.className = "icon icon-pen";
        penIcon.setAttribute("aria-hidden", "true");
        digitBtn.appendChild(penIcon);
        digitBtn.addEventListener("click", function () {
            if (typeof refs.onOpenDigitPad === "function") {
                refs.onOpenDigitPad(rowIndex, fieldName, input);
            }
        });

        wrapper.appendChild(input);
        wrapper.appendChild(digitBtn);
        td.appendChild(wrapper);
        return td;
    }

    function render() {
        if (!refs.tbody) {
            return;
        }
        var store = FSMApp.state.store;
        var isMealy = store.machineType === "mealy";
        var binary = isLegacyBinary();
        var cols = getActiveColumns();

        syncHeaderVisibility();

        while (refs.tbody.firstChild) {
            refs.tbody.removeChild(refs.tbody.firstChild);
        }

        store.rows.forEach(function (row, idx) {
            var tr = document.createElement("tr");
            tr.setAttribute("data-row-index", String(idx));

            cols.forEach(function (colDef, colIdx) {
                var val = FSMApp.state.getRowFieldValue(row, colDef.field);
                tr.appendChild(buildCellTd(idx, colDef, colIdx, val, false));
            });

            if (binary && !isMealy) {
                var hiddenOutDef = {
                    field: "out1",
                    label: "Out (X=1)",
                    kind: "out",
                    symbol: store.inputSymbols[1] || "1"
                };
                tr.appendChild(
                    buildCellTd(idx, hiddenOutDef, cols.length, FSMApp.state.getRowFieldValue(row, "out1"), true)
                );
            }

            var actionTd = document.createElement("td");
            actionTd.className = "table-cell cell-actions";
            var delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.className = "btn-icon-danger";
            delBtn.title = "Remove row";
            delBtn.setAttribute(
                "aria-label",
                "Remove state row " + (row.state || idx + 1)
            );
            var trashIcon = document.createElement("span");
            trashIcon.className = "icon icon-trash";
            trashIcon.setAttribute("aria-hidden", "true");
            delBtn.appendChild(trashIcon);
            delBtn.disabled = store.rows.length <= 1;
            delBtn.addEventListener("click", function () {
                removeRow(idx);
            });
            actionTd.appendChild(delBtn);
            tr.appendChild(actionTd);

            refs.tbody.appendChild(tr);
        });

        syncInitialStateSelectors();
    }

    function addRow() {
        var store = FSMApp.state.store;
        if (store.rows.length >= (FSMApp.state.MAX_STATES || 30)) {
            showValidationError("Maximum supported state count is 30.", []);
            return;
        }
        FSMApp.state.pushHistory();
        clearErrors();
        var used = {};
        store.rows.forEach(function (r) {
            if (r.state) {
                used[r.state.trim()] = true;
            }
        });
        var newRow = FSMApp.state.createDefaultRow(store.rows.length, used);
        store.rows.push(newRow);
        store.numStates = store.rows.length;
        store.lastResult = null;
        FSMApp.state.saveDraft();
        render();
    }

    function removeRow(index) {
        var store = FSMApp.state.store;
        if (store.rows.length <= 1) {
            showValidationError("FSM must contain at least 1 state.", []);
            return;
        }
        FSMApp.state.pushHistory();
        clearErrors();
        store.rows.splice(index, 1);
        store.numStates = store.rows.length;
        store.lastResult = null;
        FSMApp.state.saveDraft();
        render();
    }

    function setCellValue(rowIndex, fieldName, newValue) {
        var store = FSMApp.state.store;
        if (!store.rows[rowIndex]) {
            return;
        }
        FSMApp.state.pushHistory();
        FSMApp.state.setRowFieldValue(rowIndex, fieldName, newValue);
        store.lastResult = null;
        FSMApp.state.saveDraft();
        if (refs.tbody) {
            var input = refs.tbody.querySelector(
                'tr[data-row-index="' + rowIndex + '"] input[data-field="' + fieldName + '"]'
            );
            if (input) {
                input.value = String(newValue);
                input.classList.remove("cell-invalid");
                input.removeAttribute("aria-invalid");
            }
        }
        if (fieldName === "state") {
            syncInitialStateSelectors();
        }
    }

    function validateClientSide() {
        clearErrors();
        var store = FSMApp.state.store;
        var rows = store.rows;
        if (!rows || rows.length === 0) {
            showValidationError("FSM must contain at least 1 state.", []);
            return false;
        }

        var isMealy = store.machineType === "mealy";
        var syms = store.inputSymbols || ["0", "1"];
        var binary = isLegacyBinary();
        var stateSet = {};
        var firstSeen = {};
        var i;

        for (i = 0; i < rows.length; i++) {
            var name = String(rows[i].state || "").trim();
            if (!name) {
                showValidationError("Row " + (i + 1) + ": State name cannot be empty.", [
                    { rowIndex: i, field: "state" }
                ]);
                return false;
            }
            if (Object.prototype.hasOwnProperty.call(firstSeen, name)) {
                showValidationError(
                    'Duplicate state name "' + name + '" in rows ' + (firstSeen[name] + 1) + " and " + (i + 1) + ".",
                    [
                        { rowIndex: firstSeen[name], field: "state" },
                        { rowIndex: i, field: "state" }
                    ]
                );
                return false;
            }
            firstSeen[name] = i;
            stateSet[name] = true;
        }

        var dontCare = { "-": true, "?": true };
        for (i = 0; i < rows.length; i++) {
            var r = rows[i];
            var st = String(r.state).trim();

            for (var s = 0; s < syms.length; s++) {
                var sym = syms[s];
                var nextField = binary ? "next" + s : "next:" + sym;
                var nextVal = String(FSMApp.state.getRowFieldValue(r, nextField) || "").trim();
                if (!nextVal || !Object.prototype.hasOwnProperty.call(stateSet, nextVal)) {
                    showValidationError(
                        'Undefined Next State (X=' + sym + ') "' + nextVal + '" in row "' + st + '".',
                        [{ rowIndex: i, field: nextField }]
                    );
                    return false;
                }
            }

            if (isMealy) {
                for (var o = 0; o < syms.length; o++) {
                    var oSym = syms[o];
                    var outField = binary ? "out" + o : "out:" + oSym;
                    var outVal = String(FSMApp.state.getRowFieldValue(r, outField) || "").trim();
                    if (!outVal || dontCare[outVal]) {
                        showValidationError(
                            outVal
                                ? 'Don\'t-care output "' + outVal + '" in row "' + st + '" is not supported.'
                                : 'Missing Output (X=' + oSym + ') in row "' + st + '".',
                            [{ rowIndex: i, field: outField }]
                        );
                        return false;
                    }
                }
            } else {
                var firstSym = syms[0];
                var mooreField = binary ? "out0" : "out:" + firstSym;
                var mooreOut = String(FSMApp.state.getRowFieldValue(r, mooreField) || "").trim();
                if (!mooreOut || dontCare[mooreOut]) {
                    showValidationError(
                        mooreOut
                            ? 'Don\'t-care output "' + mooreOut + '" in row "' + st + '" is not supported.'
                            : 'Missing Output in row "' + st + '".',
                        [{ rowIndex: i, field: mooreField }]
                    );
                    return false;
                }
            }
        }

        return true;
    }

    function highlightServerError(err) {
        var message = (err && err.message) || "Validation failed.";
        var targets = [];
        var details = (err && err.details) || {};
        var syms = FSMApp.state.store.inputSymbols || ["0", "1"];
        var binary = isLegacyBinary();

        if (typeof details.row_index === "number") {
            var field = "state";
            var symIdx = details.symbol !== undefined ? syms.indexOf(String(details.symbol)) : 0;
            if (symIdx < 0) {
                symIdx = 0;
            }
            if (err.code === "UNDEFINED_NEXT_STATE") {
                field = binary ? "next" + symIdx : "next:" + syms[symIdx];
            } else if (
                err.code === "MISSING_OUTPUT" ||
                err.code === "INCOMPLETE_SPEC_NOT_SUPPORTED" ||
                err.code === "MOORE_OUTPUT_MISMATCH"
            ) {
                field = binary ? "out" + symIdx : "out:" + syms[symIdx];
            }
            targets.push({ rowIndex: details.row_index, field: field });
        }
        showValidationError(message, targets);
    }

    FSMApp.tableEditor = {
        init: init,
        render: render,
        addRow: addRow,
        removeRow: removeRow,
        setCellValue: setCellValue,
        clearErrors: clearErrors,
        showValidationError: showValidationError,
        validateClientSide: validateClientSide,
        highlightServerError: highlightServerError,
        syncInitialStateSelectors: syncInitialStateSelectors,
        getFieldLabel: getFieldLabel,
        getActiveColumns: getActiveColumns,
        parseTabularPaste: parseTabularPaste,
        applyTabularPaste: applyTabularPaste
    };
})(window);
