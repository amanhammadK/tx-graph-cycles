# tx-graph-cycles

Pure-Python directed temporal transaction-graph analyzer for financial crime and AML typology detection over CSV and JSONL transfer ledgers.

`tx-graph-cycles` has zero third-party runtime dependencies (Python 3.10+ standard library only) and outputs structured JSON, Markdown reports, and Graphviz DOT graphs.

## Detected Typologies

- **Round-tripping cycles (`A -> B -> C -> A`):** Iterative Tarjan strongly connected component (SCC) decomposition paired with depth-bounded Johnson elementary circuit enumeration and chronological, amount-consistent multiedge chain matching across cycle rotations.
- **Smurfing / structuring bursts:** Rolling-window detection of repeated transfers clustered below a configurable reporting threshold (default `[8,000, 10,000)`), deduplicated across outbound, inbound, and account-pair views.
- **High-velocity pass-through mule accounts:** Sliding-window inflow/outflow parity scoring paired with FIFO cash-flow matching to verify funds enter before leaving and measure average dwell time.
- **Fan-out / fan-in bursts:** Rolling-window distinct-counterparty scatter (`fan_out`) and consolidation (`fan_in`) detection with coefficient-of-variation (CV) scoring to surface uniform split transfers.

## Architecture

```text
  CSV / JSONL Ledger (file or stdin)
                 |
                 v
       +-------------------+
       |   parser.py       |  Flexible column aliases, ISO-8601 / epoch timestamps,
       |                   |  strict amount & schema validation
       +-------------------+
                 |
                 v
       +-------------------+
       |   graph.py        |  Chronologically sorted directed temporal multigraph
       |                   |  + iterative Tarjan SCC decomposition
       +-------------------+
                 |
                 +----------------------+----------------------+----------------------+
                 |                      |                      |                      |
                 v                      v                      v                      v
        +-----------------+    +-----------------+    +-----------------+    +-----------------+
        | Bounded Johnson |    |  Structuring    |    |  Pass-Through   |    |  Fan-Out/Fan-In |
        | Temporal Cycles |    | Sliding Window  |    |   FIFO Mules    |    |  Degree Bursts  |
        +-----------------+    +-----------------+    +-----------------+    +-----------------+
                 |                      |                      |                      |
                 +----------------------+----------------------+----------------------+
                                        |
                                        v
                              +-------------------+
                              |   analyzer.py     |  Per-account risk aggregation
                              |   formatters.py   |  -> JSON | Markdown | Graphviz DOT
                              +-------------------+
```

## Installation

Requires Python 3.10 or newer.

```bash
pip install git+https://github.com/amanhammadK/tx-graph-cycles.git
```

For local development:

```bash
git clone https://github.com/amanhammadK/tx-graph-cycles.git
cd tx-graph-cycles
pip install -e ".[dev]"
```

## Input Format

Accepts CSV or JSONL ledgers with four required fields (common column aliases such as `source`/`from`, `target`/`to`, `value`, and `ts` are accepted automatically) plus optional `tx_id`, `currency`, and extra metadata columns:

```csv
tx_id,src,dst,amount,timestamp,currency
TX-0001,SHELL_A,SHELL_B,45000.00,2026-03-01T08:15:00Z,USD
TX-0002,SHELL_B,SHELL_C,44100.00,2026-03-01T09:15:00Z,USD
TX-0003,SHELL_C,SHELL_A,43250.00,2026-03-01T10:45:00Z,USD
```

Timestamps may be ISO-8601 strings (with or without timezone offset) or numeric POSIX epochs in seconds or milliseconds.

## Quick Start

Generate a deterministic synthetic ledger with embedded typologies and pipe it straight into `analyze`:

```bash
tx-graph-cycles generate-sample --background-tx 40 | tx-graph-cycles analyze - --format markdown
```

Sample output:

```markdown
# Transaction Graph Analysis Report

## Ledger Summary

| Metric | Value |
| --- | ---: |
| Transactions | 67 |
| Accounts | 40 |
| Directed account pairs | 56 |
| Non-trivial SCCs | 3 |
| Total volume | 400,742.57 |
| Time span | 45.83h |
| Total findings | 7 |

## Round-Tripping Cycles (3)

| Path | Hops | Initial | Final | Retention | Duration | Risk |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `SHELL_A -> SHELL_B -> SHELL_C -> SHELL_A` | 3 | 45,000.00 | 43,250.00 | 96.1% | 2.50h | 0.81 |
| `RING_1 -> RING_2 -> RING_3 -> RING_4 -> RING_1` | 4 | 18,500.00 | 17,450.00 | 94.3% | 4.00h | 0.80 |
| `CORP_06 -> CORP_10 -> CORP_06` | 2 | 904.54 | 987.52 | 109.2% | 20.05h | 0.49 |

## Structuring / Smurfing (1)

| Entity | Direction | Count | Avg Amount | Total | Threshold | Duration | Risk |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `SMURF_SRC -> SMURF_VAULT` | pair | 4 | 9,595.00 | 38,380.00 | 10,000.00 | 6.50h | 0.71 |

## Pass-Through Mule Accounts (1)

| Account | Inflow | Outflow | Parity | Avg Dwell | In/Out Tx | Risk |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `MULE_01` | 19,500.00 | 19,100.00 | 97.9% | 24.7m | 3/3 | 0.87 |

## Fan-Out / Fan-In Bursts (2)

| Hub | Type | Counterparties | Tx | Total | Amount CV | Duration | Risk |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `GATHER_HUB` | fan_in | 5 | 5 | 15,800.00 | 0.01 | 36.0m | 0.71 |
| `SCATTER_HUB` | fan_out | 5 | 5 | 12,475.00 | 0.01 | 32.0m | 0.71 |
```

Export flagged subgraphs to Graphviz DOT and render with `dot`:

```bash
tx-graph-cycles analyze ledger.csv --format dot -o findings.dot
dot -Tsvg findings.dot -o findings.svg
```

Use in CI or batch screening pipelines with non-zero exit code on detections:

```bash
tx-graph-cycles analyze transfers.jsonl --format json --fail-on-findings -o report.json
```

Exit codes: `0` (success / no findings under `--fail-on-findings`), `1` (input or configuration error), `2` (findings detected with `--fail-on-findings`).

## CLI Reference

### Subcommands

| Subcommand | Description |
| --- | --- |
| `analyze <input>` | Run anomaly detectors over a CSV/JSONL ledger (or `-` for stdin) and emit JSON, Markdown, or DOT |
| `summary <input>` | Print structural, SCC, and volume statistics for a ledger in JSON or Markdown |
| `generate-sample` | Write a deterministic synthetic CSV or JSONL ledger with embedded AML typologies |

### Key `analyze` Flags

| Flag | Default | Description |
| --- | --- | --- |
| `-f, --format` | `markdown` | Output format: `json`, `markdown`, or `dot` |
| `-o, --output` | stdout | Write output to a file path |
| `--input-format` | `auto` | Force `csv` or `jsonl` input parsing |
| `--detectors` | `all` | Comma-separated subset of `cycles,structuring,mules,bursts` |
| `--min-cycle-len` / `--max-cycle-len` | `2` / `6` | Hop-length bounds for Johnson elementary cycle search |
| `--cycle-window-hours` | `48.0` | Maximum elapsed hours from first to last hop in a cycle |
| `--amount-tolerance` | `0.15` | Allowed fractional amount drift per hop and relative to initial transfer |
| `--cycle-min-amount` | `100.0` | Minimum transaction amount included in cycle search |
| `--reporting-threshold` | `10000.0` | Reporting threshold ceiling for structuring detection |
| `--structuring-ratio` | `0.80` | Lower bound fraction of threshold (e.g. `0.80` -> `[8000, 10000)`) |
| `--structuring-min-count` | `3` | Minimum near-threshold transfers required in a structuring window |
| `--structuring-window-hours` | `72.0` | Rolling window length in hours for structuring detection |
| `--mule-window-hours` | `24.0` | Rolling window length in hours for pass-through mule scoring |
| `--mule-min-volume` | `5000.0` | Minimum inflow and outflow volume inside the mule window |
| `--mule-balance-ratio` | `0.85` | Minimum `min(inflow, outflow) / max(inflow, outflow)` parity ratio |
| `--mule-max-dwell-hours` | `6.0` | Maximum average FIFO dwell time between inflow and outflow |
| `--burst-window-hours` | `6.0` | Rolling window length in hours for fan-out/fan-in burst detection |
| `--burst-min-degree` | `4` | Minimum distinct counterparties in a burst window |
| `--burst-min-volume` | `2000.0` | Minimum aggregate volume for a burst finding |
| `--dot-all` | off | Include unflagged background edges when `--format dot` is selected |
| `--fail-on-findings` | off | Exit with code `2` if one or more findings are detected |

## Python API

```python
from tx_graph_cycles import AnalysisConfig, analyze_file, render_json

config = AnalysisConfig(
    max_cycle_len=5,
    cycle_window_hours=24.0,
    reporting_threshold=10_000.0,
)
report = analyze_file("ledger.csv", config=config)

print(f"Total findings: {report.total_findings}")
print(render_json(report))
```

## Development

```bash
ruff format --check src tests
ruff check src tests
pytest -q
```

## License

MIT. See [LICENSE](LICENSE).
