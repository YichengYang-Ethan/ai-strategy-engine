# AI Strategy Engine

Describe a trading idea in plain English. The agent turns it into a strategy you can read, backtest, activate, and leave running on Kalshi or Polymarket NBA and NFL game markets. All orders are simulated. There is no code that places a real order.

- [PLAN.md](PLAN.md): scope, order of work, known limits
- [docs/architecture.md](docs/architecture.md): how the code is laid out
- [docs/decisions](docs/decisions/README.md): why it is built this way
- [docs/basis.md](docs/basis.md): where every number comes from
- [docs/sop.zh-CN.md](docs/sop.zh-CN.md): how to work on it (Chinese)

## Try it

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), and the Codex CLI signed in. Market data is public, so no account is needed on either venue.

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

| Strategy | Venue | Games | Trades | Winners | P&L |
|---|---|---|---|---|---|
| Lakers under 35%, exits at 60% and 20%, $100 | Kalshi | 7 | 5 | 2 | +$29.68 |
| | Polymarket | 7 | 5 | 3 | +$330.89 |
| NBA up 10 points in 5 minutes, exit at +5, $50 | Kalshi | 10 | 18 | 15 | -$91.62 |
| | Polymarket | 10 | 20 | 13 | not reliable, see below |
| NFL 20c to 30c, scan at 09:00 New York, $20 | Kalshi | 16 | 5 | 1 | -$36.54 |
| | Polymarket | 16 | 6 | 1 | -$53.07 |
| NBA favorite over 70% losing at halftime, $25 | Kalshi | 16 | 1 | 1 | +$14.56 |
| | Polymarket | 16 | 1 | 1 | +$15.12 |

Kalshi's history has a bid and an ask for every minute. Polymarket's has only a midpoint, so the two are not equally good evidence:

- Most of the Lakers gap is one game. On Kalshi the stop was hit at 0.19. Polymarket's five-minute prices for that day never went that low, so the position was held to a win.
- A midpoint can jump because the book is thin. That looks like momentum, and it can't be told apart from a real move. The backtest says so.

The momentum idea wins often and still loses money on Kalshi. The prompt has no stop loss, so a few positions went to zero.

## Data

Prices, order books and history come from the public APIs of Kalshi and Polymarket. Start times, scores and halftime come from ESPN's public scoreboard, which ESPN does not document. If it stops answering, strategies that need a score do nothing and the others carry on.

## Checks

```bash
make check   # lint, types, layers, tests. The same as CI
make live    # reads the real APIs and compares results between the two venues
```
