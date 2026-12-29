# 0005 Decimal money, order book fills, final results only

**Choice.** Money is `Decimal`. Buys take asks and sells take bids, level by level. A position settles only on a final result.

**Why.**

- [Decimal numbers can be represented exactly](https://docs.python.org/3/library/decimal.html). A rule at 0.35 must not depend on how a float stores 0.35.
- Kalshi aligns a direct member's balance to [$0.0001](https://docs.kalshi.com/getting_started/fee_rounding). The first version rounded up to a cent, which was too much. Polymarket rounds to [five decimals](https://docs.polymarket.com/trading/fees).
- On Kalshi a `determined` result can still be disputed and amended. Only [`finalized`](https://docs.kalshi.com/getting_started/market_lifecycle) is paid out. The first version settled too early.
- On Polymarket a market can be closed and not resolved. Resolved markets can also pay a fraction.

**Cost.** Live fills assume the visible book is still there and that the order goes through at once. Polymarket can [delay orders during live games](https://docs.polymarket.com/market-data/market-details#market-timing). The simulation does not model that yet.
