# Contributing to bbcodex

<!-- --8<-- [start:body] -->
bbcodex takes changes as pull requests against `main`. Run `make check` before you open one. CI runs the same checks, and it also builds and lints the documentation and builds and checks the packages.

## Development setup

bbcodex uses [uv](https://docs.astral.sh/uv/) for dependencies and tools. The checks need Linux or macOS, `make` and `bash`.

1. Fork the repository on GitHub, clone your fork, and add the main repository as the `upstream` remote. Replace `YOUR_USER` with your GitHub user name:

    ```bash
    git clone https://github.com/YOUR_USER/bbcodex.git
    cd bbcodex
    git remote add upstream https://github.com/yyyyyyyan/bbcodex.git
    ```

    With the [GitHub CLI](https://cli.github.com/), these two commands do the same:

    ```bash
    gh repo fork yyyyyyyan/bbcodex --clone
    cd bbcodex
    ```

2. Install the development dependencies. uv creates the project's `.venv`, which the `Makefile` targets use:

    ```bash
    uv sync --locked --dev --extra cli
    ```

3. Install the git hooks with [prek](https://prek.j178.dev/):

    ```bash
    uv run --locked prek install
    ```

    The hooks run ruff, pydoclint and ty from `uv.lock`, so run step 2 first. `ty` runs on `git push`, not on commit. Git worktrees share `.git/hooks`, so one install covers every worktree of the clone.

4. Optional: with [direnv](https://direnv.net/), run `direnv allow` in each checkout or worktree, and again after `.envrc` changes. That puts `.venv/bin` on your `PATH` inside the repository. The committed `.envrc` sets only `VIRTUAL_ENV` and `PATH`, and only once `.venv` exists. It installs nothing, so run step 2 yourself.

The `docs-lint` hook checks the documentation with [Vale](https://vale.sh/). The first time the hook runs, `scripts/install_vale.sh` downloads Vale 3.28.1 from the [Vale releases on GitHub](https://github.com/vale-cli/vale/releases/tag/v3.28.1). The hook runs on `make check`, on `make docs-lint`, and on a commit that changes a Markdown file. The archive is 12 MB, and the program is 28 MB in `.vale/bin/`. The script checks the archive's SHA-256 before it installs the program.

## Running checks

Each check has a `Makefile` target:

```bash
make check         # pre-commit, typecheck and test: what CI runs
make lint          # ruff check
make format        # ruff format
make typecheck     # ty check, with every rule at error level
make test          # pytest with coverage
make pre-commit    # every commit hook, through prek
make pre-push      # the push hooks: ty, and gitleaks over the whole history
make secrets       # gitleaks over the whole history, as CI runs it
make docs          # mkdocs build --strict
make docs-lint     # Vale and rumdl on the documentation pages
make docs-fmt      # rumdl fmt on the same pages
make docs-examples # rerun the command-line examples and rewrite their output
```

`make check` takes about 7 minutes and runs about 7,500 tests, so a run that prints nothing for a while is still working. `make docs-lint` and `make docs-fmt` read the pages that `DOCS_LINT_PATHS` lists at the top of the `Makefile`. When you add a page of documentation, add it to that list.

For a change that touches no documentation, skip the two documentation hooks, as CI's hook run does:

```bash
SKIP=docs-lint,docs-fmt make check
```

The targets run `uv run --locked`, so they fail when `uv.lock` is out of date with `pyproject.toml`, rather than rewrite it. Change dependencies with `uv add` or `uv remove`, or edit `pyproject.toml` and run `uv lock`, and commit the updated `uv.lock`.

## Code style

[Ruff](https://docs.astral.sh/ruff/) formats and lints the code, and [ty](https://docs.astral.sh/ty/) checks types with every rule at error level. The [code standard](https://github.com/yyyyyyyan/bbcodex/blob/main/docs/code-standard.md) sets the rest: structure, errors, type annotations, docstrings, comments, suppressions and tests.

The documentation, `README.md`, docstrings, CLI help and error messages follow the [writing standard](https://github.com/yyyyyyyan/bbcodex/blob/main/docs/writing-standard.md).

Check a documentation change on the built site in a browser, at desktop and phone width, before you open the pull request. Before a change that rewrites a page merges, the maintainer follows that page as its reader, from a clean install. The writing standard's [Review](https://github.com/yyyyyyyan/bbcodex/blob/main/docs/writing-standard.md#review) section gives both checks.

## Pull requests

1. Fetch the main repository, and create a branch from its `main`:

    ```bash
    git fetch upstream
    git switch -c fix-empty-code upstream/main
    ```

2. Make your change. A pull request holds one concern, so a behavior fix that you find during a refactor goes in a pull request of its own.

3. Run `make check`, and `make docs` if you changed the documentation.

4. Push the branch to your fork:

    ```bash
    git push -u origin fix-empty-code
    ```

5. Open a pull request from that branch against `main` of `yyyyyyyan/bbcodex`, on GitHub or with `gh pr create`.

The pull request body says what changed, why, and how you checked it, with the commands that you ran and what they printed. A change to the public API, which is `bbcodex.__all__` and the public methods of `BBCode`, is a breaking change, so say so in the body.

Pull requests are squash-merged: all the commits of a pull request become one commit on `main`, and the pull request's title becomes that commit's message. So the title follows the commit message rules below.

### Commit messages

Commit messages and pull request titles follow [Conventional Commits](https://www.conventionalcommits.org/):

```text
feat: add support for [table] tags
fix: handle empty [code] blocks
refactor: simplify profile layer resolution
test: add edge cases for validator
docs: update CLI reference
```

## Changing a profile

Most changes to a profile add one tag to a built-in profile, or fix one.

1. Add or change the tag definition in `bbcodex/builtins/profiles/<profile>.toml`. Map the tag to a [role][roles] when one describes it, and give it a `template` only when none does.
2. Add `tests/fixtures/<profile>/<name>.bbcode`, with the smallest post that shows the tag. Step 5 writes the `.md` file that goes with it. Write the post yourself, or use a public example that you may redistribute. Keep members-only posts, screenshots, account names and private URLs out of fixtures and issue reports.
3. For a new tag, add a line that uses it to `tests/fixtures/<profile>/matrix.bbcode`, so that every preset renders it.
4. For a tag with `raw = true`, add the Markdown of `[<tag>][b]x` to `_UNCLOSED_RAW_MARKDOWN` in `tests/test_e2e.py`. Without that entry, the tests fail with a `KeyError` that names the tag.
5. Run `UPDATE_GOLDENS=1 uv run --locked pytest tests/test_e2e.py -k <profile>`. It writes the new `.md` files, rewrites the ones whose output changed, and fails once for each file it writes. Read each file before you commit it, then run the tests again without the flag. A change to a profile that others build on, such as `common` or `gazelle`, changes them too, so leave out `-k` for it.
6. Run `make check`.

## Adding a profile

Profiles are TOML files in `bbcodex/builtins/profiles/`. A profile says which tags a platform has, how they parse, and which role each tag renders as. The [profiles guide][profiles-guide] describes every field.

1. Create `bbcodex/builtins/profiles/yourprofile.toml` with a `description` and `layers = ["common"]`, and add a member for it to `Profile` in `bbcodex/profiles.py`.
2. Map each tag that has a [role][roles] to that role, including platform aliases such as Gazelle's `[hide]`. Give a tag a `template` only when no role describes it.
3. Add test fixtures in `tests/fixtures/yourprofile/`, as `.bbcode` input files and `.md` expected output files. The tests find every fixture in that directory and render it with the `gfm` preset. A `.bbcode` file without its `.md` fails.
4. Add `tests/fixtures/yourprofile/matrix.bbcode`: the contents of `tests/fixtures/presets/input.bbcode`, followed by the tags your profile adds. Every profile renders its matrix sample under every preset, and each result is a golden file, `matrix.<preset>.md`.
5. Generate the `.md` files that steps 3 and 4 need with `UPDATE_GOLDENS=1 uv run --locked pytest tests/test_e2e.py -k yourprofile`. The run fails once for each file it writes, and names the file. Read each file before you commit it, because the command writes whatever the code produces, right or wrong. Then run the tests again without the flag.
6. Add a row for the profile to the built-in profile tables in `docs/guide/profiles.md` and `README.md`.
7. Run `make check`.

The tests in `tests/test_profiles.py` that check every built-in profile pick up the new profile by themselves.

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

Presets are TOML files in `bbcodex/builtins/presets/`, and bbcodex loads preset files only from there, so a preset for another Markdown flavor is added to bbcodex in a pull request. A preset says how each role renders in one Markdown flavor. The [presets guide][presets-guide] describes every field.

1. Create `bbcodex/builtins/presets/yourpreset.toml` with a `description` and the preset it builds on in `layers`, and add a member for it to `Preset` in `bbcodex/profiles.py`.
2. Add a `[roles.<name>]` table for each role whose Markdown differs from the layer. A role table replaces the layer's whole definition, so repeat every field that the role still needs. Cite the flavor's specification for each one in the pull request.
3. Add the preset's expected output for the shared sample to `_SAMPLE_BY_PRESET` in `tests/test_e2e.py`. The tests find the preset by themselves.
4. Generate its golden files with `UPDATE_GOLDENS=1 uv run --locked pytest tests/test_e2e.py -k yourpreset`. That writes `tests/fixtures/presets/yourpreset.md` and a `matrix.yourpreset.md` for every profile, and the run fails once for each file it writes. Read each file before you commit it, because the command writes whatever the code produces, right or wrong. Then run the tests again without the flag.
5. Add a row for the preset to the built-in preset tables in `docs/guide/presets.md` and `README.md`.
6. Run `make check`.

Tests check that every preset defines exactly the built-in roles, in its own tables or through its layers. The roles are listed in `_ROLE_VOCABULARY` in `tests/test_profiles.py`. The tests also fail when two presets give the same output. They compare the outputs on the golden-file input, on the shared sample and on every profile's matrix sample.

To add a role, add its name to `_ROLE_VOCABULARY` and define it in `commonmark`, which every built-in preset builds on. Define it again in another preset only where its Markdown differs.

### Preset format

```toml
description = "Your Markdown flavor"
layers = ["commonmark"]

[roles.strikethrough]
template = "~~{content}~~"
distribute = true
skip_blank = true
```

<!-- --8<-- [end:body] -->

[roles]: https://bbcodex.md/guide/presets/#roles
[profiles-guide]: https://bbcodex.md/guide/profiles/
[presets-guide]: https://bbcodex.md/guide/presets/
