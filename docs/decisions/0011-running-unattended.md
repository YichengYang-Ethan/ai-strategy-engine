# 0011 What it takes to run with nobody watching

An outside review on 2026-12-29 read the code with one question: what happens to open positions when something goes wrong at night? It reproduced eleven problems. Ten are fixed, each with a test. The eleventh is under "Not solved". This page keeps the choices behind the fixes.

**One worker per account, held by a lock.** The worker takes an `flock` for as long as it lives. The system releases it however the process ends, so a stale file can't block a restart. A process id alone left a gap in which two workers could start. As a second guard, the database refuses a ticket if the strategy already has an order out in that market, or wants to buy what it already holds. The refused side sends nothing.

**One loop per venue.** Each venue gets its own thread, connections and heartbeat. When both shared a loop, a venue that stopped answering delayed the other one's exits by minutes. The page shows the older of the two heartbeats, and a pass that failed doesn't count as one.

**Exits before entries, and failures stay small.** In a pass every held market is handled before any new entry. A held market that can't be read is skipped and the user is told once. The others go on.

**A position remembers its venue and league.** They used to come from the current version of the strategy, so moving a strategy to another venue left its old position without exits.

**Take profit has a floor, a stop doesn't.** A take profit sells at its target or better, and keeps what the book can't take. A stop or a time limit sells at any bid, because its job is to get out. On a thin book a stop can therefore fill far below its level.

**One place counts what is at stake.** `application/exposure.py` adds positions and unanswered buys. Every limit reads from there.

**An unknown loss blocks entries, and doesn't pause.** If a held market has no price and the worst case would pass the daily loss limit, new entries wait. Pausing needs a loss that is known.

**A gap is reported.** After five minutes without a pass, each active strategy's log says how long nothing was checked.

**Cost.** Two threads write to one SQLite file. Writes are short and wait for each other, which is fine at one pass every five seconds. A server with many users needs another store.

**Not solved here.** The worker is a process on one machine. A closed laptop pauses it, and after a reboot it has to be started again. On a server both are solved ([0016](0016-one-container.md)). A restart also clears the recent prices, so a momentum rule sees nothing until its window has filled again.

**One request pace per machine, added 2027-01-01.** A venue counts requests per address, but each process kept its own pace. With the page, a test and the worker running together Kalshi refused some requests, and the worker went up to 19 seconds without prices. Now they take turns through one small locked file, and a refusal holds everybody.

That alone wasn't enough, because the pace itself was too fast. Six requests a second passed in short backtests and was refused in long ones. Four is the fastest that held for 20 seconds, so a long backtest now takes about half as long again, and the worker was not refused once during a full acceptance run beside it.
