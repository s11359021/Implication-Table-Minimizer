"""AI Vision & Digit Recognition package for FSM Implication Table Minimizer."""

from fsm_minimizer.vision.digit_classifier import DigitClassifier
from fsm_minimizer.vision.gemini_scanner import scan_table_with_gemini
from fsm_minimizer.vision.models import DigitPrediction, TableScanResult, VisionError
from fsm_minimizer.vision.pipeline import recognize_digit, scan_table
from fsm_minimizer.vision.preprocessing import prepare_digit_patch

__all__ = [
    "DigitClassifier",
    "DigitPrediction",
    "TableScanResult",
    "VisionError",
    "prepare_digit_patch",
    "recognize_digit",
    "scan_table",
    "scan_table_with_gemini",
]
