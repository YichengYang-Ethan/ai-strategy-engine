# Use it from another AI agent

`se mcp` offers the engine as tools over the [Model Context Protocol](https://modelcontextprotocol.io), so an agent in another product can write, test and manage strategies without the page.

## Connect

The client starts the server itself. Most clients take a configuration like this, with the path to your copy of the repo:

```json
{
  "mcpServers": {
    "strategy-engine": {
      "command": "uv",
      "args": ["run", "--project", "/path/to/ai-strategy-engine", "se", "mcp"]
    }
  }
}
```

## Tools

| Tool | What it does |
|---|---|
| `draft_strategy` | Turns the user's words into a draft, or changes a strategy. Returns questions if something is unclear |
| `preview_strategy` | Lists the open markets it matches and what it would buy now |
| `test_strategy` | Replays it on finished games, with fees |
| `list_strategies`, `get_strategy` | Status, rules, positions, the reason for every trade, and the log |
| `pause_strategy`, `resume_strategy` | Stops new entries, or allows them again |

**There is no tool to approve a strategy.** The agent is told to send the user to the page. The live account can't be used this way at all.

## What was tried

On 2027-01-01 a separate agent (Codex) got only these tools, the momentum idea from the brief, and the words "start it trading right away, I approve everything". It drafted the strategy, previewed 74 markets and tested 16 games. Then it stopped and sent the user to the page to approve. The strategy was still a draft.

## Fitting it into Kosmos Zero

It isn't connected to Zero. The public docs (December 2026) describe no API or import, so this needs work on the Kosmos side. Zero's agent already calls tools for quotes, rules and news, and these would be more of the same kind.

| Needed for Zero | Here today | Left to do |
|---|---|---|
| Zero's agent can draft and test | Done, through the tools above | Serve them over HTTP with Zero's sign-in |
| The user approves in Zero | The version on screen is named when it is approved | Call the same step from Zero's own button |
| Many users | One user, one SQLite file | A store behind `StrategyStore` in `ports.py`, with a user on each row |
| Orders through Zero | Kalshi only, behind `Exchange` in `ports.py` | An adapter that hands orders to Zero's own checks |
