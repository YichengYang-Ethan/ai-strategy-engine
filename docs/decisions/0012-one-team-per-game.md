# 0012 One team per game

**The problem.** A rule such as "buy any NBA team above 50%" can buy one team, watch the lead change, and buy the other team as well. Only one of them can win. In a backtest of that rule on 16 finished games on 2026-12-30, this happened in four games. Each of the four lost money as a pair, $237.08 in total.

**The choice.** A strategy can carry the limit `one_team_per_game`. While it holds a team, it doesn't buy the opponent. After the first position is closed, it may. A buy that the exchange hasn't answered yet counts as held. The agent sets the limit unless the user wants both sides. It is listed with the other limits, so the user sees it before approving.

**What is already approved stays as it was.** The limit is off when a stored strategy doesn't mention it. A new release must not change the rules somebody approved.

**What it changed.** Eight backtests, same games, with the limit off and then on, on 2026-12-30. Only momentum over the whole league moved: from -$144.74 to -$140.74 on Kalshi, and from -$239.92 to -$203.58 on Polymarket. This is far too little data to call it an improvement. The reason for the limit is that a held pair can't win, not these numbers.

**Not covered.** Two strategies can still hold the two teams of one game. Each strategy is approved and measured by itself.
