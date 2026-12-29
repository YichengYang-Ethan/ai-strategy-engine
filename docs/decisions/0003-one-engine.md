# 0003 One engine for backtest and live

**Choice.** `Engine.step` runs preview, backtest and live. A backtest decides on one bar and fills on the next one.

**Why.** Two implementations drift apart, and then a backtest tests something that never runs. Filling on the next bar stops a rule from trading at the price that triggered it.

**Checked.** After the split into layers, the old and new code gave the same 18 momentum trades on the same 10 NBA games. Total P&L moved from -$91.76 to -$91.62, which is the fee rounding fix in [0005](0005-money-and-fills.md).

**Cost.** Everything a rule needs has to exist in history too. Where it doesn't, such as 24h volume, the result says so.
