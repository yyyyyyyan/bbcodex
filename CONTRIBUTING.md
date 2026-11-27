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

3. Install the git hooks ([prek](https://prek.j178.dev/)):

   ```bash
   uv run --locked prek install
   ```

   The hooks run ruff, pydoclint and ty from `uv.lock`, so run step 2 first.
   `ty` runs on `git push`, not on commit. Git worktrees share `.git/hooks`,
   so one install covers every worktree of the clone. If you installed the
   old `pre-commit` hooks before, replace them with
   `uv run --locked prek install --force`.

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
make pre-commit  # run all commit hooks, via prek (installed by uv sync)
make pre-push    # run the pre-push hooks (ty, gitleaks over the full history)
make secrets     # scan the full history for secrets, as CI does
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

The documentation, `README.md`, docstrings, CLI help and error messages follow the [writing standard](https://yyyyyyyan.github.io/bbcodex/writing-standard/).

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

Profiles are TOML files in `bbcodex/builtins/profiles/`. A profile says which tags a platform has, how they parse, and which role each tag renders as. See the [profiles guide](https://yyyyyyyan.github.io/bbcodex/guide/profiles/) for every field.

1. Create `bbcodex/builtins/profiles/yourprofile.toml` with a `description` and `layers = ["common"]`.
2. Map each tag that has a [role](https://yyyyyyyan.github.io/bbcodex/guide/presets/#roles) to that role, including platform aliases such as Gazelle's `[hide]`. Give a tag a `template` only when no role describes it.
3. Add test fixtures in `tests/fixtures/yourprofile/`, with `.bbcode` input and `.md` expected output files.
4. Add a `test_golden_yourprofile` test in `tests/test_e2e.py` that renders the fixtures with the `gfm` preset.
5. Add the profile to `_ALL_PROFILES` in `tests/test_profiles.py`, so the role invariant tests cover it.
6. Add a row for the profile to the built-in profile tables in `docs/guide/profiles.md` and `README.md`.
7. Run `make check`.

### Profile format

```toml
description = "Your platform name"
layers = ["common"]

[tags.hide]
role = "spoiler"

[tags.artist]
template = "{content}"
```

## Adding a preset

Presets are TOML files in `bbcodex/builtins/presets/`. A preset says how each role renders in one Markdown flavor. See the [presets guide](https://yyyyyyyan.github.io/bbcodex/guide/presets/).

1. Create `bbcodex/builtins/presets/yourpreset.toml` with a `description` and the preset it builds on in `layers`.
2. Add a `[roles.<name>]` table for each role whose Markdown differs from the layer. A role table replaces the layer's whole definition, so repeat every field the role still needs. Cite the flavor's specification for each one in the pull request.
3. Add a golden file `tests/fixtures/presets/yourpreset.md`, and add the preset to `_ALL_PRESETS` in `tests/test_e2e.py` and `tests/test_profiles.py`. Add its expected output for the shared sample to `_SAMPLE_BY_PRESET` in `tests/test_e2e.py`. Tests check that every preset defines all built-in roles. They also check that each preset's output differs from every other preset's, on the golden-file input and on the shared sample.
4. Add a row for the preset to the built-in preset tables in `docs/guide/presets.md` and `README.md`.
5. Run `make check`.

### Preset format

```toml
description = "Your Markdown flavor"
layers = ["commonmark"]

[roles.strikethrough]
template = "~~{content}~~"
distribute = true
```
