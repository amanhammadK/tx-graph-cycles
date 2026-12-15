"""Edge-case tests for empty ledgers, self-loops, stdin piping, and standalone DOT rendering."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from tx_graph_cycles.analyzer import analyze_file, analyze_transactions
from tx_graph_cycles.cli import main
from tx_graph_cycles.formatters import render_dot
from tx_graph_cycles.models import Transaction
from tx_graph_cycles.sample_data import generate_sample_transactions


def test_empty_ledger_produces_clean_zero_report() -> None:
    report = analyze_transactions([])
    assert report.summary.transaction_count == 0
    assert report.summary.account_count == 0
    assert report.summary.min_timestamp is None
    assert report.total_findings == 0
    assert report.flagged_accounts == ()


def test_self_loops_are_counted_in_summary_and_ignored_by_detectors() -> None:
    txs = [
        Transaction("s1", "SELF", "SELF", 9_500.0, 1_772_352_000.0),
        Transaction("s2", "SELF", "SELF", 9_500.0, 1_772_352_600.0),
        Transaction("s3", "SELF", "SELF", 9_500.0, 1_772_353_200.0),
    ]
    report = analyze_transactions(txs)
    assert report.summary.self_loop_count == 3
    assert report.total_findings == 0


def test_cli_reads_from_stdin(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    csv_payload = (
        "src,dst,amount,timestamp\nA,B,5000,2026-03-01T08:00:00Z\nB,A,4900,2026-03-01T08:15:00Z\n"
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(csv_payload))
    rc = main(["analyze", "-", "--format", "json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["finding_counts"]["cycles"] == 1
    assert out["cycles"][0]["hop_count"] == 2


def test_render_dot_without_graph_and_analyze_file(tmp_path: Path) -> None:
    txs = generate_sample_transactions(seed=1, background_count=5)
    report = analyze_transactions(txs)
    dot = render_dot(report, graph=None)
    assert "digraph tx_graph_cycles {" in dot
    assert "SHELL_A" in dot

    csv_path = tmp_path / "ring.csv"
    csv_path.write_text(
        "src,dst,amount,timestamp\n"
        "N1,N2,1000,2026-03-01T00:00:00Z\n"
        "N2,N1,980,2026-03-01T00:10:00Z\n",
        encoding="utf-8",
    )
    file_report = analyze_file(csv_path)
    assert len(file_report.cycles) == 1
