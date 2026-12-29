# 0008 Checks that run on every change

**Choice.** `make check` runs ruff, mypy in strict mode, import-linter and the tests. CI runs the same command with the locked dependencies.

**Why.**

- A syntax error in the output layer once passed 95 tests, because none of them loaded that file. mypy and ruff caught it. [`--strict`](https://mypy.readthedocs.io/en/stable/command_line.html) covers the whole package.
- Tests use fake transports, so they don't depend on a venue being up. `make live` checks the real APIs and stays out of CI for that reason.
- `tests/test_basis.py` fails when a numeric constant has no entry in [basis.md](../basis.md).
- CI follows [uv's guide](https://docs.astral.sh/uv/guides/integration/github/), with actions pinned to a commit.
- Small changes with their tests: [Google's review guide](https://google.github.io/eng-practices/review/developer/small-cls.html).

**Cost.** Strict types need some extra annotations around JSON.
