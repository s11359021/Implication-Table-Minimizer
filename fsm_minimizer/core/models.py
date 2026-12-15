"""Typed data models and validation errors for FSM implication minimization."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

MachineType = Literal["mealy", "moore"]


class FSMValidationError(ValueError):
    """Structured validation error raised on invalid or unsupported FSM inputs."""

    def __init__(
        self,
        message: str,
        code: str = "VALIDATION_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message
        self.code = code
        self.details: dict[str, Any] = dict(details) if details is not None else {}
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "error": self.message,
            "code": self.code,
            "details": self.details,
        }


@dataclass(frozen=True)
class FSMTransitionRow:
    """Normalized transition row for a single FSM state."""

    state: str
    next_states: dict[str, str]
    outputs: dict[str, str]


@dataclass(frozen=True)
class FSMInput:
    """Normalized FSM input specification for implication table minimization."""

    machine_type: MachineType
    input_symbols: tuple[str, ...] = ("0", "1")
    rows: tuple[FSMTransitionRow, ...] = ()
    initial_state: str | None = None
    prune_unreachable: bool = False


@dataclass
class ImplicationCell:
    """Single cell (i, j) with i > j in the lower-triangular implication table."""

    row_index: int
    col_index: int
    is_invalid: bool = False
    cross_pass: int = -1
    dependencies: list[list[int]] = field(default_factory=list)
    failed_reason: list[int] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_index": self.row_index,
            "col_index": self.col_index,
            "is_invalid": self.is_invalid,
            "cross_pass": self.cross_pass,
            "dependencies": [list(dep) for dep in self.dependencies],
            "failed_reason": list(self.failed_reason) if self.failed_reason is not None else None,
        }


@dataclass
class PassEvent:
    """Compact diff of pairs crossed during a single implication sweep pass."""

    pass_index: int
    newly_crossed: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pass_index": self.pass_index,
            "newly_crossed": [
                {
                    "pair": list(item["pair"]),
                    "reason": list(item["reason"]) if item.get("reason") is not None else None,
                }
                for item in self.newly_crossed
            ],
        }


@dataclass
class MinimizedFSMResult:
    """Complete result of implication table minimization."""

    machine_type: MachineType
    input_symbols: list[str]
    original_states: list[str]
    active_states: list[str]
    reachable_states: list[str]
    unreachable_states: list[str]
    warnings: list[str]
    equivalence_classes: list[list[str]]
    state_mapping: dict[str, str]
    minimized_rows: list[dict[str, Any]]
    passes: list[PassEvent]
    final_table: list[list[dict[str, Any] | None]]
    stats: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "machine_type": self.machine_type,
            "input_symbols": list(self.input_symbols),
            "original_states": list(self.original_states),
            "active_states": list(self.active_states),
            "reachable_states": list(self.reachable_states),
            "unreachable_states": list(self.unreachable_states),
            "warnings": list(self.warnings),
            "equivalence_classes": [list(cls) for cls in self.equivalence_classes],
            "state_mapping": dict(self.state_mapping),
            "minimized_rows": [dict(row) for row in self.minimized_rows],
            "passes": [p.to_dict() for p in self.passes],
            "final_table": self.final_table,
            "stats": dict(self.stats),
        }
