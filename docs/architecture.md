# Architecture

## Layers

```
interfaces    web page and API, tools for other agents, command line, rendering, worker process, wiring (bootstrap.py)
    |
adapters      Kalshi, Polymarket, ESPN, Codex, SQLite       application   chat, preview, backtest, engine, order desk, worker
    |                                                           |
    +------------------------- ports.py ------------------------+
                                  |
domain        strategy spec, rules, fills, fees, markets, games. No I/O and no clock
```

Imports only point down. Adapters and application can't import each other. `make check` fails if one does ([0001](decisions/0001-layers.md)).

| Question | Where to look |
|---|---|
| What can a strategy say? | `domain/strategy.py` |
| When does it buy or sell? | `domain/rules.py`, then `application/engine.py` for limits and order |
| What would an order fill at? | `domain/fills.py`, `domain/fees.py` |
| Where does an order go? | `application/desk.py`. `PaperDesk` records the fill, `ExchangeDesk` sends it |
| What exactly is sent to Kalshi? | `adapters/kalshi_orders.py`, and nowhere else |
| How much does a strategy have at stake? | `application/exposure.py` |
| How much may an account spend? | `Permit` in `domain/account.py` |
| What does the app need from a venue? | `MarketData` in `ports.py` |
| How is a Polymarket field read? | `adapters/polymarket.py`, and nowhere else |
| What is stored? | `domain/records.py` for the shape, `adapters/sqlite_store.py` for the tables |
| What does the page receive? | `interfaces/web/views.py`. The TypeScript types come from it |
| What runs on a server? | `interfaces/server.py`, and the `Dockerfile` |
| What can another agent do? | `interfaces/agent_tools.py` |
| Which classes are really used? | `interfaces/bootstrap.py` |

## One message, start to finish

1. `web/app.py` or `cli.py` passes the text to `Service.chat`.
2. `drafting` asks the model for a `StrategySpec`, checks it, and sends any error back, up to three tries.
3. The spec is saved as a draft version. Nothing runs yet.
4. The page asks for a preview and a test right away. Both run the draft through `Engine` with a throwaway store. `Service.improve` changes a limit the user never gave if it kept the rule from trading, saves that as a new draft, and tests again, at most twice.
5. The user presses Activate, or types `/activate`. The model has no way to trigger it.
6. The worker reads active strategies from SQLite. Each venue has its own loop. Every 5 seconds it takes one snapshot per league and gives each quote to `Engine.step`, held markets first.

`Engine.step` does the same thing in steps 4 and 6. Only the source of quotes and books differs.

The engine works out a fill from the order book and hands it to a desk. On paper that fill is the result. On an exchange it is the plan, and the position is what the exchange reports back ([0010](decisions/0010-accounts-and-orders.md)).

## Rules that must stay true

- Orders leave the program in one place, `ExchangeDesk`, and never without a permit. Paper has no exchange at all.
- Only a person can approve a strategy. Neither our model nor another agent has a way to do it.
- Only a person at a terminal can unlock real money. The page and the chat can only lock it.
- An order is sent once. If the answer is unclear it is looked up, and nothing else happens in that market until it is known.
- A missing price, volume, score or start time means "don't act". It is never read as zero.
- An order and its position are written in one transaction, and one strategy can hold a market once at a time.
- Killing the worker at any moment loses no order and no position. It does lose the recent prices, so a momentum rule waits until its window has filled again.
- An account has one worker at a time ([0011](decisions/0011-running-unattended.md)).
- A position keeps the venue and league it was opened in.
- A position keeps the exits of the version it was opened under.
- Activating names the version on screen, and fails if a newer draft exists.
- One venue failing, or one market that can't be read, doesn't stop the other exits.

Each has a test. Where the numbers come from is in [basis.md](basis.md).
