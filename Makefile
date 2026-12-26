.PHONY: setup check check-python check-web web
setup: web/node_modules
	git config core.hooksPath .githooks
	uv sync
	cd web && npm run browser

check: check-python check-web
	python3 scripts/check_private.py --all

check-python:
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest -q

# Lint, unit tests, then browser tests against the built app and made-up data.
check-web: web
	cd web && npm run lint && npm test && npm run e2e

# Type check and build the app into web/dist, which `python -m axis.tower` serves.
web: web/node_modules
	cd web && npm run build

web/node_modules: web/package-lock.json
	cd web && npm ci --no-audit --no-fund
	touch $@
