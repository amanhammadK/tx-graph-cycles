"""Tests for graph construction and all four AML anomaly detectors."""

from __future__ import annotations

import pytest

from tx_graph_cycles.analyzer import analyze_transactions
from tx_graph_cycles.detectors import (
    detect_bursts,
    detect_cycles,
    detect_mules,
    detect_structuring,
)
from tx_graph_cycles.graph import TransactionGraph, tarjan_scc
from tx_graph_cycles.models import AnalysisConfig, Transaction
from tx_graph_cycles.sample_data import generate_sample_transactions

BASE_TS = 1_772_352_000.0  # 2026-03-01T08:00:00Z


def _tx(tx_id: str, src: str, dst: str, amount: float, minutes: float) -> Transaction:
    return Transaction(
        tx_id=tx_id,
        src=src,
        dst=dst,
        amount=amount,
        timestamp=BASE_TS + minutes * 60.0,
    )


def test_tarjan_scc_identifies_components() -> None:
    adj = {
        "A": {"B"},
        "B": {"C"},
        "C": {"A", "D"},
        "D": {"E"},
        "E": {"D"},
        "F": {"A"},
    }
    sccs = tarjan_scc(["A", "B", "C", "D", "E", "F"], adj)
    non_trivial = sorted([c for c in sccs if len(c) >= 2])
    assert non_trivial == [["A", "B", "C"], ["D", "E"]]


def test_detect_cycles_finds_rotated_temporal_ring() -> None:
    # Chronological start is at node C (not lexicographically smallest node A).
    txs = [
        _tx("t1", "C", "A", 10_000.0, 0),
        _tx("t2", "A", "B", 9_700.0, 30),
        _tx("t3", "B", "C", 9_500.0, 75),
    ]
    graph = TransactionGraph(txs)
    findings = detect_cycles(graph, AnalysisConfig())

    assert len(findings) == 1
    cycle = findings[0]
    assert cycle.nodes == ("C", "A", "B")
    assert cycle.tx_ids == ("t1", "t2", "t3")
    assert cycle.hop_count == 3
    assert cycle.duration_seconds == pytest.approx(75 * 60.0)
    assert cycle.retention_ratio == pytest.approx(0.95)


def test_detect_cycles_rejects_out_of_order_or_excessive_drift_or_window() -> None:
    # Out of chronological order: B->C happens before A->B
    out_of_order = [
        _tx("t1", "A", "B", 5_000.0, 60),
        _tx("t2", "B", "C", 4_900.0, 10),
        _tx("t3", "C", "A", 4_800.0, 90),
    ]
    assert detect_cycles(TransactionGraph(out_of_order), AnalysisConfig()) == []

    # Excessive amount drop (40% drop > 15% tolerance)
    excessive_drift = [
        _tx("t1", "A", "B", 10_000.0, 0),
        _tx("t2", "B", "C", 6_000.0, 20),
        _tx("t3", "C", "A", 5_900.0, 40),
    ]
    assert detect_cycles(TransactionGraph(excessive_drift), AnalysisConfig()) == []

    # Exceeds cycle window (48h default vs 60h elapsed)
    too_slow = [
        _tx("t1", "A", "B", 10_000.0, 0),
        _tx("t2", "B", "A", 9_900.0, 60 * 60),
    ]
    assert detect_cycles(TransactionGraph(too_slow), AnalysisConfig()) == []


def test_bounded_johnson_respects_max_cycle_len_and_finds_shorter_path() -> None:
    # Graph has a 5-cycle A->B->C->D->E->A AND a 3-cycle A->B->E->A.
    # Depth-aware blocking must still find the 3-cycle when max_cycle_len=3.
    txs = [
        _tx("e1", "A", "B", 1_000.0, 0),
        _tx("e2", "B", "C", 990.0, 5),
        _tx("e3", "C", "D", 980.0, 10),
        _tx("e4", "D", "E", 970.0, 15),
        _tx("e5", "B", "E", 985.0, 12),
        _tx("e6", "E", "A", 965.0, 20),
    ]
    graph = TransactionGraph(txs)

    strict_3 = detect_cycles(graph, AnalysisConfig(max_cycle_len=3))
    assert len(strict_3) == 1
    assert strict_3[0].hop_count == 3
    assert set(strict_3[0].nodes) == {"A", "B", "E"}

    up_to_5 = detect_cycles(graph, AnalysisConfig(max_cycle_len=5))
    hop_counts = sorted(f.hop_count for f in up_to_5)
    assert hop_counts == [3, 5]


def test_detect_structuring_pair_outbound_and_inbound() -> None:
    txs = [
        # Pair structuring: S1 -> V1 (4 transfers in [8000, 10000))
        _tx("p1", "S1", "V1", 9_500.0, 0),
        _tx("p2", "S1", "V1", 9_600.0, 60),
        _tx("p3", "S1", "V1", 9_400.0, 120),
        # Outbound structuring across multiple recipients
        _tx("o1", "SMURF_OUT", "R1", 9_100.0, 200),
        _tx("o2", "SMURF_OUT", "R2", 9_200.0, 260),
        _tx("o3", "SMURF_OUT", "R3", 9_300.0, 320),
        # Above threshold (should NOT be counted in structuring band)
        _tx("hi1", "CLEAN", "DEST", 12_000.0, 10),
        _tx("hi2", "CLEAN", "DEST", 12_500.0, 20),
        _tx("hi3", "CLEAN", "DEST", 13_000.0, 30),
    ]
    findings = detect_structuring(TransactionGraph(txs), AnalysisConfig())
    by_dir = {(f.entity, f.direction): f for f in findings}

    assert ("S1 -> V1", "pair") in by_dir
    assert by_dir[("S1 -> V1", "pair")].tx_count == 3
    assert ("SMURF_OUT", "outbound") in by_dir
    assert len(by_dir[("SMURF_OUT", "outbound")].counterparties) == 3
    assert all("CLEAN" not in f.entity for f in findings)


def test_detect_mules_flags_fast_pass_through_and_ignores_reverse_order() -> None:
    txs = [
        # True pass-through mule: funds enter then leave within 15 minutes
        _tx("m1", "IN1", "MULE", 4_000.0, 0),
        _tx("m2", "MULE", "OUT1", 3_950.0, 15),
        _tx("m3", "IN2", "MULE", 4_500.0, 30),
        _tx("m4", "MULE", "OUT2", 4_400.0, 45),
        # Non-mule: sends first, then gets refunded hours later (FIFO matched_volume == 0)
        _tx("r1", "NOT_MULE", "X1", 4_000.0, 0),
        _tx("r2", "NOT_MULE", "X2", 4_000.0, 10),
        _tx("r3", "Y1", "NOT_MULE", 4_000.0, 60),
        _tx("r4", "Y2", "NOT_MULE", 4_000.0, 70),
    ]
    findings = detect_mules(TransactionGraph(txs), AnalysisConfig())
    flagged = [f.account for f in findings]

    assert flagged == ["MULE"]
    mule = findings[0]
    assert mule.balance_ratio > 0.95
    # FIFO matches 3950 at 15m, remaining 50 from m1 at 45m, and 4350 from m3 at 15m.
    expected_dwell = (3_950.0 * 900.0 + 50.0 * 2_700.0 + 4_350.0 * 900.0) / 8_350.0
    assert mule.avg_dwell_seconds == pytest.approx(expected_dwell)


def test_detect_bursts_fan_out_and_fan_in_with_uniformity() -> None:
    txs = [
        # Uniform fan-out from HUB_OUT to 4 distinct accounts in 20m
        _tx("fo1", "HUB_OUT", "D1", 1_000.0, 0),
        _tx("fo2", "HUB_OUT", "D2", 1_000.0, 5),
        _tx("fo3", "HUB_OUT", "D3", 1_000.0, 10),
        _tx("fo4", "HUB_OUT", "D4", 1_000.0, 20),
        # Fan-in from 4 distinct senders to HUB_IN in 30m
        _tx("fi1", "S1", "HUB_IN", 800.0, 100),
        _tx("fi2", "S2", "HUB_IN", 900.0, 110),
        _tx("fi3", "S3", "HUB_IN", 850.0, 120),
        _tx("fi4", "S4", "HUB_IN", 950.0, 130),
        # Repeated transfers to only 2 distinct counterparties (should NOT trigger min_degree=4)
        _tx("lo1", "LOW_DEG", "K1", 1_500.0, 0),
        _tx("lo2", "LOW_DEG", "K2", 1_500.0, 5),
        _tx("lo3", "LOW_DEG", "K1", 1_500.0, 10),
        _tx("lo4", "LOW_DEG", "K2", 1_500.0, 15),
    ]
    findings = detect_bursts(TransactionGraph(txs), AnalysisConfig())
    by_key = {(f.hub, f.burst_type): f for f in findings}

    assert ("HUB_OUT", "fan_out") in by_key
    assert by_key[("HUB_OUT", "fan_out")].amount_cv == pytest.approx(0.0)
    assert ("HUB_IN", "fan_in") in by_key
    assert by_key[("HUB_IN", "fan_in")].distinct_counterparties == 4
    assert all(f.hub != "LOW_DEG" for f in findings)


def test_sample_ledger_triggers_all_four_typologies() -> None:
    txs = generate_sample_transactions(seed=42, background_count=30)
    report = analyze_transactions(txs)

    assert len(report.cycles) >= 2
    assert any(set(c.nodes) == {"SHELL_A", "SHELL_B", "SHELL_C"} for c in report.cycles)
    assert any(set(c.nodes) == {"RING_1", "RING_2", "RING_3", "RING_4"} for c in report.cycles)
    assert any("SMURF_SRC" in s.entity for s in report.structuring)
    assert any(m.account == "MULE_01" for m in report.mules)
    assert any(b.hub == "SCATTER_HUB" and b.burst_type == "fan_out" for b in report.bursts)
    assert any(b.hub == "GATHER_HUB" and b.burst_type == "fan_in" for b in report.bursts)
    assert len(report.flagged_accounts) > 0


def test_config_validation_rejects_bad_parameters() -> None:
    with pytest.raises(ValueError, match="Unknown detector"):
        AnalysisConfig(detectors=("cycles", "bogus")).validate()
    with pytest.raises(ValueError, match="max_cycle_len"):
        AnalysisConfig(min_cycle_len=4, max_cycle_len=2).validate()
    with pytest.raises(ValueError, match="cycle_amount_tolerance"):
        AnalysisConfig(cycle_amount_tolerance=1.5).validate()
    with pytest.raises(ValueError, match="reporting_threshold"):
        AnalysisConfig(reporting_threshold=0.0).validate()
