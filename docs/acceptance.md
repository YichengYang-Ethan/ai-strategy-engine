# The brief, part by part

Last run 2026-12-29 19:43 UTC with `make acceptance`: 47 of 47 checks passed.

It uses the real model, live Kalshi and Polymarket data, and the real server and worker, with simulated orders in a
throwaway folder. The two rules that need a game in progress also run through the live worker on recorded real games.

| Part | Check | Result | Evidence |
|---|---|---|---|
| 1 Price | Asks what is unclear | pass | ['The next game only or every Lakers game?'] |
| 1 Price | Strategy says what the user said | pass | [('price_level', 'below', 0.35)], $100, exits 0.6/0.2 |
| 1 Price | Finds the markets | pass | 3 contracts, such as ['KXNBAGAME-26DEC29HOULAL-LAL', 'KXNBAGAME-26DEC31LALNOP-LAL'] |
| 1 Price | Names its data sources | pass | Kalshi: open markets, quotes and order books; Kalshi: price history for the backtest |
| 1 Price | Tested on finished games | pass | 7 games, 5 trades, 2 winners, $+29.68 |
| 1 Price | Nothing runs before approval | pass | status is draft |
| 1 Price | Runs after approval | pass | status is active |
| 2 Momentum | Strategy says what the user said | pass | {'type': 'price_change', 'op': 'up_more_than', 'points': 0.1, 'window_minutes': 5}, $50, exit at +0.05 |
| 2 Momentum | Finds the markets | pass | 70 contracts, such as ['KXNBAGAME-26DEC29BKNPOR-BKN', 'KXNBAGAME-26DEC29BKNPOR-POR'] |
| 2 Momentum | Names its data sources | pass | Kalshi: open markets, quotes and order books; Kalshi: price history for the backtest |
| 2 Momentum | Tested on finished games | pass | 16 games, 28 trades, 24 winners, $-75.66 |
| 2 Momentum | Worker trades it on replayed real games | pass | 16 trades. First: midpoint moved +11.0 points in 5 min, then take profit: bid 0.89 is 5 points over entry |
| 3 Event | Strategy says what the user said | pass | [('pregame_price', 'above', 0.7)], losing at halftime, $25 |
| 3 Event | Finds the markets | pass | 70 contracts, such as ['KXNBAGAME-26DEC29CHIATL-ATL', 'KXNBAGAME-26DEC29CHIATL-CHI'] |
| 3 Event | Names its data sources | pass | Kalshi: open markets, quotes and order books; Kalshi: price history for the backtest; Kalshi: the price a minute before the start; ESPN: start times and halftime scores |
| 3 Event | Tested on finished games | pass | 16 games, 1 trades, 1 winners, $+14.56 |
| 3 Event | Worker trades it on replayed real games | pass | KXNBAGAME-26DEC27BKNNYK-NYK: pre-game price 0.785 above 0.70, losing by 4 at halftime, settled at 1 |
| 4 Recurring | Strategy says what the user said | pass | [('price_level', 'at_least', 0.2), ('price_level', 'at_most', 0.3)], daily at 09:00 New York, $20, $100 a day |
| 4 Recurring | Finds the markets | pass | 32 contracts, such as ['KXNFLGAME-26DEC31BALCIN-BAL', 'KXNFLGAME-26DEC31BALCIN-CIN'] |
| 4 Recurring | Names its data sources | pass | Kalshi: open markets, quotes and order books; Kalshi: price history for the backtest; ESPN: start times |
| 4 Recurring | Tested on finished games | pass | 16 games, 5 trades, 1 winners, $-36.54 |
| 4 Recurring | Worker scans each morning on replayed real games | pass | bought at 09:0x New York, per day: {'12-25': 79.45} |
| 5 Refinement | Changes the three things and nothing else | pass | $50 per position, 24h volume over 1000, pause at $50 |
| 5 Refinement | Old version runs until the edit is approved | pass | version 1 live, version 2 draft |
| 5 Refinement | Edit replaces it after approval | pass | version 2 live |
| Accounts | Lists games with prices from both venues | pass | 20 of 20 games |
| Accounts | Starts in the paper account | pass | paper |
| Accounts | Reads Kalshi's demo exchange | pass | 70 NBA contracts with an ask |
| Accounts | Demo refuses to start without a key | pass | it has no API key yet. In a terminal: uv run se --account demo add-key FILE |
| Accounts | Kalshi's demo exchange refuses an unknown key | pass | Kalshi account: HTTP 401 authentication error |
| Accounts | A script can't unlock real money | pass | This needs a person at a terminal. |
| Both venues | Same idea on Polymarket | pass | polymarket, LAL, [('price_level', 'below', 0.35)] |
| Both venues | Finds the markets | pass | 8 contracts, such as ['nba-hou-lal-2026-12-29#LAL', 'nba-lal-nop-2026-12-31#LAL'] |
| Both venues | Names its data sources | pass | Polymarket: open markets, quotes and order books; Polymarket: price history for the backtest |
| Both venues | Tested on finished games | pass | 7 games, 5 trades, 3 winners, $+330.89 |
| Deployment | Killed and restarted without a second order | pass | 1 position after SIGKILL and restart |
| Execution | Worker buys on live prices within the budget | pass | 38 KXNBAGAME-26DEC29HOULAL-LAL at 0.5, cost $19.66 |
| Generation | Asks about a contradiction instead of guessing | pass | ['Did you mean to take profit at 55%, or set a stop loss below 40%?'] |
| Generation | Says so when an idea is not supported | pass | The engine can't track player injuries or use them as entry triggers. |
| Management | Reports performance in chat with the real numbers | pass | Your strategy is active and down $1.04. It bought 38 contracts on the Lakers beating Houston at $0.50 each, for a total cost of $19.66 including fees. The position is still open. Realized profit today is $0.00. |
| Management | Pauses in chat | pass | status is paused |
| Management | Resumes in chat | pass | status is active |
| Risk limits | Pauses at the daily loss limit and opens nothing after (set so that it binds) | pass | daily loss reached $24. 5 trades instead of 16 |
| Risk limits | Stops at the daily exposure cap (set to $40 so that it binds) | pass | spent {'12-25': 39.87, '12-26': 39.57}, ['KXNFLGAME-26DEC28NYGDET-NYG: daily exposure reached'] |
| Testing | Finds that a draft can't trade, fixes the limit, tests again (spreads widened on purpose) | pass | blocked by {'spread too wide': 1}. Limit 0.05 to 0.07, then 1 trade. The 5¢ spread limit blocked entry in one market. I raised it to 6¢ and left all other limits unchanged. The 6-cent spread limit blocked the only qualifying market. I raised it to 7 cents and left all other limits unchanged. |
| Testing | The fix is a draft that waits for approval | pass | version 3 is a draft |
| Testing | Leaves the limit alone when the user asked for it | pass | The spread exceeded your 5-cent limit in one market. I kept all limits unchanged because you explicitly requested that cutoff. |
