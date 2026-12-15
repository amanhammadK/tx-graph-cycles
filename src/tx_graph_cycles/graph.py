"""Directed temporal transaction multigraph and SCC utilities."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from tx_graph_cycles.models import GraphSummary, Transaction


def tarjan_scc(nodes: Iterable[str], adjacency: dict[str, set[str]]) -> list[list[str]]:
    """Compute strongly connected components using iterative Tarjan's algorithm.

    Returns components in reverse topological order with node names sorted
    deterministically within each component.
    """
    node_set = set(nodes)
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    scc_stack: list[str] = []
    components: list[list[str]] = []

    for root in sorted(node_set):
        if root in indices:
            continue

        # Iterative DFS call stack: (node, iterator over sorted neighbors)
        call_stack: list[tuple[str, list[str], int]] = []
        indices[root] = index_counter
        lowlink[root] = index_counter
        index_counter += 1
        scc_stack.append(root)
        on_stack.add(root)
        neighbors = sorted(n for n in adjacency.get(root, ()) if n in node_set)
        call_stack.append((root, neighbors, 0))

        while call_stack:
            v, nbrs, idx = call_stack[-1]
            if idx < len(nbrs):
                call_stack[-1] = (v, nbrs, idx + 1)
                w = nbrs[idx]
                if w not in indices:
                    indices[w] = index_counter
                    lowlink[w] = index_counter
                    index_counter += 1
                    scc_stack.append(w)
                    on_stack.add(w)
                    w_nbrs = sorted(n for n in adjacency.get(w, ()) if n in node_set)
                    call_stack.append((w, w_nbrs, 0))
                elif w in on_stack and indices[w] < lowlink[v]:
                    lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if lowlink[v] == indices[v]:
                    comp: list[str] = []
                    while True:
                        member = scc_stack.pop()
                        on_stack.remove(member)
                        comp.append(member)
                        if member == v:
                            break
                    comp.sort()
                    components.append(comp)
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent]:
                        lowlink[parent] = lowlink[v]

    return components


class TransactionGraph:
    """Directed temporal multigraph built from a sequence of transactions."""

    def __init__(self, transactions: Iterable[Transaction]) -> None:
        self.transactions: list[Transaction] = sorted(
            transactions,
            key=lambda tx: (tx.timestamp, tx.tx_id, tx.src, tx.dst),
        )
        self.nodes: list[str] = []
        self.out_edges: dict[str, list[Transaction]] = defaultdict(list)
        self.in_edges: dict[str, list[Transaction]] = defaultdict(list)
        self.pair_edges: dict[tuple[str, str], list[Transaction]] = defaultdict(list)
        self.adjacency: dict[str, set[str]] = defaultdict(set)
        self.self_loops: list[Transaction] = []
        self.tx_by_id: dict[str, Transaction] = {}

        node_set: set[str] = set()
        for tx in self.transactions:
            node_set.add(tx.src)
            node_set.add(tx.dst)
            self.tx_by_id[tx.tx_id] = tx
            self.out_edges[tx.src].append(tx)
            self.in_edges[tx.dst].append(tx)
            self.pair_edges[(tx.src, tx.dst)].append(tx)
            if tx.src == tx.dst:
                self.self_loops.append(tx)
            else:
                self.adjacency[tx.src].add(tx.dst)

        self.nodes = sorted(node_set)

    def non_trivial_sccs(self) -> list[list[str]]:
        """Return strongly connected components with at least two distinct accounts."""
        return [comp for comp in tarjan_scc(self.nodes, self.adjacency) if len(comp) >= 2]

    def summary(self) -> GraphSummary:
        """Compute structural and temporal summary metrics for the graph."""
        total_volume = sum(tx.amount for tx in self.transactions)
        if self.transactions:
            min_ts: float | None = self.transactions[0].timestamp
            max_ts: float | None = self.transactions[-1].timestamp
            span = max_ts - min_ts
        else:
            min_ts = None
            max_ts = None
            span = 0.0

        return GraphSummary(
            transaction_count=len(self.transactions),
            account_count=len(self.nodes),
            unique_directed_edges=len(self.pair_edges),
            self_loop_count=len(self.self_loops),
            total_volume=total_volume,
            min_timestamp=min_ts,
            max_timestamp=max_ts,
            span_seconds=span,
            non_trivial_scc_count=len(self.non_trivial_sccs()),
        )
