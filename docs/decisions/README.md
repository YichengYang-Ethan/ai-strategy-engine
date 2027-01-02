# Decisions

One page per choice that would be expensive to reverse: what was chosen, why, and what it costs. The format follows [Architectural Decision Records](https://adr.github.io). To change one, add a new record that replaces it.

| | Decision |
|---|---|
| [0001](0001-layers.md) | Layers, with imports checked by a tool |
| [0002](0002-spec-not-code.md) | The model writes a typed spec, not code |
| [0003](0003-one-engine.md) | One engine for backtest and live |
| [0004](0004-two-venues.md) | Two venues behind one port, one venue per strategy |
| [0005](0005-money-and-fills.md) | Decimal money, order book fills, final results only |
| [0006](0006-sqlite-worker.md) | A worker process that can be killed, with state in SQLite |
| [0007](0007-polymarket-history.md) | How Polymarket's price history is cleaned |
| [0008](0008-checks.md) | Checks that run on every change |
| [0009](0009-web-chat.md) | A local web page over the same service |
| [0010](0010-accounts-and-orders.md) | Three accounts, one engine, and an order that is sent once |
| [0011](0011-running-unattended.md) | One worker, one loop per venue, exits first |
| [0012](0012-one-team-per-game.md) | One team per game |
| [0013](0013-words-to-rules.md) | Checking that words become the right rules |
| [0014](0014-a-move-needs-two-real-prices.md) | A move needs two real prices |
| [0015](0015-tools-for-other-agents.md) | Tools for other agents, without approval |
| [0016](0016-one-container.md) | One container, behind one password |
