"""Allow invocation via `python -m tx_graph_cycles`."""

from __future__ import annotations

from tx_graph_cycles.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
