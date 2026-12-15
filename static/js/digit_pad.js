/**
 * digit_pad.js — Digit Input Assistant modal (HTML5 Canvas Draw-Pad + Cell Image Upload).
 * Classic script attaching to window.FSMApp.digitPad.
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    var target = {
        rowIndex: 0,
        fieldName: "out0",
        inputEl: null,
        lastFocusedEl: null
    };

    var state = {
        isOpen: false,
        isDrawing: false,
        hasDrawn: false,
        lastX: 0,
        lastY: 0,
        lastPrediction: null,
        activeTab: "draw", // "draw" | "upload"
        selectedFile: null
    };

    var dom = {};

    function init(elements) {
        dom = elements;

        // Canvas setup (solid white background, crisp dark ink)
        resetCanvas();

        if (dom.canvas) {
            dom.canvas.addEventListener("pointerdown", onPointerDown);
            dom.canvas.addEventListener("pointermove", onPointerMove);
            dom.canvas.addEventListener("pointerup", onPointerUp);
            dom.canvas.addEventListener("pointercancel", onPointerUp);
            dom.canvas.addEventListener("pointerleave", onPointerUp);
        }

        if (dom.clearCanvasBtn) {
            dom.clearCanvasBtn.addEventListener("click", function () {
                resetCanvas();
                clearFeedback();
            });
        }

        if (dom.tabDrawBtn) {
            dom.tabDrawBtn.addEventListener("click", function () {
                switchTab("draw");
            });
        }

        if (dom.tabUploadBtn) {
            dom.tabUploadBtn.addEventListener("click", function () {
                switchTab("upload");
            });
        }

        if (dom.fileInput) {
            dom.fileInput.addEventListener("change", function () {
                var file = dom.fileInput.files && dom.fileInput.files[0];
                applySelectedFile(file);
            });
        }

        if (dom.binaryOnlyCheckbox) {
            dom.binaryOnlyCheckbox.addEventListener("change", function () {
                if (dom.binaryOnlyCheckbox.checked && dom.allowMultiCheckbox) {
                    dom.allowMultiCheckbox.checked = false;
                }
            });
        }

        if (dom.recognizeBtn) {
            dom.recognizeBtn.addEventListener("click", function () {
                runRecognize(false);
            });
        }

        if (dom.recognizeInsertBtn) {
            dom.recognizeInsertBtn.addEventListener("click", function () {
                runRecognize(true);
            });
        }

        if (dom.insertBtn) {
            dom.insertBtn.addEventListener("click", insertCurrentPrediction);
        }

        if (dom.closeBtn) {
            dom.closeBtn.addEventListener("click", close);
        }

        if (dom.backdrop) {
            dom.backdrop.addEventListener("click", function (ev) {
                if (ev.target === dom.backdrop) {
                    close();
                }
            });
        }

        global.document.addEventListener("keydown", function (ev) {
            if (!state.isOpen) {
                return;
            }
            if (ev.key === "Escape") {
                close();
                return;
            }
            if (ev.key === "Tab" && dom.backdrop) {
                var focusables = Array.prototype.slice
                    .call(
                        dom.backdrop.querySelectorAll(
                            "button:not(:disabled), input:not(:disabled), select:not(:disabled), [tabindex]:not([tabindex='-1'])"
                        )
                    )
                    .filter(function (el) {
                        var curr = el;
                        while (curr && curr !== dom.backdrop) {
                            if (curr.classList && curr.classList.contains("hidden")) {
                                return false;
                            }
                            curr = curr.parentElement;
                        }
                        return true;
                    });
                if (focusables.length === 0) {
                    return;
                }
                var first = focusables[0];
                var last = focusables[focusables.length - 1];
                var active = global.document.activeElement;
                if (ev.shiftKey && (active === first || !dom.backdrop.contains(active))) {
                    ev.preventDefault();
                    last.focus();
                } else if (!ev.shiftKey && active === last) {
                    ev.preventDefault();
                    first.focus();
                }
            }
        });
    }

    function switchTab(tabName) {
        state.activeTab = tabName === "upload" ? "upload" : "draw";
        clearFeedback();
        if (dom.tabDrawBtn && dom.tabUploadBtn) {
            var isDraw = state.activeTab === "draw";
            dom.tabDrawBtn.classList.toggle("active", isDraw);
            dom.tabDrawBtn.setAttribute("aria-selected", isDraw ? "true" : "false");
            dom.tabUploadBtn.classList.toggle("active", !isDraw);
            dom.tabUploadBtn.setAttribute("aria-selected", !isDraw ? "true" : "false");
        }
        if (dom.drawPanel && dom.uploadPanel) {
            dom.drawPanel.classList.toggle("hidden", state.activeTab !== "draw");
            dom.uploadPanel.classList.toggle("hidden", state.activeTab !== "upload");
        }
    }

    function resetCanvas() {
        if (!dom.canvas) {
            return;
        }
        var ctx = dom.canvas.getContext("2d");
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, dom.canvas.width, dom.canvas.height);
        state.hasDrawn = false;
        state.isDrawing = false;
    }

    function getCanvasPoint(ev) {
        var rect = dom.canvas.getBoundingClientRect();
        var scaleX = dom.canvas.width / rect.width;
        var scaleY = dom.canvas.height / rect.height;
        return {
            x: (ev.clientX - rect.left) * scaleX,
            y: (ev.clientY - rect.top) * scaleY
        };
    }

    function onPointerDown(ev) {
        ev.preventDefault();
        if (dom.canvas.setPointerCapture) {
            try {
                dom.canvas.setPointerCapture(ev.pointerId);
            } catch (_e) {
                // Ignore if synthetic event
            }
        }
        var pt = getCanvasPoint(ev);
        state.isDrawing = true;
        state.hasDrawn = true;
        state.lastX = pt.x;
        state.lastY = pt.y;

        var ctx = dom.canvas.getContext("2d");
        ctx.fillStyle = "#0f172a";
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 7, 0, Math.PI * 2);
        ctx.fill();
    }

    function onPointerMove(ev) {
        if (!state.isDrawing) {
            return;
        }
        ev.preventDefault();
        var pt = getCanvasPoint(ev);
        var ctx = dom.canvas.getContext("2d");
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = 14;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.beginPath();
        ctx.moveTo(state.lastX, state.lastY);
        ctx.lineTo(pt.x, pt.y);
        ctx.stroke();
        state.lastX = pt.x;
        state.lastY = pt.y;
    }

    function onPointerUp() {
        state.isDrawing = false;
    }

    function clearCandidates() {
        if (!dom.candidatesBox) {
            return;
        }
        while (dom.candidatesBox.firstChild) {
            dom.candidatesBox.removeChild(dom.candidatesBox.firstChild);
        }
        dom.candidatesBox.classList.add("hidden");
    }

    function renderCandidates(candidates, selectedDigit) {
        clearCandidates();
        if (!dom.candidatesBox || !Array.isArray(candidates) || candidates.length === 0) {
            return;
        }
        var label = global.document.createElement("span");
        label.className = "candidates-label";
        label.textContent = "Top 3:";
        dom.candidatesBox.appendChild(label);

        candidates.slice(0, 3).forEach(function (cand) {
            var btn = global.document.createElement("button");
            btn.type = "button";
            var dStr = String(cand.digit);
            var pct = Math.round((Number(cand.confidence) || 0) * 100);
            btn.className =
                selectedDigit !== undefined && String(selectedDigit) === dStr
                    ? "cand-pill active"
                    : "cand-pill";
            btn.textContent = dStr + " \u00b7 " + pct + "%";
            btn.addEventListener("click", function () {
                selectCandidate(cand, candidates);
            });
            dom.candidatesBox.appendChild(btn);
        });
        dom.candidatesBox.classList.remove("hidden");
    }

    function selectCandidate(cand, allCandidates) {
        var digitStr = String(cand.digit);
        var conf = Number(cand.confidence) || 0;
        if (dom.errorMsg) {
            dom.errorMsg.textContent = "";
            dom.errorMsg.classList.add("hidden");
        }
        state.lastPrediction = {
            digit: digitStr,
            confidence: conf,
            is_digit: true,
            warnings: [],
            candidates: allCandidates
        };
        renderPrediction(state.lastPrediction);
    }

    function clearFeedback() {
        state.lastPrediction = null;
        if (dom.errorMsg) {
            dom.errorMsg.textContent = "";
            dom.errorMsg.classList.add("hidden");
        }
        if (dom.resultBox) {
            dom.resultBox.classList.add("hidden");
        }
        clearCandidates();
        if (dom.insertBtn) {
            dom.insertBtn.disabled = true;
            dom.insertBtn.classList.add("hidden");
        }
    }

    function applySelectedFile(file) {
        state.selectedFile = file || null;
        clearFeedback();
        if (file && dom.uploadPreview) {
            var reader = new FileReader();
            reader.onload = function (ev) {
                dom.uploadPreview.src = ev.target.result;
                dom.uploadPreview.classList.remove("hidden");
            };
            reader.readAsDataURL(file);
        } else if (dom.uploadPreview) {
            dom.uploadPreview.src = "";
            dom.uploadPreview.classList.add("hidden");
        }
    }

    function handlePastedImage(file) {
        if (!state.isOpen || !file) {
            return false;
        }
        switchTab("upload");
        applySelectedFile(file);
        return true;
    }

    function openForCell(rowIndex, fieldName, inputEl) {
        target.rowIndex = rowIndex;
        target.fieldName = fieldName;
        target.inputEl = inputEl;
        target.lastFocusedEl = global.document.activeElement;

        var isOutputCell =
            fieldName === "out0" ||
            fieldName === "out1" ||
            String(fieldName).indexOf("out:") === 0;
        if (dom.binaryOnlyCheckbox) {
            dom.binaryOnlyCheckbox.checked = isOutputCell;
        }
        if (dom.allowMultiCheckbox) {
            dom.allowMultiCheckbox.checked = !isOutputCell;
        }

        var isMealy = FSMApp.state.store.machineType === "mealy";
        var fieldMap = {
            state: "State",
            next0: "Next (X=0)",
            next1: "Next (X=1)",
            out0: isMealy ? "Out (X=0)" : "Output",
            out1: "Out (X=1)"
        };
        var rowObj = FSMApp.state.store.rows[rowIndex];
        var rowLabel = (rowObj && rowObj.state) || "Row " + (rowIndex + 1);
        var resolvedFieldLabel =
            (FSMApp.tableEditor && typeof FSMApp.tableEditor.getFieldLabel === "function"
                ? FSMApp.tableEditor.getFieldLabel(fieldName)
                : fieldMap[fieldName]) || fieldName;
        if (dom.targetLabel) {
            dom.targetLabel.textContent = rowLabel + " \u00b7 " + resolvedFieldLabel;
        }

        resetCanvas();
        state.selectedFile = null;
        if (dom.fileInput) {
            dom.fileInput.value = "";
        }
        if (dom.uploadPreview) {
            dom.uploadPreview.src = "";
            dom.uploadPreview.classList.add("hidden");
        }
        clearFeedback();
        switchTab("draw");

        state.isOpen = true;
        if (dom.backdrop) {
            dom.backdrop.classList.remove("hidden");
        }
        if (dom.closeBtn) {
            dom.closeBtn.focus();
        }
    }

    function close() {
        state.isOpen = false;
        if (dom.backdrop) {
            dom.backdrop.classList.add("hidden");
        }
        if (target.lastFocusedEl && typeof target.lastFocusedEl.focus === "function") {
            target.lastFocusedEl.focus();
        }
    }

    function getCanvasBlob() {
        return new Promise(function (resolve, reject) {
            if (!dom.canvas) {
                reject(new Error("Drawing canvas unavailable."));
                return;
            }
            dom.canvas.toBlob(function (blob) {
                if (!blob) {
                    reject(new Error("Failed to export canvas image."));
                    return;
                }
                resolve(blob);
            }, "image/png");
        });
    }

    function setLoading(loading) {
        if (dom.recognizeBtn) {
            dom.recognizeBtn.disabled = loading;
            dom.recognizeBtn.textContent = loading ? "\u2026" : "Recognize";
        }
        if (dom.recognizeInsertBtn) {
            dom.recognizeInsertBtn.disabled = loading;
        }
    }

    async function runRecognize(autoInsert) {
        clearFeedback();
        var blobOrFile = null;

        try {
            if (state.activeTab === "draw") {
                blobOrFile = await getCanvasBlob();
            } else {
                if (!state.selectedFile) {
                    showModalError("Select an image first.");
                    return;
                }
                blobOrFile = state.selectedFile;
            }

            setLoading(true);
            var binaryOnly = dom.binaryOnlyCheckbox && dom.binaryOnlyCheckbox.checked;
            var allowMulti = dom.allowMultiCheckbox ? dom.allowMultiCheckbox.checked : true;

            var data = await FSMApp.api.recognizeDigitImage(blobOrFile, {
                allowMulti: allowMulti,
                allowedDigits: binaryOnly ? "0,1" : ""
            });

            state.lastPrediction = data;
            renderPrediction(data);

            if (autoInsert) {
                insertCurrentPrediction();
            }
        } catch (err) {
            var codePrefix = err && err.code ? "[" + err.code + "] " : "";
            showModalError(codePrefix + (err && err.message ? err.message : "Digit recognition failed."));
            var errCandidates =
                (err && err.payload && Array.isArray(err.payload.candidates) && err.payload.candidates) ||
                (err && err.details && Array.isArray(err.details.candidates) && err.details.candidates) ||
                [];
            if (err && err.code === "LOW_CONFIDENCE" && errCandidates.length > 0) {
                renderCandidates(errCandidates, undefined);
            }
        } finally {
            setLoading(false);
        }
    }

    function renderPrediction(data) {
        if (!dom.resultBox) {
            return;
        }
        var pct = Math.round((Number(data.confidence) || 0) * 100);
        if (dom.resultDigit) {
            dom.resultDigit.textContent = String(data.digit);
        }
        if (dom.confidenceValue) {
            dom.confidenceValue.textContent = pct + "%";
        }
        if (dom.confidenceBar) {
            dom.confidenceBar.style.width = Math.max(0, Math.min(100, pct)) + "%";
        }
        if (dom.resultWarnings) {
            dom.resultWarnings.textContent =
                Array.isArray(data.warnings) && data.warnings.length > 0
                    ? data.warnings.join(" ")
                    : "";
        }
        dom.resultBox.classList.remove("hidden");
        renderCandidates(data.candidates || [], data.digit);
        if (dom.insertBtn) {
            dom.insertBtn.disabled = !data.is_digit;
            dom.insertBtn.classList.remove("hidden");
        }
    }

    function showModalError(message) {
        if (dom.errorMsg) {
            dom.errorMsg.textContent = message;
            dom.errorMsg.classList.remove("hidden");
        }
    }

    function insertCurrentPrediction() {
        if (!state.lastPrediction || !state.lastPrediction.is_digit) {
            return;
        }
        FSMApp.tableEditor.setCellValue(
            target.rowIndex,
            target.fieldName,
            String(state.lastPrediction.digit)
        );
        close();
    }

    FSMApp.digitPad = {
        init: init,
        openForCell: openForCell,
        close: close,
        isOpen: function () { return state.isOpen; },
        handlePastedImage: handlePastedImage
    };
})(window);
