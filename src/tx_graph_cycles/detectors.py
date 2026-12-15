"""Temporal transaction-graph anomaly detectors.

Implements:
1. Bounded Johnson-style cycle search with Tarjan SCC decomposition and temporal/amount matching.
2. Rolling-window smurfing/structuring detection just below a reporting threshold.
3. High-velocity pass-through mule scoring using windowed inflow/outflow parity and FIFO dwell time.
4. Sliding-window fan-out (scatter) and fan-in (gather) burst detection.
"""

from __future__ import annotations

import bisect
import math
from collections import defaultdict, deque
from statistics import pstdev

from tx_graph_cycles.graph import TransactionGraph, tarjan_scc
from tx_graph_cycles.models import (
    AnalysisConfig,
    BurstFinding,
    CycleFinding,
    MuleFinding,
    StructuringFinding,
    Transaction,
)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


# ---------------------------------------------------------------------------
# 1. Bounded Johnson-style Round-Tripping Cycle Detection
# ---------------------------------------------------------------------------


def _johnson_from_start(
    start: str,
    local_adj: dict[str, list[str]],
    *,
    min_len: int,
    max_len: int,
    cycles: list[tuple[str, ...]],
    candidate_limit: int,
) -> None:
    """Run depth-aware Johnson circuit search rooted at `start` inside its suffix SCC."""
    blocked_depth: dict[str, int] = {}
    block_map: dict[str, set[str]] = defaultdict(set)
    in_stack: set[str] = set()
    path: list[str] = []

    def unblock(node: str) -> None:
        stack = [node]
        while stack:
            curr = stack.pop()
            if curr in blocked_depth:
                del blocked_depth[curr]
                dependents = block_map.pop(curr, ())
                for dep in dependents:
                    if dep in blocked_depth:
                        stack.append(dep)

    def circuit(node: str, depth: int) -> bool:
        if len(cycles) >= candidate_limit:
            return False

        in_stack.add(node)
        path.append(node)
        found = False

        for nbr in local_adj[node]:
            if len(cycles) >= candidate_limit:
                break
            if nbr == start:
                if min_len <= len(path) <= max_len:
                    cycles.append(tuple(path))
                    found = True
            elif len(path) < max_len and nbr not in in_stack:
                prev_blocked = blocked_depth.get(nbr)
                if prev_blocked is None or depth + 1 < prev_blocked:
                    if prev_blocked is not None:
                        unblock(nbr)
                    if circuit(nbr, depth + 1):
                        found = True

        path.pop()
        in_stack.remove(node)

        if found:
            unblock(node)
        else:
            existing = blocked_depth.get(node)
            if existing is None or depth < existing:
                blocked_depth[node] = depth
            for nbr in local_adj[node]:
                block_map[nbr].add(node)

        return found

    circuit(start, 1)


def _enumerate_bounded_cycles_in_scc(
    scc_nodes: list[str],
    adjacency: dict[str, set[str]],
    min_len: int,
    max_len: int,
    candidate_limit: int,
) -> list[tuple[str, ...]]:
    """Find elementary directed circuits up to length max_len within an SCC.

    Uses Johnson's algorithm with Tarjan SCC decomposition on each induced
    suffix subgraph V[i:] and depth-aware blocking so length bounds remain exact.
    """
    ordered = sorted(scc_nodes)
    cycles: list[tuple[str, ...]] = []
    n = len(ordered)

    for start_idx in range(n):
        if len(cycles) >= candidate_limit:
            break
        start = ordered[start_idx]
        suffix_nodes = set(ordered[start_idx:])

        # Restrict to the SCC containing `start` in the suffix subgraph.
        sub_sccs = tarjan_scc(suffix_nodes, adjacency)
        start_scc: set[str] | None = None
        for comp in sub_sccs:
            if len(comp) >= 2 and start in comp:
                start_scc = set(comp)
                break
        if start_scc is None:
            continue

        local_adj: dict[str, list[str]] = {
            node: sorted(nbr for nbr in adjacency.get(node, ()) if nbr in start_scc)
            for node in start_scc
        }
        _johnson_from_start(
            start,
            local_adj,
            min_len=min_len,
            max_len=max_len,
            cycles=cycles,
            candidate_limit=candidate_limit,
        )

    return cycles


def _find_best_temporal_chain(
    first_tx: Transaction,
    rot_edges: list[list[Transaction]],
    rot_ts: list[list[float]],
    *,
    hop_count: int,
    window_sec: float,
    tol: float,
) -> list[Transaction] | None:
    """Find the fastest, lowest-drift temporal chain starting from `first_tx`."""
    deadline = first_tx.timestamp + window_sec
    best_chain: list[Transaction] | None = None
    best_key: tuple[float, float] | None = None

    def search(
        hop_idx: int,
        prev_tx: Transaction,
        chain: list[Transaction],
        max_drift: float,
    ) -> None:
        nonlocal best_chain, best_key
        edges = rot_edges[hop_idx]
        timestamps = rot_ts[hop_idx]
        lo = bisect.bisect_left(timestamps, prev_tx.timestamp)
        hi = bisect.bisect_right(timestamps, deadline)

        for idx in range(lo, hi):
            cand = edges[idx]
            if cand.tx_id == prev_tx.tx_id:
                continue
            hop_drift = abs(cand.amount - prev_tx.amount) / prev_tx.amount
            if hop_drift > tol:
                continue
            anchor_drift = abs(cand.amount - first_tx.amount) / first_tx.amount
            if anchor_drift > tol:
                continue

            next_max_drift = max(max_drift, hop_drift)
            if hop_idx == hop_count - 1:
                duration = cand.timestamp - first_tx.timestamp
                score_key = (duration, next_max_drift)
                if best_key is None or score_key < best_key:
                    best_key = score_key
                    best_chain = [*chain, cand]
                if best_key is not None and duration > best_key[0]:
                    break
            else:
                chain.append(cand)
                search(hop_idx + 1, cand, chain, next_max_drift)
                chain.pop()
                if best_key is not None and (cand.timestamp - first_tx.timestamp) > best_key[0]:
                    break

    search(1, first_tx, [first_tx], 0.0)
    return best_chain


def _find_temporal_chains_for_cycle(
    cycle_nodes: tuple[str, ...],
    graph: TransactionGraph,
    config: AnalysisConfig,
) -> list[CycleFinding]:
    """Match monotonically timed, amount-consistent transfer chains along a static cycle."""
    hop_count = len(cycle_nodes)
    window_sec = config.cycle_window_hours * 3600.0
    tol = config.cycle_amount_tolerance
    min_amt = config.cycle_min_amount

    # Pre-fetch filtered multiedges for each directed edge in the cycle.
    base_edges: list[list[Transaction]] = []
    base_ts: list[list[float]] = []
    for i in range(hop_count):
        u = cycle_nodes[i]
        v = cycle_nodes[(i + 1) % hop_count]
        txs = [tx for tx in graph.pair_edges.get((u, v), ()) if tx.amount >= min_amt]
        if not txs:
            return []
        base_edges.append(txs)
        base_ts.append([tx.timestamp for tx in txs])

    seen_tx_sets: set[frozenset[str]] = set()
    findings: list[CycleFinding] = []

    # Check every rotation because the chronologically first hop can begin at any vertex.
    for rot in range(hop_count):
        rot_nodes = cycle_nodes[rot:] + cycle_nodes[:rot]
        rot_edges = base_edges[rot:] + base_edges[:rot]
        rot_ts = base_ts[rot:] + base_ts[:rot]

        for first_tx in rot_edges[0]:
            best_chain = _find_best_temporal_chain(
                first_tx,
                rot_edges,
                rot_ts,
                hop_count=hop_count,
                window_sec=window_sec,
                tol=tol,
            )

            if best_chain is not None:
                tx_set = frozenset(tx.tx_id for tx in best_chain)
                if tx_set in seen_tx_sets:
                    continue
                seen_tx_sets.add(tx_set)

                start_ts = best_chain[0].timestamp
                end_ts = best_chain[-1].timestamp
                duration = end_ts - start_ts
                initial_amt = best_chain[0].amount
                final_amt = best_chain[-1].amount
                total_vol = sum(tx.amount for tx in best_chain)
                retention = final_amt / initial_amt
                max_drift = max(
                    abs(best_chain[i].amount - best_chain[i - 1].amount) / best_chain[i - 1].amount
                    for i in range(1, hop_count)
                )

                time_score = _clamp01(1.0 - (duration / window_sec))
                retention_score = _clamp01(1.0 - abs(1.0 - retention) / max(tol, 0.05))
                complexity_score = _clamp01(hop_count / 5.0)
                volume_score = _clamp01(math.log10(max(initial_amt, 10.0)) / 5.0)
                risk_score = _clamp01(
                    0.35 * time_score
                    + 0.30 * retention_score
                    + 0.20 * complexity_score
                    + 0.15 * volume_score
                )

                findings.append(
                    CycleFinding(
                        nodes=rot_nodes,
                        tx_ids=tuple(tx.tx_id for tx in best_chain),
                        hop_count=hop_count,
                        start_timestamp=start_ts,
                        end_timestamp=end_ts,
                        duration_seconds=duration,
                        initial_amount=initial_amt,
                        final_amount=final_amt,
                        total_volume=total_vol,
                        retention_ratio=retention,
                        max_hop_drift=max_drift,
                        risk_score=risk_score,
                    )
                )

    findings.sort(key=lambda f: (-f.risk_score, f.duration_seconds, -f.total_volume, f.tx_ids))
    return findings[: config.cycle_max_instances_per_ring]


def detect_cycles(graph: TransactionGraph, config: AnalysisConfig) -> list[CycleFinding]:
    """Detect temporal, amount-consistent round-tripping cycles."""
    min_amt = config.cycle_min_amount
    filtered_adj: dict[str, set[str]] = defaultdict(set)
    active_nodes: set[str] = set()

    for (u, v), txs in graph.pair_edges.items():
        if u == v:
            continue
        if any(tx.amount >= min_amt for tx in txs):
            filtered_adj[u].add(v)
            active_nodes.add(u)
            active_nodes.add(v)

    sccs = [comp for comp in tarjan_scc(active_nodes, filtered_adj) if len(comp) >= 2]
    candidate_limit = max(config.max_cycles * 4, 2000)

    all_findings: list[CycleFinding] = []
    seen_global: set[frozenset[str]] = set()

    for comp in sccs:
        static_cycles = _enumerate_bounded_cycles_in_scc(
            comp,
            filtered_adj,
            min_len=config.min_cycle_len,
            max_len=config.max_cycle_len,
            candidate_limit=candidate_limit,
        )
        for cycle_nodes in static_cycles:
            for finding in _find_temporal_chains_for_cycle(cycle_nodes, graph, config):
                key = frozenset(finding.tx_ids)
                if key not in seen_global:
                    seen_global.add(key)
                    all_findings.append(finding)

    all_findings.sort(key=lambda f: (-f.risk_score, f.duration_seconds, -f.total_volume, f.tx_ids))
    return all_findings[: config.max_cycles]


# ---------------------------------------------------------------------------
# 2. Smurfing / Structuring Detection
# ---------------------------------------------------------------------------


def _select_non_overlapping_windows(
    txs: list[Transaction],
    *,
    window_sec: float,
    min_count: int,
    min_total: float,
) -> list[list[Transaction]]:
    """Find maximal non-overlapping rolling windows meeting count and volume minimums."""
    n = len(txs)
    if n < min_count:
        return []

    candidates: list[tuple[int, int, float]] = []
    left = 0
    running_total = 0.0

    for right in range(n):
        running_total += txs[right].amount
        while txs[right].timestamp - txs[left].timestamp > window_sec:
            running_total -= txs[left].amount
            left += 1
        count = right - left + 1
        if count >= min_count and running_total >= min_total:
            # Record maximal right extension (if next tx wouldn't fit or we are at end)
            at_end = right == n - 1
            next_breaks = not at_end and (
                txs[right + 1].timestamp - txs[left].timestamp > window_sec
            )
            if at_end or next_breaks:
                candidates.append((left, right, running_total))

    if not candidates:
        return []

    # Greedily select best non-overlapping windows (highest count, then highest volume).
    candidates.sort(key=lambda item: (-(item[1] - item[0] + 1), -item[2], item[0]))
    selected: list[list[Transaction]] = []
    used_indices: set[int] = set()

    for lo, hi, _ in candidates:
        if any(i in used_indices for i in range(lo, hi + 1)):
            continue
        used_indices.update(range(lo, hi + 1))
        selected.append(txs[lo : hi + 1])

    selected.sort(key=lambda win: win[0].timestamp)
    return selected


def detect_structuring(
    graph: TransactionGraph,
    config: AnalysisConfig,
) -> list[StructuringFinding]:
    """Detect repeated transfers structured just below the reporting threshold."""
    threshold = config.reporting_threshold
    band_min = threshold * config.structuring_lower_ratio
    window_sec = config.structuring_window_hours * 3600.0
    min_total = threshold * config.structuring_min_aggregate_ratio

    outbound_groups: dict[str, list[Transaction]] = defaultdict(list)
    inbound_groups: dict[str, list[Transaction]] = defaultdict(list)

    for tx in graph.transactions:
        if tx.src == tx.dst:
            continue
        if band_min <= tx.amount < threshold:
            outbound_groups[tx.src].append(tx)
            inbound_groups[tx.dst].append(tx)

    raw_findings: list[StructuringFinding] = []
    seen_tx_sets: dict[frozenset[str], StructuringFinding] = {}

    def _build_finding(
        entity: str,
        direction: str,
        window: list[Transaction],
    ) -> StructuringFinding:
        senders = sorted({tx.src for tx in window})
        receivers = sorted({tx.dst for tx in window})
        if len(senders) == 1 and len(receivers) == 1:
            resolved_dir = "pair"
            resolved_entity = f"{senders[0]} -> {receivers[0]}"
            counterparties = (receivers[0],)
        elif direction == "outbound":
            resolved_dir = "outbound"
            resolved_entity = entity
            counterparties = tuple(receivers)
        else:
            resolved_dir = "inbound"
            resolved_entity = entity
            counterparties = tuple(senders)

        amounts = [tx.amount for tx in window]
        total_amt = sum(amounts)
        avg_amt = total_amt / len(amounts)
        start_ts = window[0].timestamp
        end_ts = window[-1].timestamp
        duration = end_ts - start_ts

        # Proximity to reporting threshold (higher when clustered tightly just below threshold)
        band_width = max(threshold - band_min, 1e-6)
        proximity_score = _clamp01((avg_amt - band_min) / band_width)
        count_score = _clamp01((len(window) - config.structuring_min_count + 1) / 5.0)
        time_score = _clamp01(1.0 - (duration / window_sec))
        multiple_score = _clamp01((total_amt / threshold) / 5.0)
        risk_score = _clamp01(
            0.35 * proximity_score + 0.25 * count_score + 0.20 * time_score + 0.20 * multiple_score
        )

        return StructuringFinding(
            entity=resolved_entity,
            direction=resolved_dir,
            counterparties=counterparties,
            tx_ids=tuple(tx.tx_id for tx in window),
            tx_count=len(window),
            total_amount=total_amt,
            avg_amount=avg_amt,
            min_amount=min(amounts),
            max_amount=max(amounts),
            threshold=threshold,
            band_min=band_min,
            window_start=start_ts,
            window_end=end_ts,
            duration_seconds=duration,
            risk_score=risk_score,
        )

    for entity, txs in sorted(outbound_groups.items()):
        for window in _select_non_overlapping_windows(
            txs,
            window_sec=window_sec,
            min_count=config.structuring_min_count,
            min_total=min_total,
        ):
            finding = _build_finding(entity, "outbound", window)
            key = frozenset(finding.tx_ids)
            if key not in seen_tx_sets:
                seen_tx_sets[key] = finding
                raw_findings.append(finding)

    for entity, txs in sorted(inbound_groups.items()):
        for window in _select_non_overlapping_windows(
            txs,
            window_sec=window_sec,
            min_count=config.structuring_min_count,
            min_total=min_total,
        ):
            finding = _build_finding(entity, "inbound", window)
            key = frozenset(finding.tx_ids)
            if key not in seen_tx_sets:
                seen_tx_sets[key] = finding
                raw_findings.append(finding)

    raw_findings.sort(
        key=lambda f: (-f.risk_score, -f.total_amount, -f.tx_count, f.entity, f.tx_ids)
    )
    return raw_findings


# ---------------------------------------------------------------------------
# 3. High-Velocity Pass-Through Mule Scoring
# ---------------------------------------------------------------------------


def _fifo_dwell_metrics(events: list[tuple[bool, Transaction]]) -> tuple[float, float]:
    """Match inflows to subsequent outflows via FIFO to compute (matched_volume, avg_dwell_sec)."""
    inflow_queue: deque[list[float]] = deque()  # [remaining_amount, timestamp]
    matched_volume = 0.0
    weighted_dwell = 0.0

    for is_out, tx in events:
        if not is_out:
            inflow_queue.append([tx.amount, tx.timestamp])
        else:
            remaining_out = tx.amount
            while remaining_out > 1e-9 and inflow_queue:
                front = inflow_queue[0]
                if front[1] > tx.timestamp:
                    break
                take = min(remaining_out, front[0])
                dwell = tx.timestamp - front[1]
                matched_volume += take
                weighted_dwell += take * dwell
                front[0] -= take
                remaining_out -= take
                if front[0] <= 1e-9:
                    inflow_queue.popleft()

    if matched_volume <= 0.0:
        return 0.0, float("inf")
    return matched_volume, weighted_dwell / matched_volume


def detect_mules(graph: TransactionGraph, config: AnalysisConfig) -> list[MuleFinding]:
    """Score accounts acting as high-velocity pass-through mules (inflow ~= outflow)."""
    window_sec = config.mule_window_hours * 3600.0
    max_dwell_sec = config.mule_max_avg_dwell_hours * 3600.0
    findings: list[MuleFinding] = []

    for acct in graph.nodes:
        in_txs = [tx for tx in graph.in_edges.get(acct, ()) if tx.src != tx.dst]
        out_txs = [tx for tx in graph.out_edges.get(acct, ()) if tx.src != tx.dst]
        if len(in_txs) < config.mule_min_in_tx or len(out_txs) < config.mule_min_out_tx:
            continue
        if (
            sum(tx.amount for tx in in_txs) < config.mule_min_volume
            or sum(tx.amount for tx in out_txs) < config.mule_min_volume
        ):
            continue

        # Sort inflows before outflows when timestamps are identical.
        events: list[tuple[bool, Transaction]] = [
            *[(False, tx) for tx in in_txs],
            *[(True, tx) for tx in out_txs],
        ]
        events.sort(key=lambda item: (item[1].timestamp, 1 if item[0] else 0, item[1].tx_id))

        best_finding: MuleFinding | None = None
        left = 0
        in_count = 0
        out_count = 0
        inflow = 0.0
        outflow = 0.0

        for right, (is_out, tx) in enumerate(events):
            if is_out:
                out_count += 1
                outflow += tx.amount
            else:
                in_count += 1
                inflow += tx.amount

            while tx.timestamp - events[left][1].timestamp > window_sec:
                old_is_out, old_tx = events[left]
                if old_is_out:
                    out_count -= 1
                    outflow -= old_tx.amount
                else:
                    in_count -= 1
                    inflow -= old_tx.amount
                left += 1

            if (
                in_count < config.mule_min_in_tx
                or out_count < config.mule_min_out_tx
                or inflow < config.mule_min_volume
                or outflow < config.mule_min_volume
            ):
                continue

            balance_ratio = min(inflow, outflow) / max(inflow, outflow)
            if balance_ratio < config.mule_min_balance_ratio:
                continue

            window_events = events[left : right + 1]
            matched_vol, avg_dwell = _fifo_dwell_metrics(window_events)
            min_side = min(inflow, outflow)
            if matched_vol < min_side * config.mule_min_balance_ratio:
                continue
            if avg_dwell > max_dwell_sec:
                continue

            pass_through_ratio = outflow / inflow
            senders = {ev_tx.src for ev_out, ev_tx in window_events if not ev_out}
            receivers = {ev_tx.dst for ev_out, ev_tx in window_events if ev_out}
            start_ts = window_events[0][1].timestamp
            end_ts = window_events[-1][1].timestamp
            duration = end_ts - start_ts

            parity_score = _clamp01(
                (balance_ratio - config.mule_min_balance_ratio)
                / max(1.0 - config.mule_min_balance_ratio, 0.05)
            )
            velocity_score = _clamp01(1.0 - (avg_dwell / max_dwell_sec))
            breadth_score = _clamp01((len(senders) + len(receivers)) / 8.0)
            volume_score = _clamp01(math.log10(max(matched_vol, 10.0)) / 5.0)
            risk_score = _clamp01(
                0.35 * velocity_score
                + 0.30 * parity_score
                + 0.20 * volume_score
                + 0.15 * breadth_score
            )

            candidate = MuleFinding(
                account=acct,
                in_tx_count=in_count,
                out_tx_count=out_count,
                inflow_amount=inflow,
                outflow_amount=outflow,
                balance_ratio=balance_ratio,
                pass_through_ratio=pass_through_ratio,
                avg_dwell_seconds=avg_dwell,
                matched_volume=matched_vol,
                unique_senders=len(senders),
                unique_receivers=len(receivers),
                window_start=start_ts,
                window_end=end_ts,
                duration_seconds=duration,
                tx_ids=tuple(ev_tx.tx_id for _, ev_tx in window_events),
                risk_score=risk_score,
            )

            if best_finding is None or (
                candidate.risk_score,
                candidate.matched_volume,
                -candidate.avg_dwell_seconds,
            ) > (
                best_finding.risk_score,
                best_finding.matched_volume,
                -best_finding.avg_dwell_seconds,
            ):
                best_finding = candidate

        if best_finding is not None:
            findings.append(best_finding)

    findings.sort(key=lambda f: (-f.risk_score, -f.matched_volume, f.avg_dwell_seconds, f.account))
    return findings


# ---------------------------------------------------------------------------
# 4. Fan-Out / Fan-In Burst Detection
# ---------------------------------------------------------------------------


def _detect_directional_bursts(
    grouped: dict[str, list[Transaction]],
    *,
    burst_type: str,
    config: AnalysisConfig,
) -> list[BurstFinding]:
    window_sec = config.burst_window_hours * 3600.0
    min_deg = config.burst_min_degree
    min_vol = config.burst_min_volume
    findings: list[BurstFinding] = []

    for hub, raw_txs in sorted(grouped.items()):
        txs = [tx for tx in raw_txs if tx.src != tx.dst]
        if len(txs) < min_deg:
            continue

        candidates: list[tuple[int, int, int, float]] = []
        left = 0
        running_total = 0.0
        cp_counts: dict[str, int] = defaultdict(int)

        for right, tx in enumerate(txs):
            cp = tx.dst if burst_type == "fan_out" else tx.src
            cp_counts[cp] += 1
            running_total += tx.amount

            while tx.timestamp - txs[left].timestamp > window_sec:
                old_tx = txs[left]
                old_cp = old_tx.dst if burst_type == "fan_out" else old_tx.src
                cp_counts[old_cp] -= 1
                if cp_counts[old_cp] == 0:
                    del cp_counts[old_cp]
                running_total -= old_tx.amount
                left += 1

            distinct_cp = len(cp_counts)
            if distinct_cp >= min_deg and running_total >= min_vol:
                at_end = right == len(txs) - 1
                next_breaks = not at_end and (
                    txs[right + 1].timestamp - txs[left].timestamp > window_sec
                )
                if at_end or next_breaks:
                    candidates.append((left, right, distinct_cp, running_total))

        if not candidates:
            continue

        candidates.sort(key=lambda item: (-item[2], -item[3], item[0]))
        used_indices: set[int] = set()

        for lo, hi, _, _ in candidates:
            if any(i in used_indices for i in range(lo, hi + 1)):
                continue
            used_indices.update(range(lo, hi + 1))

            window = txs[lo : hi + 1]
            cps = sorted({tx.dst if burst_type == "fan_out" else tx.src for tx in window})
            amounts = [tx.amount for tx in window]
            total_amt = sum(amounts)
            avg_amt = total_amt / len(amounts)
            amount_cv = (pstdev(amounts) / avg_amt) if avg_amt > 0 and len(amounts) > 1 else 0.0
            start_ts = window[0].timestamp
            end_ts = window[-1].timestamp
            duration = end_ts - start_ts

            degree_score = _clamp01((len(cps) - min_deg + 1) / 6.0)
            time_score = _clamp01(1.0 - (duration / window_sec))
            uniformity_score = _clamp01(1.0 - min(amount_cv, 1.0))
            volume_score = _clamp01(math.log10(max(total_amt, 10.0)) / 5.0)
            risk_score = _clamp01(
                0.35 * degree_score
                + 0.25 * time_score
                + 0.20 * uniformity_score
                + 0.20 * volume_score
            )

            findings.append(
                BurstFinding(
                    hub=hub,
                    burst_type=burst_type,
                    counterparties=tuple(cps),
                    distinct_counterparties=len(cps),
                    tx_count=len(window),
                    total_amount=total_amt,
                    avg_amount=avg_amt,
                    amount_cv=amount_cv,
                    window_start=start_ts,
                    window_end=end_ts,
                    duration_seconds=duration,
                    tx_ids=tuple(tx.tx_id for tx in window),
                    risk_score=risk_score,
                )
            )

    return findings


def detect_bursts(graph: TransactionGraph, config: AnalysisConfig) -> list[BurstFinding]:
    """Detect rapid fan-out (scatter) and fan-in (gather) transfer bursts."""
    fan_out = _detect_directional_bursts(graph.out_edges, burst_type="fan_out", config=config)
    fan_in = _detect_directional_bursts(graph.in_edges, burst_type="fan_in", config=config)
    combined = fan_out + fan_in
    combined.sort(key=lambda f: (-f.risk_score, -f.distinct_counterparties, -f.total_amount, f.hub))
    return combined
