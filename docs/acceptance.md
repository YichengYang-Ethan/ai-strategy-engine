# The brief, part by part

Last run 2027-01-01 22:24 UTC with `make acceptance`: 48 of 48 checks passed.

It uses the real model, live Kalshi and Polymarket data, and the real server and worker, with simulated orders in a
throwaway folder. The two rules that need a game in progress also run through the live worker on recorded real games.

| Part | Check | Result | Evidence |
|---|---|---|---|
| 1 Price | Asks what is unclear | pass | ['Should this apply to the next Lakers game only or every Lakers game?'] |
| 1 Price | Strategy says what the user said | pass | [('price_level', 'below', 0.35)], $100, exits 0.6/0.2 |
| 1 Price | Finds the markets | pass | 2 contracts, such as ['KXNBAGAME-27JAN02LALCHI-LAL', 'KXNBAGAME-27JAN03LALTOR-LAL'] |
| 1 Price | Names its data sources | pass | Kalshi: open markets, quotes and order books; Kalshi: price history for the backtest |
| 1 Price | Tested on finished games | pass | 7 games, 4 trades, 1 winners, $-39.95 |
| 1 Price | Saying yes to a draft does not make another version | pass | version 1, then 1 |
| 1 Price | Nothing runs before approval | pass | status is draft |
| 1 Price | Runs after approval | pass | status is active |
| 2 Momentum | Strategy says what the user said | pass | {'type': 'price_change', 'op': 'up_more_than', 'points': 0.1, 'window_minutes': 5}, $50, exit at +0.05 |
| 2 Momentum | Finds the markets | pass | 68 contracts, such as ['KXNBAGAME-27JAN01BOSUTA-BOS', 'KXNBAGAME-27JAN01BOSUTA-UTA'] |
| 2 Momentum | Names its data sources | pass | Kalshi: open markets, quotes and order books; Kalshi: price history for the backtest |
| 2 Momentum | Tested on finished games | pass | 16 games, 22 trades, 15 winners, $-286.92 |
| 2 Momentum | Worker trades it on replayed real games | pass | 12 trades. First: midpoint moved +11.0 points in 5 min, then settled at 0 |
| 3 Event | Strategy says what the user said | pass | [('pregame_price', 'above', 0.7)], losing at halftime, $25 |
| 3 Event | Finds the markets | pass | 68 contracts, such as ['KXNBAGAME-27JAN01SASWAS-SAS', 'KXNBAGAME-27JAN01SASWAS-WAS'] |
| 3 Event | Names its data sources | pass | Kalshi: open markets, quotes and order books; Kalshi: price history for the backtest; Kalshi: the price a minute before the start; ESPN: start times and halftime scores |
| 3 Event | Tested on finished games | pass | 16 games, 2 trades, 2 winners, $+21.65 |
| 3 Event | Worker trades it on replayed real games | pass | KXNBAGAME-26DEC30NOPDET-DET: pre-game price 0.795 above 0.70, losing by 3 at halftime, settled at 1; KXNBAGAME-26DEC31SASCHA-SAS: pre-game price 0.765 above 0.70, losing by 3 at halftime, settled at 1 |
| 4 Recurring | Strategy says what the user said | pass | [('price_level', 'at_least', 0.2), ('price_level', 'at_most', 0.3)], daily at 09:00 New York, $20, $100 a day |
| 4 Recurring | Finds the markets | pass | 30 contracts, such as ['KXNFLGAME-27JAN02WASJAC-JAC', 'KXNFLGAME-27JAN02WASJAC-WAS'] |
| 4 Recurring | Names its data sources | pass | Kalshi: open markets, quotes and order books; Kalshi: price history for the backtest; ESPN: start times |
| 4 Recurring | Tested on finished games | pass | 16 games, 5 trades, 1 winners, $-36.68 |
| 4 Recurring | Worker scans each morning on replayed real games | pass | bought at 09:0x New York, per day: {'12-25': 99.45} |
| 5 Refinement | Changes the three things and nothing else | pass | $50 per position, 24h volume over 1000, pause at $50 |
| 5 Refinement | Old version runs until the edit is approved | pass | version 1 live, version 2 draft |
| 5 Refinement | Edit replaces it after approval | pass | version 2 live |
| Accounts | Lists games with prices from both venues | pass | 20 of 20 games |
| Accounts | Starts in the paper account | pass | paper |
| Accounts | Reads Kalshi's demo exchange | pass | 64 NBA contracts with an ask |
| Accounts | Demo refuses to start without a key | pass | it has no API key yet. In a terminal: uv run se --account demo add-key FILE |
| Accounts | Kalshi's demo exchange refuses an unknown key | pass | Kalshi account: HTTP 401 authentication error |
| Accounts | A script can't unlock real money | pass | This needs a person at a terminal. |
| Both venues | Same idea on Polymarket | pass | polymarket, LAL, [('price_level', 'below', 0.35)] |
| Both venues | Finds the markets | pass | 8 contracts, such as ['nba-lal-chi-2027-01-02#LAL', 'nba-lal-tor-2027-01-03#LAL'] |
| Both venues | Names its data sources | pass | Polymarket: open markets, quotes and order books; Polymarket: price history for the backtest |
| Both venues | Tested on finished games | pass | 7 games, 4 trades, 2 winners, $+239.82 |
| Deployment | Killed and restarted without a second order | pass | 1 position after SIGKILL and restart |
| Execution | Worker buys on live prices within the budget | pass | 25 KXNBAGAME-27JAN02LALCHI-LAL at 0.76, cost $19.32 |
| Generation | Says so when an idea is not supported | pass | The engine can't track player injuries or use injury news to trigger a Lakers purchase. |
| Generation | Asks about a contradiction instead of guessing | pass | ['Did you mean to take profit at 55%, or set a stop loss below 40%? If so, at what price?'] |
| Management | Reports performance in chat with the real numbers | pass | Your strategy is active and down $0.82 overall.  It bought 25 contracts on the Lakers beating the Bulls at 76¢ each, below your 95¢ threshold.  Total cost was $19.32, including $0.32 in fees. The position is still open, with an unrealized loss of $0.82. Realized P&L today is $0.00. |
| Management | Pauses in chat | pass | status is paused |
| Management | Resumes in chat | pass | status is active |
| Risk limits | Pauses at the daily loss limit and opens nothing after (set so that it binds) | pass | daily loss reached $139. 6 trades instead of 12 |
| Risk limits | Stops at the daily exposure cap (set to $40 so that it binds) | pass | spent {'12-25': 39.87, '12-26': 39.57, '12-27': 20.0}, ['KXNFLGAME-26DEC28NYGDET-NYG: daily exposure reached'] |
| Testing | Finds that a draft can't trade, fixes the limit, tests again (spreads widened on purpose) | pass | blocked by {'spread too wide': 2}. Limit 0.05 to 0.07, then 2 trade. The 5-cent spread limit blocked entries in two markets. I raised it to 6 cents and kept all other limits unchanged. The spread exceeded the 6¢ limit in two markets. I raised the limit to 7¢ and left all other settings unchanged. |
| Testing | The fix is a draft that waits for approval | pass | version 3 is a draft |
| Testing | Leaves the limit alone when the user asked for it | pass | The spread exceeded 5 cents in two markets. I kept your requested 5-cent limit unchanged. |
