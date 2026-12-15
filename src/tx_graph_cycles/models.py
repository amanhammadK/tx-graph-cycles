"""Data models and configuration for transaction-graph analysis."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def format_utc_timestamp(ts: float) -> str:
    """Format a POSIX timestamp in seconds as an ISO-8601 UTC string."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    if dt.microsecond:
        return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class Transaction:
    """A single directed value transfer between two accounts."""

    tx_id: str
    src: str
    dst: str
    amount: float
    timestamp: float
    currency: str = "USD"
    metadata: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "tx_id": self.tx_id,
            "src": self.src,
            "dst": self.dst,
            "amount": round(self.amount, 2),
            "timestamp": format_utc_timestamp(self.timestamp),
            "currency": self.currency,
        }
        if self.metadata:
            data["metadata"] = dict(self.metadata)
        return data


@dataclass(slots=True)
class AnalysisConfig:
    """Tunable parameters for temporal graph anomaly detectors."""

    # Round-tripping cycle parameters
    min_cycle_len: int = 2
    max_cycle_len: int = 6
    max_cycles: int = 500
    cycle_window_hours: float = 48.0
    cycle_amount_tolerance: float = 0.15
    cycle_min_amount: float = 100.0
    cycle_max_instances_per_ring: int = 5

    # Structuring / smurfing parameters
    reporting_threshold: float = 10_000.0
    structuring_lower_ratio: float = 0.80
    structuring_min_count: int = 3
    structuring_window_hours: float = 72.0
    structuring_min_aggregate_ratio: float = 1.0

    # Pass-through mule parameters
    mule_window_hours: float = 24.0
    mule_min_volume: float = 5_000.0
    mule_min_in_tx: int = 2
    mule_min_out_tx: int = 2
    mule_min_balance_ratio: float = 0.85
    mule_max_avg_dwell_hours: float = 6.0

    # Fan-out / fan-in burst parameters
    burst_window_hours: float = 6.0
    burst_min_degree: int = 4
    burst_min_volume: float = 2_000.0

    # Enabled detectors
    detectors: tuple[str, ...] = ("cycles", "structuring", "mules", "bursts")

    def validate(self) -> None:
        """Validate parameter ranges and raise ValueError on invalid settings."""
        valid_detectors = {"cycles", "structuring", "mules", "bursts"}
        unknown = set(self.detectors) - valid_detectors
        if unknown:
            raise ValueError(f"Unknown detector(s): {', '.join(sorted(unknown))}")
        if self.min_cycle_len < 2:
            raise ValueError("min_cycle_len must be >= 2")
        if self.max_cycle_len < self.min_cycle_len:
            raise ValueError("max_cycle_len must be >= min_cycle_len")
        if self.max_cycles < 1:
            raise ValueError("max_cycles must be >= 1")
        if self.cycle_window_hours <= 0:
            raise ValueError("cycle_window_hours must be > 0")
        if not 0.0 <= self.cycle_amount_tolerance < 1.0:
            raise ValueError("cycle_amount_tolerance must be in [0.0, 1.0)")
        if self.cycle_min_amount < 0:
            raise ValueError("cycle_min_amount must be >= 0")
        if self.reporting_threshold <= 0:
            raise ValueError("reporting_threshold must be > 0")
        if not 0.0 < self.structuring_lower_ratio < 1.0:
            raise ValueError("structuring_lower_ratio must be in (0.0, 1.0)")
        if self.structuring_min_count < 2:
            raise ValueError("structuring_min_count must be >= 2")
        if self.structuring_window_hours <= 0:
            raise ValueError("structuring_window_hours must be > 0")
        if self.mule_window_hours <= 0:
            raise ValueError("mule_window_hours must be > 0")
        if self.mule_min_volume < 0:
            raise ValueError("mule_min_volume must be >= 0")
        if self.mule_min_in_tx < 1 or self.mule_min_out_tx < 1:
            raise ValueError("mule_min_in_tx and mule_min_out_tx must be >= 1")
        if not 0.0 < self.mule_min_balance_ratio <= 1.0:
            raise ValueError("mule_min_balance_ratio must be in (0.0, 1.0]")
        if self.mule_max_avg_dwell_hours <= 0:
            raise ValueError("mule_max_avg_dwell_hours must be > 0")
        if self.burst_window_hours <= 0:
            raise ValueError("burst_window_hours must be > 0")
        if self.burst_min_degree < 2:
            raise ValueError("burst_min_degree must be >= 2")
        if self.burst_min_volume < 0:
            raise ValueError("burst_min_volume must be >= 0")


@dataclass(frozen=True, slots=True)
class CycleFinding:
    """A temporal, amount-consistent round-tripping cycle (A -> B -> ... -> A)."""

    nodes: tuple[str, ...]
    tx_ids: tuple[str, ...]
    hop_count: int
    start_timestamp: float
    end_timestamp: float
    duration_seconds: float
    initial_amount: float
    final_amount: float
    total_volume: float
    retention_ratio: float
    max_hop_drift: float
    risk_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": list(self.nodes),
            "path": " -> ".join([*self.nodes, self.nodes[0]]),
            "tx_ids": list(self.tx_ids),
            "hop_count": self.hop_count,
            "start_timestamp": format_utc_timestamp(self.start_timestamp),
            "end_timestamp": format_utc_timestamp(self.end_timestamp),
            "duration_seconds": round(self.duration_seconds, 2),
            "initial_amount": round(self.initial_amount, 2),
            "final_amount": round(self.final_amount, 2),
            "total_volume": round(self.total_volume, 2),
            "retention_ratio": round(self.retention_ratio, 4),
            "max_hop_drift": round(self.max_hop_drift, 4),
            "risk_score": round(self.risk_score, 4),
        }


@dataclass(frozen=True, slots=True)
class StructuringFinding:
    """Repeated transfers structured just below the reporting threshold."""

    entity: str
    direction: str  # "outbound", "inbound", or "pair"
    counterparties: tuple[str, ...]
    tx_ids: tuple[str, ...]
    tx_count: int
    total_amount: float
    avg_amount: float
    min_amount: float
    max_amount: float
    threshold: float
    band_min: float
    window_start: float
    window_end: float
    duration_seconds: float
    risk_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity": self.entity,
            "direction": self.direction,
            "counterparties": list(self.counterparties),
            "tx_ids": list(self.tx_ids),
            "tx_count": self.tx_count,
            "total_amount": round(self.total_amount, 2),
            "avg_amount": round(self.avg_amount, 2),
            "min_amount": round(self.min_amount, 2),
            "max_amount": round(self.max_amount, 2),
            "threshold": round(self.threshold, 2),
            "band_min": round(self.band_min, 2),
            "window_start": format_utc_timestamp(self.window_start),
            "window_end": format_utc_timestamp(self.window_end),
            "duration_seconds": round(self.duration_seconds, 2),
            "risk_score": round(self.risk_score, 4),
        }


@dataclass(frozen=True, slots=True)
class MuleFinding:
    """An account exhibiting high-velocity pass-through behavior (inflow ~= outflow)."""

    account: str
    in_tx_count: int
    out_tx_count: int
    inflow_amount: float
    outflow_amount: float
    balance_ratio: float
    pass_through_ratio: float
    avg_dwell_seconds: float
    matched_volume: float
    unique_senders: int
    unique_receivers: int
    window_start: float
    window_end: float
    duration_seconds: float
    tx_ids: tuple[str, ...]
    risk_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "account": self.account,
            "in_tx_count": self.in_tx_count,
            "out_tx_count": self.out_tx_count,
            "inflow_amount": round(self.inflow_amount, 2),
            "outflow_amount": round(self.outflow_amount, 2),
            "balance_ratio": round(self.balance_ratio, 4),
            "pass_through_ratio": round(self.pass_through_ratio, 4),
            "avg_dwell_seconds": round(self.avg_dwell_seconds, 2),
            "matched_volume": round(self.matched_volume, 2),
            "unique_senders": self.unique_senders,
            "unique_receivers": self.unique_receivers,
            "window_start": format_utc_timestamp(self.window_start),
            "window_end": format_utc_timestamp(self.window_end),
            "duration_seconds": round(self.duration_seconds, 2),
            "tx_ids": list(self.tx_ids),
            "risk_score": round(self.risk_score, 4),
        }


@dataclass(frozen=True, slots=True)
class BurstFinding:
    """A high-degree fan-out (scatter) or fan-in (gather) transfer burst."""

    hub: str
    burst_type: str  # "fan_out" or "fan_in"
    counterparties: tuple[str, ...]
    distinct_counterparties: int
    tx_count: int
    total_amount: float
    avg_amount: float
    amount_cv: float  # coefficient of variation (lower = more uniform splitting)
    window_start: float
    window_end: float
    duration_seconds: float
    tx_ids: tuple[str, ...]
    risk_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "hub": self.hub,
            "burst_type": self.burst_type,
            "counterparties": list(self.counterparties),
            "distinct_counterparties": self.distinct_counterparties,
            "tx_count": self.tx_count,
            "total_amount": round(self.total_amount, 2),
            "avg_amount": round(self.avg_amount, 2),
            "amount_cv": round(self.amount_cv, 4),
            "window_start": format_utc_timestamp(self.window_start),
            "window_end": format_utc_timestamp(self.window_end),
            "duration_seconds": round(self.duration_seconds, 2),
            "tx_ids": list(self.tx_ids),
            "risk_score": round(self.risk_score, 4),
        }


@dataclass(frozen=True, slots=True)
class AccountSummary:
    """Aggregated risk profile for a flagged account."""

    account: str
    risk_score: float
    flags: tuple[str, ...]
    in_tx_count: int
    out_tx_count: int
    total_inflow: float
    total_outflow: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "account": self.account,
            "risk_score": round(self.risk_score, 4),
            "flags": list(self.flags),
            "in_tx_count": self.in_tx_count,
            "out_tx_count": self.out_tx_count,
            "total_inflow": round(self.total_inflow, 2),
            "total_outflow": round(self.total_outflow, 2),
        }


@dataclass(frozen=True, slots=True)
class GraphSummary:
    """High-level structural and temporal metrics of the ledger graph."""

    transaction_count: int
    account_count: int
    unique_directed_edges: int
    self_loop_count: int
    total_volume: float
    min_timestamp: float | None
    max_timestamp: float | None
    span_seconds: float
    non_trivial_scc_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "transaction_count": self.transaction_count,
            "account_count": self.account_count,
            "unique_directed_edges": self.unique_directed_edges,
            "self_loop_count": self.self_loop_count,
            "total_volume": round(self.total_volume, 2),
            "min_timestamp": (
                format_utc_timestamp(self.min_timestamp) if self.min_timestamp is not None else None
            ),
            "max_timestamp": (
                format_utc_timestamp(self.max_timestamp) if self.max_timestamp is not None else None
            ),
            "span_seconds": round(self.span_seconds, 2),
            "non_trivial_scc_count": self.non_trivial_scc_count,
        }


@dataclass(frozen=True, slots=True)
class AnalysisReport:
    """Complete output of a transaction-graph analysis run."""

    summary: GraphSummary
    config: AnalysisConfig
    cycles: tuple[CycleFinding, ...] = ()
    structuring: tuple[StructuringFinding, ...] = ()
    mules: tuple[MuleFinding, ...] = ()
    bursts: tuple[BurstFinding, ...] = ()
    flagged_accounts: tuple[AccountSummary, ...] = ()

    @property
    def total_findings(self) -> int:
        return len(self.cycles) + len(self.structuring) + len(self.mules) + len(self.bursts)

    def to_dict(self) -> dict[str, Any]:
        config_dict = asdict(self.config)
        config_dict["detectors"] = list(self.config.detectors)
        return {
            "summary": self.summary.to_dict(),
            "finding_counts": {
                "total": self.total_findings,
                "cycles": len(self.cycles),
                "structuring": len(self.structuring),
                "mules": len(self.mules),
                "bursts": len(self.bursts),
                "flagged_accounts": len(self.flagged_accounts),
            },
            "config": config_dict,
            "flagged_accounts": [acct.to_dict() for acct in self.flagged_accounts],
            "cycles": [finding.to_dict() for finding in self.cycles],
            "structuring": [finding.to_dict() for finding in self.structuring],
            "mules": [finding.to_dict() for finding in self.mules],
            "bursts": [finding.to_dict() for finding in self.bursts],
        }
