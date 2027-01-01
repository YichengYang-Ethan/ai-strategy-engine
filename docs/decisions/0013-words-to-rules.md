# 0013 Checking that words become the right rules

**The problem.** A strategy that runs perfectly is still wrong if it isn't what the user asked for. A handful of prompts tried by hand doesn't show how often that happens.

**Two checks, one for each step.**

1. **Words to rules.** `acceptance/phrases.py` holds phrases with the exact strategy each one has to become. `make language` sends them to the real model and compares every field of the strategy except its name. A missing limit fails, and so does one the user never asked for. Results are in [language.md](../language.md).
2. **Rules to trades.** `tests/test_invariants.py` runs 500 random strategies on random prices. A second reading of the rules, which shares no rule code with the engine, checks every entry, exit, limit and skipped entry. Seven bugs were planted to test the test. It caught six, and all seven once the fake order book had a second price level.

**What the phrases showed.**

- "Buy the underdog before the game" was read as a condition on the earlier price, so it bought after the start. The agent now separates when to buy from what the price was.
- Two common requests had no rule at all: a stop counted from the entry price, and trading only while the game is played. They are now `stop_loss_points` and `only_after_start`. Strategies stored before this have neither.
- "Sell when I'm up 20%" can mean 20 points or 20 percent of the money. The agent asks.

- The worst find was a single wrong number. "Cash out at 90" became a take profit of 0.99, while the message said 90¢. That was one answer in more than 600, so better wording can't rule it out. `application/numbers.py` now compares the numbers in a draft with the numbers the user typed. If one doesn't match, in either direction, the model has to check its answer once more. Corrupting one number at a time in 272 correct drafts, it noticed 1,374 of 1,402. It misses a number written as a word, and a wrong number that happens to appear elsewhere in the sentence. About one correct draft in five gets a second look it didn't need, which costs one more model call.

**A stop is not a guaranteed price.** On 16 finished Kalshi games on 2027-01-01, a five point stop was hit 17 times. The loss was 5.9 to 10.2 cents a contract with fees, because the price can jump past the stop.

**How the score moved.** The first 288 phrases gave 285 right. 36 harder ones were added, and with a new prompt 284 of 324 were right. 36 of those 40 misses were halftime strategies with a redundant "only after the start". After the last changes it was 324 of 324. One phrase was reworded along the way, because "once the game starts trading above 80 cents" can be read in two ways, and asking is accepted as an answer to it.

**Limits of the check.** One person wrote both the phrases and the answers, and the same phrases were used to improve the prompt. The score says that known wordings work. It is not an estimate for what strangers will type.
