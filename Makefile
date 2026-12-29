.PHONY: check fix live
check:  ## everything CI runs
	uv run ruff check src tests
	uv run ruff format --check src tests
	uv run mypy
	uv run lint-imports
	uv run pytest -q

fix:  ## apply formatting and safe lint fixes
	uv run ruff check --fix src tests
	uv run ruff format src tests

live:  ## check our reading of the real public APIs
	uv run pytest -q -m live
