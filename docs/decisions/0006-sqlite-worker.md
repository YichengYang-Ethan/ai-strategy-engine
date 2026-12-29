# 0006 A worker process that can be killed, with state in SQLite

**Choice.** The worker is its own process and polls every 5 seconds. State is in one SQLite file in WAL mode. The schema version is in `PRAGMA user_version`.

**Why.**

- A strategy has to outlive the chat window.
- [In WAL mode](https://www.sqlite.org/wal.html) readers don't block the writer, so chat can show status while the worker trades.
- There is one way to start, whether the last stop was clean or not. NautilusTrader calls this [crash-only design](https://nautilustrader.io/docs/latest/concepts/architecture).
- Kosmos: "Uncertain orders are checked, never resent" ([docs](https://www.kosmos.fyi/docs/agents/trading-permissions)). Here a unique index allows one open position per strategy and market, so a repeat is refused by the database.
- Settings come from [environment variables](https://12factor.net/config). Today that is only `SE_HOME`.

**Checked on 2026-12-29.** Four strategies on both venues, worker killed with SIGKILL and started again. Eight positions afterwards, each bought once.

**Cost.** WAL needs every process on the same computer, and there is one writer at a time. Several users or servers would need Postgres behind the same `StrategyStore` port.
