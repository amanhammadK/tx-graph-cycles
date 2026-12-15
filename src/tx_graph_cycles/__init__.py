"""Directed temporal transaction-graph analyzer for financial crime typologies."""

from __future__ import annotations

__version__ = "0.1.0"

from tx_graph_cycles.analyzer import analyze_file, analyze_graph, analyze_transactions
from tx_graph_cycles.detectors import (
    detect_bursts,
    detect_cycles,
    detect_mules,
    detect_structuring,
)
from tx_graph_cycles.formatters import render_dot, render_json, render_markdown
from tx_graph_cycles.graph import TransactionGraph, tarjan_scc
from tx_graph_cycles.models import (
    AccountSummary,
    AnalysisConfig,
    AnalysisReport,
    BurstFinding,
    CycleFinding,
    GraphSummary,
    MuleFinding,
    StructuringFinding,
    Transaction,
    format_utc_timestamp,
)
from tx_graph_cycles.parser import (
    LedgerParseError,
    load_ledger,
    load_ledger_stream,
    parse_ledger_text,
    parse_timestamp,
)
from tx_graph_cycles.sample_data import generate_sample_transactions, serialize_transactions

__all__ = [
    "__version__",
    "AccountSummary",
    "AnalysisConfig",
    "AnalysisReport",
    "BurstFinding",
    "CycleFinding",
    "GraphSummary",
    "LedgerParseError",
    "MuleFinding",
    "StructuringFinding",
    "Transaction",
    "TransactionGraph",
    "analyze_file",
    "analyze_graph",
    "analyze_transactions",
    "detect_bursts",
    "detect_cycles",
    "detect_mules",
    "detect_structuring",
    "format_utc_timestamp",
    "generate_sample_transactions",
    "load_ledger",
    "load_ledger_stream",
    "parse_ledger_text",
    "parse_timestamp",
    "render_dot",
    "render_json",
    "render_markdown",
    "serialize_transactions",
    "tarjan_scc",
]
