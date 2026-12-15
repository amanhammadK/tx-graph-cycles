"""CSV and JSONL ledger parsing with strict validation."""

from __future__ import annotations

import csv
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from tx_graph_cycles.models import Transaction


class LedgerParseError(ValueError):
    """Raised when a ledger file or stream contains malformed records."""


_SRC_ALIASES = ("src", "source", "from", "from_account", "sender", "originator")
_DST_ALIASES = ("dst", "dest", "destination", "target", "to", "to_account", "receiver")
_AMOUNT_ALIASES = ("amount", "value", "amt")
_TIMESTAMP_ALIASES = ("timestamp", "time", "ts", "datetime", "date", "created_at")
_TX_ID_ALIASES = ("tx_id", "id", "transaction_id", "ref")
_CURRENCY_ALIASES = ("currency", "ccy", "asset")

_KNOWN_ALIASES = frozenset(
    _SRC_ALIASES
    + _DST_ALIASES
    + _AMOUNT_ALIASES
    + _TIMESTAMP_ALIASES
    + _TX_ID_ALIASES
    + _CURRENCY_ALIASES
)


def parse_timestamp(raw: Any, *, line_no: int | None = None) -> float:
    """Parse an ISO-8601 string or numeric POSIX epoch (seconds or ms) into UTC seconds."""
    prefix = f"Line {line_no}: " if line_no is not None else ""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise LedgerParseError(f"{prefix}missing timestamp")

    if isinstance(raw, bool):
        raise LedgerParseError(f"{prefix}invalid boolean timestamp: {raw!r}")

    if isinstance(raw, (int, float)):
        val = float(raw)
        if not math.isfinite(val):
            raise LedgerParseError(f"{prefix}non-finite numeric timestamp: {raw!r}")
        return val / 1000.0 if abs(val) >= 1e11 else val

    text = str(raw).strip()

    # Numeric epoch encoded as string
    try:
        numeric = float(text)
    except ValueError:
        numeric = None

    if numeric is not None:
        if not math.isfinite(numeric):
            raise LedgerParseError(f"{prefix}non-finite numeric timestamp: {text!r}")
        return numeric / 1000.0 if abs(numeric) >= 1e11 else numeric

    # ISO-8601 handling (supporting trailing 'Z' on Python 3.10+)
    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        dt = None

    if dt is None:
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M:%S.%f",
            "%Y/%m/%d %H:%M:%S",
            "%Y-%m-%d",
        ):
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue

    if dt is None:
        raise LedgerParseError(f"{prefix}unrecognized timestamp format: {text!r}")

    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return dt.timestamp()


def _parse_amount(raw: Any, *, line_no: int) -> float:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise LedgerParseError(f"Line {line_no}: missing amount")
    if isinstance(raw, bool):
        raise LedgerParseError(f"Line {line_no}: invalid boolean amount: {raw!r}")

    if isinstance(raw, (int, float)):
        val = float(raw)
    else:
        cleaned = str(raw).strip().replace(",", "")
        try:
            val = float(cleaned)
        except ValueError as exc:
            raise LedgerParseError(f"Line {line_no}: invalid amount {raw!r}") from exc

    if not math.isfinite(val) or val <= 0.0:
        raise LedgerParseError(
            f"Line {line_no}: amount must be a finite positive number, got {raw!r}"
        )
    return val


def _extract_field(record: dict[str, Any], aliases: tuple[str, ...]) -> tuple[str | None, Any]:
    for key in aliases:
        if key in record and record[key] is not None:
            val = record[key]
            if not isinstance(val, str) or val.strip() != "":
                return key, val
    return None, None


def _record_to_transaction(raw_record: dict[str, Any], *, line_no: int, seq: int) -> Transaction:
    normalized = {
        str(k).strip().lower(): v
        for k, v in raw_record.items()
        if k is not None and str(k).strip() != ""
    }

    _, src_val = _extract_field(normalized, _SRC_ALIASES)
    _, dst_val = _extract_field(normalized, _DST_ALIASES)
    _, amount_val = _extract_field(normalized, _AMOUNT_ALIASES)
    _, ts_val = _extract_field(normalized, _TIMESTAMP_ALIASES)
    _, tx_id_val = _extract_field(normalized, _TX_ID_ALIASES)
    _, currency_val = _extract_field(normalized, _CURRENCY_ALIASES)

    if src_val is None or not str(src_val).strip():
        raise LedgerParseError(f"Line {line_no}: missing required 'src' account field")
    if dst_val is None or not str(dst_val).strip():
        raise LedgerParseError(f"Line {line_no}: missing required 'dst' account field")

    src = str(src_val).strip()
    dst = str(dst_val).strip()
    amount = _parse_amount(amount_val, line_no=line_no)
    timestamp = parse_timestamp(ts_val, line_no=line_no)
    tx_id = str(tx_id_val).strip() if tx_id_val is not None else f"tx_{seq:06d}"
    currency = str(currency_val).strip().upper() if currency_val is not None else "USD"

    metadata: dict[str, str] = {}
    for k, v in normalized.items():
        if k not in _KNOWN_ALIASES and v is not None and str(v).strip() != "":
            metadata[k] = str(v).strip()

    return Transaction(
        tx_id=tx_id,
        src=src,
        dst=dst,
        amount=amount,
        timestamp=timestamp,
        currency=currency,
        metadata=metadata,
    )


def _detect_format(path: Path | None, text_sample: str) -> str:
    if path is not None:
        suffix = path.suffix.lower()
        if suffix in {".jsonl", ".ndjson", ".json"}:
            return "jsonl"
        if suffix in {".csv", ".tsv"}:
            return "csv"

    for line in text_sample.splitlines():
        stripped = line.strip()
        if stripped:
            return "jsonl" if stripped.startswith("{") else "csv"
    return "csv"


def load_ledger_stream(stream: TextIO, *, fmt: str = "auto") -> list[Transaction]:
    """Load transactions from a text stream in CSV or JSONL format."""
    if fmt not in {"auto", "csv", "jsonl"}:
        raise ValueError(f"Unsupported ledger format: {fmt!r}")

    content = stream.read()
    resolved_fmt = _detect_format(None, content) if fmt == "auto" else fmt
    return parse_ledger_text(content, fmt=resolved_fmt)


def parse_ledger_text(content: str, *, fmt: str = "auto") -> list[Transaction]:
    """Parse ledger text in CSV or JSONL format into Transaction objects."""
    if fmt not in {"auto", "csv", "jsonl"}:
        raise ValueError(f"Unsupported ledger format: {fmt!r}")

    resolved_fmt = _detect_format(None, content) if fmt == "auto" else fmt
    if not content.strip():
        return []

    if resolved_fmt == "jsonl":
        return _parse_jsonl(content)
    return _parse_csv(content)


def load_ledger(path: str | Path, *, fmt: str = "auto") -> list[Transaction]:
    """Load transactions from a CSV or JSONL file on disk."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Ledger file not found: {file_path}")
    if not file_path.is_file():
        raise LedgerParseError(f"Ledger path is not a file: {file_path}")

    content = file_path.read_text(encoding="utf-8-sig")
    resolved_fmt = _detect_format(file_path, content) if fmt == "auto" else fmt
    return parse_ledger_text(content, fmt=resolved_fmt)


def _parse_jsonl(content: str) -> list[Transaction]:
    transactions: list[Transaction] = []
    seq = 1
    for line_no, raw_line in enumerate(content.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise LedgerParseError(f"Line {line_no}: invalid JSON ({exc.msg})") from exc
        if not isinstance(obj, dict):
            raise LedgerParseError(f"Line {line_no}: JSONL record must be an object")
        transactions.append(_record_to_transaction(obj, line_no=line_no, seq=seq))
        seq += 1
    return transactions


def _parse_csv(content: str) -> list[Transaction]:
    reader = csv.DictReader(io.StringIO(content))
    if reader.fieldnames is None:
        return []

    lower_fields = {name.strip().lower() for name in reader.fieldnames if name is not None}
    has_src = any(a in lower_fields for a in _SRC_ALIASES)
    has_dst = any(a in lower_fields for a in _DST_ALIASES)
    has_amt = any(a in lower_fields for a in _AMOUNT_ALIASES)
    has_ts = any(a in lower_fields for a in _TIMESTAMP_ALIASES)

    if not (has_src and has_dst and has_amt and has_ts):
        missing = []
        if not has_src:
            missing.append("src")
        if not has_dst:
            missing.append("dst")
        if not has_amt:
            missing.append("amount")
        if not has_ts:
            missing.append("timestamp")
        raise LedgerParseError(f"CSV header missing required column(s): {', '.join(missing)}")

    transactions: list[Transaction] = []
    seq = 1
    for line_no, row in enumerate(reader, start=2):
        # Skip completely empty trailing/blank lines
        if all(v is None or str(v).strip() == "" for v in row.values()):
            continue
        transactions.append(_record_to_transaction(row, line_no=line_no, seq=seq))
        seq += 1
    return transactions
