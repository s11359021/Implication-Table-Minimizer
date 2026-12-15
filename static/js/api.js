/**
 * api.js — HTTP API client for the FSM Implication Table Minimizer.
 * Classic script attaching to window.FSMApp.api (no ES module import/export).
 */
(function (global) {
    "use strict";

    var FSMApp = (global.FSMApp = global.FSMApp || {});

    /**
     * Parse a fetch Response safely as JSON, throwing a structured Error on non-2xx.
     */
    async function parseJsonResponse(response) {
        var text = await response.text();
        var data = null;
        if (text) {
            try {
                data = JSON.parse(text);
            } catch (_err) {
                data = null;
            }
        }

        if (!response.ok) {
            var message =
                (data && typeof data.error === "string" && data.error) ||
                "Request failed with HTTP " + response.status;
            var err = new Error(message);
            err.status = response.status;
            err.code = (data && data.code) || "HTTP_ERROR";
            err.details = (data && data.details) || {};
            err.payload = data;
            throw err;
        }

        if (data === null) {
            throw new Error("Server returned an empty or non-JSON response.");
        }
        return data;
    }

    /**
     * GET /health — fetch backend readiness for Gemini & local digit classifier.
     */
    async function checkHealth() {
        var response = await fetch("/health", {
            method: "GET",
            headers: { Accept: "application/json" }
        });
        return parseJsonResponse(response);
    }

    /**
     * POST /api/minimize — execute implication table minimization on the backend.
     */
    async function minimizeFsm(payload) {
        var response = await fetch("/api/minimize", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                Accept: "application/json"
            },
            body: JSON.stringify(payload)
        });
        return parseJsonResponse(response);
    }

    /**
     * POST /scan — scan a full transition table image using 'auto', 'local', or 'gemini'.
     */
    async function scanTableImage(fileOrBlob, mode) {
        var formData = new FormData();
        formData.append("image", fileOrBlob, fileOrBlob.name || "table.png");
        formData.append("mode", mode || "auto");

        var response = await fetch("/scan", {
            method: "POST",
            body: formData
        });
        return parseJsonResponse(response);
    }

    /**
     * POST /api/recognize-digit — recognize a drawn or uploaded cell digit image locally.
     */
    async function recognizeDigitImage(fileOrBlob, options) {
        var opts = options || {};
        var formData = new FormData();
        formData.append("image", fileOrBlob, fileOrBlob.name || "digit.png");
        if (typeof opts.allowMulti === "boolean") {
            formData.append("allow_multi", opts.allowMulti ? "true" : "false");
        }
        if (opts.allowedDigits && String(opts.allowedDigits).trim() !== "") {
            formData.append("allowed_digits", String(opts.allowedDigits).trim());
        }

        var response = await fetch("/api/recognize-digit", {
            method: "POST",
            body: formData
        });
        return parseJsonResponse(response);
    }

    FSMApp.api = {
        checkHealth: checkHealth,
        minimizeFsm: minimizeFsm,
        scanTableImage: scanTableImage,
        recognizeDigitImage: recognizeDigitImage
    };
})(window);
