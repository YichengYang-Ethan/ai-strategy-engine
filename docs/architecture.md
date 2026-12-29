# Architecture

## Layers

```
interfaces    web page and API, command line, rendering, worker process, wiring (bootstrap.py)
    |
adapters      Kalshi, Polymarket, ESPN, Codex, SQLite       application   chat, preview, backtest, engine, worker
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
| What does the app need from a venue? | `MarketData` in `ports.py` |
| How is a Polymarket field read? | `adapters/polymarket.py`, and nowhere else |
| What is stored? | `domain/records.py` for the shape, `adapters/sqlite_store.py` for the tables |
| What does the page receive? | `interfaces/web/views.py`. The TypeScript types come from it |
| Which classes are really used? | `interfaces/bootstrap.py` |

## One message, start to finish

1. `web/app.py` or `cli.py` passes the text to `Service.chat`.
2. `drafting` asks the model for a `StrategySpec`, checks it, and sends any error back, up to three tries.
3. The spec is saved as a draft version. Nothing runs yet.
4. The page asks for a preview and a test right away. Both run the draft through `Engine` with a throwaway store. `Service.improve` changes a limit the user never gave if it kept the rule from trading, saves that as a new draft, and tests again, at most twice.
5. The user presses Activate, or types `/activate`. The model has no way to trigger it.
6. The worker reads active strategies from SQLite. Every 5 seconds it takes one snapshot per venue and league and gives each quote to `Engine.step`.

`Engine.step` does the same thing in steps 4 and 6. Only the source of quotes and books differs.

## Rules that must stay true

- No code can place a real order. `MarketData` has no method for it.
- A missing price, volume, score or start time means "don't act". It is never read as zero.
- An order and its position are written in one transaction, and one strategy can hold a market once at a time.
- The worker keeps nothing it can't rebuild, so killing it at any moment is safe.
- A position keeps the exits of the version it was opened under.
- Activating names the version on screen, and fails if a newer draft exists.
- One venue failing doesn't stop exits on the other.

Each has a test. Where the numbers come from is in [basis.md](basis.md).
