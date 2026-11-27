# Contributing to bbcodex

Thank you for your interest in contributing to bbcodex! This guide covers
everything you need to get started.

## Development setup

bbcodex uses [uv](https://docs.astral.sh/uv/) for dependency management.

1. Clone the repository:

   ```bash
   git clone https://github.com/yyyyyyyan/bbcodex.git
   cd bbcodex
   ```

2. Install dev dependencies. uv creates the project-local `.venv` and the
   `Makefile` targets use it automatically:

   ```bash
   uv sync --dev --extra cli
   ```

3. Install pre-commit hooks:

   ```bash
   uv run pre-commit install
   ```

4. Optional: with [direnv](https://direnv.net/) installed, run
   `direnv allow` in each checkout or worktree, and again after `.envrc`
   changes, so that `.venv/bin` is on your `PATH` inside the repository. The
   committed `.envrc` only sets `VIRTUAL_ENV` and `PATH` once `.venv` exists;
   it never installs anything, so run step 2 yourself.

## Running checks

The `Makefile` provides targets for all checks:

```bash
make check      # run all checks (pre-commit + typecheck + test)
make lint        # ruff check
make format      # ruff format
make typecheck   # ty check
make test        # pytest with coverage
make pre-commit  # run all pre-commit hooks
```

The targets run `uv run --locked`, so they fail instead of rewriting
`uv.lock` when it is out of date with `pyproject.toml`. After changing
dependencies with `uv add` or `uv remove` (or editing `pyproject.toml` and
running `uv lock`), commit the updated `uv.lock`.

All checks must pass before a PR can be merged.

## Code style

- **Formatter/linter:** [Ruff](https://docs.astral.sh/ruff/) --- double
  quotes, LF line endings, space indentation, force-single-line imports
- **Type checker:** [ty](https://docs.astral.sh/ty/) with all rules at error
  level --- all functions must have full type annotations
- **Docstrings:** Sphinx style (`:param name:`, `:returns:`, `:raises:`).
  Required on all public modules, classes, and functions. No type hints in
  docstrings --- types live in annotations only
- **Data types:** Frozen dataclasses with `slots=True`
- **No local variable type annotations** --- only annotate function parameters,
  return types, and class-level attributes

## PR workflow

1. Create a branch from `main`
2. Make your changes
3. Ensure all checks pass (`make check`)
4. Open a pull request

### Commit messages

Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
feat: add support for [table] tags
fix: handle empty [code] blocks
refactor: simplify profile layer resolution
test: add edge cases for validator
docs: update CLI reference
```

## Adding a profile

Profiles are TOML files in `bbcodex/builtins/profiles/`.

1. Create `bbcodex/builtins/profiles/yourprofile.toml`
2. Add a `description` field and define tags (see existing profiles for
   examples)
3. Add test fixtures in `tests/fixtures/yourprofile/` with `.bbcode` input
   and `.md` expected output files
4. Run `make check` to verify

### Profile format

```toml
description = "Your platform name"
layers = ["common"]  # inherit common tags

[tags.custom]
template = "**{content}**"
```

## Adding a preset

Presets are TOML files in `bbcodex/builtins/presets/`.

1. Create `bbcodex/builtins/presets/yourpreset.toml`
2. Add a `description` field and define tag mappings
3. Add test fixtures in `tests/fixtures/presets/` if needed
4. Run `make check` to verify

### Preset format

```toml
description = "Your Markdown flavor"
layers = ["commonmark"]  # inherit base mappings

[tags.s]
template = "~~{content}~~"
```
