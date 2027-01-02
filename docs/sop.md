# Standard operating procedure

Part A is for running strategies. Part B is for changing the code. There is also a [Chinese version](sop.zh-CN.md) of Part B.

## Three rules that never bend

1. **Paper money is the default.** Real orders need a person at a terminal to type the limits and confirm. The page, the chat and scripts can't unlock them.
2. **The model writes strategies. It never starts one.** Only the user can activate a strategy or an edit.
3. **Missing data means no action.** A missing price, volume or score is never read as zero.

# Part A. Running strategies

## A1. Set up, once

You need Git, [uv](https://docs.astral.sh/uv/), Node 22 or newer, and the Codex CLI signed in. No exchange account is needed for paper.

```bash
git clone https://github.com/YichengYang-Ethan/ai-strategy-engine.git
```

```bash
cd ai-strategy-engine && make start
```

Open http://127.0.0.1:8321. The header should say **Paper**.

## A2. Create a strategy

1. Type the idea in plain English. Example: *Buy $100 of the Lakers winning if their probability drops below 35%. Take profit at 60% and cut losses at 20%.*
2. Answer the question if the agent asks one.
3. Check the draft before you go on:

| Look at | Ask yourself |
|---|---|
| Entry, size and exits | Are these my numbers? |
| "I assumed" | Do I agree with every line? |
| Markets | Are these the right games? |
| Backtest | Did it trade when I expected it to? Were any entries blocked, and why? |

4. If something is wrong, say so in chat. You get a new draft.
5. Press **Activate**. This also starts the background worker.

A backtest covers 7 to 16 games. Use it to check that the rules do what you meant. It can't tell you whether the idea makes money.

## A3. While it runs

| You want to | Do this |
|---|---|
| See if it is working | The header says when the worker last checked. `uv run se status` shows the same strategies in a terminal |
| Know why it bought | Ask in chat, or read the log on the page. Each trade has its reason |
| Change it | Say the change in chat, check the new version, then activate it. The old version runs until you do |
| Stop new trades | Press **Pause**, or say "pause". Open positions still follow their exits |
| Stop everything | `uv run se worker stop`. **Stop losses stop too**, because nothing is checking prices |
| Start again after a reboot | `uv run se worker start`. It picks up its open positions and doesn't buy twice |

To keep it running without your computer, use a server ([deploy.md](deploy.md)).

You can close the page and the server. The worker keeps going as long as the computer is awake.

## A4. When something looks wrong

| What you see | What it means and what to do |
|---|---|
| The strategy does nothing | Check that it is active, then read the log. "Held back" lines give the reason an entry was blocked |
| "worker was away" in the log | The computer slept or lost power. Nothing was checked in that time, including stops |
| "does not answer" in `worker.log` | A venue is down. It is logged once, and again when it is back. Exits there wait |
| "no price" in the log | That market has no usable quote, so its exits wait. Other markets carry on |
| Momentum is quiet after a restart | Recent prices are kept in memory. It needs one full window first |
| Halftime never triggers | The score feed may be down. Look for `score feed` in `~/.ai-strategy-engine/worker.log` |
| An error that names Kalshi, Polymarket or the score feed | Usually a rate limit or a short outage. Wait a minute and try again |
| Kalshi and Polymarket tests differ | Polymarket's history has no bid and ask. Read the note under the result |
| A result looks too good | Find the largest trade and read the raw prices five minutes either side |

## A5. Moving towards real money

Do these in order and don't skip one.

1. **Paper.** Run at least one night of live games. Match every trade to the raw prices.
2. **Kalshi demo.** Add a demo key, then buy and sell at least once. `uv run se --account demo account` must end with "Ready" and must not say "The exchange holds less than our records".
3. **Live.** Start with the smallest limits. The unlock asks for a limit per order and per day, and ends after 12 hours.

If anything goes wrong, stop new orders first:

```bash
uv run se --account live lock
```

Open positions still follow their exits. To stop those as well, stop the live worker and close the positions on Kalshi by hand:

```bash
uv run se --account live worker stop
```

Where this project stands: paper has traded live games. Demo has filled one buy and one sell in an unemployment market. Live has never been used.

# Part B. Changing the code

## B1. Every change

1. Branch. `main` should always be ready to demo.
2. Find the layer with the table in B2.
3. Write a test that fails. For a bug, it must reproduce the bug.
4. Make the change. Run `make fix`, then `make check`.
5. Run the extra checks for what you touched:

| You touched | Also run |
|---|---|
| The page | `make check-web` |
| The web API | `make api`, then `make check-web` |
| The image or server mode | `make check-image`, or let CI run it |
| A venue adapter | `make live` |
| Chat, server or worker | `make acceptance`, about three minutes |
| The prompt or the strategy fields | `make language`, and `make acceptance` |
| Rules, fills or fees | The same backtests before and after. Explain every difference |

6. One commit does one thing, with its test. Say what changed and why.
7. If the choice is hard to undo, add a page in [decisions](decisions/README.md).

## B2. Where things go

| To | Change |
|---|---|
| Add an entry condition | The type in `domain/strategy.py`, the check in `domain/rules.py`, the wording in `interfaces/render.py`, and when to use it in `application/drafting.py` |
| Change what other agents can do | `interfaces/agent_tools.py`. Never add a tool that approves |
| Add a risk limit | `Risk` in `domain/strategy.py`, and `_blocked_by` in `application/engine.py` |
| Change how orders are sent | `application/desk.py` for the steps, `adapters/kalshi_orders.py` for what Kalshi receives |
| Change the server mode | `interfaces/server.py`, `Dockerfile` and `compose.yaml` |
| Add a league | `League` in `domain/market.py`, and the maps in the three adapters |
| Use another model | A class with `complete()`, swapped in at `interfaces/bootstrap.py` |
| Change a database table | Add a step at the end of `MIGRATIONS`. Never edit an old one |

Strategies are stored as JSON. A new field needs a default. Renaming or removing one needs a migration, tried on a copy of the database first. Restart the worker after any change to the fields.

[architecture.md](architecture.md) explains the layers. `make check` fails if one imports from a layer it shouldn't.

## B3. Add a venue

1. Read its docs and answer six questions. How many markets does one game have? How is the order book laid out? Which field holds the game date, and in what time zone? Which status is final? How are fees worked out and rounded? Does the history have a bid and an ask?
2. Check each answer against real data. If the docs and the data disagree, follow the data and write down the date.
3. Write one file in `adapters/` that implements `MarketData` from `ports.py`. The venue's own field names stay in that file.
4. Put anything its history can't show in `history_limits`, so the user sees it under the backtest.
5. Add it to `Venue` in `domain/market.py` and to `venues()` in `interfaces/bootstrap.py`.
6. Test a normal market, an empty side of the book, closed but not settled, settled, and paged history. Then compare the same games with an existing venue in `tests/test_live.py`.

## B4. Every number needs a basis

Each numeric constant has a row in [basis.md](basis.md), or the tests fail. Label it honestly:

- **Doc**: the official docs say so. Link them.
- **Measured**: we ran it. Give the date.
- **Choice**: our own judgment. Give the reason.
- **Unconfirmed**: no first-hand source yet.

## B5. Order code

Three things must stay true, and `tests/test_desk.py` and `tests/test_exchange_flow.py` check them.

1. Save the order before sending it.
2. If the result is unknown, look it up. Never send it again.
3. What the exchange reports is what was filled.

## B6. Before a demo

1. `make check`, `make check-web`, `make live` and `make acceptance` all pass.
2. Use a clean folder, so old strategies don't show:

```bash
SE_HOME=/tmp/se-demo uv run se web --port 8330
```

3. Go through it once: an idea, a question, the draft, the test, Activate, an edit, "how is it doing?"
4. Close the page and the server, and check that the worker is still running. Stop it when you finish:

```bash
SE_HOME=/tmp/se-demo uv run se worker stop
```
