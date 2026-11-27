.PHONY: lint format typecheck test check pre-commit docs docs-serve

lint:
	uv run --locked ruff check bbcodex/ tests/

format:
	uv run --locked ruff format bbcodex/ tests/

typecheck:
	uv run --locked --extra cli ty check bbcodex/ tests/

test:
	uv run --locked --extra cli pytest -r a --cov -v

pre-commit:
	uv run --locked pre-commit run --all-files

check: pre-commit typecheck test

docs:
	uv run --locked --group docs mkdocs build --strict

docs-serve:
	uv run --locked --group docs mkdocs serve
