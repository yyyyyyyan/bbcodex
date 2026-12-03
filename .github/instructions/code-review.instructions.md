---
applyTo: "**"
excludeAgent: "cloud-agent"
---

# Reviewing bbcodex pull requests

Raise a finding only when you can name its cost: a bug, a change in behavior, or work for the next maintainer. Cite the file and line. Don't report formatting, import order, or anything that ruff, ty or pydoclint report.

## Code

Check these in order:

1. Behavior. Flag any change to converted Markdown, `validate` or `fix` results, CLI output or exit codes. A `refactor:` pull request must change none of them; if its body shows no before-and-after render of the fixtures, ask for one.
2. Comments. List every new `#` comment in the diff. Flag one that restates the code, is a section banner, names an issue or pull request, describes history or plans, or is commented-out code.
3. Suppressions. Flag every new `# noqa`, `# ruff: ignore`, `# ty: ignore`, `# pragma: no cover` and other ignore comment, and every new `per-file-ignores` entry.
4. Structure. Flag a new private helper with one caller, and a block that repeats code already in `bbcodex/`. Search for the same expression before you accept a new helper. Flag an import of another module's `_private` name.
5. Docstrings. Flag a private helper's docstring that restates the signature. Flag a public function or method whose docstring leaves out a parameter, the return value or a raised exception.
6. Errors. Flag a new failure that raises a built-in exception where a `BBCodexError` subclass fits, and a message that doesn't quote the bad value. An invalid tag definition, malformed TOML and an undefined role raise `ValueError` or `TypeError` by design.
7. Tests. Flag copy-pasted tests that differ only in data, substring asserts where `==` works, and asserts that can't fail. Flag an inline expected Markdown string that belongs in a golden pair under `tests/fixtures/`.
8. Data. Flag tag behavior written as code instead of a tag definition in a profile. Flag a TOML entry identical to the one in the layer it builds on.

## Prose

The rules for Markdown files, docstrings, CLI help and error messages are in `docs/writing-standard.md`. For each finding, quote the sentence and say what the reader loses.

1. Voice. Flag a sentence that nobody would say aloud: a clipped sentence, a chain of nouns, or a sentence with its articles dropped. Give the sentence that a person would say.
2. Type. Name the page's type: tutorial, how-to, reference or explanation. Flag a paragraph that belongs to another type, and say where it goes.
3. First sentence. The first sentence of a page and of each section states a fact about bbcodex. Flag one that announces, greets or sets a scene.
4. Deletion. Flag a sentence that the page could lose with no loss of fact: a restatement, a closing summary, a sentence that repeats the heading.
5. Evidence. Flag a claim about behavior that no example on the page shows, and a quality claimed with no number or link.
6. Form. Flag bold text, a clause set off with a dash, a bullet that opens with a label and a heading in title case. Flag "we", "e.g.", "i.e." and "etc.".
7. Words. Flag praise ("simple", "powerful", "robust", "seamless") and filler ("note that", "in order to", "and more"). Flag a long sentence only when it reads badly aloud, and keep one that reads naturally, whatever its length. Flag a list of three where the facts give two or four, and a thing defined by what it is not.
8. Terms. Flag a second word for a term from the standard's terms table, such as "dialect" for profile or "bundled" for built-in.
9. Once. Flag a fact that another page already states, and name that page.

Raise no finding about taste. If a sentence is correct, plain and needed, leave it.
