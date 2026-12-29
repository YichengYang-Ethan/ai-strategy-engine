# AI Strategy Engine: project outline

Turn a plain-English trading idea into a strategy that can be tested, approved, and left running on prediction markets. All orders are simulated.

## The main design choice

The language model writes and edits a **strategy spec**. It does not run the strategy.

```
user message
   -> agent (LLM)        asks questions, or writes a typed spec
   -> validator          rejects specs that contradict themselves or name markets that don't exist
   -> backtest           replays real Kalshi minute quotes through the same engine used live
   -> user approval      an explicit command, never decided by the model
   -> worker             background process: quotes -> engine -> simulated orders
   -> chat               status, edits, pause, resume
```

Why a spec and not generated Python: it can be shown to the user in full, checked before it runs, compared between versions, and replayed. The cost is that an idea outside the spec can't be expressed until a new condition type is added. In that case the agent has to say so.

## What the brief asks for, and how each part is judged done

| Part of the brief | What gets built | Done when |
|---|---|---|
| Strategy generation | Agent that returns questions or a spec | The five example prompts give a valid spec, a useful question, or a clear "can't do this yet" |
| Data discovery | Kalshi market lookup, later live scores | "Lakers" resolves to the right contract without the user knowing a ticker |
| Validation and testing | Spec checks, a repair loop, a backtest | A contradictory spec is sent back to the agent with the error, and a backtest runs on settled games |
| Deployment | Versioned specs, approval, background worker | A strategy keeps running after the chat closes and after a restart, with no repeated orders |
| Autonomous execution | Order book fills, fees, risk limits, settlement | Every fill can be traced to a quote, a rule, and a spec version |
| Conversational management | Status, edit, pause, resume | "Cut size in half and pause if I lose $50 in a day" makes a new version that needs approval |

## Order of work

1. **Lakers price strategy, end to end.** Chat, spec, backtest, approval, worker, pause, edit.
2. **Momentum scan.** Price change over a time window, across every open NBA market.
3. **Edits through chat.** Liquidity filter, half size, daily loss stop.
4. **Daily NFL scan.** A schedule, a price band, a daily exposure cap.
5. **Halftime strategy.** Live scores matched to contracts, plus the pre-game price.
6. **Demo.** A small web chat with positions and a log, and a recorded run.

## Rules the engine follows

- Buy at the ask and sell at the bid. Never fill at the midpoint or the last trade.
- Live fills walk the visible order book, so a large order can fill partly or not at all.
- Backtests act on one minute's quote and fill on the next one.
- Fees use Kalshi's quadratic taker formula.
- A pause stops new entries. Open positions still follow their exits.
- An order and its position are saved in one transaction with a fixed order id, so a restart can't repeat it.
- An edit creates a new version. The old version keeps running until the new one is approved.

## Known limits

- Kalshi's history has minute quotes but no depth, so backtests assume the order fits at the quoted price.
- A handful of settled games shows whether the logic works. It does not show whether the idea makes money.
- Quotes are polled over REST. A websocket feed is a later step.

## Open questions for Kosmos

1. When is this due, and is a live demo or a repo preferred?
2. Is Kalshi enough for the first version, or is Polymarket needed too?
3. Standalone, or built to fit into Kosmos Zero? Any preferred stack?
4. Is there a live score feed to use?

Defaults until answered: Kalshi only, standalone, Python, simulated orders.
