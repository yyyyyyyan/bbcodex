# Copilot instructions for bbcodex

bbcodex converts BBCode to Markdown. It is a Python 3.11+ library with no runtime dependencies, plus a Typer command-line tool behind the `cli` extra. Text goes through `bbcodex/parser.py`, `bbcodex/transform.py` and `bbcodex/postprocess.py`. A profile in `bbcodex/builtins/profiles/` maps each tag to a role or a template. A preset in `bbcodex/builtins/presets/` renders roles for one Markdown flavor.

- Use uv with the project's `.venv`, and never pass `--active` to uv. `make check` runs pre-commit, ty and pytest, and fails below 99% coverage. `make docs` builds the site in strict mode.
- `bbcodex.__all__` and the public methods of `BBCode` are the public API. Changing them breaks callers.
- A new tag is a tag definition in a profile, never an `if name == "...":` branch.
- Inline a helper that has one caller. Compute a value once. Delete dead code and dead fields. A module never imports another module's `_private` names.
- Raise a `BBCodexError` subclass that carries the offending name, and its position when the input has one. An invalid tag definition, malformed TOML and an undefined role raise `ValueError` or `TypeError`; keep that.
- Annotate parameters, return types and class attributes. Annotate a local only for an empty collection, a `None` start, or an `Any` or `Literal` value.
- Docstrings use the Sphinx style with double backticks and no types. A function's first line is imperative; a class or module may start with a noun phrase. A private helper gets one line.
- A comment states a reason the code can't show. No banners, issue numbers, history, plans or commented-out code.
- Don't add a suppression without the maintainer's approval. That covers `# noqa`, `# ruff: ignore`, `# ty: ignore`, `# pragma: no cover` and a new `per-file-ignores` entry.
- Write end-to-end tests as golden pairs in `tests/fixtures/<profile>/`. Use `pytest.mark.parametrize` for cases that differ only in data, assert exact output with `==`, and check the exception's context on error paths.
- A `refactor:` pull request leaves every converted, validated and fixed output unchanged.
- Write prose by `docs/writing-standard.md`. That means no bold, no dash asides, no praise words, sentence-case headings, the reader addressed as "you", and one paragraph per line.
- Commit messages and pull request titles follow Conventional Commits: `<type>: <description>`, lowercase, imperative, no period.
