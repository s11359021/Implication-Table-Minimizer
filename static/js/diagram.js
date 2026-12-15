/**
 * diagram.js — Zero-dependency SVG State Diagram visualizer for Original vs Minimized FSMs.
 * Supports equivalence-class color matching, cross-diagram hover/focus highlighting,
 * unreachable state notation, large-FSM scrollable auto-sizing, and standalone SVG export.
 * Classic script attaching to window.FSMApp.diagram (no ES module import/export).
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    var SVG_NS = "http://www.w3.org/2000/svg";
    var FONT_SANS = "'Space Grotesk', 'Segoe UI Variable', 'Segoe UI', system-ui, sans-serif";
    var FONT_MONO = "'JetBrains Mono', 'Cascadia Mono', ui-monospace, Consolas, monospace";

    // Curated WCAG-safe palette for merged equivalence classes (group.length > 1)
    var EQ_PALETTE = [
        { fill: "#eff6ff", stroke: "#2563eb", text: "#1e40af", dot: "#2563eb" }, // Cobalt
        { fill: "#ecfdf5", stroke: "#059669", text: "#065f46", dot: "#059669" }, // Emerald
        { fill: "#f5f3ff", stroke: "#7c3aed", text: "#5b21b6", dot: "#7c3aed" }, // Violet
        { fill: "#fffbeb", stroke: "#d97706", text: "#92400e", dot: "#d97706" }, // Amber
        { fill: "#fff1f2", stroke: "#e11d48", text: "#9f1239", dot: "#e11d48" }, // Rose
        { fill: "#f0fdfa", stroke: "#0d9488", text: "#115e59", dot: "#0d9488" }, // Teal
        { fill: "#eef2ff", stroke: "#4f46e5", text: "#3730a3", dot: "#4f46e5" }, // Indigo
        { fill: "#fff7ed", stroke: "#ea580c", text: "#9a3412", dot: "#ea580c" }  // Orange
    ];

    var SINGLETON_STYLE = {
        fill: "#ffffff",
        stroke: "#475569",
        text: "#0f172a",
        dot: "#94a3b8"
    };

    var UNREACHABLE_STYLE = {
        fill: "#f8fafc",
        stroke: "#94a3b8",
        text: "#64748b",
        dot: "#cbd5e1",
        dashed: true
    };

    var dom = {
        container: null,
        modeButtons: [],
        exportBtn: null
    };

    var state = {
        viewMode: "compare", // "compare" | "original" | "minimized"
        lastResult: null,
        lastOriginalRows: [],
        lastInitialState: "",
        eqColorByGroupIdx: {},
        eqGroupByState: {},
        activeHighlight: null // { eqGroup: number, diagramKey: string|null, stateName: string|null }
    };

    function createSvgEl(tag, attrs) {
        var el = global.document.createElementNS
            ? global.document.createElementNS(SVG_NS, tag)
            : global.document.createElement(tag);
        if (attrs) {
            Object.keys(attrs).forEach(function (k) {
                if (attrs[k] !== undefined && attrs[k] !== null) {
                    el.setAttribute(k, String(attrs[k]));
                }
            });
        }
        return el;
    }

    function escapeXml(str) {
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&apos;");
    }

    function clearEl(el) {
        if (!el) {
            return;
        }
        while (el.firstChild) {
            el.removeChild(el.firstChild);
        }
    }

    function init(elements) {
        dom.container = elements.container || null;
        dom.modeButtons = elements.modeButtons || [];
        dom.exportBtn = elements.exportBtn || null;

        Array.prototype.forEach.call(dom.modeButtons, function (btn) {
            btn.addEventListener("click", function () {
                var mode = btn.getAttribute("data-diagram-mode") || "compare";
                setViewMode(mode);
            });
        });

        if (dom.exportBtn) {
            dom.exportBtn.addEventListener("click", exportCurrentSvg);
        }
    }

    function setViewMode(mode) {
        if (mode !== "compare" && mode !== "original" && mode !== "minimized") {
            return;
        }
        state.viewMode = mode;
        Array.prototype.forEach.call(dom.modeButtons, function (btn) {
            var active = btn.getAttribute("data-diagram-mode") === mode;
            btn.classList.toggle("active", active);
            btn.setAttribute("aria-pressed", active ? "true" : "false");
        });
        renderCurrent();
    }

    function buildColorMap(result) {
        var classes = Array.isArray(result.equivalence_classes) ? result.equivalence_classes : [];
        var colorByGroupIdx = {};
        var groupByState = {};
        var mergedIdx = 0;

        classes.forEach(function (group, gIdx) {
            if (group.length > 1) {
                colorByGroupIdx[gIdx] = EQ_PALETTE[mergedIdx % EQ_PALETTE.length];
                mergedIdx += 1;
            } else {
                colorByGroupIdx[gIdx] = SINGLETON_STYLE;
            }
            group.forEach(function (stName) {
                groupByState[stName] = gIdx;
            });
        });

        state.eqColorByGroupIdx = colorByGroupIdx;
        state.eqGroupByState = groupByState;
        return {
            colorByGroupIdx: colorByGroupIdx,
            groupByState: groupByState
        };
    }

    function getEqStyleForGroup(groupIdx) {
        if (
            groupIdx !== undefined &&
            Object.prototype.hasOwnProperty.call(state.eqColorByGroupIdx, groupIdx)
        ) {
            return state.eqColorByGroupIdx[groupIdx];
        }
        return SINGLETON_STYLE;
    }

    function getEqDotColor(groupIdx) {
        return getEqStyleForGroup(groupIdx).dot;
    }

    function normalizeRowFields(row, isMealy, symbols) {
        var syms = Array.isArray(symbols) && symbols.length > 0 ? symbols : ["0", "1"];
        var st = String(row.state !== undefined ? row.state : "").trim();
        var nextStates = {};
        var outputs = {};
        syms.forEach(function (sym, idx) {
            nextStates[sym] = FSMApp.state
                ? FSMApp.state.readResultNext(row, sym, idx).trim()
                : String((row.next_states && row.next_states[sym]) || "").trim();
            outputs[sym] = isMealy
                ? (FSMApp.state
                      ? FSMApp.state.readResultOut(row, sym, idx).trim()
                      : String((row.outputs && row.outputs[sym]) || "").trim())
                : (FSMApp.state
                      ? FSMApp.state.readResultOut(row, syms[0], 0).trim()
                      : String((row.outputs && row.outputs[syms[0]]) || "").trim());
        });
        return {
            state: st,
            next_states: nextStates,
            outputs: outputs,
            out0: syms.length > 0 ? outputs[syms[0]] : ""
        };
    }

    function computeGraphSpec(rows, options) {
        var isMealy = options.machineType === "mealy";
        var syms = Array.isArray(options.inputSymbols) && options.inputSymbols.length > 0
            ? options.inputSymbols
            : ["0", "1"];
        var initialState = options.initialState || "";
        var unreachableSet = {};
        (options.unreachableStates || []).forEach(function (s) {
            unreachableSet[s] = true;
        });

        var normRows = rows.map(function (r) {
            return normalizeRowFields(r, isMealy, syms);
        });
        var n = normRows.length;
        var nodeRadius = isMealy ? 24 : 28;
        var minSpacing = isMealy ? 96 : 108;
        var ringRadius = 0;

        if (n === 1) {
            ringRadius = 0;
        } else if (n === 2) {
            ringRadius = isMealy ? 78 : 88;
        } else {
            ringRadius = Math.max(isMealy ? 94 : 104, (n * minSpacing) / (2 * Math.PI));
        }

        var pad = nodeRadius + (n <= 2 ? 64 : 56);
        var width = n === 1 ? 240 : Math.ceil((ringRadius + pad) * 2);
        var height = n === 1 ? 186 : Math.ceil((ringRadius + pad) * 2);
        if (n === 2) {
            height = Math.ceil((nodeRadius + 64) * 2 + 20);
        }

        var cx = width / 2;
        var cy = n === 1 ? height / 2 + 24 : height / 2;

        var positions = {};
        var nodes = normRows.map(function (row, idx) {
            var x = cx;
            var y = cy;
            var angle = -Math.PI / 2;
            if (n === 2) {
                angle = idx === 0 ? Math.PI : 0;
                x = cx + (idx === 0 ? -ringRadius : ringRadius);
                y = cy;
            } else if (n >= 3) {
                angle = -Math.PI / 2 + (2 * Math.PI * idx) / n;
                x = cx + ringRadius * Math.cos(angle);
                y = cy + ringRadius * Math.sin(angle);
            }

            var isUnreachable = Boolean(unreachableSet[row.state]);
            var eqGroup = Object.prototype.hasOwnProperty.call(state.eqGroupByState, row.state)
                ? state.eqGroupByState[row.state]
                : undefined;
            var style = isUnreachable ? UNREACHABLE_STYLE : getEqStyleForGroup(eqGroup);

            positions[row.state] = { x: x, y: y, angle: angle };
            return {
                state: row.state,
                out0: row.out0,
                x: x,
                y: y,
                angle: angle,
                r: nodeRadius,
                isInitial: row.state === initialState,
                isUnreachable: isUnreachable,
                eqGroup: eqGroup,
                style: style
            };
        });

        // Group parallel edges between same (from, to) across all input symbols
        var edgeMap = {};
        var edgeList = [];
        normRows.forEach(function (row) {
            syms.forEach(function (sym) {
                var toState = row.next_states[sym];
                var outVal = row.outputs[sym];
                if (!positions[toState]) {
                    return;
                }
                var key = row.state + "\u0000" + toState;
                var label = isMealy ? sym + "/" + outVal : sym;
                if (!edgeMap[key]) {
                    edgeMap[key] = {
                        from: row.state,
                        to: toState,
                        labels: [label],
                        isSelf: row.state === toState
                    };
                    edgeList.push(edgeMap[key]);
                } else {
                    edgeMap[key].labels.push(label);
                }
            });
        });

        var edges = edgeList.map(function (e) {
            var p1 = positions[e.from];
            var p2 = positions[e.to];
            var labelText = e.labels.join(", ");
            var fromEq = Object.prototype.hasOwnProperty.call(state.eqGroupByState, e.from)
                ? state.eqGroupByState[e.from]
                : undefined;
            var isUnreachableEdge = Boolean(unreachableSet[e.from]);
            var geom = e.isSelf
                ? computeSelfLoop(p1, nodeRadius, n)
                : computeDirectedArc(p1, p2, nodeRadius, Boolean(edgeMap[e.to + "\u0000" + e.from]), n);

            return {
                from: e.from,
                to: e.to,
                fromEq: fromEq,
                label: labelText,
                isSelf: e.isSelf,
                isUnreachable: isUnreachableEdge,
                d: geom.d,
                labelX: geom.labelX,
                labelY: geom.labelY
            };
        });

        return {
            title: options.title || "",
            diagramKey: options.diagramKey || "diagram",
            isMealy: isMealy,
            nodeCount: n,
            isLarge: n > 10,
            width: width,
            height: height,
            nodes: nodes,
            edges: edges
        };
    }

    function computeSelfLoop(p, r, n) {
        var dir = n === 1 ? -Math.PI / 2 : p.angle;
        var spread = 0.44;
        var loopReach = r + 42;
        var sx = p.x + Math.cos(dir - spread) * r;
        var sy = p.y + Math.sin(dir - spread) * r;
        var ex = p.x + Math.cos(dir + spread) * (r + 3.5);
        var ey = p.y + Math.sin(dir + spread) * (r + 3.5);
        var c1x = p.x + Math.cos(dir - 0.72) * loopReach;
        var c1y = p.y + Math.sin(dir - 0.72) * loopReach;
        var c2x = p.x + Math.cos(dir + 0.72) * loopReach;
        var c2y = p.y + Math.sin(dir + 0.72) * loopReach;
        // Exact cubic Bezier midpoint nudged slightly outward so labels never notch the loop stroke
        var midX = 0.125 * sx + 0.375 * c1x + 0.375 * c2x + 0.125 * ex;
        var midY = 0.125 * sy + 0.375 * c1y + 0.375 * c2y + 0.125 * ey;
        var lx = midX + Math.cos(dir) * 10;
        var ly = midY + Math.sin(dir) * 10;

        return {
            d:
                "M " +
                round1(sx) +
                " " +
                round1(sy) +
                " C " +
                round1(c1x) +
                " " +
                round1(c1y) +
                ", " +
                round1(c2x) +
                " " +
                round1(c2y) +
                ", " +
                round1(ex) +
                " " +
                round1(ey),
            labelX: round1(lx),
            labelY: round1(ly)
        };
    }

    function computeDirectedArc(p1, p2, r, isBidirectional, n) {
        var dx = p2.x - p1.x;
        var dy = p2.y - p1.y;
        var dist = Math.hypot(dx, dy) || 1;
        var ux = dx / dist;
        var uy = dy / dist;
        var nx = -uy;
        var ny = ux;

        // Curve slightly outward; stronger separation for bidirectional pairs
        var curveOffset = isBidirectional ? (n === 2 ? 36 : Math.min(34, dist * 0.19)) : Math.min(14, dist * 0.06);
        var mx = (p1.x + p2.x) / 2 + nx * curveOffset;
        var my = (p1.y + p2.y) / 2 + ny * curveOffset;

        // Start & end vectors directed along the quadratic curve tangents
        var sdx = mx - p1.x;
        var sdy = my - p1.y;
        var sLen = Math.hypot(sdx, sdy) || 1;
        var sx = p1.x + (sdx / sLen) * r;
        var sy = p1.y + (sdy / sLen) * r;

        var edx = p2.x - mx;
        var edy = p2.y - my;
        var eLen = Math.hypot(edx, edy) || 1;
        var ex = p2.x - (edx / eLen) * (r + 3.5);
        var ey = p2.y - (edy / eLen) * (r + 3.5);

        // Quadratic Bezier point at t=0.5 (midpoint along arc)
        var qx = 0.25 * sx + 0.5 * mx + 0.25 * ex;
        var qy = 0.25 * sy + 0.5 * my + 0.25 * ey;
        var labelPush = isBidirectional ? 11 : 9;

        return {
            d:
                "M " +
                round1(sx) +
                " " +
                round1(sy) +
                " Q " +
                round1(mx) +
                " " +
                round1(my) +
                " " +
                round1(ex) +
                " " +
                round1(ey),
            labelX: round1(qx + nx * labelPush),
            labelY: round1(qy + ny * labelPush)
        };
    }

    function computeInitialArrow(node) {
        // Enter cleanly from the left (or radially inward-from-left if another angle fits better)
        var angle = Math.PI;
        if (Math.abs(Math.sin(node.angle)) < 0.35 && Math.cos(node.angle) > 0.7) {
            angle = 0; // Rightmost node: enter from outside right
        } else if (node.angle < -1.1 && node.angle > -2.0) {
            angle = Math.PI; // Top node: enter from left
        }
        var startDist = node.r + 28;
        var endDist = node.r + 3.5;
        return {
            x1: round1(node.x + Math.cos(angle) * startDist),
            y1: round1(node.y + Math.sin(angle) * startDist),
            x2: round1(node.x + Math.cos(angle) * endDist),
            y2: round1(node.y + Math.sin(angle) * endDist)
        };
    }

    function round1(val) {
        return Math.round(val * 10) / 10;
    }

    function renderGraphSvgElement(spec) {
        var markerId = "fsm-arrow-" + spec.diagramKey;
        var markerDimId = "fsm-arrow-init-" + spec.diagramKey;
        var svg = createSvgEl("svg", {
            xmlns: SVG_NS,
            viewBox: "0 0 " + spec.width + " " + spec.height,
            width: spec.width,
            height: spec.height,
            role: "img",
            "aria-label": spec.title + " state diagram",
            class: spec.isLarge ? "fsm-svg fsm-svg-large" : "fsm-svg"
        });

        var defs = createSvgEl("defs");

        var marker = createSvgEl("marker", {
            id: markerId,
            viewBox: "0 0 10 10",
            refX: "8.2",
            refY: "5",
            markerWidth: "6",
            markerHeight: "6",
            orient: "auto"
        });
        marker.appendChild(createSvgEl("path", { d: "M 0 1.4 L 9 5 L 0 8.6 z", fill: "#475569", class: "fsm-arrow-head" }));
        defs.appendChild(marker);

        var initMarker = createSvgEl("marker", {
            id: markerDimId,
            viewBox: "0 0 10 10",
            refX: "8.2",
            refY: "5",
            markerWidth: "6.5",
            markerHeight: "6.5",
            orient: "auto"
        });
        initMarker.appendChild(createSvgEl("path", { d: "M 0 1.4 L 9 5 L 0 8.6 z", fill: "#09090b", class: "fsm-init-arrow-head" }));
        defs.appendChild(initMarker);

        svg.appendChild(defs);

        // Edges layer
        var edgesGroup = createSvgEl("g", { class: "fsm-edges-layer" });
        spec.edges.forEach(function (edge) {
            var eg = createSvgEl("g", {
                class: "fsm-edge" + (edge.isUnreachable ? " fsm-edge-unreachable" : ""),
                "data-from": edge.from,
                "data-to": edge.to,
                "data-from-eq": edge.fromEq !== undefined ? String(edge.fromEq) : ""
            });

            var pathAttrs = {
                d: edge.d,
                fill: "none",
                stroke: edge.isUnreachable ? "#94a3b8" : "#64748b",
                "stroke-width": "1.5",
                "marker-end": "url(#" + markerId + ")",
                class: "fsm-edge-path"
            };
            if (edge.isUnreachable) {
                pathAttrs["stroke-dasharray"] = "4 3";
            }
            eg.appendChild(createSvgEl("path", pathAttrs));

            var label = createSvgEl("text", {
                x: edge.labelX,
                y: edge.labelY,
                "text-anchor": "middle",
                "dominant-baseline": "central",
                class: "fsm-edge-label",
                "font-family": FONT_MONO,
                "font-size": "10.5",
                "font-weight": "600",
                fill: edge.isUnreachable ? "#64748b" : "#334155",
                stroke: "#ffffff",
                "stroke-width": "4",
                "stroke-linejoin": "round",
                "paint-order": "stroke fill"
            });
            label.textContent = edge.label;
            eg.appendChild(label);

            edgesGroup.appendChild(eg);
        });
        svg.appendChild(edgesGroup);

        // Nodes layer
        var nodesGroup = createSvgEl("g", { class: "fsm-nodes-layer" });
        spec.nodes.forEach(function (node) {
            if (node.isInitial) {
                var arrow = computeInitialArrow(node);
                nodesGroup.appendChild(
                    createSvgEl("line", {
                        x1: arrow.x1,
                        y1: arrow.y1,
                        x2: arrow.x2,
                        y2: arrow.y2,
                        stroke: "#09090b",
                        "stroke-width": "1.8",
                        "marker-end": "url(#" + markerDimId + ")",
                        class: "fsm-init-arrow"
                    })
                );
            }

            var ng = createSvgEl("g", {
                class: "fsm-node" + (node.isUnreachable ? " fsm-node-unreachable" : ""),
                tabindex: "0",
                role: "group",
                "aria-label": spec.isMealy
                    ? "State " + node.state
                    : "State " + node.state + ", output " + node.out0,
                "data-diagram": spec.diagramKey,
                "data-state": node.state,
                "data-eq-group": node.eqGroup !== undefined ? String(node.eqGroup) : ""
            });

            var circleAttrs = {
                cx: round1(node.x),
                cy: round1(node.y),
                r: node.r,
                fill: node.style.fill,
                stroke: node.style.stroke,
                "stroke-width": node.isInitial ? "2.4" : "1.8",
                class:
                    "fsm-node-circle" +
                    (node.eqGroup !== undefined &&
                    state.lastResult &&
                    state.lastResult.equivalence_classes &&
                    state.lastResult.equivalence_classes[node.eqGroup] &&
                    state.lastResult.equivalence_classes[node.eqGroup].length > 1
                        ? " is-merged"
                        : "")
            };
            if (node.style.dashed) {
                circleAttrs["stroke-dasharray"] = "4 3";
            }
            ng.appendChild(createSvgEl("circle", circleAttrs));

            if (spec.isMealy) {
                var nameText = createSvgEl("text", {
                    x: round1(node.x),
                    y: round1(node.y),
                    "text-anchor": "middle",
                    "dominant-baseline": "central",
                    "font-family": FONT_MONO,
                    "font-size": node.state.length > 3 ? "10" : "12.5",
                    "font-weight": "700",
                    fill: node.style.text,
                    class: "fsm-node-text"
                });
                nameText.textContent = node.state;
                ng.appendChild(nameText);
            } else {
                var stateLbl = createSvgEl("text", {
                    x: round1(node.x),
                    y: round1(node.y - 8),
                    "text-anchor": "middle",
                    "dominant-baseline": "central",
                    "font-family": FONT_MONO,
                    "font-size": node.state.length > 3 ? "9.5" : "11.5",
                    "font-weight": "700",
                    fill: node.style.text,
                    class: "fsm-node-text"
                });
                stateLbl.textContent = node.state;
                ng.appendChild(stateLbl);

                ng.appendChild(
                    createSvgEl("line", {
                        x1: round1(node.x - node.r + 7),
                        y1: round1(node.y + 1),
                        x2: round1(node.x + node.r - 7),
                        y2: round1(node.y + 1),
                        stroke: node.style.stroke,
                        "stroke-width": "0.9",
                        opacity: "0.45",
                        class: "fsm-node-divider"
                    })
                );

                var outLbl = createSvgEl("text", {
                    x: round1(node.x),
                    y: round1(node.y + 11.5),
                    "text-anchor": "middle",
                    "dominant-baseline": "central",
                    "font-family": FONT_MONO,
                    "font-size": "10",
                    "font-weight": "600",
                    fill: node.style.text,
                    opacity: "0.88",
                    class: "fsm-node-text"
                });
                outLbl.textContent = node.out0;
                ng.appendChild(outLbl);
            }

            ng.addEventListener("mouseenter", function () {
                applyHighlight({
                    eqGroup: node.eqGroup,
                    diagramKey: spec.diagramKey,
                    stateName: node.state
                });
            });
            ng.addEventListener("mouseleave", clearHighlight);
            ng.addEventListener("focus", function () {
                applyHighlight({
                    eqGroup: node.eqGroup,
                    diagramKey: spec.diagramKey,
                    stateName: node.state
                });
            });
            ng.addEventListener("blur", clearHighlight);

            nodesGroup.appendChild(ng);
        });
        svg.appendChild(nodesGroup);

        return svg;
    }

    function applyHighlight(info) {
        if (!dom.container || !info) {
            return;
        }
        state.activeHighlight = info;
        var eqStr = info.eqGroup !== undefined && info.eqGroup !== null ? String(info.eqGroup) : "";

        var nodes = dom.container.querySelectorAll(".fsm-node");
        Array.prototype.forEach.call(nodes, function (el) {
            var matchEq = eqStr !== "" && el.getAttribute("data-eq-group") === eqStr;
            var matchExact =
                info.stateName !== null &&
                el.getAttribute("data-diagram") === info.diagramKey &&
                el.getAttribute("data-state") === info.stateName;
            var active = matchEq || matchExact;
            el.classList.toggle("is-highlighted", active);
            el.classList.toggle("is-dimmed", !active);
        });

        var edges = dom.container.querySelectorAll(".fsm-edge");
        Array.prototype.forEach.call(edges, function (el) {
            var edgeMatch = false;
            if (info.stateName !== null && info.diagramKey === "original") {
                edgeMatch =
                    el.getAttribute("data-from") === info.stateName ||
                    (eqStr !== "" && el.getAttribute("data-from-eq") === eqStr);
            } else if (eqStr !== "") {
                edgeMatch = el.getAttribute("data-from-eq") === eqStr;
            }
            el.classList.toggle("is-highlighted", edgeMatch);
            el.classList.toggle("is-dimmed", !edgeMatch);
        });

        var cards = global.document.querySelectorAll(".partition-card");
        Array.prototype.forEach.call(cards, function (card) {
            var cardEq = card.getAttribute("data-eq-group");
            var match = eqStr !== "" && cardEq === eqStr;
            card.classList.toggle("is-highlighted", match);
        });
    }

    function clearHighlight() {
        state.activeHighlight = null;
        if (!dom.container) {
            return;
        }
        Array.prototype.forEach.call(dom.container.querySelectorAll(".fsm-node"), function (el) {
            el.classList.remove("is-highlighted", "is-dimmed");
        });
        Array.prototype.forEach.call(dom.container.querySelectorAll(".fsm-edge"), function (el) {
            el.classList.remove("is-highlighted", "is-dimmed");
        });
        Array.prototype.forEach.call(global.document.querySelectorAll(".partition-card"), function (card) {
            card.classList.remove("is-highlighted");
        });
    }

    function applyTraceHighlight(trace) {
        if (!dom.container || !trace) {
            return;
        }
        clearTraceHighlight();
        Array.prototype.forEach.call(dom.container.querySelectorAll(".fsm-node"), function (el) {
            var d = el.getAttribute("data-diagram");
            var st = el.getAttribute("data-state");
            if (
                (d === "original" && st === trace.origState) ||
                (d === "minimized" && st === trace.minState)
            ) {
                el.classList.add("is-sim-active");
            }
        });
        Array.prototype.forEach.call(dom.container.querySelectorAll(".fsm-edge"), function (el) {
            var from = el.getAttribute("data-from");
            var to = el.getAttribute("data-to");
            var parentSvg = el.parentNode && el.parentNode.parentNode;
            var isMinSvg =
                parentSvg &&
                typeof parentSvg.getAttribute === "function" &&
                String(parentSvg.getAttribute("aria-label") || "").indexOf("Minimized") === 0;
            if (
                (!isMinSvg && trace.origEdge && from === trace.origEdge.from && to === trace.origEdge.to) ||
                (isMinSvg && trace.minEdge && from === trace.minEdge.from && to === trace.minEdge.to)
            ) {
                el.classList.add("is-sim-edge");
            }
        });
    }

    function clearTraceHighlight() {
        if (!dom.container) {
            return;
        }
        Array.prototype.forEach.call(dom.container.querySelectorAll(".fsm-node"), function (el) {
            el.classList.remove("is-sim-active");
        });
        Array.prototype.forEach.call(dom.container.querySelectorAll(".fsm-edge"), function (el) {
            el.classList.remove("is-sim-edge");
        });
    }

    function getGraphSpecs() {
        var result = state.lastResult;
        if (!result) {
            return null;
        }
        var machineType = result.machine_type === "moore" ? "moore" : "mealy";
        var inputSymbols = FSMApp.state
            ? FSMApp.state.getResultSymbols(result)
            : (result.input_symbols || ["0", "1"]);
        var mapping = result.state_mapping || {};
        var origInitial = state.lastInitialState || (result.original_states && result.original_states[0]) || "";
        var minInitial = mapping[origInitial] || origInitial;
        if (
            result.minimized_rows &&
            result.minimized_rows.length > 0 &&
            !result.minimized_rows.some(function (r) {
                return r.state === minInitial;
            })
        ) {
            minInitial = result.minimized_rows[0].state;
        }

        var originalSpec = computeGraphSpec(state.lastOriginalRows || [], {
            title: "Original",
            diagramKey: "original",
            machineType: machineType,
            inputSymbols: inputSymbols,
            initialState: origInitial,
            unreachableStates: result.unreachable_states || []
        });

        var minimizedSpec = computeGraphSpec(result.minimized_rows || [], {
            title: "Minimized",
            diagramKey: "minimized",
            machineType: machineType,
            inputSymbols: inputSymbols,
            initialState: minInitial,
            unreachableStates: []
        });

        return {
            original: originalSpec,
            minimized: minimizedSpec
        };
    }

    function renderPanel(spec, countLabel) {
        var panel = global.document.createElement("div");
        panel.className = "diagram-panel";

        var head = global.document.createElement("div");
        head.className = "diagram-panel-head";

        var title = global.document.createElement("span");
        title.className = "diagram-panel-title";
        title.textContent = spec.title;

        var meta = global.document.createElement("span");
        meta.className = "diagram-panel-meta";
        meta.textContent = countLabel;

        head.appendChild(title);
        head.appendChild(meta);

        var scroll = global.document.createElement("div");
        scroll.className = spec.isLarge
            ? "diagram-canvas-scroll is-scrollable"
            : "diagram-canvas-scroll";
        scroll.appendChild(renderGraphSvgElement(spec));

        panel.appendChild(head);
        panel.appendChild(scroll);
        return panel;
    }

    function render(result, originalRows, initialState) {
        state.lastResult = result || null;
        state.lastOriginalRows = Array.isArray(originalRows)
            ? originalRows.map(function (r) {
                  return Object.assign({}, r);
              })
            : [];
        state.lastInitialState = initialState || "";
        if (result) {
            buildColorMap(result);
        }
        renderCurrent();
    }

    function renderCurrent() {
        if (!dom.container || !state.lastResult) {
            return;
        }
        clearEl(dom.container);
        var specs = getGraphSpecs();
        if (!specs) {
            return;
        }

        dom.container.classList.toggle("diagram-grid-compare", state.viewMode === "compare");
        dom.container.classList.toggle("diagram-grid-single", state.viewMode !== "compare");

        if (state.viewMode === "compare" || state.viewMode === "original") {
            var oCount = specs.original.nodeCount;
            dom.container.appendChild(
                renderPanel(specs.original, oCount + (oCount === 1 ? " state" : " states"))
            );
        }
        if (state.viewMode === "compare" || state.viewMode === "minimized") {
            var mCount = specs.minimized.nodeCount;
            dom.container.appendChild(
                renderPanel(specs.minimized, mCount + (mCount === 1 ? " state" : " states"))
            );
        }
    }

    // Pure XML serializer (works in all browsers & offline Node.js harnesses)
    function serializeSpecBody(spec, offsetX, offsetY, idPrefix) {
        var mId = idPrefix + "-arrow";
        var miId = idPrefix + "-init";
        var parts = [];
        parts.push(
            '<defs>' +
                '<marker id="' + mId + '" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6" markerHeight="6" orient="auto">' +
                '<path d="M 0 1.4 L 9 5 L 0 8.6 z" fill="#475569"/></marker>' +
                '<marker id="' + miId + '" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">' +
                '<path d="M 0 1.4 L 9 5 L 0 8.6 z" fill="#09090b"/></marker>' +
                '</defs>'
        );
        parts.push('<g transform="translate(' + offsetX + "," + offsetY + ')">');

        spec.edges.forEach(function (edge) {
            var stroke = edge.isUnreachable ? "#94a3b8" : "#64748b";
            var dash = edge.isUnreachable ? ' stroke-dasharray="4 3"' : "";
            parts.push(
                '<path d="' + escapeXml(edge.d) + '" fill="none" stroke="' + stroke +
                    '" stroke-width="1.5"' + dash + ' marker-end="url(#' + mId + ')"/>'
            );
            parts.push(
                '<text x="' + edge.labelX + '" y="' + edge.labelY + '" text-anchor="middle" dominant-baseline="central" ' +
                    'font-family="' + escapeXml(FONT_MONO) + '" font-size="10.5" font-weight="600" ' +
                    'fill="' + (edge.isUnreachable ? "#64748b" : "#334155") + '" stroke="#ffffff" stroke-width="4" ' +
                    'stroke-linejoin="round" paint-order="stroke fill">' + escapeXml(edge.label) + "</text>"
            );
        });

        spec.nodes.forEach(function (node) {
            if (node.isInitial) {
                var arrow = computeInitialArrow(node);
                parts.push(
                    '<line x1="' + arrow.x1 + '" y1="' + arrow.y1 + '" x2="' + arrow.x2 + '" y2="' + arrow.y2 +
                        '" stroke="#09090b" stroke-width="1.8" marker-end="url(#' + miId + ')"/>'
                );
            }
            var dash = node.style.dashed ? ' stroke-dasharray="4 3"' : "";
            parts.push(
                '<circle cx="' + round1(node.x) + '" cy="' + round1(node.y) + '" r="' + node.r +
                    '" fill="' + node.style.fill + '" stroke="' + node.style.stroke +
                    '" stroke-width="' + (node.isInitial ? "2.4" : "1.8") + '"' + dash + "/>"
            );
            if (spec.isMealy) {
                parts.push(
                    '<text x="' + round1(node.x) + '" y="' + round1(node.y) + '" text-anchor="middle" dominant-baseline="central" ' +
                        'font-family="' + escapeXml(FONT_MONO) + '" font-size="' + (node.state.length > 3 ? "10" : "12.5") +
                        '" font-weight="700" fill="' + node.style.text + '">' + escapeXml(node.state) + "</text>"
                );
            } else {
                parts.push(
                    '<text x="' + round1(node.x) + '" y="' + round1(node.y - 8) + '" text-anchor="middle" dominant-baseline="central" ' +
                        'font-family="' + escapeXml(FONT_MONO) + '" font-size="' + (node.state.length > 3 ? "9.5" : "11.5") +
                        '" font-weight="700" fill="' + node.style.text + '">' + escapeXml(node.state) + "</text>"
                );
                parts.push(
                    '<line x1="' + round1(node.x - node.r + 7) + '" y1="' + round1(node.y + 1) +
                        '" x2="' + round1(node.x + node.r - 7) + '" y2="' + round1(node.y + 1) +
                        '" stroke="' + node.style.stroke + '" stroke-width="0.9" opacity="0.45"/>'
                );
                parts.push(
                    '<text x="' + round1(node.x) + '" y="' + round1(node.y + 11.5) + '" text-anchor="middle" dominant-baseline="central" ' +
                        'font-family="' + escapeXml(FONT_MONO) + '" font-size="10" font-weight="600" ' +
                        'fill="' + node.style.text + '">' + escapeXml(node.out0) + "</text>"
                );
            }
        });

        parts.push("</g>");
        return parts.join("\n");
    }

    function buildExportSvgString() {
        var specs = getGraphSpecs();
        if (!specs) {
            return { filename: "fsm.svg", content: "" };
        }
        var headerH = 44;
        if (state.viewMode === "original") {
            var o = specs.original;
            var ow = o.width + 24;
            var oh = o.height + headerH + 16;
            return {
                filename: "fsm_original.svg",
                content:
                    '<?xml version="1.0" encoding="UTF-8"?>\n' +
                    '<svg xmlns="' + SVG_NS + '" width="' + ow + '" height="' + oh + '" viewBox="0 0 ' + ow + " " + oh + '">\n' +
                    '<rect width="100%" height="100%" fill="#ffffff"/>\n' +
                    '<text x="' + (ow / 2) + '" y="26" text-anchor="middle" font-family="' + escapeXml(FONT_SANS) +
                    '" font-size="14" font-weight="700" fill="#09090b">Original (' + o.nodeCount + ")</text>\n" +
                    serializeSpecBody(o, 12, headerH, "orig") +
                    "\n</svg>\n"
            };
        }
        if (state.viewMode === "minimized") {
            var m = specs.minimized;
            var mw = m.width + 24;
            var mh = m.height + headerH + 16;
            return {
                filename: "fsm_minimized.svg",
                content:
                    '<?xml version="1.0" encoding="UTF-8"?>\n' +
                    '<svg xmlns="' + SVG_NS + '" width="' + mw + '" height="' + mh + '" viewBox="0 0 ' + mw + " " + mh + '">\n' +
                    '<rect width="100%" height="100%" fill="#ffffff"/>\n' +
                    '<text x="' + (mw / 2) + '" y="26" text-anchor="middle" font-family="' + escapeXml(FONT_SANS) +
                    '" font-size="14" font-weight="700" fill="#09090b">Minimized (' + m.nodeCount + ")</text>\n" +
                    serializeSpecBody(m, 12, headerH, "min") +
                    "\n</svg>\n"
            };
        }

        // Combined Compare SVG
        var orig = specs.original;
        var min = specs.minimized;
        var gap = 56;
        var totalW = orig.width + gap + min.width + 32;
        var bodyH = Math.max(orig.height, min.height);
        var totalH = bodyH + headerH + 20;
        var origY = headerH + (bodyH - orig.height) / 2;
        var minY = headerH + (bodyH - min.height) / 2;
        var dividerX = 16 + orig.width + gap / 2;
        var arrowY = headerH + bodyH / 2;

        return {
            filename: "fsm_compare.svg",
            content:
                '<?xml version="1.0" encoding="UTF-8"?>\n' +
                '<svg xmlns="' + SVG_NS + '" width="' + totalW + '" height="' + totalH + '" viewBox="0 0 ' + totalW + " " + totalH + '">\n' +
                '<rect width="100%" height="100%" fill="#ffffff"/>\n' +
                '<text x="' + (16 + orig.width / 2) + '" y="26" text-anchor="middle" font-family="' + escapeXml(FONT_SANS) +
                '" font-size="14" font-weight="700" fill="#09090b">Original (' + orig.nodeCount + ")</text>\n" +
                '<text x="' + (16 + orig.width + gap + min.width / 2) + '" y="26" text-anchor="middle" font-family="' + escapeXml(FONT_SANS) +
                '" font-size="14" font-weight="700" fill="#09090b">Minimized (' + min.nodeCount + ")</text>\n" +
                '<line x1="' + dividerX + '" y1="16" x2="' + dividerX + '" y2="' + (totalH - 16) + '" stroke="#e4e4e7" stroke-width="1"/>\n' +
                '<circle cx="' + dividerX + '" cy="' + arrowY + '" r="14" fill="#fafafa" stroke="#e4e4e7" stroke-width="1"/>\n' +
                '<text x="' + dividerX + '" y="' + arrowY + '" text-anchor="middle" dominant-baseline="central" font-family="' +
                escapeXml(FONT_SANS) + '" font-size="14" font-weight="600" fill="#475569">\u2192</text>\n' +
                serializeSpecBody(orig, 16, origY, "orig") +
                "\n" +
                serializeSpecBody(min, 16 + orig.width + gap, minY, "min") +
                "\n</svg>\n"
        };
    }

    function exportCurrentSvg() {
        var payload = buildExportSvgString();
        if (!payload.content) {
            return;
        }
        var blob = new Blob([payload.content], { type: "image/svg+xml;charset=utf-8" });
        var url = URL.createObjectURL(blob);
        var a = global.document.createElement("a");
        a.href = url;
        a.download = payload.filename;
        global.document.body.appendChild(a);
        a.click();
        global.document.body.removeChild(a);
        setTimeout(function () {
            URL.revokeObjectURL(url);
        }, 1000);
    }

    FSMApp.diagram = {
        init: init,
        render: render,
        setViewMode: setViewMode,
        getEqStyleForGroup: getEqStyleForGroup,
        getEqDotColor: getEqDotColor,
        applyHighlight: applyHighlight,
        clearHighlight: clearHighlight,
        applyTraceHighlight: applyTraceHighlight,
        clearTraceHighlight: clearTraceHighlight,
        buildExportSvgString: buildExportSvgString,
        exportCurrentSvg: exportCurrentSvg
    };
})(window);
