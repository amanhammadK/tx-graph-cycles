"""Deterministic synthetic ledger generator with embedded AML typologies."""

from __future__ import annotations

import csv
import io
import json
import random
from datetime import datetime, timezone

from tx_graph_cycles.models import Transaction, format_utc_timestamp


def generate_sample_transactions(
    *,
    seed: int = 42,
    background_count: int = 40,
) -> list[Transaction]:
    """Generate a deterministic ledger with cycles, structuring, mule, and burst patterns."""
    rng = random.Random(seed)
    base_ts = datetime(2026, 3, 1, 8, 0, 0, tzinfo=timezone.utc).timestamp()
    txs: list[Transaction] = []
    seq = 1

    def add(src: str, dst: str, amount: float, offset_minutes: float) -> None:
        nonlocal seq
        txs.append(
            Transaction(
                tx_id=f"TX-{seq:04d}",
                src=src,
                dst=dst,
                amount=round(amount, 2),
                timestamp=base_ts + offset_minutes * 60.0,
                currency="USD",
            )
        )
        seq += 1

    # 1. 3-hop round-tripping cycle: SHELL_A -> SHELL_B -> SHELL_C -> SHELL_A (~96% in 2.5h)
    add("SHELL_A", "SHELL_B", 45_000.00, 15)
    add("SHELL_B", "SHELL_C", 44_100.00, 75)
    add("SHELL_C", "SHELL_A", 43_250.00, 165)

    # 2. 4-hop round-tripping ring: RING_1 -> RING_2 -> RING_3 -> RING_4 -> RING_1 (~94% in 4h)
    add("RING_1", "RING_2", 18_500.00, 300)
    add("RING_2", "RING_3", 18_100.00, 370)
    add("RING_3", "RING_4", 17_800.00, 445)
    add("RING_4", "RING_1", 17_450.00, 540)

    # 3. Smurfing / structuring sequence just below $10,000 reporting threshold
    add("SMURF_SRC", "SMURF_VAULT", 9_650.00, 600)
    add("SMURF_SRC", "SMURF_VAULT", 9_400.00, 720)
    add("SMURF_SRC", "SMURF_VAULT", 9_820.00, 860)
    add("SMURF_SRC", "SMURF_VAULT", 9_510.00, 990)

    # 4. High-velocity pass-through mule account (MULE_01): inflow ~= outflow within ~25m dwell
    add("FEEDER_1", "MULE_01", 6_200.00, 1100)
    add("MULE_01", "EXIT_1", 6_050.00, 1120)
    add("FEEDER_2", "MULE_01", 7_800.00, 1160)
    add("MULE_01", "EXIT_2", 7_650.00, 1185)
    add("FEEDER_3", "MULE_01", 5_500.00, 1210)
    add("MULE_01", "EXIT_3", 5_400.00, 1235)

    # 5. Fan-out scatter burst from SCATTER_HUB to 5 distinct accounts in 40 minutes
    for idx in range(1, 6):
        add("SCATTER_HUB", f"RECV_BURST_{idx}", 2_450.00 + idx * 15.0, 1400 + idx * 8)

    # 6. Fan-in consolidation burst from 5 distinct accounts to GATHER_HUB in 45 minutes
    for idx in range(1, 6):
        add(f"SEND_BURST_{idx}", "GATHER_HUB", 3_100.00 + idx * 20.0, 1600 + idx * 9)

    # 7. Benign background commercial traffic
    merchants = [f"CORP_{i:02d}" for i in range(1, 13)]
    for _ in range(background_count):
        src, dst = rng.sample(merchants, 2)
        amt = rng.uniform(120.0, 4_200.0)
        offset = rng.uniform(0.0, 2_800.0)
        add(src, dst, amt, offset)

    txs.sort(key=lambda tx: (tx.timestamp, tx.tx_id))
    return txs


def serialize_transactions(transactions: list[Transaction], *, fmt: str = "csv") -> str:
    """Serialize transactions as CSV or JSONL text."""
    if fmt == "jsonl":
        lines = [
            json.dumps(
                {
                    "tx_id": tx.tx_id,
                    "src": tx.src,
                    "dst": tx.dst,
                    "amount": round(tx.amount, 2),
                    "timestamp": format_utc_timestamp(tx.timestamp),
                    "currency": tx.currency,
                }
            )
            for tx in transactions
        ]
        return "\n".join(lines) + ("\n" if lines else "")

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(["tx_id", "src", "dst", "amount", "timestamp", "currency"])
        for tx in transactions:
            writer.writerow(
                [
                    tx.tx_id,
                    tx.src,
                    tx.dst,
                    f"{tx.amount:.2f}",
                    format_utc_timestamp(tx.timestamp),
                    tx.currency,
                ]
            )
        return buf.getvalue()

    raise ValueError(f"Unsupported output format: {fmt!r}")
