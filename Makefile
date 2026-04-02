.PHONY: lint format typecheck test check pre-commit docs docs-serve

lint:
	uv run --active ruff check bbcodex/ tests/

format:
	uv run --active ruff format bbcodex/ tests/

typecheck:
	uv run --active ty check bbcodex/ tests/

test:
	uv run --active pytest -r a --cov -v

pre-commit:
	uv run --active pre-commit run --all-files

check: pre-commit typecheck test

docs:
	uv run --group docs --active mkdocs build --strict

docs-serve:
	uv run --group docs --active mkdocs serve
