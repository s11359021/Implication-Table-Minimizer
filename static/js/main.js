/**
 * main.js — Application bootstrap, 3-step stepper navigation, AI Table Scan card, and event wiring.
 * Classic script attaching to window.FSMApp.main.
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    var dom = {};
    var selectedScanFile = null;
    var lastRenderedStep = 0;
    var THEME_STORAGE_KEY = "fsm_minimizer_theme_v1";

    function byId(id) {
        return global.document.getElementById(id);
    }

    function collectDom() {
        dom = {
            // Stepper
            stepperIndicator: byId("stepperIndicator"),
            stepButtons: [byId("stepNav1"), byId("stepNav2"), byId("stepNav3")],
            stepPanels: [byId("step1"), byId("step2"), byId("step3")],

            // Health badge & Theme toggle
            healthBadge: byId("healthBadge"),
            themeToggleBtn: byId("themeToggleBtn"),

            // Step 1 controls
            machineTypeSelect: byId("machineType"),
            numStatesInput: byId("numStates"),
            inputSymbolsStep1: byId("inputSymbolsStep1"),
            initialStateStep1: byId("initialStateStep1"),
            pruneUnreachableStep1: byId("pruneUnreachableStep1"),
            step1Error: byId("step1Error"),
            step1NextBtn: byId("step1NextBtn"),
            presetButtons: global.document.querySelectorAll("[data-preset-id]"),

            // Step 2 controls
            step2MachineBadge: byId("step2MachineBadge"),
            rowCountBadge: byId("rowCountBadge"),
            initialStateStep2: byId("initialStateStep2"),
            inputSymbolsStep2: byId("inputSymbolsStep2"),
            pruneUnreachableStep2: byId("pruneUnreachableStep2"),
            undoBtn: byId("undoBtn"),
            redoBtn: byId("redoBtn"),
            addRowBtn: byId("addRowBtn"),
            backToStep1Btn: byId("backToStep1Btn"),
            resetBtn: byId("resetBtn"),
            minimizeBtn: byId("minimizeBtn"),
            minimizeSpinner: byId("minimizeSpinner"),
            inputError: byId("inputError"),
            fsmInputHeadRow: byId("fsmInputHeadRow"),
            fsmInputBody: byId("fsmInputBody"),
            out0Header: byId("out0Header"),
            out1Header: byId("out1Header"),

            // AI Scan Card
            dropZone: byId("scanDropZone"),
            imageInput: byId("imageInput"),
            scanPreview: byId("scanPreview"),
            scanModeSelect: byId("scanModeSelect"),
            scanBtn: byId("scanBtn"),
            scanStatus: byId("scanStatus"),

            // Step 3 controls
            kpiStrip: byId("kpiStrip"),
            reachabilityBanner: byId("reachabilityBanner"),
            partitionsContainer: byId("partitionsContainer"),
            stateDiagramContainer: byId("stateDiagramContainer"),
            diagramModeButtons: global.document.querySelectorAll("[data-diagram-mode]"),
            exportSvgBtn: byId("exportSvgBtn"),
            simInput: byId("simInput"),
            simStepBtn: byId("simStepBtn"),
            simPlayBtn: byId("simPlayBtn"),
            simResetBtn: byId("simResetBtn"),
            simError: byId("simError"),
            simTraceBox: byId("simTraceBox"),
            passSlider: byId("passSlider"),
            prevPassBtn: byId("prevPassBtn"),
            nextPassBtn: byId("nextPassBtn"),
            passLabel: byId("passLabel"),
            viewAllToggle: byId("viewAllPassesToggle"),
            implicationViewer: byId("implicationViewer"),
            minimizedTableWrap: byId("minimizedTableWrap"),
            exportJsonBtn: byId("exportJsonBtn"),
            exportCsvBtn: byId("exportCsvBtn"),
            exportMoreBtn: byId("exportMoreBtn"),
            exportMenu: byId("exportMenu"),
            exportFormatBtns: global.document.querySelectorAll("[data-export-format]"),
            exportModalBackdrop: byId("exportModalBackdrop"),
            exportModalTitle: byId("exportModalTitle"),
            exportModalClose: byId("exportModalClose"),
            exportPreviewCode: byId("exportPreviewCode"),
            exportCopyBtn: byId("exportCopyBtn"),
            exportDownloadBtn: byId("exportDownloadBtn"),
            backToStep2Btn: byId("backToStep2Btn"),
            startOverBtn: byId("startOverBtn"),

            // Digit Pad Modal
            digitModalBackdrop: byId("digitModalBackdrop"),
            digitModalClose: byId("digitModalClose"),
            digitTargetLabel: byId("digitTargetLabel"),
            digitTabDraw: byId("digitTabDraw"),
            digitTabUpload: byId("digitTabUpload"),
            digitDrawPanel: byId("digitDrawPanel"),
            digitUploadPanel: byId("digitUploadPanel"),
            digitCanvas: byId("digitCanvas"),
            digitClearBtn: byId("digitClearBtn"),
            digitFileInput: byId("digitFileInput"),
            digitUploadPreview: byId("digitUploadPreview"),
            digitBinaryOnly: byId("digitBinaryOnly"),
            digitAllowMulti: byId("digitAllowMulti"),
            digitRecognizeBtn: byId("digitRecognizeBtn"),
            digitRecognizeInsertBtn: byId("digitRecognizeInsertBtn"),
            digitInsertBtn: byId("digitInsertBtn"),
            digitErrorMsg: byId("digitErrorMsg"),
            digitResultBox: byId("digitResultBox"),
            digitResultValue: byId("digitResultValue"),
            digitConfidenceValue: byId("digitConfidenceValue"),
            digitConfidenceBar: byId("digitConfidenceBar"),
            digitResultWarnings: byId("digitResultWarnings"),
            digitCandidates: byId("digitCandidates")
        };
    }

    function applyTheme(theme, persist) {
        var resolved = theme === "dark" ? "dark" : "light";
        var root = global.document.documentElement;
        if (root && typeof root.setAttribute === "function") {
            root.setAttribute("data-theme", resolved);
        }
        if (dom.themeToggleBtn) {
            var isDark = resolved === "dark";
            dom.themeToggleBtn.setAttribute("aria-pressed", isDark ? "true" : "false");
            dom.themeToggleBtn.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
            dom.themeToggleBtn.title = isDark ? "Light mode" : "Dark mode";
        }
        if (persist) {
            try {
                if (global.localStorage) {
                    global.localStorage.setItem(THEME_STORAGE_KEY, resolved);
                }
            } catch (_e) {
                // Ignore restricted storage
            }
        }
    }

    function initTheme() {
        var stored = null;
        try {
            if (global.localStorage) {
                stored = global.localStorage.getItem(THEME_STORAGE_KEY);
            }
        } catch (_e) {
            stored = null;
        }
        if (stored === "dark" || stored === "light") {
            applyTheme(stored, false);
            return;
        }
        var prefersDark =
            global.matchMedia &&
            global.matchMedia("(prefers-color-scheme: dark)").matches;
        applyTheme(prefersDark ? "dark" : "light", false);
    }

    function syncUndoRedoButtons() {
        if (dom.undoBtn) {
            dom.undoBtn.disabled = !FSMApp.state.canUndo();
        }
        if (dom.redoBtn) {
            dom.redoBtn.disabled = !FSMApp.state.canRedo();
        }
    }

    function syncStep1ControlsFromStore() {
        var store = FSMApp.state.store;
        if (dom.machineTypeSelect) {
            dom.machineTypeSelect.value = store.machineType;
        }
        if (dom.numStatesInput) {
            dom.numStatesInput.value = String(store.numStates);
        }
        if (dom.pruneUnreachableStep1) {
            dom.pruneUnreachableStep1.checked = Boolean(store.pruneUnreachable);
        }
        if (dom.pruneUnreachableStep2) {
            dom.pruneUnreachableStep2.checked = Boolean(store.pruneUnreachable);
        }
        var symText = (store.inputSymbols || ["0", "1"]).join(", ");
        if (dom.inputSymbolsStep1) {
            dom.inputSymbolsStep1.value = symText;
        }
        if (dom.inputSymbolsStep2) {
            dom.inputSymbolsStep2.value = symText;
        }
        if (dom.step2MachineBadge) {
            dom.step2MachineBadge.textContent =
                store.machineType === "moore" ? "Moore" : "Mealy";
        }
        syncUndoRedoButtons();
        FSMApp.tableEditor.syncInitialStateSelectors();
    }

    function updateStepperIndicator(instant) {
        var indicator = dom.stepperIndicator;
        var activeIdx = (FSMApp.state.store.currentStep || 1) - 1;
        var activeBtn = dom.stepButtons[activeIdx];
        if (!indicator || !activeBtn) {
            return;
        }
        var left = activeBtn.offsetLeft;
        var width = activeBtn.offsetWidth;
        if (typeof left !== "number" || typeof width !== "number" || width <= 0) {
            return;
        }
        if (instant) {
            indicator.style.transition = "none";
        }
        indicator.style.width = width + "px";
        indicator.style.transform = "translate3d(" + left + "px, 0, 0)";
        indicator.classList.add("is-ready");
        if (instant) {
            // Force reflow before re-enabling smooth pill sliding
            void indicator.offsetWidth;
            indicator.style.transition = "";
        }
    }

    function goToStep(stepNum) {
        var store = FSMApp.state.store;
        if (stepNum === 3 && !store.lastResult) {
            return;
        }
        var prevStep = lastRenderedStep;
        var isInitial = prevStep === 0;
        var directionClass = "";
        if (!isInitial && stepNum !== prevStep) {
            directionClass = stepNum > prevStep ? "enter-next" : "enter-prev";
        }

        store.currentStep = stepNum;
        lastRenderedStep = stepNum;

        dom.stepPanels.forEach(function (panel, idx) {
            if (!panel) {
                return;
            }
            var active = idx + 1 === stepNum;
            panel.classList.remove("enter-next", "enter-prev");
            panel.classList.toggle("hidden", !active);
            if (active && directionClass) {
                panel.classList.add(directionClass);
            }
        });

        dom.stepButtons.forEach(function (btn, idx) {
            if (!btn) {
                return;
            }
            var targetStep = idx + 1;
            var isActive = targetStep === stepNum;
            var isCompleted = targetStep < stepNum || (targetStep === 3 && Boolean(store.lastResult));
            btn.classList.toggle("active", isActive);
            btn.classList.toggle("completed", isCompleted && !isActive);
            btn.setAttribute("aria-current", isActive ? "step" : "false");
            if (targetStep === 3) {
                btn.disabled = !store.lastResult;
            }
        });

        updateStepperIndicator(isInitial);

        if (stepNum === 1) {
            syncStep1ControlsFromStore();
        } else if (stepNum === 2) {
            syncStep1ControlsFromStore();
            FSMApp.tableEditor.render();
        }

        if (!isInitial && stepNum !== prevStep && typeof global.scrollTo === "function") {
            var prefersReduced =
                global.matchMedia &&
                global.matchMedia("(prefers-reduced-motion: reduce)").matches;
            try {
                global.scrollTo({
                    top: 0,
                    behavior: prefersReduced ? "auto" : "smooth"
                });
            } catch (_e) {
                global.scrollTo(0, 0);
            }
        }
    }

    function handleStep1Proceed() {
        if (dom.step1Error) {
            dom.step1Error.textContent = "";
            dom.step1Error.classList.add("hidden");
        }
        var rawN = parseInt(dom.numStatesInput ? dom.numStatesInput.value : "4", 10);
        if (isNaN(rawN) || rawN < 1 || rawN > 30) {
            if (dom.step1Error) {
                dom.step1Error.textContent = "States must be between 1 and 30.";
                dom.step1Error.classList.remove("hidden");
            }
            return;
        }

        var selectedType =
            dom.machineTypeSelect && dom.machineTypeSelect.value === "moore"
                ? "moore"
                : "mealy";

        var store = FSMApp.state.store;
        var parsedSyms = dom.inputSymbolsStep1
            ? FSMApp.state.parseInputSymbols(dom.inputSymbolsStep1.value)
            : { ok: true, symbols: store.inputSymbols };
        if (!parsedSyms.ok) {
            if (dom.step1Error) {
                dom.step1Error.textContent = parsedSyms.error;
                dom.step1Error.classList.remove("hidden");
            }
            return;
        }

        if (dom.pruneUnreachableStep1) {
            store.pruneUnreachable = Boolean(dom.pruneUnreachableStep1.checked);
        }
        if (dom.initialStateStep1 && dom.initialStateStep1.value) {
            store.initialState = dom.initialStateStep1.value;
        }

        // Preserve edited rows across Step 2 -> Step 1 -> Step 2 back-navigation!
        FSMApp.state.reconcileRows(rawN, selectedType, parsedSyms.symbols);
        FSMApp.tableEditor.clearErrors();
        goToStep(2);
    }

    function handlePresetLoad(presetId) {
        var preset = FSMApp.state.applyPreset(presetId);
        if (!preset) {
            return;
        }
        FSMApp.tableEditor.clearErrors();
        setScanStatus("", "neutral");
        syncStep1ControlsFromStore();
        goToStep(2);
    }

    function setScanStatus(message, tone) {
        if (!dom.scanStatus) {
            return;
        }
        dom.scanStatus.textContent = message;
        dom.scanStatus.classList.remove(
            "status-neutral",
            "status-loading",
            "status-success",
            "status-error"
        );
        if (message) {
            dom.scanStatus.classList.add("status-" + (tone || "neutral"));
        }
    }

    function handleScanFileSelection(file) {
        selectedScanFile = file || null;
        setScanStatus("", "neutral");
        if (!file) {
            if (dom.scanPreview) {
                dom.scanPreview.src = "";
                dom.scanPreview.classList.add("hidden");
            }
            return;
        }
        setScanStatus(file.name, "neutral");
        if (dom.scanPreview) {
            var reader = new FileReader();
            reader.onload = function (ev) {
                dom.scanPreview.src = ev.target.result;
                dom.scanPreview.classList.remove("hidden");
            };
            reader.readAsDataURL(file);
        }
    }

    async function handleScanSubmit() {
        var file =
            selectedScanFile ||
            (dom.imageInput && dom.imageInput.files && dom.imageInput.files[0]);

        if (!file) {
            setScanStatus("Choose an image first.", "error");
            return;
        }

        var mode = dom.scanModeSelect ? dom.scanModeSelect.value : "auto";

        try {
            if (dom.scanBtn) {
                dom.scanBtn.disabled = true;
            }
            setScanStatus("Scanning...", "loading");

            var scanData = await FSMApp.api.scanTableImage(file, mode);
            FSMApp.state.applyScanResult(scanData);
            FSMApp.tableEditor.clearErrors();
            syncStep1ControlsFromStore();
            FSMApp.tableEditor.render();

            var confPct = Math.round((Number(scanData.confidence) || 0) * 100);
            var warningText =
                Array.isArray(scanData.warnings) && scanData.warnings.length > 0
                    ? " \u00b7 " + scanData.warnings.join(" ")
                    : "";
            setScanStatus(
                "Scan complete \u00b7 " +
                    String(scanData.detected_type || "").toUpperCase() +
                    " (" +
                    confPct +
                    "%)" +
                    warningText,
                "success"
            );
        } catch (err) {
            var codeStr = err && err.code ? "[" + err.code + "] " : "";
            setScanStatus(
                "Scan failed: " + codeStr + (err && err.message ? err.message : "Unknown error."),
                "error"
            );
        } finally {
            if (dom.scanBtn) {
                dom.scanBtn.disabled = false;
            }
        }
    }

    function setMinimizeLoading(loading) {
        if (dom.minimizeBtn) {
            dom.minimizeBtn.disabled = loading;
        }
        if (dom.minimizeSpinner) {
            dom.minimizeSpinner.classList.toggle("hidden", !loading);
        }
    }

    async function handleRunMinimization() {
        if (!FSMApp.tableEditor.validateClientSide()) {
            return;
        }

        var store = FSMApp.state.store;
        if (dom.initialStateStep2 && dom.initialStateStep2.value) {
            store.initialState = dom.initialStateStep2.value;
        }
        if (dom.pruneUnreachableStep2) {
            store.pruneUnreachable = Boolean(dom.pruneUnreachableStep2.checked);
        }

        var payload = FSMApp.state.buildMinimizePayload();

        try {
            setMinimizeLoading(true);
            var result = await FSMApp.api.minimizeFsm(payload);
            FSMApp.renderer.renderResults(result);
            goToStep(3);
        } catch (err) {
            FSMApp.tableEditor.highlightServerError(err);
        } finally {
            setMinimizeLoading(false);
        }
    }

    function handleReset() {
        var store = FSMApp.state.store;
        if (FSMApp.simulator && typeof FSMApp.simulator.stopPlay === "function") {
            FSMApp.simulator.stopPlay();
        }
        FSMApp.state.clearDraft();
        FSMApp.state.clearHistory();
        store.machineType = "mealy";
        store.inputSymbols = ["0", "1"];
        store.numStates = 4;
        store.rows = [];
        store.initialState = "a";
        store.pruneUnreachable = false;
        store.lastResult = null;
        store.selectedPass = 0;
        store.viewAllPasses = false;
        selectedScanFile = null;

        if (dom.imageInput) {
            dom.imageInput.value = "";
        }
        if (dom.scanPreview) {
            dom.scanPreview.src = "";
            dom.scanPreview.classList.add("hidden");
        }
        setScanStatus("", "neutral");
        FSMApp.tableEditor.clearErrors();
        FSMApp.state.reconcileRows(4, "mealy", ["0", "1"]);
        syncStep1ControlsFromStore();
        goToStep(1);
    }

    function handleStep2SymbolsChange() {
        if (!dom.inputSymbolsStep2) {
            return;
        }
        var parsed = FSMApp.state.parseInputSymbols(dom.inputSymbolsStep2.value);
        if (!parsed.ok) {
            FSMApp.tableEditor.showValidationError(parsed.error, []);
            return;
        }
        FSMApp.state.pushHistory();
        FSMApp.state.setInputSymbols(parsed.symbols);
        FSMApp.tableEditor.clearErrors();
        syncStep1ControlsFromStore();
        FSMApp.tableEditor.render();
    }

    function handleUndo() {
        if (FSMApp.state.undo()) {
            FSMApp.tableEditor.clearErrors();
            syncStep1ControlsFromStore();
            FSMApp.tableEditor.render();
        }
    }

    function handleRedo() {
        if (FSMApp.state.redo()) {
            FSMApp.tableEditor.clearErrors();
            syncStep1ControlsFromStore();
            FSMApp.tableEditor.render();
        }
    }

    function handleGlobalPaste(ev) {
        var cd = ev.clipboardData;
        if (!cd || !cd.items) {
            return;
        }
        var imageFile = null;
        for (var i = 0; i < cd.items.length; i++) {
            var item = cd.items[i];
            if (item && item.type && item.type.indexOf("image/") === 0 && typeof item.getAsFile === "function") {
                imageFile = item.getAsFile();
                break;
            }
        }
        if (!imageFile) {
            return;
        }
        if (FSMApp.digitPad && FSMApp.digitPad.isOpen && FSMApp.digitPad.isOpen()) {
            ev.preventDefault();
            FSMApp.digitPad.handlePastedImage(imageFile);
        } else if (FSMApp.state.store.currentStep === 2) {
            ev.preventDefault();
            handleScanFileSelection(imageFile);
            setScanStatus("Pasted image ready.", "neutral");
        }
    }

    async function loadHealthStatus() {
        if (!dom.healthBadge) {
            return;
        }
        try {
            var health = await FSMApp.api.checkHealth();
            FSMApp.state.store.health = health;
            var localReady = Boolean(health.local_digit_model_ready);
            var geminiReady = Boolean(health.gemini_configured);
            // Short visible label; the dot color plus the title/aria-label carry the full status.
            var detail =
                "Local AI " +
                (localReady ? "ready" : "unavailable") +
                (geminiReady ? ", Gemini configured" : "");
            var label;
            if (localReady && geminiReady) {
                label = "AI \u00b7 Gemini";
            } else if (localReady) {
                label = "AI";
            } else if (geminiReady) {
                label = "Gemini";
            } else {
                label = "AI off";
            }
            dom.healthBadge.textContent = label;
            dom.healthBadge.title = detail;
            dom.healthBadge.setAttribute("aria-label", detail);
            dom.healthBadge.classList.toggle("badge-ready", localReady || geminiReady);
        } catch (_err) {
            dom.healthBadge.textContent = "AI off";
            dom.healthBadge.title = "AI service unreachable";
            dom.healthBadge.setAttribute("aria-label", "AI service unreachable");
            dom.healthBadge.classList.remove("badge-ready");
        }
    }

    function wireEvents() {
        // Stepper header direct navigation
        if (dom.stepButtons[0]) {
            dom.stepButtons[0].addEventListener("click", function () {
                goToStep(1);
            });
        }
        if (dom.stepButtons[1]) {
            dom.stepButtons[1].addEventListener("click", function () {
                if (FSMApp.state.store.rows.length === 0) {
                    FSMApp.state.reconcileRows(
                        dom.numStatesInput ? dom.numStatesInput.value : 4,
                        dom.machineTypeSelect ? dom.machineTypeSelect.value : "mealy"
                    );
                }
                goToStep(2);
            });
        }
        if (dom.stepButtons[2]) {
            dom.stepButtons[2].addEventListener("click", function () {
                if (FSMApp.state.store.lastResult) {
                    goToStep(3);
                }
            });
        }

        // Step 1
        if (dom.step1NextBtn) {
            dom.step1NextBtn.addEventListener("click", handleStep1Proceed);
        }
        if (dom.initialStateStep1) {
            dom.initialStateStep1.addEventListener("change", function () {
                FSMApp.state.store.initialState = dom.initialStateStep1.value;
            });
        }
        if (dom.pruneUnreachableStep1) {
            dom.pruneUnreachableStep1.addEventListener("change", function () {
                FSMApp.state.store.pruneUnreachable = Boolean(dom.pruneUnreachableStep1.checked);
            });
        }

        Array.prototype.forEach.call(dom.presetButtons, function (btn) {
            btn.addEventListener("click", function () {
                var id = btn.getAttribute("data-preset-id");
                handlePresetLoad(id);
            });
        });

        if (dom.themeToggleBtn) {
            dom.themeToggleBtn.addEventListener("click", function () {
                var curr = global.document.documentElement.getAttribute("data-theme");
                applyTheme(curr === "dark" ? "light" : "dark", true);
            });
        }

        // Step 2
        if (dom.addRowBtn) {
            dom.addRowBtn.addEventListener("click", function () {
                FSMApp.tableEditor.addRow();
            });
        }
        if (dom.undoBtn) {
            dom.undoBtn.addEventListener("click", handleUndo);
        }
        if (dom.redoBtn) {
            dom.redoBtn.addEventListener("click", handleRedo);
        }
        if (dom.inputSymbolsStep2) {
            dom.inputSymbolsStep2.addEventListener("change", handleStep2SymbolsChange);
        }
        if (dom.initialStateStep2) {
            dom.initialStateStep2.addEventListener("change", function () {
                FSMApp.state.store.initialState = dom.initialStateStep2.value;
                FSMApp.state.saveDraft();
            });
        }
        if (dom.pruneUnreachableStep2) {
            dom.pruneUnreachableStep2.addEventListener("change", function () {
                FSMApp.state.store.pruneUnreachable = Boolean(dom.pruneUnreachableStep2.checked);
                FSMApp.state.saveDraft();
            });
        }
        if (dom.backToStep1Btn) {
            dom.backToStep1Btn.addEventListener("click", function () {
                goToStep(1);
            });
        }
        if (dom.resetBtn) {
            dom.resetBtn.addEventListener("click", handleReset);
        }
        if (dom.minimizeBtn) {
            dom.minimizeBtn.addEventListener("click", handleRunMinimization);
        }

        // AI Scan upload + drag-and-drop
        if (dom.imageInput) {
            dom.imageInput.addEventListener("change", function () {
                var f = dom.imageInput.files && dom.imageInput.files[0];
                handleScanFileSelection(f);
            });
        }
        if (dom.dropZone) {
            dom.dropZone.addEventListener("dragover", function (ev) {
                ev.preventDefault();
                dom.dropZone.classList.add("drag-over");
            });
            dom.dropZone.addEventListener("dragleave", function () {
                dom.dropZone.classList.remove("drag-over");
            });
            dom.dropZone.addEventListener("drop", function (ev) {
                ev.preventDefault();
                dom.dropZone.classList.remove("drag-over");
                var files = ev.dataTransfer && ev.dataTransfer.files;
                if (files && files.length > 0) {
                    handleScanFileSelection(files[0]);
                }
            });
        }
        if (dom.scanBtn) {
            dom.scanBtn.addEventListener("click", handleScanSubmit);
        }

        // Step 3
        if (dom.backToStep2Btn) {
            dom.backToStep2Btn.addEventListener("click", function () {
                goToStep(2);
            });
        }
        if (dom.startOverBtn) {
            dom.startOverBtn.addEventListener("click", handleReset);
        }

        if (typeof global.addEventListener === "function") {
            global.addEventListener("resize", function () {
                updateStepperIndicator(true);
            });
        }

        global.document.addEventListener("paste", handleGlobalPaste);
        global.document.addEventListener("keydown", function (ev) {
            if (FSMApp.state.store.currentStep !== 2) {
                return;
            }
            if (FSMApp.digitPad && FSMApp.digitPad.isOpen && FSMApp.digitPad.isOpen()) {
                return;
            }
            var mod = ev.ctrlKey || ev.metaKey;
            if (!mod) {
                return;
            }
            var k = String(ev.key || "").toLowerCase();
            if (k === "z" && !ev.shiftKey) {
                ev.preventDefault();
                handleUndo();
            } else if ((k === "z" && ev.shiftKey) || k === "y") {
                ev.preventDefault();
                handleRedo();
            }
        });
    }

    function bootstrap() {
        collectDom();
        initTheme();

        var restored = FSMApp.state.loadDraft();
        if (!restored) {
            FSMApp.state.reconcileRows(4, "mealy", ["0", "1"]);
        }
        FSMApp.state.onHistoryChange(syncUndoRedoButtons);

        FSMApp.digitPad.init({
            backdrop: dom.digitModalBackdrop,
            closeBtn: dom.digitModalClose,
            targetLabel: dom.digitTargetLabel,
            tabDrawBtn: dom.digitTabDraw,
            tabUploadBtn: dom.digitTabUpload,
            drawPanel: dom.digitDrawPanel,
            uploadPanel: dom.digitUploadPanel,
            canvas: dom.digitCanvas,
            clearCanvasBtn: dom.digitClearBtn,
            fileInput: dom.digitFileInput,
            uploadPreview: dom.digitUploadPreview,
            binaryOnlyCheckbox: dom.digitBinaryOnly,
            allowMultiCheckbox: dom.digitAllowMulti,
            recognizeBtn: dom.digitRecognizeBtn,
            recognizeInsertBtn: dom.digitRecognizeInsertBtn,
            insertBtn: dom.digitInsertBtn,
            errorMsg: dom.digitErrorMsg,
            resultBox: dom.digitResultBox,
            resultDigit: dom.digitResultValue,
            confidenceValue: dom.digitConfidenceValue,
            confidenceBar: dom.digitConfidenceBar,
            resultWarnings: dom.digitResultWarnings,
            candidatesBox: dom.digitCandidates
        });

        FSMApp.tableEditor.init({
            theadRow: dom.fsmInputHeadRow,
            tbody: dom.fsmInputBody,
            out0Header: dom.out0Header,
            out1Header: dom.out1Header,
            errorBox: dom.inputError,
            initialStateSelects: [dom.initialStateStep1, dom.initialStateStep2],
            numStatesInput: dom.numStatesInput,
            rowCountBadge: dom.rowCountBadge,
            onOpenDigitPad: function (rowIndex, fieldName, inputEl) {
                FSMApp.digitPad.openForCell(rowIndex, fieldName, inputEl);
            }
        });

        if (FSMApp.diagram) {
            FSMApp.diagram.init({
                container: dom.stateDiagramContainer,
                modeButtons: dom.diagramModeButtons,
                exportBtn: dom.exportSvgBtn
            });
        }

        if (FSMApp.simulator) {
            FSMApp.simulator.init({
                input: dom.simInput,
                stepBtn: dom.simStepBtn,
                playBtn: dom.simPlayBtn,
                resetBtn: dom.simResetBtn,
                errorBox: dom.simError,
                traceBox: dom.simTraceBox
            });
        }

        FSMApp.renderer.init({
            kpiStrip: dom.kpiStrip,
            reachabilityBanner: dom.reachabilityBanner,
            partitionsContainer: dom.partitionsContainer,
            passSlider: dom.passSlider,
            prevPassBtn: dom.prevPassBtn,
            nextPassBtn: dom.nextPassBtn,
            passLabel: dom.passLabel,
            viewAllToggle: dom.viewAllToggle,
            implicationViewer: dom.implicationViewer,
            minimizedTableWrap: dom.minimizedTableWrap,
            exportJsonBtn: dom.exportJsonBtn,
            exportCsvBtn: dom.exportCsvBtn,
            exportMoreBtn: dom.exportMoreBtn,
            exportMenu: dom.exportMenu,
            exportFormatBtns: dom.exportFormatBtns,
            exportModalBackdrop: dom.exportModalBackdrop,
            exportModalTitle: dom.exportModalTitle,
            exportModalClose: dom.exportModalClose,
            exportPreviewCode: dom.exportPreviewCode,
            exportCopyBtn: dom.exportCopyBtn,
            exportDownloadBtn: dom.exportDownloadBtn
        });

        wireEvents();
        syncStep1ControlsFromStore();
        goToStep(1);
        loadHealthStatus();
    }

    FSMApp.main = {
        bootstrap: bootstrap,
        goToStep: goToStep
    };

    if (global.document.readyState === "loading") {
        global.document.addEventListener("DOMContentLoaded", bootstrap);
    } else {
        bootstrap();
    }
})(window);
