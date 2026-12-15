/**
 * exporters.js — Generates Verilog-2001, Markdown, and LaTeX representations of minimized FSMs.
 * Supports Mealy/Moore machines and arbitrary input alphabets.
 * Classic script attaching to window.FSMApp.exporters.
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    function getRowsAndSymbols(result) {
        var rows = Array.isArray(result && result.minimized_rows) ? result.minimized_rows : [];
        var symbols = FSMApp.state.getResultSymbols(result);
        var isMealy = Boolean(result && result.machine_type === "mealy");
        return { rows: rows, symbols: symbols, isMealy: isMealy };
    }

    function escapeLatex(text) {
        return String(text || "")
            .replace(/\\/g, "\\textbackslash{}")
            .replace(/([&%$#_{}])/g, "\\$1")
            .replace(/~/g, "\\textasciitilde{}")
            .replace(/\^/g, "\\textasciicircum{}");
    }

    function escapeMd(text) {
        return String(text || "").replace(/\|/g, "\\|");
    }

    function sanitizeIdent(raw, fallback) {
        var cleaned = String(raw || "")
            .toUpperCase()
            .replace(/[^A-Z0-9_]/g, "_");
        if (!cleaned) {
            return fallback;
        }
        if (/^[0-9]/.test(cleaned)) {
            return "S_" + cleaned;
        }
        return cleaned;
    }

    function bitsForCount(count) {
        var n = Math.max(1, count);
        var bits = 1;
        while ((1 << bits) < n) {
            bits += 1;
        }
        return bits;
    }

    function formatVerilogLiteral(val, width) {
        var str = String(val || "").trim();
        if (/^[01]+$/.test(str) && str.length === width) {
            return width + "'b" + str;
        }
        if (/^[0-9]+$/.test(str)) {
            var num = parseInt(str, 10);
            var maxVal = (1 << width) - 1;
            if (num >= 0 && num <= maxVal) {
                return width + "'d" + num;
            }
        }
        return width + "'d0 /* " + str.replace(/\*\//g, "") + " */";
    }

    function maxBitWidth(values) {
        var width = 1;
        values.forEach(function (v) {
            var str = String(v || "").trim();
            if (/^[01]+$/.test(str)) {
                width = Math.max(width, str.length);
            } else if (/^[0-9]+$/.test(str)) {
                var num = parseInt(str, 10);
                width = Math.max(width, bitsForCount(num + 1));
            }
        });
        return width;
    }

    function buildMarkdown(result) {
        var spec = getRowsAndSymbols(result);
        var headers = ["State"];
        spec.symbols.forEach(function (sym) {
            headers.push("Next (X=" + sym + ")");
        });
        if (spec.isMealy) {
            spec.symbols.forEach(function (sym) {
                headers.push("Out (X=" + sym + ")");
            });
        } else {
            headers.push("Output");
        }

        var lines = [
            "| " + headers.map(escapeMd).join(" | ") + " |",
            "| " + headers.map(function () { return "---"; }).join(" | ") + " |"
        ];

        spec.rows.forEach(function (row) {
            var cols = [escapeMd(row.state)];
            spec.symbols.forEach(function (sym, idx) {
                cols.push(escapeMd(FSMApp.state.readResultNext(row, sym, idx)));
            });
            if (spec.isMealy) {
                spec.symbols.forEach(function (sym, idx) {
                    cols.push(escapeMd(FSMApp.state.readResultOut(row, sym, idx)));
                });
            } else {
                cols.push(escapeMd(FSMApp.state.readResultOut(row, spec.symbols[0], 0)));
            }
            lines.push("| " + cols.join(" | ") + " |");
        });
        return lines.join("\n") + "\n";
    }

    function buildLatex(result) {
        var spec = getRowsAndSymbols(result);
        var colCount = 1 + spec.symbols.length + (spec.isMealy ? spec.symbols.length : 1);
        var colSpec = new Array(colCount).fill("c").join(" | ");
        var headers = ["State"];
        spec.symbols.forEach(function (sym) {
            headers.push("Next ($X=" + escapeLatex(sym) + "$)");
        });
        if (spec.isMealy) {
            spec.symbols.forEach(function (sym) {
                headers.push("Out ($X=" + escapeLatex(sym) + "$)");
            });
        } else {
            headers.push("Output");
        }

        var lines = [
            "\\begin{table}[htbp]",
            "\\centering",
            "\\begin{tabular}{| " + colSpec + " |}",
            "\\hline",
            headers.join(" & ") + " \\\\",
            "\\hline"
        ];

        spec.rows.forEach(function (row) {
            var cols = [escapeLatex(row.state)];
            spec.symbols.forEach(function (sym, idx) {
                cols.push(escapeLatex(FSMApp.state.readResultNext(row, sym, idx)));
            });
            if (spec.isMealy) {
                spec.symbols.forEach(function (sym, idx) {
                    cols.push(escapeLatex(FSMApp.state.readResultOut(row, sym, idx)));
                });
            } else {
                cols.push(escapeLatex(FSMApp.state.readResultOut(row, spec.symbols[0], 0)));
            }
            lines.push(cols.join(" & ") + " \\\\");
        });

        lines.push("\\hline");
        lines.push("\\end{tabular}");
        lines.push("\\caption{Minimized " + (spec.isMealy ? "Mealy" : "Moore") + " FSM (" + spec.rows.length + " states)}");
        lines.push("\\end{table}");
        return lines.join("\n") + "\n";
    }

    function buildVerilog(result, initialState) {
        var spec = getRowsAndSymbols(result);
        var rows = spec.rows;
        var syms = spec.symbols;
        if (rows.length === 0) {
            return "// Empty FSM\n";
        }

        var stateWidth = bitsForCount(rows.length);
        var inWidth = maxBitWidth(syms);
        if (syms.length > (1 << inWidth)) {
            inWidth = bitsForCount(syms.length);
        }

        var allOuts = [];
        rows.forEach(function (row) {
            syms.forEach(function (sym, idx) {
                allOuts.push(FSMApp.state.readResultOut(row, sym, idx));
            });
        });
        var outWidth = maxBitWidth(allOuts);

        // Unique state localparam names
        var usedNames = {};
        var paramByState = {};
        rows.forEach(function (row, idx) {
            var base = "ST_" + sanitizeIdent(row.state, "S" + idx);
            var candidate = base;
            var suffix = 1;
            while (Object.prototype.hasOwnProperty.call(usedNames, candidate)) {
                candidate = base + "_" + suffix;
                suffix += 1;
            }
            usedNames[candidate] = true;
            paramByState[row.state] = candidate;
        });

        var mapping = (result && result.state_mapping) || {};
        var resetStateKey = mapping[initialState] || initialState || rows[0].state;
        if (!Object.prototype.hasOwnProperty.call(paramByState, resetStateKey)) {
            resetStateKey = rows[0].state;
        }
        var resetParam = paramByState[resetStateKey];

        var inRange = inWidth > 1 ? "[" + (inWidth - 1) + ":0] " : "";
        var outRange = outWidth > 1 ? "[" + (outWidth - 1) + ":0] " : "";
        var stRange = stateWidth > 1 ? "[" + (stateWidth - 1) + ":0] " : "";

        var lines = [
            "// Minimized " + (spec.isMealy ? "Mealy" : "Moore") + " FSM (" + rows.length + " states)",
            "// Generated by FSM Minimizer",
            "module minimized_fsm (",
            "    input  wire        clk,",
            "    input  wire        rst,",
            "    input  wire " + inRange + "x,",
            "    output reg  " + outRange + "z",
            ");",
            ""
        ];

        rows.forEach(function (row, idx) {
            lines.push(
                "    localparam " +
                    stRange +
                    paramByState[row.state] +
                    " = " +
                    stateWidth +
                    "'d" +
                    idx +
                    ";"
            );
        });

        lines.push("");
        lines.push("    reg " + stRange + "state, next_state;");
        lines.push("");
        lines.push("    // State register");
        lines.push("    always @(posedge clk) begin");
        lines.push("        if (rst)");
        lines.push("            state <= " + resetParam + ";");
        lines.push("        else");
        lines.push("            state <= next_state;");
        lines.push("    end");
        lines.push("");
        lines.push("    // Next-state & output logic");
        lines.push("    always @(*) begin");
        lines.push("        next_state = state;");
        lines.push("        z = " + outWidth + "'d0;");
        lines.push("        case (state)");

        rows.forEach(function (row) {
            var pName = paramByState[row.state];
            lines.push("            " + pName + ": begin");
            if (!spec.isMealy) {
                lines.push(
                    "                z = " +
                        formatVerilogLiteral(FSMApp.state.readResultOut(row, syms[0], 0), outWidth) +
                        ";"
                );
            }
            lines.push("                case (x)");
            syms.forEach(function (sym, idx) {
                var nextKey = FSMApp.state.readResultNext(row, sym, idx);
                var nextParam = paramByState[nextKey] || resetParam;
                var inLit = formatVerilogLiteral(sym, inWidth);
                if (spec.isMealy) {
                    var outLit = formatVerilogLiteral(
                        FSMApp.state.readResultOut(row, sym, idx),
                        outWidth
                    );
                    lines.push("                    " + inLit + ": begin");
                    lines.push("                        next_state = " + nextParam + ";");
                    lines.push("                        z = " + outLit + ";");
                    lines.push("                    end");
                } else {
                    lines.push("                    " + inLit + ": next_state = " + nextParam + ";");
                }
            });
            lines.push("                    default: next_state = state;");
            lines.push("                endcase");
            lines.push("            end");
        });

        lines.push("            default: next_state = " + resetParam + ";");
        lines.push("        endcase");
        lines.push("    end");
        lines.push("");
        lines.push("endmodule");
        return lines.join("\n") + "\n";
    }

    function generate(format, result, initialState) {
        if (format === "verilog") {
            return {
                title: "Verilog-2001",
                filename: "minimized_fsm.v",
                mimeType: "text/plain;charset=utf-8",
                content: buildVerilog(result, initialState)
            };
        }
        if (format === "markdown") {
            return {
                title: "Markdown Table",
                filename: "minimized_fsm.md",
                mimeType: "text/markdown;charset=utf-8",
                content: buildMarkdown(result)
            };
        }
        if (format === "latex") {
            return {
                title: "LaTeX Table",
                filename: "minimized_fsm.tex",
                mimeType: "application/x-tex;charset=utf-8",
                content: buildLatex(result)
            };
        }
        return {
            title: "Export",
            filename: "minimized_fsm.txt",
            mimeType: "text/plain;charset=utf-8",
            content: ""
        };
    }

    FSMApp.exporters = {
        buildMarkdown: buildMarkdown,
        buildLatex: buildLatex,
        buildVerilog: buildVerilog,
        generate: generate
    };
})(window);
