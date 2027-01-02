# Where the numbers come from

Every numeric constant in the code has a row here, and a test checks that. The kinds are:

- **Doc**: stated in the source's documentation.
- **Measured**: seen by running it, with the date.
- **Choice**: our own judgement. It can be changed without breaking a fact.
- **Unconfirmed**: believed, but the primary source has not been read.

## Venues

| Constant | Value | Kind | Basis |
|---|---|---|---|
| `kalshi.TAKER_RATE` | 0.07 | Measured | Three fills on Kalshi's demo exchange on 2026-12-29 were charged exactly this rate, rounded up to $0.0001. They were in an unemployment market. Kalshi's API gives the NBA and NFL the same fee type with a multiplier of 1, but no game market has been filled yet |
| `kalshi.FEE_UNIT` | $0.0001 | Doc | [Fee rounding](https://docs.kalshi.com/getting_started/fee_rounding), direct members |
| `kalshi.MAX_PERIODS` | 5,000 | Doc | Candlesticks: a longer span is rejected with a 400 |
| `kalshi.PAGE` | 1,000 | Measured | Accepted and paged correctly, 2026-12-29 |
| `kalshi.PER_SECOND` | 4 | Measured | History requests without a login, 2027-01-01: 79 in 20 s at 4 a second and none refused. At 5 a second the first refusal came after 10 s, at 6 after 4 to 6 s. Kalshi refills a budget steadily and lets short bursts through ([rate limits](https://docs.kalshi.com/getting_started/rate_limits)), but publishes no number for calls without a login. All processes on a machine share this pace |
| `pace.STALE` | 120 s | Choice | Longer than any real wait: 30 s from `Retry-After`, plus the queue. Anything further ahead is left from before a reboot |
| `polymarket.PAGE` | 100 | Measured | 200 asked for, 100 returned, 2026-12-29 |
| `polymarket.MAX_SPAN` | 15 days | Doc | [Price history](https://docs.polymarket.com/api-reference/data-api/overview) |
| `polymarket.FEE_UNIT` | $0.00001 | Doc | [Fees](https://docs.polymarket.com/trading/fees). The rate itself is read from each market |
| `polymarket.HALF_SPREAD` | $0.005 | Choice | History has no spread. One cent in total is the tightest quote on a one-cent grid, so this flatters the result |
| `polymarket.CENT` | $0.01 | Choice | Assumed quotes are rounded away from the middle to a whole cent |
| Polymarket pace | 10 a second | Doc | Published limits are 400, 150 and 20 a second ([rate limits](https://docs.polymarket.com/api-reference/rate-limits)) |
| `espn.KEEP_LIVE` | 15 s | Choice | Halftime lasts well over ten minutes, so 15 seconds late is fine |
| `espn.KEEP_IDLE` | 5 min | Choice | Start times rarely move |
| `espn.KEEP_FINAL` | 1 h | Choice | Finished games don't change |
| `espn.KEEP_FAILED` | 30 s | Choice | Don't keep asking a feed that is down |
| `server.LOOK_EVERY` | 5 s | Choice | As often as the worker looks at prices, so a dead worker costs about one or two passes |
| `server.SHORTEST_PASSWORD` | 16 characters | Choice | There is no limit on wrong tries, so the password has to be too long to guess |
| `http.LONGEST_WAIT` | 8 s | Choice | Doubling stops here |
| Retries | 8 tries, doubling from 0.5 s | Measured | 5 tries gave up after 7 seconds when four backtests and two workers ran at once, 2026-12-29. 8 tries wait up to 31 seconds. Backing off is [AWS's advice](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/). There is no jitter, because at most three processes ask: the page, the terminal chat and the worker. `Retry-After` is followed, up to 30 s. Only reads are retried |
| `history_cache.FORMAT` | 1 | Choice | Raise it when the cached format or the cleaning rule changes |

## Engine

| Constant | Value | Kind | Basis |
|---|---|---|---|
| `engine.KEEP_MIDS` | 4 h 2 min | Choice | The longest price-change window the spec allows is 240 minutes |
| `engine.WINDOW_SLACK` | 90 s | Choice | A minute bar can be up to a minute off. More would let a gap in the data pass as a move |
| `calendar.SCAN_WINDOW` | 30 min | Choice | Later than that, "every morning" is no longer what the user asked for |
| `snapshots.PREGAME_LOOKBACK` | 6 h | Choice | Kalshi leaves out minutes without a change, so look back for the last one |
| `snapshots.RETRY_PREGAME` | 5 min | Choice | Don't ask every 5 seconds for history that isn't there |
| `backtest.DEEP` | 1,000,000 | Choice | History has no depth. Every backtest says that it assumes the order fits |
| `backtest.FILL_WITHIN` | 5 min | Choice | Equal to Polymarket's older bar size. A quote from later than that says nothing about the fill |
| `backtest.CARRY` | 1 h | Choice | How old a quote may be when a scan is due |
| `service.GAMES_ONE_TEAM` | 7 | Choice | About two weeks of one NBA team |
| `service.GAMES_LEAGUE` | 16 | Choice | About one NFL week |
| `service.MAX_FIXES` | 2 | Choice | A limit that two changes can't fix needs the user |
| `drafting.REMEMBER` | 12 turns | Choice | Keeps the prompt short. The current spec is always included |
| `service.CHART_BEFORE` | 30 min | Choice | Enough of the price before and after a trade to see why it happened |
| `service.LOG_DEPTH` | 2,000 events | Choice | One strategy logged 32 held-back markets in one pass on 2026-12-30. This leaves room for many such passes in the 50 lines the page shows |
| `journal.NAMED` | 3 | Choice | Enough to recognise the games without filling the terminal |
| `service.CHART_MAX` | 3 days | Choice | A game market rarely moves much earlier than that |
| `board.KEEP` | 15 s | Choice | The same pace as the score feed during games |
| `board.MAX_GAMES` | 10 per league | Choice | One night of the NBA, or most of an NFL week |
| Page refresh | every 5 s | Choice | The worker makes one pass in that time |
| Worker pass | every 5 s | Choice | Fast enough for minute-scale rules, and far under both venues' limits |

## Orders on an exchange

| Constant | Value | Kind | Basis |
|---|---|---|---|
| `desk.READ_LAG` | 10 s | Measured | Kalshi's order reads run behind its writes. A new order can briefly be missing or show too few fills |
| `worker.ABSENT` | 5 min | Choice | Long enough that a slow pass is not reported, short enough to notice a closed laptop |
| `bootstrap.WORKER_TIMEOUT` | 5 s | Choice | One pass. The next one starts anyway, and a held position should not wait for a dead server |
| `bootstrap.WORKER_TRIES` | 3 | Choice | Enough for one rate limit answer. Eight tries took up to 111 s |
| `daemon.PATIENCE` | 30 s | Choice | Covers the slowest pass above, so a stopped worker is gone before a new one starts |
| `desk.RETRY` | 60 s | Choice | A refusal such as a region rule does not pass in seconds. A dropped connection may |
| `desk.GIVE_UP` | 2 min | Choice | Far longer than the lag above. A ticket the exchange still does not list was never received |
| `kalshi_orders.LOOK_BACK` | 60 s | Choice | Kalshi refuses a signature more than 30 s off its clock, so 60 s covers both directions |
| Request timeout | 10 s | Choice | After that the outcome counts as unknown and is looked up |
| Order type | `fill_or_kill` to buy, `immediate_or_cancel` with `reduce_only` to sell | [Kalshi, create order](https://docs.kalshi.com/api-reference/orders/create-order-v2) | A buy is all or nothing, so nothing is left resting. A sell takes what is there and can't open a new position |
| Demo limits | $100 per order, $1,000 per day | Choice | Mock funds. The example strategies fit |
| Live limits | none by default | Choice | The user types both numbers, and they run out after 12 hours unless told otherwise |
