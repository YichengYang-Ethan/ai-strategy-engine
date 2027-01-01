# 0013 Checking that words become the right rules

**The problem.** A strategy that runs perfectly is still wrong if it isn't what the user asked for. A handful of prompts tried by hand doesn't show how often that happens.

**Two checks, one for each step.**

1. **Words to rules.** `acceptance/phrases.py` holds phrases with the exact strategy each one has to become. `make language` sends them to the real model and compares every field of the strategy except its name. A missing limit fails, and so does one the user never asked for. Results are in [language.md](../language.md).
2. **Rules to trades.** `tests/test_invariants.py` runs 500 random strategies on random prices. A second reading of the rules, which shares no rule code with the engine, checks every entry, exit, limit and skipped entry. Seven bugs were planted to test the test. It caught six, and all seven once the fake order book had a second price level.

**What the phrases showed.**

- "Buy the underdog before the game" was read as a condition on the earlier price, so it bought after the start. The agent now separates when to buy from what the price was.
- Two common requests had no rule at all: a stop counted from the entry price, and trading only while the game is played. They are now `stop_loss_points` and `only_after_start`. Strategies stored before this have neither.
- "Sell when I'm up 20%" can mean 20 points or 20 percent of the money. The agent asks.

**A stop is not a guaranteed price.** On 16 finished Kalshi games on 2027-01-01, a five point stop was hit 17 times. The loss was 5.9 to 10.2 cents a contract with fees, because the price can jump past the stop.

**Limits of the check.** One person wrote both the phrases and the answers, and the same phrases were used to improve the prompt. The score says that known wordings work. It is not an estimate for what strangers will type.
