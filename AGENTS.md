# AGENTS.md

This file holds the instructions for coding agents that work on bbcodex. People start at `CONTRIBUTING.md`, which links to the code standard in `docs/code-standard.md`.

## Project

bbcodex converts BBCode to Markdown. It is a Python 3.12+ library with no runtime dependencies, plus a command-line tool built on Typer and Rich behind the `cli` extra. The license is GPL-3.0-or-later (`COPYING`).

The package is `bbcodex/` in a flat layout. Tests are in `tests/`, and the MkDocs site is in `docs/`. `scripts/` holds the CI check for the built packages (`scripts/check_dist.py`). The code standard applies to `scripts/` too, and `tests/` tests it.

## Setup and commands

Use uv for every dependency and tool command. uv works in the project's own `.venv`:

```bash
uv sync --locked --dev --extra cli
uv run --locked prek install
```

prek installs the commit and push hooks from `.pre-commit-config.yaml`. One install covers every worktree of the clone.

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
| `make docs-examples` | Reruns the commands in the `bash` blocks marked `{ .cli }` in `README.md` and `docs/`, and rewrites the output blocks after them, and the colored copies in `docs/readme/` that the README's blocks name. Run it when the CLI's output changes. `make test` fails when an output block differs. |

The targets run `uv run --locked`, so they fail when `uv.lock` is out of date. Change dependencies with `uv add` or `uv remove`, and commit `uv.lock`.

The package checks in the `checks` job have no make target. They build the sdist and wheel, check them with `scripts/check_dist.py` and install the wheel in a fresh environment. When you add a top-level file or directory, or change what the packages ship, run `uv build` and `python3 -I scripts/check_dist.py dist --tracked <file>`, where `<file>` holds the output of `git ls-files -z`.

## Architecture

Text goes through one module per stage: `bbcodex/parser.py` builds the tree, `bbcodex/transform.py` turns it into Markdown, and `bbcodex/postprocess.py` cleans up the Markdown.

| Module | What it owns |
|---|---|
| `bbcodex/__init__.py` | `BBCode`, the public entry point. It merges the profile's tags with `extra_tags` and binds each role to the preset. |
| `bbcodex/parser.py` | Tokenizing and the stack-based parser, with recovery from unclosed and misnested tags. Also `AttrReader`, which splits an attribute into tokens for the tokenizer and `parse_attrs` |
| `bbcodex/ast.py` | `TextNode`, `TagNode` and the `Node` union. Frozen data with no behavior. |
| `bbcodex/transform.py` | `TagDef`, `UnknownTagStrategy`, attribute parsing (`parse_attrs`), the regex pre-pass (`apply_regex_tags`) and `transform` |
| `bbcodex/postprocess.py` | `normalize_block_spacing`, the Markdown blank-line cleanup |
| `bbcodex/emit.py` | `emit_bbcode`, which writes a tree back as BBCode for `fix` |
| `bbcodex/escape.py` | Escaping plain text: `mark_text`, `escape_marked_line` and the flavor rules behind `SYNTAX_EXTENSIONS`. Also `encode` and the encoders it picks for a placeholder value, and `is_unsafe_url` |
| `bbcodex/validator.py` | `validate`, `fix` and `ValidationIssue` |
| `bbcodex/profiles.py` | `load_profile`, `load_preset` and `resolve_profile`: TOML loading and layer resolution, with cycle detection. Also `Profile` and `Preset`, the names of the built-in profiles and presets, and `PresetDef` and `ProfileDef`, a preset and a profile built in Python, which a preset or profile file is parsed into |
| `bbcodex/stored.py` | `STORED_FORMS` and the decoders that turn the form in which a platform stores its posts back into the BBCode as typed, such as `decode_phpbb`. `BBCode(stored=True)` runs one before anything else. |
| `bbcodex/exceptions.py` | `BBCodexError` and its subclasses |
| `bbcodex/cli.py` | The Typer app. It is the only module that reads the environment, the configuration file or user directories. |
| `bbcodex/builtins/` | The built-in profiles and presets, as TOML |

A profile maps each tag to a role, such as `bold`, or gives it a template. A preset renders roles for one Markdown flavor and adds no tags. The split exists because a tag name means different things on different platforms, so only the profile can say what a tag means. `docs/writing-standard.md` defines the terms.

- The public API is `bbcodex.__all__` and the public methods of `BBCode`. A change to either is a breaking change; say so in the pull request.
- Add a new tag as data, in a tag definition in a profile. If it needs a new role, add the role to `_ROLE_VOCABULARY` in `tests/test_profiles.py`, define it in `commonmark`, which every built-in preset builds on, and define it again in another preset only where its Markdown differs. Never add an `if name == "...":` branch. Delete a TOML entry that is identical to the one in the layer it builds on.
- Put each change in the module that owns the concern. Transform logic stays out of the parser, and Markdown cleanup stays in `postprocess.py`.
- Library code is pure. It reads only its built-in TOML and the profile directories that the caller passes. It keeps no global state.
- Before you write a helper, look for an existing one: `Node`, the exceptions, `TagDef`, `load_profile`, `emit_bbcode`, `normalize_block_spacing`, and the fixture helpers in `tests/conftest.py`.

## Code standard

`docs/code-standard.md` sets the code standard, with the rules for comments, suppressions and tests. Read it before you change code.

## Documentation

`docs/writing-standard.md` sets the rules for the documentation, `README.md`, docstrings, CLI help and error messages. Read it before you write any of them. Run every example you add, and paste what it prints.

Its Review section sets how a documentation change is checked. You check every changed page on the built site in a browser, at desktop and phone width. When a change rewrites a page, a reviewer who didn't write it follows the page as its reader, from a clean install, before it merges.

## Commits and pull requests

- Commit messages and pull request titles follow Conventional Commits: `<type>: <description>`, in lowercase and the imperative, with no period. The types are `feat`, `fix`, `refactor`, `test`, `docs`, `chore`, `ci` and `build`.
- Pull requests are squash-merged, so the title becomes the commit on `main`.
- Keep each pull request to one concern. A behavior fix found during a refactor goes in its own `fix:` pull request.
- The pull request body says what changed, why, and how you checked it, with the commands and their results.
- Don't push to `main`. Don't pass `--no-verify`. Force-push only your own branch, with `--force-with-lease`.
