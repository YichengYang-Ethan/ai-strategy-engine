# AI Strategy Engine

**Type a trading idea in plain English. Get a strategy that tests itself, waits for your approval, and then trades on its own.**

It works on NBA and NFL winner markets on Kalshi and Polymarket. Orders are simulated by default.

[![Demo: an idea becomes a tested strategy, is approved, and is edited in chat](docs/images/demo.gif)](https://claude.ai/artifact/AtJabodoY9c2VQkPxmJbDT)

**Start here:** [Guide](https://claude.ai/artifact/AtJabodoY9c2VQkPxmJbDT) · [Run it in one command](#try-it) · [Every part of the brief, checked](docs/acceptance.md)

## How it works for a user

**1. Say what you want.** If something is unclear, the agent asks before it writes anything.

![The agent asks whether to trade one Lakers game or every game](docs/images/step1.jpg)

**2. Read the rules it wrote.** Entry, size, exits, limits, and everything the agent assumed.

![A draft strategy with its rules and the Activate button](docs/images/step2.jpg)

**3. Look at the test.** The draft is replayed on finished games, with fees.

![Backtest result with a profit and loss chart](docs/images/step3.jpg)

**4. Approve it, then edit it in chat.** Nothing trades before you press Activate. An edit is a new version, and the old one runs until you approve it.

![Version 2 beside version 1, with the changes marked](docs/images/step4.jpg)

**5. Ask how it is going.** Ask why it bought something, or tell it to pause or resume.

![The agent explains an open position with its real numbers](docs/images/step5.jpg)

## Try it

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22+ to build the page, and the Codex CLI signed in. Market data is public, so no account is needed on either venue.

```bash
make start
```

It checks what is missing, installs the rest, builds the page and serves it. The same by hand is `uv sync`, `make web` and `uv run se web`.

Open http://127.0.0.1:8321 and type an idea. The agent asks about anything unclear, writes the strategy, finds the markets it applies to, and tests it on finished games. If a limit that you never asked for kept it from trading, it changes that limit and tests again. Nothing runs until you press Activate.

A background worker then checks the strategy every 5 seconds. It keeps running after the page and the server are closed. `uv run se status` shows every strategy, and `uv run se worker stop` stops the worker. It runs on this computer, so it pauses while the computer sleeps and has to be started again after a reboot. On a server it runs all day and comes back by itself: `docker compose up` ([how](docs/deploy.md)).

The same chat works in a terminal with `uv run se chat`. Another AI agent can use the engine as tools through `uv run se mcp` ([how](docs/integration.md)). It can draft, test and pause. Only a person can approve.

## Three accounts

| Account | Prices | Orders | Page |
|---|---|---|---|
| Paper, the default | Live, Kalshi and Polymarket | Filled here against the live order book | `uv run se web`, port 8321 |
| Kalshi demo | Kalshi's test exchange | Sent to the test exchange, with mock funds | `uv run se --account demo web`, port 8322 |
| Live | Live, Kalshi | Sent to Kalshi, with real money | `uv run se --account live web`, port 8323 |

Each account has its own database, worker and page, and the page names the account at the top. Demo and live need an API key that you create on Kalshi:

```bash
uv run se --account demo add-key ~/Downloads/your-key-file.txt
```

The live account stays locked until a person types the limits and confirms them in a terminal. The permission runs out after 12 hours, and `uv run se --account live lock` or the button on the page ends it at once. No route, chat message or model answer can unlock it. The reasoning is in [0010](docs/decisions/0010-accounts-and-orders.md).

On 2026-12-29 the order code bought and sold three contracts on the demo exchange. Fills, fees and cash matched the exchange to $0.0001. That was an unemployment market. Kalshi refuses sports orders from some places, Nevada among them, and the strategies here trade sports, so no strategy has been filled on an exchange yet. Live has never been used.

## The brief, part by part

`make acceptance` runs the five example prompts and the six parts of the brief against the real model, live market data, and the real server and worker. The results, with evidence for each check, are in [docs/acceptance.md](docs/acceptance.md).

| Example | Conversation, test and approval | Execution |
|---|---|---|
| 1. Lakers price levels | Yes | Worker, live prices. The entry is proven with a price rule that is true now |
| 2. NBA momentum | Yes | Worker, live prices since 2026-12-30 |
| 3. Favorite losing at halftime | Yes | Worker, recorded real games |
| 4. Morning NFL underdog scan | Yes | Worker, recorded real games |
| 5. Edit in chat | Yes | New version replaces the old one after approval |

## Backtests

Settled games through 2026-12-28, after fees. They show that the rules run correctly. They are far too small to say anything about an edge.

| Strategy | Venue | Games | Trades | Winners | P&L |
|---|---|---|---|---|---|
| Lakers under 35%, exits at 60% and 20%, $100 | Kalshi | 7 | 5 | 2 | +$29.68 |
| | Polymarket | 7 | 5 | 3 | +$330.89 |
| NBA up 10 points in 5 minutes, exit at +5, $50 | Kalshi | 16 | 28 | 24 | -$75.66 |
| | Polymarket | 10 | 20 | 13 | not reliable, see below |
| NFL 20c to 30c, scan at 09:00 New York, $20 | Kalshi | 16 | 5 | 1 | -$36.54 |
| | Polymarket | 16 | 6 | 1 | -$53.07 |
| NBA favorite over 70% losing at halftime, $25 | Kalshi | 16 | 1 | 1 | +$14.56 |
| | Polymarket | 16 | 1 | 1 | +$15.12 |

Kalshi's history has a bid and an ask for every minute. Polymarket's has only a midpoint, so the two are not equally good evidence:

- Most of the Lakers gap is one game. On Kalshi the stop was hit at 0.19. Polymarket's five-minute prices for that day never went that low, so the position was held to a win.
- A midpoint can jump because the book is thin. That looks like momentum, and it can't be told apart from a real move. The backtest says so.

These runs are from before strategies could be limited to [one team per game](docs/decisions/0012-one-team-per-game.md). That page has the effect on newer games.

The momentum idea wins often and still loses money on Kalshi. The prompt has no stop loss, so a few positions went to zero.

## Data

Prices, order books and history come from the public APIs of Kalshi and Polymarket. Start times, scores and halftime come from ESPN's public scoreboard, which ESPN does not document. If it stops answering, strategies that need a score do nothing and the others carry on.

## Checks

```bash
make check        # Python: lint, types, layers, tests
make check-web    # page: lint, tests, types, build
make check-image  # builds the image, kills the worker, restarts it. Needs Docker
make live         # reads the real APIs and compares results between the two venues
make acceptance   # the brief, end to end. Takes about three minutes and uses the model
```

## More documents

| Document | What is in it |
|---|---|
| [SOP](docs/sop.md) ([Chinese](docs/sop.zh-CN.md)) | How to run it and how to change it, step by step |
| [Deploy](docs/deploy.md) | How to run it on a server, and what happens when something breaks |
| [Integration](docs/integration.md) | How another agent uses it, and what fitting it into Kosmos Zero would take |
| [Architecture](docs/architecture.md) | How the code is laid out |
| [Decisions](docs/decisions/README.md) | Why it is built this way |
| [Basis](docs/basis.md) | Where every number comes from |
| [Language test](docs/language.md) | 324 phrases and the strategy each should become |
| [Plan](PLAN.md) | Scope, order of work and known limits |
| [Demo video](docs/demo.mp4) | The full 76 seconds. Waiting times are sped up eight times |
