"""Tests for JSON/Markdown/DOT formatters and the tx-graph-cycles CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tx_graph_cycles.analyzer import analyze_graph
from tx_graph_cycles.cli import main
from tx_graph_cycles.formatters import render_dot, render_json, render_markdown
from tx_graph_cycles.graph import TransactionGraph
from tx_graph_cycles.sample_data import generate_sample_transactions, serialize_transactions


def test_formatters_produce_valid_json_markdown_and_dot() -> None:
    txs = generate_sample_transactions(seed=7, background_count=10)
    graph = TransactionGraph(txs)
    report = analyze_graph(graph)

    json_text = render_json(report)
    parsed = json.loads(json_text)
    assert parsed["finding_counts"]["total"] == report.total_findings
    assert parsed["summary"]["transaction_count"] == len(txs)

    md_text = render_markdown(report)
    assert "# Transaction Graph Analysis Report" in md_text
    assert "## Round-Tripping Cycles" in md_text
    assert "## Structuring / Smurfing" in md_text
    assert "## Pass-Through Mule Accounts" in md_text
    assert "## Fan-Out / Fan-In Bursts" in md_text
    assert "SHELL_A" in md_text

    dot_flagged = render_dot(report, graph=graph, only_flagged=True)
    assert dot_flagged.startswith("digraph tx_graph_cycles {")
    assert dot_flagged.strip().endswith("}")
    assert '"SHELL_A" -> "SHELL_B"' in dot_flagged
    assert "[cycle]" in dot_flagged

    dot_all = render_dot(report, graph=graph, only_flagged=False)
    assert len(dot_all.splitlines()) >= len(dot_flagged.splitlines())


def test_cli_generate_sample_and_analyze_json_and_dot(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sample_csv = tmp_path / "sample.csv"
    rc = main(
        ["generate-sample", "--format", "csv", "--background-tx", "15", "-o", str(sample_csv)]
    )
    assert rc == 0
    assert sample_csv.exists()

    rc_json = main(["analyze", str(sample_csv), "--format", "json"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["finding_counts"]["cycles"] >= 2
    assert payload["finding_counts"]["mules"] >= 1

    dot_out = tmp_path / "graph.dot"
    rc_dot = main(
        [
            "analyze",
            str(sample_csv),
            "--format",
            "dot",
            "--detectors",
            "cycles,mules",
            "-o",
            str(dot_out),
        ]
    )
    assert rc_dot == 0
    dot_content = dot_out.read_text(encoding="utf-8")
    assert "digraph tx_graph_cycles {" in dot_content
    assert "MULE_01" in dot_content


def test_cli_fail_on_findings_exit_codes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Ledger with anomalies -> exit code 2 when --fail-on-findings is passed
    risky_file = tmp_path / "risky.jsonl"
    risky_file.write_text(
        serialize_transactions(generate_sample_transactions(background_count=5), fmt="jsonl"),
        encoding="utf-8",
    )
    rc_risky = main(["analyze", str(risky_file), "--format", "json", "--fail-on-findings"])
    assert rc_risky == 2
    _ = capsys.readouterr()

    # Clean ledger with two unrelated transfers -> exit code 0
    clean_file = tmp_path / "clean.csv"
    clean_file.write_text(
        "src,dst,amount,timestamp\n"
        "ALICE,BOB,150.00,2026-03-01T10:00:00Z\n"
        "CAROL,DAVE,200.00,2026-03-01T11:00:00Z\n",
        encoding="utf-8",
    )
    rc_clean = main(["analyze", str(clean_file), "--format", "json", "--fail-on-findings"])
    assert rc_clean == 0
    clean_payload = json.loads(capsys.readouterr().out)
    assert clean_payload["finding_counts"]["total"] == 0


def test_cli_summary_and_error_handling(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ledger = tmp_path / "mini.csv"
    ledger.write_text(
        "src,dst,amount,timestamp\nA,B,500,2026-03-01T00:00:00Z\nB,A,490,2026-03-01T01:00:00Z\n",
        encoding="utf-8",
    )
    rc_sum = main(["summary", str(ledger), "--format", "json"])
    assert rc_sum == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["transaction_count"] == 2
    assert summary["non_trivial_scc_count"] == 1

    # Missing file returns exit code 1 with error message on stderr
    rc_missing = main(["analyze", str(tmp_path / "missing.csv")])
    assert rc_missing == 1
    assert "error:" in capsys.readouterr().err

    # Invalid detector name returns exit code 1
    rc_bad_det = main(["analyze", str(ledger), "--detectors", "invalid_name"])
    assert rc_bad_det == 1
    assert "error:" in capsys.readouterr().err
