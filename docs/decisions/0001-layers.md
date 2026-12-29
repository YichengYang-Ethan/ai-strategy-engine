# 0001 Layers, with imports checked by a tool

**Choice.** `interfaces` > `adapters | application` > `ports` > `domain`. import-linter enforces it.

**Why.** The first version was twelve flat files. The engine parsed Kalshi tickers and the Kalshi client knew about scores, so a second venue would have meant edits everywhere.

- [Ports and adapters](https://alistair.cockburn.us/hexagonal-architecture) exists so that an application can be driven by users, programs or tests alike, and be developed apart from its devices and databases. That is the need here: chat now, web later, tests always.
- [NautilusTrader](https://nautilustrader.io/docs/latest/concepts/architecture), an open-source trading engine, names the same pattern in its own design.
- [import-linter layers](https://import-linter.readthedocs.io/en/stable/contract_types/layers/) turns the picture into a check, including "these two layers are independent".
- The [src layout](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/) keeps tests from importing the working copy by accident.

**Cost.** More files, and a new field from a venue passes through `Market` or `Quote` before a rule can use it.
