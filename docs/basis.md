# Where the numbers come from

Every numeric constant in the code has a row here, and a test checks that. The kinds are:

- **Doc**: stated in the source's documentation.
- **Measured**: seen by running it, with the date.
- **Choice**: our own judgement. It can be changed without breaking a fact.
- **Unconfirmed**: believed, but the primary source has not been read.

## Venues

| Constant | Value | Kind | Basis |
|---|---|---|---|
| `kalshi.TAKER_RATE` | 0.07 | Unconfirmed | Kalshi's API says the fee type is quadratic and gives a multiplier of 1 for both leagues, but not the rate. Third-party guides agree on 0.07 ([one](https://www.oddsshopper.com/articles/prediction-markets/kalshi-fees), [two](https://www.botforkalshi.com/blog/kalshi-fees-explained.md)). The [official PDF](https://kalshi.com/docs/kalshi-fee-schedule.pdf) refused automated reading, so a person should check it |
| `kalshi.FEE_UNIT` | $0.0001 | Doc | [Fee rounding](https://docs.kalshi.com/getting_started/fee_rounding), direct members |
| `kalshi.MAX_PERIODS` | 5,000 | Doc | Candlesticks: a longer span is rejected with a 400 |
| `kalshi.PAGE` | 1,000 | Measured | Accepted and paged correctly, 2026-12-29 |
| Kalshi pace | 6 a second | Measured | The backtests of 2026-12-29 ran at this pace without failing. Limits without a login are not published |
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
| Page refresh | every 5 s | Choice | The worker makes one pass in that time |
| Worker pass | every 5 s | Choice | Fast enough for minute-scale rules, and far under both venues' limits |
