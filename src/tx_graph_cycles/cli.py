"""Command-line interface for tx-graph-cycles."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from tx_graph_cycles import __version__
from tx_graph_cycles.analyzer import analyze_graph
from tx_graph_cycles.formatters import render_dot, render_json, render_markdown
from tx_graph_cycles.graph import TransactionGraph
from tx_graph_cycles.models import AnalysisConfig, Transaction
from tx_graph_cycles.parser import LedgerParseError, load_ledger, load_ledger_stream
from tx_graph_cycles.sample_data import generate_sample_transactions, serialize_transactions

_ALL_DETECTORS = ("cycles", "structuring", "mules", "bursts")


def _parse_detectors(raw: str) -> tuple[str, ...]:
    value = raw.strip().lower()
    if value == "all":
        return _ALL_DETECTORS
    parts = tuple(dict.fromkeys(p.strip() for p in value.split(",") if p.strip()))
    if not parts:
        raise ValueError("--detectors must specify at least one detector or 'all'")
    unknown = set(parts) - set(_ALL_DETECTORS)
    if unknown:
        raise ValueError(
            f"Unknown detector(s): {', '.join(sorted(unknown))}. "
            f"Valid choices: all, {', '.join(_ALL_DETECTORS)}"
        )
    return parts


def _load_input(source: str, fmt: str) -> list[Transaction]:
    if source == "-":
        return load_ledger_stream(sys.stdin, fmt=fmt)
    return load_ledger(source, fmt=fmt)


def _write_output(text: str, output_path: str | None) -> None:
    if output_path:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
        if text and not text.endswith("\n"):
            sys.stdout.write("\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tx-graph-cycles",
        description=(
            "Directed temporal transaction-graph analyzer for round-tripping cycles, "
            "smurfing/structuring bursts, pass-through mule accounts, and fan-out/fan-in bursts."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- analyze ---
    analyze_p = subparsers.add_parser(
        "analyze",
        help="Analyze a CSV or JSONL transaction ledger and report anomalous patterns.",
    )
    analyze_p.add_argument(
        "input",
        help="Path to CSV or JSONL ledger file, or '-' to read from stdin.",
    )
    analyze_p.add_argument(
        "--input-format",
        choices=("auto", "csv", "jsonl"),
        default="auto",
        help="Input ledger format (default: auto).",
    )
    analyze_p.add_argument(
        "-f",
        "--format",
        dest="output_format",
        choices=("json", "markdown", "dot"),
        default="markdown",
        help="Output report format (default: markdown).",
    )
    analyze_p.add_argument(
        "-o",
        "--output",
        default=None,
        help="Write output to file path instead of stdout.",
    )
    analyze_p.add_argument(
        "--detectors",
        default="all",
        help=(
            "Comma-separated detectors to run: all,cycles,structuring,mules,bursts (default: all)."
        ),
    )
    analyze_p.add_argument(
        "--min-cycle-len",
        type=int,
        default=2,
        help="Minimum cycle hop length (default: 2).",
    )
    analyze_p.add_argument(
        "--max-cycle-len",
        type=int,
        default=6,
        help="Maximum cycle hop length for bounded Johnson search (default: 6).",
    )
    analyze_p.add_argument(
        "--max-cycles",
        type=int,
        default=500,
        help="Maximum number of cycle findings to return (default: 500).",
    )
    analyze_p.add_argument(
        "--cycle-window-hours",
        type=float,
        default=48.0,
        help="Maximum elapsed time in hours for a round-tripping cycle (default: 48.0).",
    )
    analyze_p.add_argument(
        "--amount-tolerance",
        type=float,
        default=0.15,
        help="Allowed fractional amount drift per hop and from initial transfer (default: 0.15).",
    )
    analyze_p.add_argument(
        "--cycle-min-amount",
        type=float,
        default=100.0,
        help="Minimum transfer amount considered in cycle search (default: 100.0).",
    )
    analyze_p.add_argument(
        "--reporting-threshold",
        type=float,
        default=10_000.0,
        help="Regulatory reporting threshold for structuring detection (default: 10000.0).",
    )
    analyze_p.add_argument(
        "--structuring-ratio",
        type=float,
        default=0.80,
        help="Lower bound fraction of reporting threshold for structuring band (default: 0.80).",
    )
    analyze_p.add_argument(
        "--structuring-min-count",
        type=int,
        default=3,
        help="Minimum number of near-threshold transfers in a structuring burst (default: 3).",
    )
    analyze_p.add_argument(
        "--structuring-window-hours",
        type=float,
        default=72.0,
        help="Rolling time window in hours for structuring detection (default: 72.0).",
    )
    analyze_p.add_argument(
        "--mule-window-hours",
        type=float,
        default=24.0,
        help="Rolling window in hours for pass-through mule detection (default: 24.0).",
    )
    analyze_p.add_argument(
        "--mule-min-volume",
        type=float,
        default=5_000.0,
        help="Minimum inflow and outflow volume for mule scoring (default: 5000.0).",
    )
    analyze_p.add_argument(
        "--mule-balance-ratio",
        type=float,
        default=0.85,
        help="Minimum min(inflow, outflow)/max(inflow, outflow) parity ratio (default: 0.85).",
    )
    analyze_p.add_argument(
        "--mule-max-dwell-hours",
        type=float,
        default=6.0,
        help="Maximum average FIFO dwell time in hours for mule scoring (default: 6.0).",
    )
    analyze_p.add_argument(
        "--burst-window-hours",
        type=float,
        default=6.0,
        help="Rolling window in hours for fan-out/fan-in burst detection (default: 6.0).",
    )
    analyze_p.add_argument(
        "--burst-min-degree",
        type=int,
        default=4,
        help="Minimum distinct counterparties for a fan-out/fan-in burst (default: 4).",
    )
    analyze_p.add_argument(
        "--burst-min-volume",
        type=float,
        default=2_000.0,
        help="Minimum aggregate transfer volume for a burst finding (default: 2000.0).",
    )
    analyze_p.add_argument(
        "--dot-all",
        action="store_true",
        help="When format is 'dot', include unflagged background transactions as well.",
    )
    analyze_p.add_argument(
        "--fail-on-findings",
        action="store_true",
        help="Exit with status code 2 when one or more findings are detected.",
    )

    # --- summary ---
    summary_p = subparsers.add_parser(
        "summary",
        help="Print structural and volume metrics for a transaction ledger.",
    )
    summary_p.add_argument(
        "input",
        help="Path to CSV or JSONL ledger file, or '-' to read from stdin.",
    )
    summary_p.add_argument(
        "--input-format",
        choices=("auto", "csv", "jsonl"),
        default="auto",
        help="Input ledger format (default: auto).",
    )
    summary_p.add_argument(
        "-f",
        "--format",
        dest="output_format",
        choices=("json", "markdown"),
        default="markdown",
        help="Summary output format (default: markdown).",
    )

    # --- generate-sample ---
    sample_p = subparsers.add_parser(
        "generate-sample",
        help="Generate a deterministic synthetic ledger containing known AML typologies.",
    )
    sample_p.add_argument(
        "-f",
        "--format",
        dest="output_format",
        choices=("csv", "jsonl"),
        default="csv",
        help="Output ledger format (default: csv).",
    )
    sample_p.add_argument(
        "-o",
        "--output",
        default=None,
        help="Write sample ledger to file path instead of stdout.",
    )
    sample_p.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for deterministic background traffic (default: 42).",
    )
    sample_p.add_argument(
        "--background-tx",
        type=int,
        default=40,
        help="Number of benign background transactions to include (default: 40).",
    )

    return parser


def _run_analyze(args: argparse.Namespace) -> int:
    detectors = _parse_detectors(args.detectors)
    config = AnalysisConfig(
        min_cycle_len=args.min_cycle_len,
        max_cycle_len=args.max_cycle_len,
        max_cycles=args.max_cycles,
        cycle_window_hours=args.cycle_window_hours,
        cycle_amount_tolerance=args.amount_tolerance,
        cycle_min_amount=args.cycle_min_amount,
        reporting_threshold=args.reporting_threshold,
        structuring_lower_ratio=args.structuring_ratio,
        structuring_min_count=args.structuring_min_count,
        structuring_window_hours=args.structuring_window_hours,
        mule_window_hours=args.mule_window_hours,
        mule_min_volume=args.mule_min_volume,
        mule_min_balance_ratio=args.mule_balance_ratio,
        mule_max_avg_dwell_hours=args.mule_max_dwell_hours,
        burst_window_hours=args.burst_window_hours,
        burst_min_degree=args.burst_min_degree,
        burst_min_volume=args.burst_min_volume,
        detectors=detectors,
    )
    config.validate()

    transactions = _load_input(args.input, args.input_format)
    graph = TransactionGraph(transactions)
    report = analyze_graph(graph, config=config)

    if args.output_format == "json":
        rendered = render_json(report)
    elif args.output_format == "dot":
        rendered = render_dot(report, graph=graph, only_flagged=not args.dot_all)
    else:
        rendered = render_markdown(report)

    _write_output(rendered, args.output)
    if args.fail_on_findings and report.total_findings > 0:
        return 2
    return 0


def _run_summary(args: argparse.Namespace) -> int:
    transactions = _load_input(args.input, args.input_format)
    graph = TransactionGraph(transactions)
    summary = graph.summary()
    data = summary.to_dict()

    if args.output_format == "json":
        rendered = json.dumps(data, indent=2)
    else:
        lines = [
            "# Ledger Graph Summary",
            "",
            "| Metric | Value |",
            "| --- | ---: |",
            f"| Transactions | {summary.transaction_count:,} |",
            f"| Accounts | {summary.account_count:,} |",
            f"| Directed account pairs | {summary.unique_directed_edges:,} |",
            f"| Self-loops | {summary.self_loop_count:,} |",
            f"| Non-trivial SCCs | {summary.non_trivial_scc_count:,} |",
            f"| Total volume | {summary.total_volume:,.2f} |",
            f"| Span (seconds) | {summary.span_seconds:,.2f} |",
        ]
        rendered = "\n".join(lines)

    _write_output(rendered, None)
    return 0


def _run_generate_sample(args: argparse.Namespace) -> int:
    if args.background_tx < 0:
        raise ValueError("--background-tx must be >= 0")
    txs = generate_sample_transactions(
        seed=args.seed,
        background_count=args.background_tx,
    )
    rendered = serialize_transactions(txs, fmt=args.output_format)
    _write_output(rendered, args.output)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the tx-graph-cycles CLI."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "analyze":
            return _run_analyze(args)
        if args.command == "summary":
            return _run_summary(args)
        if args.command == "generate-sample":
            return _run_generate_sample(args)
    except (FileNotFoundError, LedgerParseError, ValueError, OSError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
