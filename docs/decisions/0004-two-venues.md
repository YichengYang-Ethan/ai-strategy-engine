# 0004 Two venues behind one port, one venue per strategy

**Choice.** Kalshi and Polymarket each implement `MarketData`. Everything past the adapter sees the same `Market`, `Quote` and `Book`. A strategy names one venue. Kalshi is the default and the agent states it as an assumption.

**Why one venue per strategy.** [Kosmos warns](https://www.kosmos.fyi/docs/markets/find-markets.md) that the rules can differ between the two venues for the same question. Fees, minimum sizes and history differ too. Treating the two contracts as one would hide that.

**What the adapters even out**

| | Kalshi | Polymarket |
|---|---|---|
| A game is | Two markets, one per team | One market with two outcomes |
| Book | Bids for YES and NO | Bids and asks for each outcome |
| Game date | In the ticker | `eventDate`. The slug has the UTC date for NFL |
| Team codes | Used as they are | `LA` and `JAX` become `LAR` and `JAC` |
| Final when | `finalized` | Closed and resolved |
| Volume | Its own unit | Its own unit, so a volume limit does not carry over |

**Checked on 2026-12-29.** All 68 open NBA and 32 open NFL contracts on Kalshi were found on Polymarket by date and team. The last 32 settled contracts in each league paid the same on both. `make live` repeats the second check.

**Cost.** Arbitrage across venues can't be expressed as one strategy.
