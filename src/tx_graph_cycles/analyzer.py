"""High-level orchestration for analyzing ledgers and building reports."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from tx_graph_cycles.detectors import (
    detect_bursts,
    detect_cycles,
    detect_mules,
    detect_structuring,
)
from tx_graph_cycles.graph import TransactionGraph
from tx_graph_cycles.models import (
    AccountSummary,
    AnalysisConfig,
    AnalysisReport,
    BurstFinding,
    CycleFinding,
    MuleFinding,
    StructuringFinding,
    Transaction,
)
from tx_graph_cycles.parser import load_ledger


def _aggregate_flagged_accounts(
    graph: TransactionGraph,
    cycles: list[CycleFinding],
    structuring: list[StructuringFinding],
    mules: list[MuleFinding],
    bursts: list[BurstFinding],
) -> tuple[AccountSummary, ...]:
    scores: dict[str, list[float]] = defaultdict(list)
    flags: dict[str, set[str]] = defaultdict(set)

    for finding in cycles:
        for node in finding.nodes:
            scores[node].append(finding.risk_score)
            flags[node].add("round_trip_cycle")

    for finding in structuring:
        if finding.direction == "pair":
            src = finding.entity.split(" -> ", 1)[0]
            scores[src].append(finding.risk_score)
            flags[src].add("structuring_outbound")
            for dst in finding.counterparties:
                scores[dst].append(finding.risk_score * 0.85)
                flags[dst].add("structuring_inbound")
        elif finding.direction == "outbound":
            scores[finding.entity].append(finding.risk_score)
            flags[finding.entity].add("structuring_outbound")
        else:
            scores[finding.entity].append(finding.risk_score)
            flags[finding.entity].add("structuring_inbound")

    for finding in mules:
        scores[finding.account].append(finding.risk_score)
        flags[finding.account].add("pass_through_mule")

    for finding in bursts:
        scores[finding.hub].append(finding.risk_score)
        flags[finding.hub].add(f"{finding.burst_type}_hub")

    summaries: list[AccountSummary] = []
    for acct, acct_scores in scores.items():
        # Combine peak risk with multi-signal corroboration bonus (capped at 1.0).
        peak = max(acct_scores)
        distinct_flag_count = len(flags[acct])
        combined_risk = min(1.0, peak + 0.08 * (distinct_flag_count - 1))

        in_txs = graph.in_edges.get(acct, ())
        out_txs = graph.out_edges.get(acct, ())
        summaries.append(
            AccountSummary(
                account=acct,
                risk_score=combined_risk,
                flags=tuple(sorted(flags[acct])),
                in_tx_count=len(in_txs),
                out_tx_count=len(out_txs),
                total_inflow=sum(tx.amount for tx in in_txs),
                total_outflow=sum(tx.amount for tx in out_txs),
            )
        )

    summaries.sort(
        key=lambda s: (
            -s.risk_score,
            -len(s.flags),
            -(s.total_inflow + s.total_outflow),
            s.account,
        )
    )
    return tuple(summaries)


def analyze_graph(
    graph: TransactionGraph,
    config: AnalysisConfig | None = None,
) -> AnalysisReport:
    """Run all configured detectors against a pre-built TransactionGraph."""
    cfg = config if config is not None else AnalysisConfig()
    cfg.validate()

    enabled = set(cfg.detectors)
    cycles = detect_cycles(graph, cfg) if "cycles" in enabled else []
    structuring = detect_structuring(graph, cfg) if "structuring" in enabled else []
    mules = detect_mules(graph, cfg) if "mules" in enabled else []
    bursts = detect_bursts(graph, cfg) if "bursts" in enabled else []

    flagged_accounts = _aggregate_flagged_accounts(graph, cycles, structuring, mules, bursts)
    return AnalysisReport(
        summary=graph.summary(),
        config=cfg,
        cycles=tuple(cycles),
        structuring=tuple(structuring),
        mules=tuple(mules),
        bursts=tuple(bursts),
        flagged_accounts=flagged_accounts,
    )


def analyze_transactions(
    transactions: Iterable[Transaction],
    config: AnalysisConfig | None = None,
) -> AnalysisReport:
    """Build a temporal transaction graph and run all configured detectors."""
    graph = TransactionGraph(transactions)
    return analyze_graph(graph, config=config)


def analyze_file(
    path: str | Path,
    *,
    fmt: str = "auto",
    config: AnalysisConfig | None = None,
) -> AnalysisReport:
    """Load a CSV/JSONL ledger from disk and run full anomaly analysis."""
    transactions = load_ledger(path, fmt=fmt)
    return analyze_transactions(transactions, config=config)
