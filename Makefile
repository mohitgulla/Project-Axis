.PHONY: setup check
setup:
	git config core.hooksPath .githooks
	uv sync
check:
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest -q
	python3 scripts/check_private.py --all
