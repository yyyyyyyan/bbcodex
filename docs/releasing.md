# Release bbcodex

Pushing a `vX.Y.Z` tag runs `.github/workflows/release.yml`. The workflow builds the package once, checks it, publishes the same files to PyPI with Trusted Publishing, and creates the GitHub release from the matching `CHANGELOG.md` section. Publishing runs only when the repository variable `PYPI_PUBLISH` is `true`. Without it, a tag push still builds and checks the package.

## What you need

- Maintainer rights on the repository, and on the `bbcodex` project on PyPI and TestPyPI.
- A pending publisher on each index, registered once. Use the project `bbcodex`, the owner `yyyyyyyan`, the repository `bbcodex` and the workflow `release.yml`. Use the environment `pypi` on PyPI and `testpypi` on TestPyPI. The registration is at `https://pypi.org/manage/account/publishing/` and `https://test.pypi.org/manage/account/publishing/`.
- The GitHub environments `pypi` and `testpypi`. On the Free plan, GitHub offers environments only for public repositories, so create them when the repository goes public. Restrict `pypi` to the tags `v*` and add a required reviewer.
- A clean `main` that passes CI.

While the repository is private, leave `PYPI_PUBLISH` unset. GitHub environments do not exist on a private repository on the Free plan, so the publish jobs cannot run, and the workflow only builds and checks the package.

## Check the build with a dry run

Run a dry run before the first release, and after any change to `release.yml`.

1. On a pushed branch, run `uv version 0.1.0rc1`, with the release candidate version you want, and push the change. TestPyPI never accepts a filename twice, so use a version you have not uploaded.

2. Set the repository variable `PYPI_PUBLISH` to `true`.

3. Run the Release workflow on that branch from the Actions tab. The only choice is `testpypi`.

4. Install the upload from a clean directory:

    ```bash
    uv run --no-project --index https://test.pypi.org/simple/ --index-strategy unsafe-best-match --with "bbcodex[cli]==0.1.0rc1" bbcodex --version
    ```

5. Discard the branch. The version bump does not go to `main`.

The dry run publishes to TestPyPI only. It creates no tag and no GitHub release.

## Cut a release

1. Choose the version. The first release ships `0.1.0`, the version `pyproject.toml` already has, so skip the bump. For every later release, run `uv version --bump patch` on a branch. Use `minor` or `major` when the change calls for it. The command edits `pyproject.toml` and `uv.lock`.

2. Update `CHANGELOG.md`:
    - For the first release, rename the `[Unreleased]` heading to `## [0.1.0] - YYYY-MM-DD`.
    - For every later release, run `make changelog TAG=vX.Y.Z`. The command prepends the section that git-cliff generates from the commit subjects since the last final tag. Edit the section by hand: a dependency bump that users must know about is hidden by default, so add it yourself.

3. Open a pull request titled `chore: release vX.Y.Z` and squash-merge it.

4. Tag the merge commit on an updated `main` and push the tag:

    ```bash
    git tag -a vX.Y.Z -m vX.Y.Z
    git push origin vX.Y.Z
    ```

5. Approve the `pypi` deployment in the Actions run when the environment has a required reviewer.

The `build` job runs these gates before anything is uploaded, and fails when one of them does not hold:

| Gate | Fails when |
|---|---|
| On `main` | The tagged commit is not an ancestor of `origin/main`. |
| Version | The tag differs from `v` plus `project.version`. |
| Changelog | `CHANGELOG.md` has no `## [X.Y.Z]` section with content. |
| Contents | `scripts/check_dist.py`, `twine` or `check-wheel-contents` reports a problem. |
| Smoke test | The wheel does not install, run `bbcodex --version` or convert in a fresh venv. |

Only a tag push publishes to PyPI. Running the workflow by hand, on a branch or on a tag, can publish to TestPyPI and never to PyPI.

## Check the release

1. Open `https://pypi.org/project/bbcodex/`. The new version is listed, the README renders, and the attestation shows on the file page.
2. Run `uv run --no-project --with "bbcodex[cli]==X.Y.Z" bbcodex --version`. It prints `bbcodex X.Y.Z`.
3. Open the GitHub release. It holds the sdist, the wheel and the changelog section as notes.

## Recover from a bad release

PyPI never accepts a filename a second time, even after a deletion. Don't delete a release.

1. Yank the version on PyPI, with a reason. Pinned installs keep working, and `pip install bbcodex` skips the version.
2. Fix `main`, bump the patch version and release again.
3. Edit the notes of the bad GitHub release to say that it was yanked, and why.
4. When an upload stops halfway, re-run the failed `publish-pypi` job. It skips the files PyPI already has. When PyPI has the files but the GitHub release is missing, re-run the failed `github-release` job. When the build failed before publishing, delete the tag with `git push --delete origin vX.Y.Z`, fix the problem and tag again.
5. When an artifact leaked a secret, yank the version and ask PyPI support to delete the files.
