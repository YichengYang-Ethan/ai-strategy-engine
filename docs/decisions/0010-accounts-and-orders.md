# 0010 Three accounts, one engine, and an order that is sent once

**Choice.** A strategy runs in a paper, demo or live account. The engine is the same in all three. It passes each planned fill to a desk: `PaperDesk` records it, `ExchangeDesk` sends it to Kalshi. Each account has its own folder, database, worker and page.

**Why separate accounts and not a switch.** A switch can be in the wrong position. With a database per account, mock and real positions can't be added together, and a worker started for one account has no way to reach another.

**How an order is sent.**

1. A ticket with its own id is saved.
2. It is sent once. A buy is [`fill_or_kill`](https://docs.kalshi.com/api-reference/orders/create-order-v2) at the worst price the plan needed, with the quantity cut so that even that price stays inside the budget. A sell is `immediate_or_cancel` with `reduce_only`, so it can't open a new position.
3. The position is written from what the exchange says it filled, and the ticket is removed in the same transaction.

A `201` means accepted, not filled. A timeout or a `5xx` means nobody knows, so the ticket stays and the order is looked up by its id. Kalshi's reads run behind its writes, so a missing order is only given up after two minutes. A crash between steps 1 and 3 ends in the same place. While a ticket is open the strategy does nothing else in that market.

**How real money is protected.**

- Live is locked by default. Unlocking asks a person at a terminal for a limit per order, a limit per day, and the words "real money".
- The permission runs out, 12 hours later unless told otherwise. It is a file that is read before every order, so removing it works at once.
- Selling is still allowed on a locked account, because it only reduces what is held.
- Activation is refused when the account could never fill the strategy.
- The private key must be readable by its owner only.
- The account check compares our positions with the exchange's and names any market where it holds less.

**Cost.** Exchange orders are all or nothing on the way in, so a thin book means no entry where paper would also have filled only in part. Polymarket orders are not built. Only paper works there.

**Not verified.** Nothing has been filled on Kalshi's demo or live exchange, because both need the owner's key. The adapter was written from Kalshi's documents and is tested against an exchange held in memory. Kalshi says that prices and behavior on demo [may differ from the real one](https://docs.kalshi.com/getting_started/demo_env), so a demo run proves the path and says nothing about profit.
