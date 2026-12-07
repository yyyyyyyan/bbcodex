# Code standard

The reader of the code is a maintainer who knows Python and this pipeline. Ruff and ty enforce formatting, imports and types; this page covers what they can't check.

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
- Write an end-to-end case as a golden pair, `<name>.bbcode` and `<name>.md`, in `tests/fixtures/<profile>/`. A preset case is the shared `tests/fixtures/presets/input.bbcode` plus one `<preset>.md` per preset. Each built-in profile also has a `matrix.bbcode` with one `matrix.<preset>.md` per preset. `tests/fixtures/site/` holds the cases of `site`, a profile for a made-up Gazelle site that the `site_profiles` fixture in `tests/conftest.py` writes, for tags that only a site's own profile defines, such as video embeds. The tests find fixtures, profiles and presets by themselves, so a new fixture or profile needs files and no test code. A new preset also needs its expected output in `_SAMPLE_BY_PRESET`, and a new raw tag its Markdown in `_UNCLOSED_RAW_MARKDOWN`, both in `tests/test_e2e.py`. The helpers `golden_cases`, `assert_golden` and `read_fixture` in `tests/conftest.py` load and compare them, and `UPDATE_GOLDENS=1` rewrites the golden files for you to review. A rewrite fails the test that did it, so run the tests again without the flag. Add a pair instead of an inline expected string.
- Test one behavior per test. Use `pytest.mark.parametrize` for cases that differ only in data, never a loop of asserts.
- Compare the exact output with `==`. Use a substring check only when the rest of the output doesn't matter to the test.
- For an error, assert the exception class and its context, such as `.tag`, `.position` or `.chain`.
- Each bug fix comes with a regression test that holds the smallest input that shows the bug.
- Don't test the language, such as an import succeeding or `x is not None`, and don't test dead internals.
- Tests use no network, clock or randomness. The one exception is a check that running time stays linear: it uses `assert_scales_linearly` or `assert_cost_independent_of_depth` from `tests/conftest.py`, which compare CPU time at two sizes instead of timing against a fixed bound.
- A test's docstring says what the test proves. Don't repeat the test's name.

A `refactor:` pull request doesn't change output, so it changes no golden file. Render every fixture under every profile and preset through `convert`, `validate` and `fix`, once on `main` and once on the branch. Show in the pull request that the two renders are identical byte for byte. For a CLI change, also compare the command output and exit codes.
