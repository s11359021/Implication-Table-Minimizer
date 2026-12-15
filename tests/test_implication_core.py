"""Unit, regression, oracle, and performance tests for fsm_minimizer.core and config."""

from __future__ import annotations

import json
import os
import random
import time
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from fsm_minimizer.config import AppConfig, DEFAULT_DIGIT_WEIGHTS_PATH, load_config
from fsm_minimizer.core import (
    FSMInput,
    FSMTransitionRow,
    FSMValidationError,
    minimize_fsm,
    parse_fsm_input,
)


def _hopcroft_oracle_partition(fsm: FSMInput) -> list[set[str]]:
    """Independent iterative partition-refinement oracle for completely specified FSMs."""
    rows_by_state = {r.state: r for r in fsm.rows}
    # Initial partition by output signature across all input symbols
    sig_groups: dict[tuple[str, ...], set[str]] = {}
    for r in fsm.rows:
        sig = tuple(r.outputs[sym] for sym in fsm.input_symbols)
        sig_groups.setdefault(sig, set()).add(r.state)
    partition = list(sig_groups.values())

    changed = True
    while changed:
        changed = False
        state_to_block: dict[str, int] = {}
        for block_id, block in enumerate(partition):
            for st in block:
                state_to_block[st] = block_id

        new_partition: list[set[str]] = []
        for block in partition:
            sub_groups: dict[tuple[int, ...], set[str]] = {}
            for st in block:
                r = rows_by_state[st]
                dest_sig = tuple(state_to_block[r.next_states[sym]] for sym in fsm.input_symbols)
                sub_groups.setdefault(dest_sig, set()).add(st)
            if len(sub_groups) > 1:
                changed = True
            new_partition.extend(sub_groups.values())
        partition = new_partition

    return partition


def _simulate_outputs(
    rows_by_state: dict[str, dict[str, dict[str, str]]],
    start_state: str,
    input_seq: list[str],
) -> tuple[str, ...]:
    curr = start_state
    outs: list[str] = []
    for sym in input_seq:
        row = rows_by_state[curr]
        outs.append(row["outputs"][sym])
        curr = row["next_states"][sym]
    return tuple(outs)


class TestConfig(unittest.TestCase):
    def test_defaults_and_frozen(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            cfg = load_config(load_env_file=False)
        self.assertIsInstance(cfg, AppConfig)
        self.assertIsNone(cfg.gemini_api_key)
        self.assertEqual(cfg.gemini_model, "gemini-2.5-flash")
        self.assertEqual(cfg.gemini_timeout_seconds, 20.0)
        self.assertEqual(cfg.max_upload_bytes, 5 * 1024 * 1024)
        self.assertEqual(cfg.digit_confidence_threshold, 0.65)
        self.assertEqual(cfg.digit_max_entropy, 1.4)
        self.assertEqual(cfg.digit_weights_path, DEFAULT_DIGIT_WEIGHTS_PATH)
        self.assertEqual(cfg.cors_origins, "*")

        with self.assertRaises(FrozenInstanceError):
            cfg.gemini_model = "other"  # type: ignore[misc]

    def test_env_overrides_and_google_key_fallback(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GOOGLE_API_KEY": "fallback-key",
                "GEMINI_MODEL": "gemini-2.5-pro",
                "GEMINI_TIMEOUT_SECONDS": "12.5",
                "MAX_UPLOAD_BYTES": "1048576",
                "DIGIT_CONFIDENCE_THRESHOLD": "0.75",
                "DIGIT_MAX_ENTROPY": "1.1",
                "CORS_ORIGINS": "http://localhost:5000",
            },
            clear=True,
        ):
            cfg = load_config(load_env_file=False)
        self.assertEqual(cfg.gemini_api_key, "fallback-key")
        self.assertEqual(cfg.gemini_model, "gemini-2.5-pro")
        self.assertEqual(cfg.gemini_timeout_seconds, 12.5)
        self.assertEqual(cfg.max_upload_bytes, 1048576)
        self.assertEqual(cfg.digit_confidence_threshold, 0.75)
        self.assertEqual(cfg.digit_max_entropy, 1.1)
        self.assertEqual(cfg.cors_origins, "http://localhost:5000")


class TestImplicationCore(unittest.TestCase):
    def test_textbook_seven_state_mealy(self) -> None:
        # Classic 7-state textbook Mealy FSM (a..g -> 5 states: {a, d}, {b}, {c, e}, {f}, {g})
        payload = {
            "machine_type": "mealy",
            "transitions": [
                {"state": "a", "next0": "b", "next1": "c", "out0": "0", "out1": "0"},
                {"state": "b", "next0": "d", "next1": "f", "out0": "0", "out1": "1"},
                {"state": "c", "next0": "f", "next1": "e", "out0": "1", "out1": "0"},
                {"state": "d", "next0": "b", "next1": "g", "out0": "0", "out1": "0"},
                {"state": "e", "next0": "f", "next1": "c", "out0": "1", "out1": "0"},
                {"state": "f", "next0": "a", "next1": "d", "out0": "1", "out1": "1"},
                {"state": "g", "next0": "f", "next1": "a", "out0": "1", "out1": "1"},
            ],
        }
        # Note: f and g have (a,d) vs (f,a); wait: f->(a,d) on (0,1), g->(f,a) on (0,1).
        # Pair (f,g) depends on (a,f) [crossed at pass 0] and (d,a) -> so (f,g) crosses at pass 1!
        # Pair (a,d) depends on (c,g) [crossed at pass 0] -> wait: let's construct exact 7->5 textbook machine!
        # Let's use the exact 7->5 machine where {a, d} and {c, e} merge:
        # a: 0->b/0, 1->c/0
        # b: 0->d/0, 1->f/1
        # c: 0->f/1, 1->e/0
        # d: 0->b/0, 1->e/0
        # e: 0->f/1, 1->c/0
        # f: 0->g/1, 1->a/1
        # g: 0->f/0, 1->d/1
        payload["transitions"] = [
            {"state": "a", "next0": "b", "next1": "c", "out0": "0", "out1": "0"},
            {"state": "b", "next0": "d", "next1": "f", "out0": "0", "out1": "1"},
            {"state": "c", "next0": "f", "next1": "e", "out0": "1", "out1": "0"},
            {"state": "d", "next0": "b", "next1": "e", "out0": "0", "out1": "0"},
            {"state": "e", "next0": "f", "next1": "c", "out0": "1", "out1": "0"},
            {"state": "f", "next0": "g", "next1": "a", "out0": "1", "out1": "1"},
            {"state": "g", "next0": "f", "next1": "d", "out0": "0", "out1": "1"},
        ]

        res = minimize_fsm(payload)
        self.assertEqual(res.machine_type, "mealy")
        self.assertEqual(res.original_states, ["a", "b", "c", "d", "e", "f", "g"])
        self.assertEqual(res.active_states, ["a", "b", "c", "d", "e", "f", "g"])
        self.assertEqual(res.equivalence_classes, [["a", "d"], ["b"], ["c", "e"], ["f"], ["g"]])
        self.assertEqual(res.state_mapping["d"], "a")
        self.assertEqual(res.state_mapping["e"], "c")
        self.assertEqual(res.stats["original_count"], 7)
        self.assertEqual(res.stats["active_count"], 7)
        self.assertEqual(res.stats["minimized_count"], 5)
        self.assertEqual(res.stats["reduction_count"], 2)
        self.assertAlmostEqual(res.stats["reduction_percent"], 28.57, places=2)

        # Verify JSON serialization works cleanly with snake_case cell keys
        as_dict = res.to_dict()
        dumped = json.dumps(as_dict)
        self.assertIn('"row_index"', dumped)
        self.assertIn('"cross_pass"', dumped)
        self.assertIn('"failed_reason"', dumped)

    def test_moore_minimization_and_out1_normalization(self) -> None:
        # 5-state Moore machine where S0~S3 and S1~S4 -> reduces to 3 states
        payload = {
            "machine_type": "moore",
            "transitions": [
                {"state": "S0", "next0": "S1", "next1": "S2", "out0": "0"},
                {"state": "S1", "next0": "S3", "next1": "S4", "out0": "0", "out1": ""},
                {"state": "S2", "next0": "S0", "next1": "S2", "out0": "1", "out1": None},
                {"state": "S3", "next0": "S4", "next1": "S2", "out0": "0"},
                {"state": "S4", "next0": "S0", "next1": "S1", "out0": "0"},
            ],
        }
        res = minimize_fsm(payload)
        self.assertEqual(res.equivalence_classes, [["S0", "S3"], ["S1", "S4"], ["S2"]])
        self.assertEqual(res.stats["minimized_count"], 3)
        for row in res.minimized_rows:
            self.assertEqual(row["out0"], row["out1"])
            self.assertEqual(row["outputs"]["0"], row["outputs"]["1"])

    def test_dependencies_preserved_after_multipass_crossing(self) -> None:
        # Construct a 4-state FSM requiring Pass 2 propagation:
        # 0 (A): 0->B/0, 1->A/0
        # 1 (B): 0->C/0, 1->B/0
        # 2 (C): 0->D/0, 1->C/0
        # 3 (D): 0->D/1, 1->D/0
        # Pass 0: (D,A), (D,B), (D,C) crossed (output mismatch on input 0)
        # Pass 1: (C,B) depends on (D,C) -> crossed in Pass 1 by (D,C)!
        # Pass 2: (B,A) depends on (C,B) -> crossed in Pass 2 by (C,B)!
        payload = {
            "machine_type": "mealy",
            "transitions": [
                {"state": "A", "next0": "B", "next1": "A", "out0": "0", "out1": "0"},
                {"state": "B", "next0": "C", "next1": "B", "out0": "0", "out1": "0"},
                {"state": "C", "next0": "D", "next1": "C", "out0": "0", "out1": "0"},
                {"state": "D", "next0": "D", "next1": "D", "out0": "1", "out1": "0"},
            ],
        }
        res = minimize_fsm(payload)
        self.assertEqual(res.stats["minimized_count"], 4)
        self.assertEqual([p.pass_index for p in res.passes], [0, 1, 2])

        # Cell (1, 0) = (B, A) crossed in Pass 2 by [2, 1], dependencies must still contain [[2, 1], [1, 0]]
        cell_ba = res.final_table[1][0]
        assert cell_ba is not None
        self.assertTrue(cell_ba["is_invalid"])
        self.assertEqual(cell_ba["cross_pass"], 2)
        self.assertEqual(cell_ba["failed_reason"], [2, 1])
        self.assertEqual(cell_ba["dependencies"], [[2, 1], [1, 0]])

        # Upper triangle and diagonal must be None
        self.assertIsNone(res.final_table[0][0])
        self.assertIsNone(res.final_table[0][1])

    def test_n_equals_1_fast_path(self) -> None:
        for mtype in ("mealy", "moore"):
            res = minimize_fsm(
                {
                    "machine_type": mtype,
                    "transitions": [
                        {"state": "q0", "next0": "q0", "next1": "q0", "out0": "0", "out1": "0"}
                    ],
                }
            )
            self.assertEqual(res.equivalence_classes, [["q0"]])
            self.assertEqual(res.passes, [])
            self.assertEqual(res.final_table, [[None]])
            self.assertEqual(res.stats["active_count"], 1)
            self.assertEqual(res.stats["minimized_count"], 1)
            self.assertEqual(res.stats["reduction_count"], 0)
            self.assertEqual(res.stats["pass_count"], 0)

    def test_all_equivalent_and_cyclic_implication(self) -> None:
        # A <-> B cyclic implication with identical outputs
        res = minimize_fsm(
            {
                "machine_type": "mealy",
                "transitions": [
                    {"state": "A", "next0": "B", "next1": "A", "out0": "1", "out1": "0"},
                    {"state": "B", "next0": "A", "next1": "B", "out0": "1", "out1": "0"},
                    {"state": "C", "next0": "A", "next1": "C", "out0": "1", "out1": "0"},
                ],
            }
        )
        self.assertEqual(res.equivalence_classes, [["A", "B", "C"]])
        self.assertEqual(len(res.passes), 1)
        self.assertEqual(res.passes[0].pass_index, 0)
        self.assertEqual(res.passes[0].newly_crossed, [])

    def test_all_distinct_states(self) -> None:
        res = minimize_fsm(
            {
                "machine_type": "mealy",
                "transitions": [
                    {"state": "S0", "next0": "S1", "next1": "S2", "out0": "0", "out1": "0"},
                    {"state": "S1", "next0": "S2", "next1": "S0", "out0": "0", "out1": "1"},
                    {"state": "S2", "next0": "S0", "next1": "S1", "out0": "1", "out1": "0"},
                ],
            }
        )
        self.assertEqual(res.equivalence_classes, [["S0"], ["S1"], ["S2"]])
        self.assertEqual(res.stats["reduction_count"], 0)

    def test_unreachable_states_warning_and_pruning(self) -> None:
        payload = {
            "machine_type": "moore",
            "initial_state": "S0",
            "transitions": [
                {"state": "S0", "next0": "S1", "next1": "S0", "out0": "0"},
                {"state": "S1", "next0": "S0", "next1": "S1", "out0": "1"},
                {"state": "DeadA", "next0": "DeadB", "next1": "DeadA", "out0": "0"},
                {"state": "DeadB", "next0": "DeadA", "next1": "DeadB", "out0": "1"},
            ],
        }
        res_unpruned = minimize_fsm(payload, prune_unreachable=False)
        self.assertEqual(res_unpruned.reachable_states, ["S0", "S1"])
        self.assertEqual(res_unpruned.unreachable_states, ["DeadA", "DeadB"])
        self.assertEqual(res_unpruned.active_states, ["S0", "S1", "DeadA", "DeadB"])
        self.assertTrue(len(res_unpruned.warnings) == 1)
        self.assertEqual(res_unpruned.equivalence_classes, [["S0", "DeadA"], ["S1", "DeadB"]])

        res_pruned = minimize_fsm(payload, prune_unreachable=True)
        self.assertEqual(res_pruned.original_states, ["S0", "S1", "DeadA", "DeadB"])
        self.assertEqual(res_pruned.active_states, ["S0", "S1"])
        self.assertEqual(res_pruned.equivalence_classes, [["S0"], ["S1"]])
        self.assertEqual(len(res_pruned.final_table), 2)
        self.assertEqual(res_pruned.stats["original_count"], 4)
        self.assertEqual(res_pruned.stats["active_count"], 2)
        self.assertEqual(res_pruned.stats["minimized_count"], 2)

    def test_general_alphabet_3_symbols_and_1_symbol(self) -> None:
        # |Σ| = 3
        res3 = minimize_fsm(
            {
                "machine_type": "mealy",
                "input_symbols": ["a", "b", "c"],
                "transitions": [
                    {
                        "state": "q0",
                        "next_states": {"a": "q1", "b": "q0", "c": "q2"},
                        "outputs": {"a": "0", "b": "1", "c": "0"},
                    },
                    {
                        "state": "q1",
                        "next_states": {"a": "q0", "b": "q1", "c": "q2"},
                        "outputs": {"a": "0", "b": "1", "c": "0"},
                    },
                    {
                        "state": "q2",
                        "next_states": {"a": "q2", "b": "q2", "c": "q2"},
                        "outputs": {"a": "1", "b": "1", "c": "0"},
                    },
                ],
            }
        )
        self.assertEqual(res3.input_symbols, ["a", "b", "c"])
        self.assertEqual(res3.equivalence_classes, [["q0", "q1"], ["q2"]])

        # |Σ| = 1
        res1 = minimize_fsm(
            {
                "machine_type": "moore",
                "input_symbols": ["tick"],
                "transitions": [
                    {"state": "s0", "next_states": {"tick": "s1"}, "outputs": {"tick": "0"}},
                    {"state": "s1", "next_states": {"tick": "s0"}, "outputs": {"tick": "0"}},
                ],
            }
        )
        self.assertEqual(res1.equivalence_classes, [["s0", "s1"]])
        self.assertIn("next0", res1.minimized_rows[0])
        self.assertNotIn("next1", res1.minimized_rows[0])

    def test_union_find_transitivity_and_numeric_state_order(self) -> None:
        # Ensure q2..q10 preserves definition order (never alphabetical q10 < q2)
        # and A ~ B ~ C collapses into single class with canonical root q1
        states = [f"q{i}" for i in range(1, 11)]
        rows = []
        for idx, st in enumerate(states):
            # q1, q5, q10 equivalent (group 0); others distinct via unique outputs
            if st in {"q1", "q5", "q10"}:
                rows.append({"state": st, "next0": "q2", "next1": "q1", "out0": "0", "out1": "0"})
            else:
                rows.append(
                    {"state": st, "next0": st, "next1": st, "out0": str(idx), "out1": str(idx)}
                )
        res = minimize_fsm({"machine_type": "mealy", "transitions": rows})
        self.assertEqual(res.equivalence_classes[0], ["q1", "q5", "q10"])
        self.assertEqual(res.state_mapping["q10"], "q1")
        row_states = [r["state"] for r in res.minimized_rows]
        self.assertEqual(row_states, ["q1", "q2", "q3", "q4", "q6", "q7", "q8", "q9"])

    def test_validation_errors(self) -> None:
        cases = [
            ({"machine_type": "mealy", "transitions": []}, "EMPTY_FSM"),
            ({"machine_type": "unknown", "transitions": [{"state": "a", "next0": "a", "next1": "a", "out0": "0", "out1": "0"}]}, "INVALID_MACHINE_TYPE"),
            ({"machine_type": "mealy", "transitions": [{"state": "  ", "next0": "a", "next1": "a", "out0": "0", "out1": "0"}]}, "EMPTY_STATE_NAME"),
            (
                {
                    "machine_type": "mealy",
                    "transitions": [
                        {"state": "a", "next0": "a", "next1": "a", "out0": "0", "out1": "0"},
                        {"state": "a", "next0": "a", "next1": "a", "out0": "0", "out1": "0"},
                    ],
                },
                "DUPLICATE_STATE",
            ),
            (
                {
                    "machine_type": "mealy",
                    "transitions": [{"state": "a", "next0": "missing", "next1": "a", "out0": "0", "out1": "0"}],
                },
                "UNDEFINED_NEXT_STATE",
            ),
            (
                {
                    "machine_type": "mealy",
                    "transitions": [{"state": "a", "next0": "a", "next1": "a", "out0": "-", "out1": "0"}],
                },
                "INCOMPLETE_SPEC_NOT_SUPPORTED",
            ),
            (
                {
                    "machine_type": "mealy",
                    "transitions": [{"state": "a", "next0": "a", "next1": "a", "out0": "0", "out1": ""}],
                },
                "MISSING_OUTPUT",
            ),
            (
                {
                    "machine_type": "moore",
                    "transitions": [{"state": "a", "next0": "a", "next1": "a", "out0": "0", "out1": "1"}],
                },
                "MOORE_OUTPUT_MISMATCH",
            ),
            (
                {
                    "machine_type": "mealy",
                    "initial_state": "nope",
                    "transitions": [{"state": "a", "next0": "a", "next1": "a", "out0": "0", "out1": "0"}],
                },
                "INVALID_INITIAL_STATE",
            ),
            (
                {
                    "machine_type": "mealy",
                    "input_symbols": ["0", "1"],
                    "transitions": [
                        {
                            "state": "a",
                            "next_states": {"0": "a"},
                            "outputs": {"0": "0", "1": "0"},
                        }
                    ],
                },
                "ALPHABET_MISMATCH",
            ),
        ]
        for payload, expected_code in cases:
            with self.subTest(expected_code=expected_code):
                with self.assertRaises(FSMValidationError) as ctx:
                    minimize_fsm(payload)
                self.assertEqual(ctx.exception.code, expected_code)

    def test_performance_n_100(self) -> None:
        rng = random.Random(42)
        n = 100
        states = [f"S{i}" for i in range(n)]
        rows = []
        for i, st in enumerate(states):
            # Create non-trivial dependencies by sharing outputs across groups
            rows.append(
                {
                    "state": st,
                    "next0": states[rng.randrange(n)],
                    "next1": states[rng.randrange(n)],
                    "out0": str(i % 2),
                    "out1": str((i // 2) % 2),
                }
            )
        payload = {"machine_type": "mealy", "transitions": rows}

        t0 = time.perf_counter()
        res = minimize_fsm(payload)
        elapsed = time.perf_counter() - t0

        self.assertLess(elapsed, 0.25, f"N=100 took {elapsed:.4f}s, expected < 0.25s")
        self.assertEqual(res.stats["active_count"], 100)
        self.assertGreaterEqual(res.stats["minimized_count"], 1)

    def test_random_fsm_oracle_cross_check(self) -> None:
        rng = random.Random(2026)
        for trial in range(40):
            n = rng.randint(1, 14)
            sigma_size = rng.choice([1, 2, 3])
            symbols = tuple(f"x{k}" for k in range(sigma_size))
            mtype = rng.choice(["mealy", "moore"])
            states = [f"q{i}" for i in range(n)]
            out_choices = ["0", "1"] if trial % 2 == 0 else ["0", "1", "2"]

            rows = []
            for st in states:
                next_states = {sym: states[rng.randrange(n)] for sym in symbols}
                if mtype == "moore":
                    out_val = rng.choice(out_choices)
                    outputs = {sym: out_val for sym in symbols}
                else:
                    outputs = {sym: rng.choice(out_choices) for sym in symbols}
                rows.append(FSMTransitionRow(state=st, next_states=next_states, outputs=outputs))

            fsm = FSMInput(machine_type=mtype, input_symbols=symbols, rows=tuple(rows))  # type: ignore[arg-type]
            parsed = parse_fsm_input(fsm)
            res = minimize_fsm(parsed)

            # 1. Cross-check partition against Hopcroft-style partition-refinement oracle
            oracle_blocks = {frozenset(b) for b in _hopcroft_oracle_partition(parsed)}
            actual_blocks = {frozenset(c) for c in res.equivalence_classes}
            self.assertEqual(
                actual_blocks,
                oracle_blocks,
                f"Partition mismatch on trial {trial} ({mtype}, N={n}, |Σ|={sigma_size})",
            )

            # 2. Behavioral trace equivalence check between original and minimized FSM
            orig_map = {
                r.state: {"next_states": r.next_states, "outputs": r.outputs} for r in parsed.rows
            }
            min_map = {
                r["state"]: {"next_states": r["next_states"], "outputs": r["outputs"]}
                for r in res.minimized_rows
            }
            for st in states:
                rep = res.state_mapping[st]
                for _ in range(10):
                    seq = [rng.choice(symbols) for _ in range(rng.randint(1, n + 3))]
                    self.assertEqual(
                        _simulate_outputs(orig_map, st, seq),
                        _simulate_outputs(min_map, rep, seq),
                    )


if __name__ == "__main__":
    unittest.main()
