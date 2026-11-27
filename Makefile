.PHONY: lint format typecheck test check pre-commit pre-push secrets docs docs-serve

lint:
	uv run --locked ruff check bbcodex/ tests/ scripts/

format:
	uv run --locked ruff format bbcodex/ tests/ scripts/

typecheck:
	uv run --locked --extra cli ty check bbcodex/ tests/ scripts/

test:
	uv run --locked --extra cli pytest -r a --cov -v

pre-commit:
	uv run --locked prek run --all-files --show-diff-on-failure

pre-push:
	uv run --locked prek run --all-files --stage pre-push

secrets:
	uv run --locked prek run gitleaks-history --all-files --stage manual

check: pre-commit typecheck test

docs:
	uv run --locked --group docs mkdocs build --strict

docs-serve:
	uv run --locked --group docs mkdocs serve
