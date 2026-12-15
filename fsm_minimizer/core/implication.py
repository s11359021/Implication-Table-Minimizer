"""High-performance O(N^2 * |Σ|) implication table FSM minimization engine."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Mapping, Sequence
from typing import Any

from fsm_minimizer.core.models import (
    FSMInput,
    FSMTransitionRow,
    FSMValidationError,
    ImplicationCell,
    MachineType,
    MinimizedFSMResult,
    PassEvent,
)

_DONT_CARE_VALUES = frozenset({"-", "?"})


def _normalize_token(value: Any, *, field_name: str, details: dict[str, Any]) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise FSMValidationError(
            f"Field '{field_name}' cannot be a boolean.",
            code="VALIDATION_ERROR",
            details=details,
        )
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return value.strip()
    raise FSMValidationError(
        f"Field '{field_name}' must be a string.",
        code="VALIDATION_ERROR",
        details=details,
    )


def _validate_machine_type(raw_type: Any) -> MachineType:
    if not isinstance(raw_type, str):
        raise FSMValidationError(
            "machine_type must be 'mealy' or 'moore'.",
            code="INVALID_MACHINE_TYPE",
            details={"machine_type": raw_type},
        )
    normalized = raw_type.strip().lower()
    if normalized not in ("mealy", "moore"):
        raise FSMValidationError(
            f"Invalid machine_type {raw_type!r}; expected 'mealy' or 'moore'.",
            code="INVALID_MACHINE_TYPE",
            details={"machine_type": raw_type},
        )
    return normalized  # type: ignore[return-value]


def _validate_input_symbols(raw_symbols: Any) -> tuple[str, ...]:
    if isinstance(raw_symbols, (str, bytes, Mapping)) or not isinstance(raw_symbols, Sequence):
        raise FSMValidationError(
            "input_symbols must be a non-empty sequence of distinct strings.",
            code="ALPHABET_MISMATCH",
            details={"input_symbols": raw_symbols},
        )
    symbols: list[str] = []
    seen: set[str] = set()
    for idx, sym in enumerate(raw_symbols):
        if not isinstance(sym, str) or not sym.strip():
            raise FSMValidationError(
                f"Input symbol at index {idx} must be a non-empty string.",
                code="ALPHABET_MISMATCH",
                details={"index": idx, "symbol": sym},
            )
        cleaned = sym.strip()
        if cleaned in seen:
            raise FSMValidationError(
                f"Duplicate input symbol {cleaned!r}.",
                code="ALPHABET_MISMATCH",
                details={"symbol": cleaned},
            )
        seen.add(cleaned)
        symbols.append(cleaned)
    if not symbols:
        raise FSMValidationError(
            "input_symbols cannot be empty.",
            code="ALPHABET_MISMATCH",
            details={"input_symbols": []},
        )
    return tuple(symbols)


def _validate_output_token(
    raw_val: Any,
    *,
    row_index: int,
    state: str,
    symbol: str,
) -> str:
    details = {"row_index": row_index, "state": state, "symbol": symbol}
    token = _normalize_token(raw_val, field_name=f"outputs[{symbol}]", details=details)
    if token is None or token == "":
        raise FSMValidationError(
            f"Missing output for state {state!r} on input {symbol!r}.",
            code="MISSING_OUTPUT",
            details=details,
        )
    if token in _DONT_CARE_VALUES:
        raise FSMValidationError(
            f"Incompletely specified output {token!r} for state {state!r} on input {symbol!r} "
            "is not supported; standard implication minimization requires completely specified FSMs.",
            code="INCOMPLETE_SPEC_NOT_SUPPORTED",
            details={**details, "value": token},
        )
    return token


def _validate_next_state_token(
    raw_val: Any,
    *,
    row_index: int,
    state: str,
    symbol: str,
) -> str:
    details = {"row_index": row_index, "state": state, "symbol": symbol}
    token = _normalize_token(raw_val, field_name=f"next_states[{symbol}]", details=details)
    if token in _DONT_CARE_VALUES:
        raise FSMValidationError(
            f"Incompletely specified next state {token!r} for state {state!r} on input {symbol!r} "
            "is not supported; standard implication minimization requires completely specified FSMs.",
            code="INCOMPLETE_SPEC_NOT_SUPPORTED",
            details={**details, "value": token},
        )
    if token is None or token == "":
        raise FSMValidationError(
            f"Missing next state for state {state!r} on input {symbol!r}.",
            code="UNDEFINED_NEXT_STATE",
            details={**details, "next_state": ""},
        )
    return token


def _parse_row(
    raw_row: FSMTransitionRow | Mapping[str, Any],
    *,
    row_index: int,
    machine_type: MachineType,
    input_symbols: tuple[str, ...],
) -> FSMTransitionRow:
    if isinstance(raw_row, FSMTransitionRow):
        state = _normalize_token(
            raw_row.state, field_name="state", details={"row_index": row_index}
        )
        if not state:
            raise FSMValidationError(
                f"State name at row {row_index} cannot be empty.",
                code="EMPTY_STATE_NAME",
                details={"row_index": row_index},
            )
        if set(raw_row.next_states.keys()) != set(input_symbols):
            raise FSMValidationError(
                f"Row {state!r} next_states keys {sorted(raw_row.next_states.keys())} "
                f"do not match input_symbols {list(input_symbols)}.",
                code="ALPHABET_MISMATCH",
                details={"row_index": row_index, "state": state},
            )
        if set(raw_row.outputs.keys()) != set(input_symbols):
            raise FSMValidationError(
                f"Row {state!r} outputs keys {sorted(raw_row.outputs.keys())} "
                f"do not match input_symbols {list(input_symbols)}.",
                code="ALPHABET_MISMATCH",
                details={"row_index": row_index, "state": state},
            )
        norm_nexts = {
            sym: _validate_next_state_token(
                raw_row.next_states[sym], row_index=row_index, state=state, symbol=sym
            )
            for sym in input_symbols
        }
        norm_outs = {
            sym: _validate_output_token(
                raw_row.outputs[sym], row_index=row_index, state=state, symbol=sym
            )
            for sym in input_symbols
        }
        if machine_type == "moore" and len(set(norm_outs.values())) > 1:
            raise FSMValidationError(
                f"Moore machine state {state!r} has conflicting outputs {norm_outs}.",
                code="MOORE_OUTPUT_MISMATCH",
                details={"row_index": row_index, "state": state, "outputs": norm_outs},
            )
        return FSMTransitionRow(state=state, next_states=norm_nexts, outputs=norm_outs)

    if not isinstance(raw_row, Mapping):
        raise FSMValidationError(
            f"Transition row at index {row_index} must be a mapping.",
            code="VALIDATION_ERROR",
            details={"row_index": row_index},
        )

    state = _normalize_token(
        raw_row.get("state"), field_name="state", details={"row_index": row_index}
    )
    if not state:
        raise FSMValidationError(
            f"State name at row {row_index} cannot be empty.",
            code="EMPTY_STATE_NAME",
            details={"row_index": row_index},
        )

    if "next_states" in raw_row:
        raw_nexts = raw_row.get("next_states")
        if not isinstance(raw_nexts, Mapping):
            raise FSMValidationError(
                f"Row {state!r} 'next_states' must be a mapping.",
                code="ALPHABET_MISMATCH",
                details={"row_index": row_index, "state": state},
            )
        if set(raw_nexts.keys()) != set(input_symbols):
            raise FSMValidationError(
                f"Row {state!r} next_states keys {sorted(raw_nexts.keys())} "
                f"do not match input_symbols {list(input_symbols)}.",
                code="ALPHABET_MISMATCH",
                details={"row_index": row_index, "state": state},
            )
        if "outputs" not in raw_row or raw_row.get("outputs") is None:
            raise FSMValidationError(
                f"Row {state!r} is missing 'outputs'.",
                code="MISSING_OUTPUT",
                details={"row_index": row_index, "state": state},
            )
        raw_outs = raw_row.get("outputs")
        if not isinstance(raw_outs, Mapping):
            raise FSMValidationError(
                f"Row {state!r} 'outputs' must be a mapping.",
                code="ALPHABET_MISMATCH",
                details={"row_index": row_index, "state": state},
            )
        if set(raw_outs.keys()) != set(input_symbols):
            raise FSMValidationError(
                f"Row {state!r} outputs keys {sorted(raw_outs.keys())} "
                f"do not match input_symbols {list(input_symbols)}.",
                code="ALPHABET_MISMATCH",
                details={"row_index": row_index, "state": state},
            )
        norm_nexts = {
            sym: _validate_next_state_token(
                raw_nexts[sym], row_index=row_index, state=state, symbol=sym
            )
            for sym in input_symbols
        }
        norm_outs = {
            sym: _validate_output_token(
                raw_outs[sym], row_index=row_index, state=state, symbol=sym
            )
            for sym in input_symbols
        }
        if machine_type == "moore" and len(set(norm_outs.values())) > 1:
            raise FSMValidationError(
                f"Moore machine state {state!r} has conflicting outputs {norm_outs}.",
                code="MOORE_OUTPUT_MISMATCH",
                details={"row_index": row_index, "state": state, "outputs": norm_outs},
            )
        return FSMTransitionRow(state=state, next_states=norm_nexts, outputs=norm_outs)

    # Legacy binary format: {"state", "next0", "next1", "out0", "out1"?}
    if len(input_symbols) != 2:
        raise FSMValidationError(
            "Legacy row format (next0/next1/out0/out1) requires exactly 2 input symbols.",
            code="ALPHABET_MISMATCH",
            details={"row_index": row_index, "state": state, "input_symbols": list(input_symbols)},
        )
    s0, s1 = input_symbols[0], input_symbols[1]
    next0 = _validate_next_state_token(
        raw_row.get("next0"), row_index=row_index, state=state, symbol=s0
    )
    next1 = _validate_next_state_token(
        raw_row.get("next1"), row_index=row_index, state=state, symbol=s1
    )
    out0 = _validate_output_token(
        raw_row.get("out0"), row_index=row_index, state=state, symbol=s0
    )

    raw_out1 = raw_row.get("out1")
    if machine_type == "moore":
        out1_token = _normalize_token(
            raw_out1,
            field_name="out1",
            details={"row_index": row_index, "state": state, "symbol": s1},
        )
        if out1_token is None or out1_token == "":
            out1 = out0
        elif out1_token in _DONT_CARE_VALUES:
            raise FSMValidationError(
                f"Incompletely specified output {out1_token!r} for state {state!r} on input {s1!r} "
                "is not supported.",
                code="INCOMPLETE_SPEC_NOT_SUPPORTED",
                details={"row_index": row_index, "state": state, "symbol": s1, "value": out1_token},
            )
        elif out1_token != out0:
            raise FSMValidationError(
                f"Moore machine state {state!r} has mismatched outputs out0={out0!r} and out1={out1_token!r}.",
                code="MOORE_OUTPUT_MISMATCH",
                details={"row_index": row_index, "state": state, "out0": out0, "out1": out1_token},
            )
        else:
            out1 = out1_token
    else:
        out1 = _validate_output_token(
            raw_out1, row_index=row_index, state=state, symbol=s1
        )

    return FSMTransitionRow(
        state=state,
        next_states={s0: next0, s1: next1},
        outputs={s0: out0, s1: out1},
    )


def parse_fsm_input(
    data: FSMInput | Mapping[str, Any],
    *,
    machine_type: MachineType | None = None,
    input_symbols: Sequence[str] | None = None,
    initial_state: str | None = None,
    prune_unreachable: bool | None = None,
) -> FSMInput:
    """Parse and strictly validate either an FSMInput object or JSON-style dict."""
    if isinstance(data, FSMInput):
        resolved_type = _validate_machine_type(
            machine_type if machine_type is not None else data.machine_type
        )
        resolved_symbols = _validate_input_symbols(
            input_symbols if input_symbols is not None else data.input_symbols
        )
        raw_rows: Sequence[Any] = data.rows
        resolved_initial = initial_state if initial_state is not None else data.initial_state
        resolved_prune = (
            bool(prune_unreachable) if prune_unreachable is not None else bool(data.prune_unreachable)
        )
    elif isinstance(data, Mapping):
        resolved_type = _validate_machine_type(
            machine_type if machine_type is not None else data.get("machine_type")
        )
        raw_sym_source = (
            input_symbols
            if input_symbols is not None
            else data.get("input_symbols")
        )
        resolved_symbols = (
            _validate_input_symbols(raw_sym_source)
            if raw_sym_source is not None
            else ("0", "1")
        )
        raw_rows_obj = data.get("transitions")
        if raw_rows_obj is None and "rows" in data:
            raw_rows_obj = data.get("rows")
        if (
            raw_rows_obj is None
            or isinstance(raw_rows_obj, (str, bytes, Mapping))
            or not isinstance(raw_rows_obj, Sequence)
        ):
            raise FSMValidationError(
                "FSM input must include a non-empty 'transitions' list.",
                code="EMPTY_FSM",
            )
        raw_rows = raw_rows_obj
        resolved_initial = (
            initial_state if initial_state is not None else data.get("initial_state")
        )
        resolved_prune = (
            bool(prune_unreachable)
            if prune_unreachable is not None
            else bool(data.get("prune_unreachable", False))
        )
    else:
        raise FSMValidationError(
            "FSM input must be an FSMInput or mapping.",
            code="VALIDATION_ERROR",
        )

    if len(raw_rows) == 0:
        raise FSMValidationError("FSM must contain at least one state.", code="EMPTY_FSM")

    parsed_rows: list[FSMTransitionRow] = []
    seen_states: dict[str, int] = {}
    for idx, raw_row in enumerate(raw_rows):
        row = _parse_row(
            raw_row,
            row_index=idx,
            machine_type=resolved_type,
            input_symbols=resolved_symbols,
        )
        if row.state in seen_states:
            raise FSMValidationError(
                f"Duplicate state name {row.state!r} at rows {seen_states[row.state]} and {idx}.",
                code="DUPLICATE_STATE",
                details={
                    "state": row.state,
                    "first_row_index": seen_states[row.state],
                    "row_index": idx,
                },
            )
        seen_states[row.state] = idx
        parsed_rows.append(row)

    # Verify all next states exist in defined state set
    for idx, row in enumerate(parsed_rows):
        for sym in resolved_symbols:
            nxt = row.next_states[sym]
            if nxt not in seen_states:
                raise FSMValidationError(
                    f"Undefined next state {nxt!r} in row {row.state!r} for input {sym!r}.",
                    code="UNDEFINED_NEXT_STATE",
                    details={
                        "row_index": idx,
                        "state": row.state,
                        "symbol": sym,
                        "next_state": nxt,
                    },
                )

    normalized_initial: str | None = None
    if resolved_initial is not None:
        normalized_initial = _normalize_token(
            resolved_initial,
            field_name="initial_state",
            details={"initial_state": resolved_initial},
        )
        if not normalized_initial or normalized_initial not in seen_states:
            raise FSMValidationError(
                f"Initial state {resolved_initial!r} is not defined in the FSM.",
                code="INVALID_INITIAL_STATE",
                details={"initial_state": resolved_initial},
            )

    return FSMInput(
        machine_type=resolved_type,
        input_symbols=resolved_symbols,
        rows=tuple(parsed_rows),
        initial_state=normalized_initial,
        prune_unreachable=resolved_prune,
    )


def _compute_reachability(
    fsm: FSMInput,
) -> tuple[list[str], list[str], str]:
    row_by_state = {row.state: row for row in fsm.rows}
    init_state = fsm.initial_state if fsm.initial_state is not None else fsm.rows[0].state

    visited: set[str] = {init_state}
    queue: deque[str] = deque([init_state])
    while queue:
        curr = queue.popleft()
        row = row_by_state[curr]
        for sym in fsm.input_symbols:
            nxt = row.next_states[sym]
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)

    reachable = [row.state for row in fsm.rows if row.state in visited]
    unreachable = [row.state for row in fsm.rows if row.state not in visited]
    return reachable, unreachable, init_state


def _build_minimized_rows(
    active_rows: Sequence[FSMTransitionRow],
    input_symbols: Sequence[str],
    equivalence_classes: Sequence[Sequence[str]],
    state_mapping: Mapping[str, str],
) -> list[dict[str, Any]]:
    row_by_state = {row.state: row for row in active_rows}
    minimized_rows: list[dict[str, Any]] = []
    num_symbols = len(input_symbols)

    for eq_class in equivalence_classes:
        rep_state = eq_class[0]
        src_row = row_by_state[rep_state]
        next_map = {sym: state_mapping[src_row.next_states[sym]] for sym in input_symbols}
        out_map = {sym: src_row.outputs[sym] for sym in input_symbols}

        entry: dict[str, Any] = {
            "state": rep_state,
            "next_states": next_map,
            "outputs": out_map,
        }
        if num_symbols >= 2:
            s0, s1 = input_symbols[0], input_symbols[1]
            entry["next0"] = next_map[s0]
            entry["next1"] = next_map[s1]
            entry["out0"] = out_map[s0]
            entry["out1"] = out_map[s1]
        elif num_symbols == 1:
            s0 = input_symbols[0]
            entry["next0"] = next_map[s0]
            entry["out0"] = out_map[s0]

        minimized_rows.append(entry)

    return minimized_rows


def minimize_fsm(
    fsm_or_payload: FSMInput | Mapping[str, Any],
    *,
    machine_type: MachineType | None = None,
    input_symbols: Sequence[str] | None = None,
    initial_state: str | None = None,
    prune_unreachable: bool | None = None,
) -> MinimizedFSMResult:
    """Minimize a completely specified Mealy or Moore FSM using O(N^2 * |Σ|) implication BFS."""
    t_start = time.perf_counter()

    fsm = parse_fsm_input(
        fsm_or_payload,
        machine_type=machine_type,
        input_symbols=input_symbols,
        initial_state=initial_state,
        prune_unreachable=prune_unreachable,
    )

    original_states = [row.state for row in fsm.rows]
    reachable_states, unreachable_states, init_state = _compute_reachability(fsm)

    warnings: list[str] = []
    if unreachable_states:
        joined = ", ".join(unreachable_states)
        if fsm.prune_unreachable:
            warnings.append(
                f"Pruned {len(unreachable_states)} unreachable state(s) from initial state "
                f"'{init_state}': {joined}."
            )
        else:
            warnings.append(
                f"Detected {len(unreachable_states)} unreachable state(s) from initial state "
                f"'{init_state}': {joined}."
            )

    if fsm.prune_unreachable:
        reachable_set = set(reachable_states)
        active_rows = [row for row in fsm.rows if row.state in reachable_set]
        active_states = list(reachable_states)
    else:
        active_rows = list(fsm.rows)
        active_states = list(original_states)

    m = len(active_states)
    symbols = list(fsm.input_symbols)
    num_symbols = len(symbols)

    # N = 1 fast path
    if m == 1:
        s0 = active_states[0]
        eq_classes = [[s0]]
        state_mapping = {s0: s0}
        minimized_rows = _build_minimized_rows(active_rows, symbols, eq_classes, state_mapping)
        elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
        return MinimizedFSMResult(
            machine_type=fsm.machine_type,
            input_symbols=symbols,
            original_states=original_states,
            active_states=active_states,
            reachable_states=reachable_states,
            unreachable_states=unreachable_states,
            warnings=warnings,
            equivalence_classes=eq_classes,
            state_mapping=state_mapping,
            minimized_rows=minimized_rows,
            passes=[],
            final_table=[[None]],
            stats={
                "original_count": len(original_states),
                "active_count": 1,
                "minimized_count": 1,
                "reduction_count": 0,
                "reduction_percent": 0.0,
                "pass_count": 0,
                "elapsed_ms": elapsed_ms,
            },
        )

    state_to_idx = {state: idx for idx, state in enumerate(active_states)}
    state_outputs = [tuple(row.outputs[sym] for sym in symbols) for row in active_rows]
    state_nexts = [tuple(state_to_idx[row.next_states[sym]] for sym in symbols) for row in active_rows]

    cells: list[list[ImplicationCell | None]] = [[None] * m for _ in range(m)]
    reverse_deps: list[list[tuple[int, int]]] = [[] for _ in range(m * m)]

    wave_queue: list[tuple[int, int]] = []
    pass0_crossed: list[dict[str, Any]] = []

    # Pass 0: output mismatch separation and reverse-dependency graph construction
    for i in range(1, m):
        out_i = state_outputs[i]
        next_i = state_nexts[i]
        row_cells = cells[i]
        for j in range(i):
            if out_i != state_outputs[j]:
                row_cells[j] = ImplicationCell(
                    row_index=i,
                    col_index=j,
                    is_invalid=True,
                    cross_pass=0,
                    dependencies=[],
                    failed_reason=None,
                )
                wave_queue.append((i, j))
                pass0_crossed.append({"pair": [i, j], "reason": None})
            else:
                next_j = state_nexts[j]
                deps: list[list[int]] = []
                for x in range(num_symbols):
                    p = next_i[x]
                    q = next_j[x]
                    if p != q:
                        if p < q:
                            p, q = q, p
                        dep = [p, q]
                        if dep not in deps:
                            deps.append(dep)
                            reverse_deps[p * m + q].append((i, j))
                row_cells[j] = ImplicationCell(
                    row_index=i,
                    col_index=j,
                    is_invalid=False,
                    cross_pass=-1,
                    dependencies=deps,
                    failed_reason=None,
                )

    passes: list[PassEvent] = [PassEvent(pass_index=0, newly_crossed=pass0_crossed)]

    # Pass 1, 2, ...: Wave-based BFS propagation along reverse dependencies
    pass_num = 1
    while wave_queue:
        next_wave: list[tuple[int, int]] = []
        pass_crossed: list[dict[str, Any]] = []
        for p, q in wave_queue:
            reason = [p, q]
            for i, j in reverse_deps[p * m + q]:
                cell = cells[i][j]
                if cell is not None and not cell.is_invalid:
                    cell.is_invalid = True
                    cell.cross_pass = pass_num
                    cell.failed_reason = reason
                    # Note: cell.dependencies is intentionally preserved for pass-slider replay
                    next_wave.append((i, j))
                    pass_crossed.append({"pair": [i, j], "reason": reason})
        if not next_wave:
            break
        passes.append(PassEvent(pass_index=pass_num, newly_crossed=pass_crossed))
        wave_queue = next_wave
        pass_num += 1

    # Canonical Union-Find preserving smallest active_states index as representative
    parent = list(range(m))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra = find(a)
        rb = find(b)
        if ra == rb:
            return
        if ra < rb:
            parent[rb] = ra
        else:
            parent[ra] = rb

    for i in range(1, m):
        row_cells = cells[i]
        for j in range(i):
            cell = row_cells[j]
            if cell is not None and not cell.is_invalid:
                union(i, j)

    groups: dict[int, list[str]] = {}
    state_mapping: dict[str, str] = {}
    for idx, state_name in enumerate(active_states):
        rep_idx = find(idx)
        rep_name = active_states[rep_idx]
        state_mapping[state_name] = rep_name
        groups.setdefault(rep_idx, []).append(state_name)

    equivalence_classes = list(groups.values())
    minimized_rows = _build_minimized_rows(active_rows, symbols, equivalence_classes, state_mapping)

    final_table: list[list[dict[str, Any] | None]] = [
        [
            cells[i][j].to_dict() if j < i and cells[i][j] is not None else None
            for j in range(m)
        ]
        for i in range(m)
    ]

    minimized_count = len(equivalence_classes)
    reduction_count = m - minimized_count
    reduction_percent = round(100.0 * reduction_count / m, 2)
    elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 3)

    return MinimizedFSMResult(
        machine_type=fsm.machine_type,
        input_symbols=symbols,
        original_states=original_states,
        active_states=active_states,
        reachable_states=reachable_states,
        unreachable_states=unreachable_states,
        warnings=warnings,
        equivalence_classes=equivalence_classes,
        state_mapping=state_mapping,
        minimized_rows=minimized_rows,
        passes=passes,
        final_table=final_table,
        stats={
            "original_count": len(original_states),
            "active_count": m,
            "minimized_count": minimized_count,
            "reduction_count": reduction_count,
            "reduction_percent": reduction_percent,
            "pass_count": len(passes),
            "elapsed_ms": elapsed_ms,
        },
    )
