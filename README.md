# AI Strategy Engine

Describe a trading idea in plain English. The agent turns it into a strategy you can read, backtest, activate, and leave running on Kalshi NBA and NFL game markets. All orders are simulated. There is no code that places a real order.

The design and the order of work are in [PLAN.md](PLAN.md).

## Try it

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), and the Codex CLI signed in. Market data is public, so no Kalshi account is needed.

```bash
uv sync
uv run se chat
```

```
you> Buy $100 of the Lakers winning if their probability drops below 35%. Take profit at 60% and cut losses at 20%.
     Should this apply to the Lakers' next game only or every Lakers game?
you> every game
     (shows the full strategy and what it assumed)
you> /preview
     (what it would buy right now)
you> /backtest
you> /activate
you> Cut position size by half and pause trading if my daily losses exceed $50.
     (saves version 2 as a draft, version 1 keeps running until you activate)
```

`/activate` starts a background worker that keeps running after the chat closes. `uv run se status` shows every strategy, and `uv run se worker stop` stops the worker.

## Where the five example prompts stand

| Example | Today |
|---|---|
| Lakers price levels | Works end to end |
| NBA momentum | Drafts and backtests. Not yet run live |
| Favorite losing at halftime | Drafts, backtests, and runs in the worker. Not yet seen through a live halftime |
| Morning NFL underdog scan | Works end to end |
| Edit an existing strategy in chat | Works: liquidity filter, half size, daily loss limit |

## Backtests

Settled games through 2026-12-28, after fees. They show that the rules run correctly. They are far too small to say anything about an edge.

| Strategy | Games | Trades | Winners | P&L |
|---|---|---|---|---|
| Lakers under 35%, exits at 60% and 20%, $100 | 7 | 5 | 2 | +$29.62 |
| NBA up 10 points in 5 minutes, exit at +5, $50 | 10 | 18 | 14 | -$143.35 |
| NFL 20c to 30c, scan at 09:00 New York, $20 | 16 | 5 | 1 | -$36.56 |
| NBA favorite over 70% losing at halftime, $25 | 16 | 1 | 1 | +$14.56 |

The second one wins often and still loses money. The prompt has no stop loss, so four losing positions went to zero.

## Data

Prices, order books and history come from Kalshi's public API. Start times, scores and halftime come from ESPN's public scoreboard, which ESPN does not document. If it stops answering, strategies that need a score do nothing and the others carry on.

## Tests

```bash
uv run pytest
```
