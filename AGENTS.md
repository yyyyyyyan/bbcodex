# AGENTS.md

This file holds the instructions for coding agents that work on bbcodex. People start at `CONTRIBUTING.md`, which links here for the code standard.

## Project

bbcodex converts BBCode to Markdown. It is a Python 3.11+ library with no runtime dependencies, plus a command-line tool built on Typer and Rich behind the `cli` extra. The license is GPL-3.0-only (`COPYING`).

The package is `bbcodex/` in a flat layout. Tests are in `tests/`, and the MkDocs site is in `docs/`. Decision records are in `docs/adr/`. `scripts/` holds the CI check for the built packages (`scripts/check_dist.py`). The code standard applies to `scripts/` too, and `tests/` tests it.

## Setup and commands

Use uv for every dependency and tool command. uv works in the project's own `.venv`:

```bash
uv sync --locked --dev --extra cli
uv run --locked prek install
```

prek installs the commit and push hooks from `.pre-commit-config.yaml`. One install covers every worktree of the clone.

Never pass `--active` to uv. It makes uv use whatever virtual environment the shell has active instead of `.venv`. If your shell sets `VIRTUAL_ENV` to another environment, run uv and make under `env -u VIRTUAL_ENV`.

| Command | What it runs |
|---|---|
| `make lint` | `ruff check` on `bbcodex/`, `tests/` and `scripts/` |
| `make format` | `ruff format` on the same directories |
| `make typecheck` | `ty check` on the same directories, with every rule at error level |
| `make test` | pytest with coverage. It fails below 99% coverage. |
| `make pre-commit` | The commit hooks, through prek: ruff, pydoclint, typos, zizmor, actionlint, gitleaks and the file checks |
| `make pre-push` | The push hooks: ty, and gitleaks over the whole history |
| `make secrets` | gitleaks over the whole history, as CI runs it |
| `make check` | `pre-commit`, `typecheck` and `test`. It must pass before you open a pull request. |
| `make docs` | `mkdocs build --strict`. Run it when you change `docs/`, `mkdocs.yml`, `README.md`, `CONTRIBUTING.md` or a public docstring. |

The targets run `uv run --locked`, so they fail when `uv.lock` is out of date. Change dependencies with `uv add` or `uv remove`, and commit `uv.lock`.

The package checks in the `checks` job have no make target. They build the sdist and wheel, check them with `scripts/check_dist.py` and install the wheel in a fresh environment. When you add a top-level file or directory, or change what the packages ship, run `uv build` and `python3 -I scripts/check_dist.py dist --tracked <file>`, where `<file>` holds the output of `git ls-files -z`.

## Architecture

Text goes through one module per stage: `bbcodex/parser.py` builds the tree, `bbcodex/transform.py` turns it into Markdown, and `bbcodex/postprocess.py` cleans up the Markdown.

| Module | What it owns |
|---|---|
| `bbcodex/__init__.py` | `BBCode`, the public entry point. It merges the profile's tags with `extra_tags` and binds each role to the preset. |
| `bbcodex/parser.py` | Tokenizing and the stack-based parser, with recovery from unclosed and misnested tags |
| `bbcodex/ast.py` | `TextNode`, `TagNode` and the `Node` union. Frozen data with no behavior. |
| `bbcodex/transform.py` | `TagDef`, `UnknownTagStrategy`, attribute parsing (`parse_attrs`), the regex pre-pass (`apply_regex_tags`) and `transform` |
| `bbcodex/postprocess.py` | `normalize_block_spacing`, the Markdown blank-line cleanup |
| `bbcodex/emit.py` | `emit_bbcode`, which writes a tree back as BBCode for `fix` |
| `bbcodex/escape.py` | Escaping plain text: `mark_text`, `escape_marked_line` and the flavor rules behind `SYNTAX_EXTENSIONS`. Also `encode` and the encoders it picks for a placeholder value, and `is_unsafe_url` |
| `bbcodex/validator.py` | `validate`, `fix` and `ValidationIssue` |
| `bbcodex/profiles.py` | `load_profile`, `load_preset` and `resolve_profile`: TOML loading and layer resolution, with cycle detection |
| `bbcodex/exceptions.py` | `BBCodexError` and its subclasses |
| `bbcodex/cli.py` | The Typer app. It is the only module that reads the environment, the configuration file or user directories. |
| `bbcodex/builtins/` | The built-in profiles and presets, as TOML |

A profile maps each tag to a role, such as `bold`, or gives it a template. A preset renders roles for one Markdown flavor and adds no tags. `docs/adr/0009-profiles-map-tags-to-roles.md` records why, and `docs/writing-standard.md` defines the terms.

- The public API is `bbcodex.__all__` and the public methods of `BBCode`. A change to either is a breaking change; say so in the pull request.
- Add a new tag as data, in a tag definition in a profile. If it needs a new role, add the role to every built-in preset. Never add an `if name == "...":` branch. Delete a TOML entry that is identical to the one in the layer it builds on.
- Put each change in the module that owns the concern. Transform logic stays out of the parser, and Markdown cleanup stays in `postprocess.py`.
- Library code is pure. It reads only its built-in TOML and the profile directories that the caller passes. It keeps no global state.
- Before you write a helper, look for an existing one: `Node`, the exceptions, `TagDef`, `load_profile`, `emit_bbcode`, `normalize_block_spacing`, and the fixture helpers in `tests/conftest.py`.

## Code standard

The reader of the code is a maintainer who knows Python and this pipeline. Ruff and ty enforce formatting, imports and types; this section covers what they can't check.

Structure:

- Inline a helper that has one caller, unless its name explains something the code can't. Extract a helper when a block repeats at two or more call sites. Three similar lines are better than an early abstraction.
- If two branches build the same value, compute it once.
- Delete dead code, dead fields and emptied modules in the pull request that leaves them unused. Don't keep code for later, or because a test reads it.
- Don't check for a state that the types or earlier code already rule out.
- A module never imports another module's `_private` names. Make the name public, or move the code.
- Define each constant in one place, such as a default, a set of valid values or a CLI symbol. Write `len("[/]")` or a named constant instead of a bare number.
- Put imports at the top of the module. An import inside a function needs a real import cycle.
- Don't set a variable to `None` only to test it on the next line. Use `try`, `except` and `else`.
- Data types are frozen dataclasses with `slots=True`.

Errors:

- Raise a `BBCodexError` subclass that carries the context: the offending name, and its `position` when the input has one. The message quotes the bad value, and lists the valid values when the set is closed.
- An invalid tag definition, malformed TOML and an undefined role raise `ValueError` or `TypeError`. Follow that in `bbcodex/transform.py`, `bbcodex/profiles.py` and `bbcodex/__init__.py`.

Types:

- ty runs with every rule at error level. Annotate every parameter, return type and class attribute.
- Annotate a local variable only when inference falls short: an empty collection (`items: list[str] = []`), a variable that starts as `None`, or a value typed `Any` or a `Literal`.
- Use `X | None` and built-in generics. Use `cast` or `object.__setattr__` only where ty can't follow the code without it.

Docstrings use the Sphinx style, checked by ruff `D` and pydoclint:

- Every public module, class, function and method has a docstring, tests included. `__init__` and magic methods need none.
- The first line is one sentence. For a function or method, it is in the imperative: "Return the tag's Markdown." For a class or module, it may be a noun phrase: "Base exception for bbcodex errors."
- The public API documents every parameter, return value and exception with `:param name:`, `:returns:` and `:raises SomeError:`.
- A Typer command has a one-line docstring, because Typer prints it as the `--help` text. Its options carry their own `help=`.
- A private helper has a one-line docstring that says why it exists or what it guarantees. Add `:param:` only for a contract the signature doesn't show, such as "mutated in place".
- Document constructor parameters in the class docstring. Don't put types in docstrings: no `:type:` or `:rtype:`.
- Put inline code in double backticks, as in ``` ``None`` ```.

## Comments

Prefer clear names and docstrings to comments. A comment states a reason that the code, names, types and docstring don't show, such as a rule from a specification, an invariant or a workaround.

- Don't restate the code.
- Don't write section banners such as `# ====`.
- Don't put issue or pull request numbers in comments. They belong in the pull request.
- Don't describe the code's history or plans for code that doesn't exist.
- Delete code instead of commenting it out. Ruff `ERA` reports commented-out code.

## Suppressions

Don't add a suppression without the maintainer's approval. A suppression is a `# noqa`, a `# ruff: ignore`, a `# ty: ignore` or other type checker ignore comment, a `# pragma: no cover`, or a `per-file-ignores` entry in `pyproject.toml`. Fix the code instead. If a suppression is the only option, ask first and say why.

## Tests

- Most modules have a `tests/test_<module>.py`. `tests/test_bbcode.py` covers the `BBCode` class and `tests/test_e2e.py` the golden files. `emit_bbcode` is tested through `fix` in `tests/test_validator.py`, and the exceptions where they are raised.
- Write an end-to-end case as a golden pair, `<name>.bbcode` and `<name>.md`, in `tests/fixtures/<profile>/`. A preset case is the shared `tests/fixtures/presets/input.bbcode` plus one `<preset>.md` per preset. Each profile also has a `matrix.bbcode` with one `matrix.<preset>.md` per preset. The tests find fixtures, profiles and presets by themselves, so a new one needs files and no test code. The helpers `golden_cases`, `assert_golden` and `read_fixture` in `tests/conftest.py` load and compare them, and `UPDATE_GOLDENS=1` rewrites the golden files for you to review. A rewrite fails the test that did it, so run the tests again without the flag. Add a pair instead of an inline expected string.
- Test one behavior per test. Use `pytest.mark.parametrize` for cases that differ only in data, never a loop of asserts.
- Compare the exact output with `==`. Use a substring check only when the rest of the output doesn't matter to the test.
- For an error, assert the exception class and its context, such as `.tag`, `.position` or `.chain`.
- Each bug fix comes with a regression test that holds the smallest input that shows the bug.
- Don't test the language, such as an import succeeding or `x is not None`, and don't test dead internals.
- Tests use no network, clock or randomness. The one exception is a check that running time stays linear: it uses `assert_scales_linearly` or `assert_cost_independent_of_depth` from `tests/conftest.py`, which compare CPU time at two sizes instead of timing against a fixed bound.
- A test's docstring says what the test proves. Don't repeat the test's name.

A `refactor:` pull request doesn't change output. Render every fixture under every profile and preset through `convert`, `validate` and `fix`, once on `main` and once on the branch. Show in the pull request that the two renders are identical byte for byte. For a CLI change, also compare the command output and exit codes.

## Documentation

`docs/writing-standard.md` sets the rules for the documentation, `README.md`, docstrings, CLI help and error messages. Read it before you write any of them. Run every example you add, and paste what it prints.

## Commits and pull requests

- Commit messages and pull request titles follow Conventional Commits: `<type>: <description>`, in lowercase and the imperative, with no period. The types are `feat`, `fix`, `refactor`, `test`, `docs`, `chore`, `ci` and `build`.
- Pull requests are squash-merged, so the title becomes the commit on `main`.
- Keep each pull request to one concern. A behavior fix found during a refactor goes in its own `fix:` pull request.
- The pull request body says what changed, why, and how you checked it, with the commands and their results.
- Don't push to `main`. Don't pass `--no-verify`. Force-push only your own branch, with `--force-with-lease`.
