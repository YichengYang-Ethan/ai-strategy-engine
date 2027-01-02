.PHONY: start check check-web check-image fix live web api acceptance language
start:  ## set everything up and open the page. Needs uv, Node and the Codex CLI
	@for x in uv npm codex; do command -v $$x >/dev/null || { echo "Missing: $$x. See Try it in README.md"; exit 1; }; done
	@codex login status >/dev/null 2>&1 || { echo "Sign in first: codex login"; exit 1; }
	uv sync --quiet
	$(MAKE) web
	uv run se web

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

language:  ## compare what the real model makes of a few hundred phrases with the right answers
	uv run python acceptance/language.py

check-image:  ## build the image, run it, and check that it survives a crash and a restart. Needs Docker
	./scripts/check-image.sh
