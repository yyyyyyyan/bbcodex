.PHONY: lint format typecheck test check pre-commit pre-push secrets changelog docs docs-fmt docs-lint docs-serve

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

changelog:
	@test -n "$(TAG)" || { echo "changelog: set TAG, for example make changelog TAG=v0.1.1" >&2; exit 1; }
	uvx git-cliff@2.14.2 --unreleased --tag $(TAG) --prepend CHANGELOG.md

docs:
	uv run --locked --group docs mkdocs build --strict

DOCS_LINT_PATHS = README.md CONTRIBUTING.md docs/guide/profiles.md docs/guide/presets.md docs/cli.md SECURITY.md docs/writing-standard.md docs/releasing.md docs/adr/0009-profiles-map-tags-to-roles.md
VALE = .vale/bin/vale

$(VALE): scripts/install_vale.sh
	bash scripts/install_vale.sh --force
	touch $(VALE)

docs-fmt:
	uv run --locked --group docs rumdl fmt $(DOCS_LINT_PATHS)

docs-lint: $(VALE)
	@for page in $(DOCS_LINT_PATHS); do test -f "$$page" || { echo "docs-lint: $$page does not exist" >&2; exit 1; }; done
	uv run --locked --group docs rumdl check $(DOCS_LINT_PATHS)
	$(VALE) $(DOCS_LINT_PATHS)

docs-serve:
	uv run --locked --group docs mkdocs serve
