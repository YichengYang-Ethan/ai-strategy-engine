# 0014 A move needs two real prices

**The problem.** On 2027-01-01 the momentum strategy bought Detroit for a game four days away, because the "midpoint moved +21.0 points in 5 min". Nothing had moved. The market had opened five minutes earlier. Bids were still arriving, so the midpoint climbed from about 50 to 70.5 cents while the ask stayed at 71.

**The choice.** The earlier price counts only if its spread was within the strategy's own `max_spread`. The current quote already had to pass that limit. So both ends of a move are prices the strategy would accept as real. No new constant is needed.

**What it changed.** Momentum on the same 16 finished games, before and after: -$286.92 and -$285.90 on Kalshi, -$247.38 both times on Polymarket.

**Why the tests missed it.** The 500 random strategies copied the same reading of "moved", so both agreed. A live trade showed it. The case is now in `tests/test_engine.py`.
