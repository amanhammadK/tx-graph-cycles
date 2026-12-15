"""Report renderers for JSON, Markdown, and Graphviz DOT."""

from __future__ import annotations

import json
from collections import defaultdict

from tx_graph_cycles.graph import TransactionGraph
from tx_graph_cycles.models import AnalysisReport, format_utc_timestamp


def render_json(report: AnalysisReport, *, indent: int = 2) -> str:
    """Render an AnalysisReport as formatted JSON."""
    return json.dumps(report.to_dict(), indent=indent)


def _fmt_money(amount: float) -> str:
    return f"{amount:,.2f}"


def _fmt_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds / 60:.1f}m"
    return f"{seconds / 3600:.2f}h"


def render_markdown(report: AnalysisReport) -> str:
    """Render an AnalysisReport as a concise, readable Markdown report."""
    s = report.summary
    lines: list[str] = [
        "# Transaction Graph Analysis Report",
        "",
        "## Ledger Summary",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Transactions | {s.transaction_count:,} |",
        f"| Accounts | {s.account_count:,} |",
        f"| Directed account pairs | {s.unique_directed_edges:,} |",
        f"| Non-trivial SCCs | {s.non_trivial_scc_count:,} |",
        f"| Total volume | {_fmt_money(s.total_volume)} |",
        f"| Time span | {_fmt_duration(s.span_seconds)} |",
        f"| Total findings | {report.total_findings:,} |",
        "",
    ]

    if s.min_timestamp is not None and s.max_timestamp is not None:
        lines.append(
            f"Window: `{format_utc_timestamp(s.min_timestamp)}` to "
            f"`{format_utc_timestamp(s.max_timestamp)}`"
        )
        lines.append("")

    if report.flagged_accounts:
        lines.extend(
            [
                "## Flagged Accounts",
                "",
                "| Account | Risk | Flags | Inflow | Outflow | Tx (In/Out) |",
                "| --- | ---: | --- | ---: | ---: | ---: |",
            ]
        )
        for acct in report.flagged_accounts:
            flag_str = ", ".join(acct.flags)
            lines.append(
                f"| `{acct.account}` | {acct.risk_score:.2f} | {flag_str} | "
                f"{_fmt_money(acct.total_inflow)} | {_fmt_money(acct.total_outflow)} | "
                f"{acct.in_tx_count}/{acct.out_tx_count} |"
            )
        lines.append("")

    lines.append(f"## Round-Tripping Cycles ({len(report.cycles)})")
    lines.append("")
    if report.cycles:
        lines.extend(
            [
                "| Path | Hops | Initial | Final | Retention | Duration | Risk |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for c in report.cycles:
            path = " -> ".join([*c.nodes, c.nodes[0]])
            lines.append(
                f"| `{path}` | {c.hop_count} | {_fmt_money(c.initial_amount)} | "
                f"{_fmt_money(c.final_amount)} | {c.retention_ratio:.1%} | "
                f"{_fmt_duration(c.duration_seconds)} | {c.risk_score:.2f} |"
            )
    else:
        lines.append("No round-tripping cycles detected.")
    lines.append("")

    lines.append(f"## Structuring / Smurfing ({len(report.structuring)})")
    lines.append("")
    if report.structuring:
        lines.extend(
            [
                "| Entity | Direction | Count | Avg Amount | Total | Threshold | Duration | Risk |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for st in report.structuring:
            lines.append(
                f"| `{st.entity}` | {st.direction} | {st.tx_count} | "
                f"{_fmt_money(st.avg_amount)} | {_fmt_money(st.total_amount)} | "
                f"{_fmt_money(st.threshold)} | {_fmt_duration(st.duration_seconds)} | "
                f"{st.risk_score:.2f} |"
            )
    else:
        lines.append("No structuring bursts detected.")
    lines.append("")

    lines.append(f"## Pass-Through Mule Accounts ({len(report.mules)})")
    lines.append("")
    if report.mules:
        lines.extend(
            [
                "| Account | Inflow | Outflow | Parity | Avg Dwell | In/Out Tx | Risk |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for m in report.mules:
            lines.append(
                f"| `{m.account}` | {_fmt_money(m.inflow_amount)} | "
                f"{_fmt_money(m.outflow_amount)} | {m.balance_ratio:.1%} | "
                f"{_fmt_duration(m.avg_dwell_seconds)} | {m.in_tx_count}/{m.out_tx_count} | "
                f"{m.risk_score:.2f} |"
            )
    else:
        lines.append("No pass-through mule accounts detected.")
    lines.append("")

    lines.append(f"## Fan-Out / Fan-In Bursts ({len(report.bursts)})")
    lines.append("")
    if report.bursts:
        lines.extend(
            [
                "| Hub | Type | Counterparties | Tx | Total | Amount CV | Duration | Risk |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for b in report.bursts:
            lines.append(
                f"| `{b.hub}` | {b.burst_type} | {b.distinct_counterparties} | "
                f"{b.tx_count} | {_fmt_money(b.total_amount)} | {b.amount_cv:.2f} | "
                f"{_fmt_duration(b.duration_seconds)} | {b.risk_score:.2f} |"
            )
    else:
        lines.append("No fan-out or fan-in bursts detected.")
    lines.append("")

    return "\n".join(lines)


def _dot_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def render_dot(
    report: AnalysisReport,
    graph: TransactionGraph | None = None,
    *,
    only_flagged: bool = True,
) -> str:
    """Render findings (and optionally the full transaction graph) in Graphviz DOT format."""
    cycle_txs: set[str] = set()
    structuring_txs: set[str] = set()
    mule_txs: set[str] = set()
    burst_txs: set[str] = set()

    for c in report.cycles:
        cycle_txs.update(c.tx_ids)
    for st in report.structuring:
        structuring_txs.update(st.tx_ids)
    for m in report.mules:
        mule_txs.update(m.tx_ids)
    for b in report.bursts:
        burst_txs.update(b.tx_ids)

    flagged_txs = cycle_txs | structuring_txs | mule_txs | burst_txs
    account_flags = {a.account: set(a.flags) for a in report.flagged_accounts}
    account_risk = {a.account: a.risk_score for a in report.flagged_accounts}

    lines: list[str] = [
        "digraph tx_graph_cycles {",
        '  graph [rankdir=LR, fontname="Helvetica", pad="0.4", nodesep="0.5", ranksep="0.7"];',
        (
            '  node [shape=box, style="rounded,filled", fontname="Helvetica", '
            'fontsize=10, fillcolor="#f8fafc", color="#475569"];'
        ),
        '  edge [fontname="Helvetica", fontsize=9, color="#94a3b8"];',
        "",
    ]

    nodes_to_emit: set[str] = set(account_flags.keys())
    pair_agg: dict[tuple[str, str], list[tuple[str, float]]] = defaultdict(list)

    if graph is not None:
        for tx in graph.transactions:
            if only_flagged and tx.tx_id not in flagged_txs:
                continue
            nodes_to_emit.add(tx.src)
            nodes_to_emit.add(tx.dst)
            pair_agg[(tx.src, tx.dst)].append((tx.tx_id, tx.amount))
    else:
        # Reconstruct minimal edges from findings if graph object was not supplied.
        for c in report.cycles:
            for i, u in enumerate(c.nodes):
                v = c.nodes[(i + 1) % len(c.nodes)]
                nodes_to_emit.add(u)
                nodes_to_emit.add(v)
                pair_agg[(u, v)].append((c.tx_ids[i], c.initial_amount))
        for b in report.bursts:
            for cp in b.counterparties:
                u, v = (b.hub, cp) if b.burst_type == "fan_out" else (cp, b.hub)
                nodes_to_emit.add(u)
                nodes_to_emit.add(v)
                pair_agg[(u, v)].append((b.tx_ids[0], b.avg_amount))

    for node in sorted(nodes_to_emit):
        flags = account_flags.get(node, set())
        risk = account_risk.get(node)
        fill = "#f8fafc"
        border = "#475569"
        penwidth = "1.2"
        if "round_trip_cycle" in flags:
            fill = "#fee2e2"
            border = "#b91c1c"
            penwidth = "2.0"
        elif "pass_through_mule" in flags:
            fill = "#ffedd5"
            border = "#c2410c"
            penwidth = "2.0"
        elif "fan_out_hub" in flags or "fan_in_hub" in flags:
            fill = "#fef3c7"
            border = "#b45309"
            penwidth = "1.8"
        elif "structuring_outbound" in flags or "structuring_inbound" in flags:
            fill = "#ede9fe"
            border = "#6d28d9"
            penwidth = "1.8"

        label = f"{node}\\nrisk={risk:.2f}" if risk is not None else node
        lines.append(
            f'  "{_dot_escape(node)}" [label="{_dot_escape(label)}", '
            f'fillcolor="{fill}", color="{border}", penwidth={penwidth}];'
        )

    if pair_agg:
        lines.append("")

    for (src, dst), items in sorted(pair_agg.items()):
        tx_ids = {tx_id for tx_id, _ in items}
        total_amt = sum(amt for _, amt in items)
        count = len(items)

        color = "#94a3b8"
        penwidth = "1.1"
        style = "solid"
        tags: list[str] = []

        if tx_ids & cycle_txs:
            color = "#dc2626"
            penwidth = "2.2"
            tags.append("cycle")
        elif tx_ids & structuring_txs:
            color = "#7c3aed"
            penwidth = "1.9"
            style = "dashed"
            tags.append("structuring")
        elif tx_ids & mule_txs:
            color = "#ea580c"
            penwidth = "1.8"
            tags.append("mule")
        elif tx_ids & burst_txs:
            color = "#d97706"
            penwidth = "1.7"
            tags.append("burst")

        edge_label = f"{count}x {_fmt_money(total_amt)}"
        if tags:
            edge_label = f"{edge_label} [{','.join(tags)}]"

        lines.append(
            f'  "{_dot_escape(src)}" -> "{_dot_escape(dst)}" '
            f'[label="{_dot_escape(edge_label)}", color="{color}", '
            f'penwidth={penwidth}, style="{style}"];'
        )

    lines.append("}")
    return "\n".join(lines) + "\n"
