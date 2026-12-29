# 0002 The model writes a typed spec, not code

**Choice.** The model returns JSON that matches `StrategySpec`. The schema and extra checks accept or reject it. Errors go back to the model, three tries at most.

**Why.**

- The user can read all of a spec before approving it. Two versions can be compared, and a backtest can replay it.
- [Kosmos Strategies](https://www.kosmos.fyi/docs/agents/strategies-and-alerts) have the same shape: Target, Condition, Action and Timing, drafted first and activated after.
- [Structured Outputs](https://platform.openai.com/docs/guides/structured-outputs) needs every field to be `required`, which `strict_schema` arranges.
- `codex exec` runs [without a session, read-only, with an output schema](https://developers.openai.com/codex/noninteractive), so no API key is stored.

**Cost.** An idea outside the spec can't be expressed until a condition type is added. The agent has to say so.
