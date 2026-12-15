/**
 * renderer.js — Renders Step 3 results: KPIs, reachability warnings, equivalence partitions,
 * interactive implication table pass viewer, minimized FSM table, and JSON/CSV exports.
 * Classic script attaching to window.FSMApp.renderer.
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    var dom = {};

    function init(elements) {
        dom = elements;

        if (dom.passSlider) {
            dom.passSlider.addEventListener("input", function () {
                var store = FSMApp.state.store;
                store.selectedPass = parseInt(dom.passSlider.value, 10) || 0;
                renderImplicationViewer();
            });
        }

        if (dom.prevPassBtn) {
            dom.prevPassBtn.addEventListener("click", function () {
                var store = FSMApp.state.store;
                if (store.selectedPass > 0) {
                    store.selectedPass -= 1;
                    renderImplicationViewer();
                }
            });
        }

        if (dom.nextPassBtn) {
            dom.nextPassBtn.addEventListener("click", function () {
                var store = FSMApp.state.store;
                var maxPass = getMaxPassIndex(store.lastResult);
                if (store.selectedPass < maxPass) {
                    store.selectedPass += 1;
                    renderImplicationViewer();
                }
            });
        }

        if (dom.viewAllToggle) {
            dom.viewAllToggle.addEventListener("change", function () {
                FSMApp.state.store.viewAllPasses = Boolean(dom.viewAllToggle.checked);
                renderImplicationViewer();
            });
        }

        if (dom.exportJsonBtn) {
            dom.exportJsonBtn.addEventListener("click", handleExportJson);
        }

        if (dom.exportCsvBtn) {
            dom.exportCsvBtn.addEventListener("click", handleExportCsv);
        }

        if (dom.exportMoreBtn && dom.exportMenu) {
            dom.exportMoreBtn.addEventListener("click", function (ev) {
                ev.stopPropagation();
                var willOpen = dom.exportMenu.classList.contains("hidden");
                dom.exportMenu.classList.toggle("hidden", !willOpen);
                dom.exportMoreBtn.setAttribute("aria-expanded", willOpen ? "true" : "false");
            });
            global.document.addEventListener("click", function () {
                if (dom.exportMenu && !dom.exportMenu.classList.contains("hidden")) {
                    dom.exportMenu.classList.add("hidden");
                    dom.exportMoreBtn.setAttribute("aria-expanded", "false");
                }
            });
        }

        Array.prototype.forEach.call(dom.exportFormatBtns || [], function (btn) {
            btn.addEventListener("click", function (ev) {
                ev.stopPropagation();
                var fmt = btn.getAttribute("data-export-format");
                if (dom.exportMenu) {
                    dom.exportMenu.classList.add("hidden");
                }
                if (dom.exportMoreBtn) {
                    dom.exportMoreBtn.setAttribute("aria-expanded", "false");
                }
                openExportModal(fmt);
            });
        });

        if (dom.exportModalClose) {
            dom.exportModalClose.addEventListener("click", closeExportModal);
        }
        if (dom.exportModalBackdrop) {
            dom.exportModalBackdrop.addEventListener("click", function (ev) {
                if (ev.target === dom.exportModalBackdrop) {
                    closeExportModal();
                }
            });
        }
        if (dom.exportCopyBtn) {
            dom.exportCopyBtn.addEventListener("click", handleCopyExport);
        }
        if (dom.exportDownloadBtn) {
            dom.exportDownloadBtn.addEventListener("click", handleDownloadExport);
        }
        global.document.addEventListener("keydown", function (ev) {
            if (
                ev.key === "Escape" &&
                dom.exportModalBackdrop &&
                !dom.exportModalBackdrop.classList.contains("hidden")
            ) {
                closeExportModal();
            }
        });
    }

    var currentExportPayload = null;

    function openExportModal(format) {
        var result = FSMApp.state.store.lastResult;
        if (!result || !FSMApp.exporters) {
            return;
        }
        var payload = FSMApp.exporters.generate(
            format,
            result,
            FSMApp.state.store.initialState
        );
        currentExportPayload = payload;
        if (dom.exportModalTitle) {
            dom.exportModalTitle.textContent = payload.title;
        }
        if (dom.exportPreviewCode) {
            dom.exportPreviewCode.textContent = payload.content;
        }
        if (dom.exportCopyBtn) {
            dom.exportCopyBtn.textContent = "Copy";
        }
        if (dom.exportModalBackdrop) {
            dom.exportModalBackdrop.classList.remove("hidden");
        }
        if (dom.exportModalClose) {
            dom.exportModalClose.focus();
        }
    }

    function closeExportModal() {
        if (dom.exportModalBackdrop) {
            dom.exportModalBackdrop.classList.add("hidden");
        }
    }

    function handleCopyExport() {
        if (!currentExportPayload || !currentExportPayload.content) {
            return;
        }
        var nav = global.navigator;
        if (nav && nav.clipboard && typeof nav.clipboard.writeText === "function") {
            nav.clipboard.writeText(currentExportPayload.content).then(function () {
                if (dom.exportCopyBtn) {
                    dom.exportCopyBtn.textContent = "Copied";
                    setTimeout(function () {
                        if (dom.exportCopyBtn) {
                            dom.exportCopyBtn.textContent = "Copy";
                        }
                    }, 1600);
                }
            }).catch(function () {});
        }
    }

    function handleDownloadExport() {
        if (!currentExportPayload || !currentExportPayload.content) {
            return;
        }
        triggerDownload(
            currentExportPayload.filename,
            currentExportPayload.mimeType,
            currentExportPayload.content
        );
    }

    function clearElement(el) {
        if (!el) {
            return;
        }
        while (el.firstChild) {
            el.removeChild(el.firstChild);
        }
    }

    function getMaxPassIndex(result) {
        if (!result || !Array.isArray(result.passes) || result.passes.length === 0) {
            return 0;
        }
        return result.passes.length - 1;
    }

    function formatPairLabel(activeStates, pair) {
        if (!Array.isArray(pair) || pair.length < 2) {
            return "(?,?)";
        }
        var a = Math.min(pair[0], pair[1]);
        var b = Math.max(pair[0], pair[1]);
        var sA = activeStates[a] !== undefined ? activeStates[a] : String(a);
        var sB = activeStates[b] !== undefined ? activeStates[b] : String(b);
        return "(" + sA + "," + sB + ")";
    }

    function renderResults(result) {
        var store = FSMApp.state.store;
        store.lastResult = result;
        store.selectedPass = getMaxPassIndex(result);
        store.viewAllPasses = false;
        if (dom.viewAllToggle) {
            dom.viewAllToggle.checked = false;
        }

        renderKpis(result);
        renderWarnings(result);
        if (FSMApp.diagram) {
            FSMApp.diagram.render(result, store.rows, store.initialState);
        }
        if (FSMApp.simulator) {
            FSMApp.simulator.configure(result, store.rows, store.initialState);
        }
        renderPartitions(result);
        renderImplicationViewer();
        renderMinimizedTable(result);
    }

    function renderKpis(result) {
        if (!dom.kpiStrip) {
            return;
        }
        clearElement(dom.kpiStrip);
        var stats = result.stats || {};
        var reductionPct = Number(stats.reduction_percent) || 0;
        var cards = [
            {
                label: "Original",
                value: String(stats.original_count !== undefined ? stats.original_count : result.original_states.length),
                meta: result.machine_type === "moore" ? "Moore" : "Mealy"
            },
            {
                label: "Minimized",
                value: String(stats.minimized_count !== undefined ? stats.minimized_count : result.equivalence_classes.length),
                meta: ""
            },
            {
                label: "Reduced",
                value: String(Math.round(reductionPct * 10) / 10) + "%",
                meta: ""
            },
            {
                label: "Passes",
                value: String(stats.pass_count !== undefined ? stats.pass_count : result.passes.length),
                meta: ""
            }
        ];

        cards.forEach(function (item) {
            var card = document.createElement("div");
            card.className = "kpi-card";

            var labelEl = document.createElement("div");
            labelEl.className = "kpi-label";
            labelEl.textContent = item.label;

            var valueRow = document.createElement("div");
            valueRow.className = "kpi-value-row";

            var valueEl = document.createElement("span");
            valueEl.className = "kpi-value";
            valueEl.textContent = item.value;
            valueRow.appendChild(valueEl);

            if (item.meta) {
                var metaEl = document.createElement("span");
                metaEl.className = "kpi-meta";
                metaEl.textContent = item.meta;
                valueRow.appendChild(metaEl);
            }

            card.appendChild(labelEl);
            card.appendChild(valueRow);
            dom.kpiStrip.appendChild(card);
        });
    }

    function renderWarnings(result) {
        if (!dom.reachabilityBanner) {
            return;
        }
        clearElement(dom.reachabilityBanner);
        var hasUnreachable =
            Array.isArray(result.unreachable_states) && result.unreachable_states.length > 0;
        var hasWarnings = Array.isArray(result.warnings) && result.warnings.length > 0;

        if (!hasUnreachable && !hasWarnings) {
            dom.reachabilityBanner.classList.add("hidden");
            return;
        }

        dom.reachabilityBanner.classList.remove("hidden");
        dom.reachabilityBanner.textContent = hasWarnings
            ? result.warnings.join(" ")
            : "Unreachable: " + result.unreachable_states.join(", ");
    }

    function renderPartitions(result) {
        if (!dom.partitionsContainer) {
            return;
        }
        clearElement(dom.partitionsContainer);

        var classes = Array.isArray(result.equivalence_classes) ? result.equivalence_classes : [];
        classes.forEach(function (group, gIdx) {
            var rep = group[0];
            var isMerged = group.length > 1;

            var card = document.createElement("div");
            card.className = isMerged ? "partition-card partition-merged" : "partition-card";
            card.setAttribute("data-eq-group", String(gIdx));
            card.setAttribute("tabindex", "0");

            var eqStyle =
                isMerged && FSMApp.diagram && typeof FSMApp.diagram.getEqStyleForGroup === "function"
                    ? FSMApp.diagram.getEqStyleForGroup(gIdx)
                    : null;

            if (eqStyle) {
                card.style.backgroundColor = eqStyle.fill;
                card.style.borderColor = eqStyle.stroke + "55";
                var dot = document.createElement("span");
                dot.className = "partition-dot";
                dot.setAttribute("aria-hidden", "true");
                dot.style.backgroundColor = eqStyle.dot;
                card.appendChild(dot);
            }

            var groupText = document.createElement("span");
            groupText.className = "partition-set";
            groupText.textContent = "{" + group.join(", ") + "}";
            card.appendChild(groupText);

            // Only merged classes need an explicit representative; {b} -> b is redundant.
            if (isMerged) {
                var arrow = document.createElement("span");
                arrow.className = "partition-arrow";
                arrow.setAttribute("aria-hidden", "true");
                arrow.textContent = "\u2192";

                var repBadge = document.createElement("span");
                repBadge.className = "partition-rep";
                repBadge.textContent = rep;
                if (eqStyle) {
                    repBadge.style.color = eqStyle.text;
                }

                card.appendChild(arrow);
                card.appendChild(repBadge);
            }

            if (FSMApp.diagram && typeof FSMApp.diagram.applyHighlight === "function") {
                card.addEventListener("mouseenter", function () {
                    FSMApp.diagram.applyHighlight({ eqGroup: gIdx, diagramKey: null, stateName: null });
                });
                card.addEventListener("mouseleave", function () {
                    FSMApp.diagram.clearHighlight();
                });
                card.addEventListener("focus", function () {
                    FSMApp.diagram.applyHighlight({ eqGroup: gIdx, diagramKey: null, stateName: null });
                });
                card.addEventListener("blur", function () {
                    FSMApp.diagram.clearHighlight();
                });
            }

            dom.partitionsContainer.appendChild(card);
        });
    }

    function buildSinglePassTable(result, passIndex) {
        var activeStates = result.active_states || [];
        var m = activeStates.length;
        var finalTable = result.final_table || [];

        var wrapper = document.createElement("div");
        wrapper.className = "impl-table-block";

        if (FSMApp.state.store.viewAllPasses) {
            var heading = document.createElement("h4");
            heading.className = "impl-pass-heading";
            heading.textContent = "Pass " + (passIndex + 1);
            wrapper.appendChild(heading);
        }

        if (m <= 1) {
            var note = document.createElement("p");
            note.className = "muted-note";
            note.textContent = "No pairs to compare.";
            wrapper.appendChild(note);
            return wrapper;
        }

        var scrollWrap = document.createElement("div");
        scrollWrap.className = "impl-table-container";

        var table = document.createElement("table");
        table.className = "impl-table";
        table.setAttribute(
            "aria-label",
            "Implication table, pass " + (passIndex + 1)
        );

        var tbody = document.createElement("tbody");

        for (var i = 1; i < m; i++) {
            var tr = document.createElement("tr");

            var rowTh = document.createElement("th");
            rowTh.scope = "row";
            rowTh.textContent = activeStates[i];
            tr.appendChild(rowTh);

            for (var j = 0; j < i; j++) {
                var td = document.createElement("td");
                var cell = finalTable[i] && finalTable[i][j];

                if (!cell) {
                    td.className = "empty-cell";
                    tr.appendChild(td);
                    continue;
                }

                var crossedInThisOrEarlierPass =
                    cell.is_invalid && cell.cross_pass >= 0 && cell.cross_pass <= passIndex;

                if (crossedInThisOrEarlierPass) {
                    var toneClass = cell.cross_pass === 0 ? "pass-diff" : "pass-implied";
                    td.className = "impl-cell invalid-cell " + toneClass;
                    if (cell.cross_pass === passIndex && passIndex > 0) {
                        td.classList.add("newly-crossed");
                    }

                    var badge = document.createElement("span");
                    badge.className =
                        cell.cross_pass === 0 ? "cell-badge badge-x0" : "cell-badge badge-xn";
                    badge.setAttribute("aria-hidden", "true");
                    badge.textContent = "\u00d7";
                    td.appendChild(badge);

                    if (cell.cross_pass === 0) {
                        // Color + legend already convey "outputs differ"; keep text out of the cell.
                        td.title = "Outputs differ";
                        var srDiff = document.createElement("span");
                        srDiff.className = "sr-only";
                        srDiff.textContent = "Outputs differ";
                        td.appendChild(srDiff);
                    } else {
                        var reasonSpan = document.createElement("span");
                        reasonSpan.className = "reason-text";
                        reasonSpan.textContent = cell.failed_reason
                            ? formatPairLabel(activeStates, cell.failed_reason)
                            : "P" + (cell.cross_pass + 1);
                        td.title = "Crossed in pass " + (cell.cross_pass + 1);
                        td.appendChild(reasonSpan);
                    }
                } else if (!cell.dependencies || cell.dependencies.length === 0) {
                    td.className = "impl-cell valid-cell";
                    var okBadge = document.createElement("span");
                    okBadge.className = "cell-badge badge-ok";
                    okBadge.setAttribute("aria-hidden", "true");
                    okBadge.textContent = "\u2713";
                    td.title = "Equivalent";
                    var srOk = document.createElement("span");
                    srOk.className = "sr-only";
                    srOk.textContent = "Equivalent";
                    td.appendChild(okBadge);
                    td.appendChild(srOk);
                } else {
                    td.className = "impl-cell dep-cell";
                    cell.dependencies.forEach(function (dep) {
                        var depLine = document.createElement("span");
                        depLine.className = "dep-pair";
                        depLine.textContent = formatPairLabel(activeStates, dep);
                        td.appendChild(depLine);
                    });
                }

                tr.appendChild(td);
            }

            // Right-side filler cells to maintain lower-triangular alignment
            for (var k = i; k < m - 1; k++) {
                var emptyTd = document.createElement("td");
                emptyTd.className = "empty-cell";
                tr.appendChild(emptyTd);
            }

            tbody.appendChild(tr);
        }

        // Bottom column headers
        var trBottom = document.createElement("tr");
        var corner = document.createElement("td");
        corner.className = "empty-cell";
        trBottom.appendChild(corner);

        for (var c = 0; c < m - 1; c++) {
            var colTh = document.createElement("th");
            colTh.scope = "col";
            colTh.textContent = activeStates[c];
            trBottom.appendChild(colTh);
        }
        tbody.appendChild(trBottom);
        table.appendChild(tbody);
        scrollWrap.appendChild(table);
        wrapper.appendChild(scrollWrap);
        return wrapper;
    }

    function renderImplicationViewer() {
        var store = FSMApp.state.store;
        var result = store.lastResult;
        if (!result || !dom.implicationViewer) {
            return;
        }

        var passes = Array.isArray(result.passes) ? result.passes : [];
        var maxPass = getMaxPassIndex(result);
        var isLocked = passes.length <= 1;

        if (store.selectedPass > maxPass) {
            store.selectedPass = maxPass;
        }
        if (store.selectedPass < 0) {
            store.selectedPass = 0;
        }

        if (dom.passSlider) {
            dom.passSlider.min = "0";
            dom.passSlider.max = String(maxPass);
            dom.passSlider.value = String(store.selectedPass);
            dom.passSlider.disabled = isLocked || store.viewAllPasses;
        }
        if (dom.prevPassBtn) {
            dom.prevPassBtn.disabled =
                isLocked || store.viewAllPasses || store.selectedPass <= 0;
        }
        if (dom.nextPassBtn) {
            dom.nextPassBtn.disabled =
                isLocked || store.viewAllPasses || store.selectedPass >= maxPass;
        }
        if (dom.passLabel) {
            // User-facing pass numbers are 1-based so they match the "Passes" KPI (passes.length).
            if (passes.length === 0) {
                dom.passLabel.textContent = "Pass \u2013";
            } else if (store.viewAllPasses) {
                dom.passLabel.textContent = "All passes";
            } else {
                dom.passLabel.textContent = "Pass " + (store.selectedPass + 1) + " / " + passes.length;
            }
        }

        clearElement(dom.implicationViewer);

        if (store.viewAllPasses && passes.length > 0) {
            for (var p = 0; p <= maxPass; p++) {
                dom.implicationViewer.appendChild(buildSinglePassTable(result, p));
            }
        } else {
            dom.implicationViewer.appendChild(
                buildSinglePassTable(result, store.selectedPass)
            );
        }
    }

    function renderMinimizedTable(result) {
        if (!dom.minimizedTableWrap) {
            return;
        }
        clearElement(dom.minimizedTableWrap);

        var isMealy = result.machine_type === "mealy";
        var syms = FSMApp.state.getResultSymbols(result);
        var table = document.createElement("table");
        table.className = "data-table minimized-table";

        var thead = document.createElement("thead");
        var headRow = document.createElement("tr");
        var headers = ["State"];
        syms.forEach(function (sym) {
            headers.push("Next (X=" + sym + ")");
        });
        if (isMealy) {
            syms.forEach(function (sym) {
                headers.push("Out (X=" + sym + ")");
            });
        } else {
            headers.push("Output");
        }

        headers.forEach(function (title) {
            var th = document.createElement("th");
            th.scope = "col";
            th.textContent = title;
            headRow.appendChild(th);
        });
        thead.appendChild(headRow);
        table.appendChild(thead);

        var tbody = document.createElement("tbody");
        var rows = Array.isArray(result.minimized_rows) ? result.minimized_rows : [];
        rows.forEach(function (row) {
            var tr = document.createElement("tr");

            var stateTd = document.createElement("td");
            stateTd.className = "state-rep-cell";
            stateTd.textContent = String(row.state);
            tr.appendChild(stateTd);

            syms.forEach(function (sym, idx) {
                var nextTd = document.createElement("td");
                nextTd.textContent = FSMApp.state.readResultNext(row, sym, idx);
                tr.appendChild(nextTd);
            });

            if (isMealy) {
                syms.forEach(function (sym, idx) {
                    var outTd = document.createElement("td");
                    outTd.textContent = FSMApp.state.readResultOut(row, sym, idx);
                    tr.appendChild(outTd);
                });
            } else {
                var mooreOutTd = document.createElement("td");
                mooreOutTd.textContent = FSMApp.state.readResultOut(row, syms[0], 0);
                tr.appendChild(mooreOutTd);
            }

            tbody.appendChild(tr);
        });

        table.appendChild(tbody);
        dom.minimizedTableWrap.appendChild(table);
    }

    function triggerDownload(filename, mimeType, content) {
        var blob = new Blob([content], { type: mimeType });
        var url = URL.createObjectURL(blob);
        var a = global.document.createElement("a");
        a.href = url;
        a.download = filename;
        global.document.body.appendChild(a);
        a.click();
        global.document.body.removeChild(a);
        setTimeout(function () {
            URL.revokeObjectURL(url);
        }, 1000);
    }

    function handleExportJson() {
        var result = FSMApp.state.store.lastResult;
        if (!result) {
            return;
        }
        triggerDownload(
            "minimized_fsm.json",
            "application/json;charset=utf-8",
            JSON.stringify(result, null, 2)
        );
    }

    function handleExportCsv() {
        var result = FSMApp.state.store.lastResult;
        if (!result) {
            return;
        }
        var csv = FSMApp.state.buildMinimizedCsv(result);
        triggerDownload("minimized_fsm.csv", "text/csv;charset=utf-8", csv);
    }

    FSMApp.renderer = {
        init: init,
        renderResults: renderResults,
        renderImplicationViewer: renderImplicationViewer
    };
})(window);
