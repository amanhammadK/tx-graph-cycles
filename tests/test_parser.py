"""Tests for CSV and JSONL ledger parsing and validation."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from tx_graph_cycles.parser import (
    LedgerParseError,
    load_ledger,
    load_ledger_stream,
    parse_ledger_text,
    parse_timestamp,
)


def test_parse_csv_standard_and_aliases() -> None:
    csv_text = (
        "source,target,value,ts,currency,channel\n"
        "A,B,1250.50,2026-03-01T10:00:00Z,eur,wire\n"
        'B,C,"2,500.00",1772362800,usd,ach\n'
    )
    txs = parse_ledger_text(csv_text, fmt="csv")
    assert len(txs) == 2
    assert txs[0].src == "A"
    assert txs[0].dst == "B"
    assert txs[0].amount == pytest.approx(1250.50)
    assert txs[0].currency == "EUR"
    assert txs[0].metadata == {"channel": "wire"}
    assert txs[1].amount == pytest.approx(2500.00)
    assert txs[1].tx_id == "tx_000002"


def test_parse_jsonl_and_millisecond_epoch() -> None:
    jsonl_text = (
        '{"tx_id":"t1","src":"X","dst":"Y","amount":500,"timestamp":1772359200000}\n'
        '{"tx_id":"t2","src":"Y","dst":"Z","amount":495.5,"timestamp":"2026-03-01T10:30:00+00:00"}\n'
    )
    txs = parse_ledger_text(jsonl_text, fmt="auto")
    assert len(txs) == 2
    assert txs[0].tx_id == "t1"
    assert txs[0].timestamp == pytest.approx(1772359200.0)
    assert txs[1].timestamp == pytest.approx(parse_timestamp("2026-03-01T10:30:00Z"))


def test_parse_rejects_invalid_amounts_and_timestamps() -> None:
    with pytest.raises(LedgerParseError, match="finite positive"):
        parse_ledger_text("src,dst,amount,timestamp\nA,B,-10,2026-03-01T00:00:00Z\n")

    with pytest.raises(LedgerParseError, match="finite positive"):
        parse_ledger_text("src,dst,amount,timestamp\nA,B,0,2026-03-01T00:00:00Z\n")

    with pytest.raises(LedgerParseError, match="finite positive"):
        parse_ledger_text("src,dst,amount,timestamp\nA,B,nan,2026-03-01T00:00:00Z\n")

    with pytest.raises(LedgerParseError, match="unrecognized timestamp"):
        parse_ledger_text("src,dst,amount,timestamp\nA,B,100,not-a-date\n")


def test_parse_rejects_missing_headers_and_bad_jsonl() -> None:
    with pytest.raises(LedgerParseError, match="missing required column"):
        parse_ledger_text("src,dst,amount\nA,B,100\n", fmt="csv")

    with pytest.raises(LedgerParseError, match="invalid JSON"):
        parse_ledger_text("{bad json\n", fmt="jsonl")

    with pytest.raises(LedgerParseError, match="must be an object"):
        parse_ledger_text("[1, 2, 3]\n", fmt="jsonl")


def test_load_ledger_from_file_and_stream(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        '{"src":"A","dst":"B","amount":100,"timestamp":"2026-03-01T00:00:00Z"}\n',
        encoding="utf-8",
    )
    from_file = load_ledger(ledger)
    assert len(from_file) == 1
    assert from_file[0].src == "A"

    stream = io.StringIO("src,dst,amount,timestamp\nC,D,250,2026-03-01T01:00:00Z\n")
    from_stream = load_ledger_stream(stream, fmt="auto")
    assert len(from_stream) == 1
    assert from_stream[0].dst == "D"

    with pytest.raises(FileNotFoundError):
        load_ledger(tmp_path / "does_not_exist.csv")
