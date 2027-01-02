# AI Strategy Engine: project outline

Turn a plain-English trading idea into a strategy that can be tested, approved, and left running on prediction markets. Orders are simulated by default.

## The main design choice

The language model writes and edits a **strategy spec**. It does not run the strategy.

```
user message
   -> agent (LLM)        asks questions, or writes a typed spec
   -> validator          rejects specs that contradict themselves or name markets that don't exist
   -> backtest           replays real price history through the same engine used live
   -> activate           an explicit command from the user, never decided by the model
   -> worker             background process: quotes -> engine -> order desk (paper, demo or live)
   -> chat               status, edits, pause, resume
```

Why a spec and not generated Python: it can be shown to the user in full, checked before it runs, compared between versions, and replayed. The cost is that an idea outside the spec can't be expressed until a new condition type is added. In that case the agent has to say so.

## Fit with Kosmos Zero

The public docs (dated 2026-12-01) describe Strategies in Zero as Target, Condition, Action and Timing, drafted first and then activated, paper by default. This project keeps that shape and works on what those docs list as limits or don't cover.

| Zero today, per the docs | This project |
|---|---|
| Monitors Polymarket only | Kalshi and Polymarket |
| One order per action | Entry and exits kept together as one position |
| One named market | Can watch a team, a game, or a whole league |
| No backtest described | Replays settled games before activation |
| Draft in chat, then review | Same, plus edits in chat that become new versions |

One deliberate difference: in Zero a paused strategy stops watching. Here a pause stops new entries but keeps the stop loss and take profit on positions already open.

The agent, the command line and the web chat all call the same small set of functions (draft, backtest, activate, status, pause, resume). All but activate are also tools for other agents, over MCP ([integration.md](docs/integration.md)). The engine is Python. The web page is TypeScript.

## What the brief asks for, and how each part is judged done

| Part of the brief | What gets built | Done when |
|---|---|---|
| Strategy generation | Agent that returns questions or a spec | The five example prompts give a valid spec, a useful question, or a clear "can't do this yet" |
| Data discovery | Market lookup on both venues, live scores | "Lakers" resolves to the right contract without the user knowing a ticker |
| Validation and testing | Spec checks, a backtest, and a loop that repairs both | A contradictory spec is sent back to the agent with the error, and a backtest runs on settled games |
| Deployment | Versioned specs, approval, background worker | A strategy keeps running after the chat closes and after a restart, with no repeated orders |
| Autonomous execution | Order book fills, fees, risk limits, settlement | Every fill can be traced to a quote, a rule, and a spec version |
| Conversational management | Status, edit, pause, resume | "Cut size in half and pause if I lose $50 in a day" makes a new version that needs approval |

## Order of work

As of 2027-01-01 all eight steps are built. [docs/acceptance.md](docs/acceptance.md) has the evidence. Momentum has traded on live prices. Halftime has run through the worker on recorded games, not yet on a live one.

1. **Lakers price strategy, end to end.** Chat, spec, backtest, approval, worker, pause, edit.
2. **Momentum scan.** Price change over a time window, across every open NBA market.
3. **Edits through chat.** Liquidity filter, half size, daily loss stop.
4. **Daily NFL scan.** A schedule, a price band, a daily exposure cap.
5. **Halftime strategy.** Live scores matched to contracts, plus the pre-game price.
6. **Second venue and a layered code base.** Polymarket next to Kalshi. Done.
7. **Web chat.** Strategies, chat, test results, positions and a log on one page.
8. **Accounts.** Paper, Kalshi demo and live behind one order desk, a portfolio view, and tonight's games. Demo and live wait for the owner's API key.

## Rules the engine follows

- Buy at the ask and sell at the bid. Never fill at the midpoint or the last trade.
- A take profit never sells below its target. A stop sells at any bid, so on a thin book it can fill far below its level.
- Live fills walk the visible order book, so a large order can fill partly or not at all.
- Backtests act on one minute's quote and fill on the next one.
- A daily scan looks at each market once, within 30 minutes of its time. If the worker was down, the scan is skipped and logged.
- The pre-game price is the last midpoint a minute before the scheduled start, read from the venue's history, so a restart mid-game does not lose it.
- Each venue has its own fee, rounding and minimum order size.
- A pause stops new entries. Open positions still follow their exits.
- An order and its position are saved in one transaction with a fixed order id, so a restart can't repeat it.
- An edit creates a new version. The old version keeps running until the new one is approved.

## Known limits

- History has no depth, so backtests assume the order fits at the quoted price.
- Polymarket's history is a midpoint without a spread, so its backtests are weaker evidence ([why](docs/decisions/0007-polymarket-history.md)).
- Polymarket can delay orders during live games. The simulation fills at once.
- Automatic repair covers specs that fail a check and limits that keep a rule from trading. A losing backtest is shown to the user and never tuned, because tuning on a few games fits noise.
- Kalshi moves old markets to a separate history endpoint, which is not read yet. Recent games are not affected.
- A handful of settled games shows whether the logic works. It does not show whether the idea makes money.
- The backtest covers the most recent settled games only, so a daily scan does not see the other games that were open on the same morning.
- Live scores come from an undocumented ESPN endpoint and can lag. The halftime rule is only checked against finished games so far.
- Orders can go to Kalshi only. Polymarket is paper only.
- The order code has been filled on Kalshi's demo exchange, in an unemployment market. No NBA or NFL strategy has been filled there, because Kalshi refused sports orders from where it was tested. Live has never been used.
- The worker runs on one machine. On a laptop it pauses with the laptop. On a server it is started again after a crash or a reboot ([deploy.md](docs/deploy.md)). The log says how long nothing was checked.
- A restart clears the recent prices, so a momentum rule waits until its window has filled again.
- Quotes are polled over REST. A websocket feed is a later step.

## Defaults chosen where the brief is open

- A standalone app. Other agents can call it as tools, but it isn't connected to Zero.
- Kalshi unless the user names Polymarket.
- Live scores from ESPN's public scoreboard. A paid feed would replace one adapter.
- The paper account.
