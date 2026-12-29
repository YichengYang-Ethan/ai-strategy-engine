.PHONY: check check-web fix live web api acceptance
check:  ## everything CI runs
	uv run ruff check src tests acceptance
	uv run ruff format --check src tests acceptance
	uv run mypy
	uv run lint-imports
	uv run pytest -q

fix:  ## apply formatting and safe lint fixes
	uv run ruff check --fix src tests acceptance
	uv run ruff format src tests acceptance

live:  ## check our reading of the real public APIs
	uv run pytest -q -m live

web/node_modules: web/package-lock.json
	cd web && npm ci && touch node_modules

web: web/node_modules  ## build the page that `se web` serves
	cd web && npm run build

check-web: web/node_modules
	cd web && npm run lint && npm test && npm run build

api:  ## regenerate the TypeScript types after a change to the API
	uv run python -m strategy_engine.interfaces.web.schema > web/openapi.json
	cd web && npm run types

acceptance:  ## run the brief against the real model, markets, server and worker
	uv run python acceptance/run.py
