# 0007 How Polymarket's price history is cleaned

**Choice.** History is a single price a minute. Assume half a cent on either side of it, and drop prices that come from an empty book.

**Why.**

- Polymarket [clears the book when a game starts](https://docs.polymarket.com/concepts/markets-events), and its markets carry `clearBookOnStart: true`. For that minute the midpoint counts the missing side as 0 or 1. BKN at NYK on 2026-12-27 went 0.785, 0.395, 0.785. Read as a price, it made the pre-game price 0.395, and the halftime rule missed a trade that Kalshi's history shows.
- A new market shows 0.50 until somebody quotes it. The first quote then looks like a jump of up to 30 points.
- One-minute prices are kept for [at least 7 days and five-minute ones for at least 60](https://docs.polymarket.com/api-reference/data-api/overview), so older games use five-minute prices.

**The rule.** Drop a price if it is within 2 cents of half the previous one, or of halfway between the previous one and 1, and the next price is back within 3 cents of the previous one. Drop everything before the first price more than a cent away from 0.50.

**What is left.** A thin book can still look like a jump, because history doesn't show the spread. Live trading is protected by the spread limit. A backtest isn't, so the result says that price-change rules are not reliable on Polymarket's history. Five-minute prices also miss short dips: on 2026-12-19 the Lakers' bid touched 0.19 on Kalshi, while the lowest one here was 0.22.
