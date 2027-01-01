# 0015 Tools for other agents, without approval

**The choice.** `se mcp` exposes the same `Service` the page uses. MCP is an open protocol, so any agent that speaks it can connect. Inputs are plain words and ids, and the answers are the same views the page gets.

**Why the other agent sends words and not a strategy.** It could fill in the strategy itself, which saves one model call. But the prompt, the number check and the 324 test phrases all sit behind `draft_strategy`. Going around them would lose the part that has been checked.

**Why there is no tool to approve.** An agent can be wrong about what the user agreed to, and text it reads on the way can push it. So approval stays with a person on the page. `resume_strategy` only works on a version a person has already approved.

**Cost.** The MCP library brings in 15 packages. It is used in one file, `interfaces/agent_tools.py`.

**Not done.** It runs over standard input and output, for one user on one machine. A hosted version needs sign-in. [integration.md](../integration.md) lists what is left.
