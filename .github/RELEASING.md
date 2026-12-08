# Release bbcodex

Merging a pull request that changes the version in `pyproject.toml` runs `.github/workflows/release.yml`. When the tag `vX.Y.Z` for that version doesn't exist yet, the workflow tags the merge commit, builds the package once, checks it, publishes the same files to PyPI with Trusted Publishing, and creates the GitHub release from the matching `CHANGELOG.md` section. Publishing runs only when the repository variable `PYPI_PUBLISH` is `true`. Without it, the workflow still builds and checks the package, and creates no tag.

## What you need

- Maintainer rights on the repository, and an account on PyPI and on TestPyPI.
- For the first release, a pending publisher on each index. The project `bbcodex` doesn't exist on either index yet, and a pending publisher lets Trusted Publishing create it with the first upload. Register it under your account, at `https://pypi.org/manage/account/publishing/` and `https://test.pypi.org/manage/account/publishing/`. Use the project `bbcodex`, the owner `yyyyyyyan`, the repository `bbcodex` and the workflow `release.yml`. Use the environment `pypi` on PyPI and `testpypi` on TestPyPI.
- For every later release, nothing to register. The first upload turns the pending publisher into a normal publisher of the project. To change it afterwards, open the project under Your projects on the index, then its Publishing settings.
- The GitHub environments `pypi` and `testpypi`. Restrict `pypi` to the branch `main` and the tags `v*`, and add a required reviewer.
- A clean `main` that passes CI.
- The uv version that the workflows pin, inside the range that `[build-system]` in `pyproject.toml` gives `uv_build`. When you change one, change the other. If uv falls outside that range, the build downloads `uv_build` from PyPI instead of using the one built into uv. Dependabot doesn't update either of them.

A pending publisher doesn't reserve the project name. If someone registers `bbcodex` first, the pending publisher stops working, so upload soon after you register it. See PyPI's pages on [creating a project through a pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/) and on [adding a publisher to an existing project](https://docs.pypi.org/trusted-publishers/adding-a-publisher/).

## Check the build with a dry run

Run a dry run before the first release, and after any change to `release.yml`. The first dry run creates the project on TestPyPI through the pending publisher.

1. On a pushed branch, run `uv version 0.1.0rc1`, with the release candidate version you want, and push the change. TestPyPI never accepts a filename twice, so use a version you have not uploaded.

2. Set the repository variable `PYPI_PUBLISH` to `true`.

3. Run the Release workflow on that branch from the Actions tab. The only choice is `testpypi`. Note the run's ID, which is the number at the end of its URL.

4. In an empty directory, fetch the wheel that TestPyPI holds for the candidate, and check it against the hash that TestPyPI publishes:

    ```bash
    curl -sS https://test.pypi.org/pypi/bbcodex/0.1.0rc1/json > release.json
    jq -r '.urls[] | select(.packagetype == "bdist_wheel") | "\(.digests.sha256)  \(.filename)"' release.json > wheel.sha256
    jq -r '.urls[] | select(.packagetype == "bdist_wheel") | .url' release.json | xargs curl -sSLO
    sha256sum -c wheel.sha256
    ```

    The last command prints `bbcodex-0.1.0rc1-py3-none-any.whl: OK`.

5. Check that it is the wheel the workflow built. Download the run's `dist` artifact and check it against the same hash:

    ```bash
    gh run download RUN_ID --repo yyyyyyyan/bbcodex --name dist --dir built
    (cd built && sha256sum -c ../wheel.sha256)
    ```

6. Install the wheel with its CLI dependencies, which come from PyPI, and run it:

    ```bash
    uv run --no-project --with "bbcodex[cli] @ ./bbcodex-0.1.0rc1-py3-none-any.whl" bbcodex --version
    ```

    It prints `bbcodex 0.1.0rc1`.

7. Discard the branch. The version bump does not go to `main`.

The dry run publishes to TestPyPI only. It creates no tag and no GitHub release.

## Cut a release

1. Choose the version. The first release ships `0.1.0`, the version `pyproject.toml` already has, so skip the bump. For every later release, run `uv version --bump patch` on a branch. Use `minor` or `major` when the change calls for it. The command edits `pyproject.toml` and `uv.lock`.

2. Update `CHANGELOG.md`:
    - For the first release, rename the `[Unreleased]` heading to `## [0.1.0] - YYYY-MM-DD`.
    - For every later release, run `make changelog TAG=vX.Y.Z`. The command prepends the section that git-cliff generates from the commit subjects since the last final tag. Edit the section by hand: a dependency bump that users must know about is hidden by default, so add it yourself.

3. Open a pull request titled `chore: release vX.Y.Z` and squash-merge it. The merge starts the Release workflow, which tags the merge commit `vX.Y.Z` once the build passes.

4. Approve the `pypi` deployment in the Actions run when the environment has a required reviewer. When you reject it, the tag stays; delete it with `git push --delete origin vX.Y.Z` before you release that version again.

You can also tag a commit on `main` and push the tag yourself, with `git tag -a vX.Y.Z -m vX.Y.Z` and `git push origin vX.Y.Z`. The pushed tag starts the same workflow, without the tagging step.

The `build` job runs these gates before anything is tagged or uploaded, and fails when one of them does not hold:

| Gate | Fails when |
|---|---|
| On `main` | A pushed tag points at a commit that is not an ancestor of `origin/main`. |
| Version | A pushed tag differs from `v` plus `project.version`. |
| Changelog | `CHANGELOG.md` has no `## [X.Y.Z]` section with content. |
| Contents | `scripts/check_dist.py`, `twine` or `check-wheel-contents` reports a problem. |
| Smoke test | The wheel does not install, run `bbcodex --version` or convert in a fresh venv. |

Only a push to `main` that changes the version, or a pushed tag, publishes to PyPI. A push to `main` whose version already has a tag releases nothing. Running the workflow by hand, on a branch or on a tag, can publish to TestPyPI and never to PyPI.

## Check the release

1. Open `https://pypi.org/project/bbcodex/`. The new version is listed, the README renders, and the attestation shows on the file page.
2. Run `uv run --no-project --with "bbcodex[cli]==X.Y.Z" bbcodex --version`. It prints `bbcodex X.Y.Z`.
3. Open the GitHub release. It holds the sdist, the wheel and the changelog section as notes.

## Recover from a bad release

PyPI never accepts a filename a second time, even after a deletion. A bad release is therefore fixed with a new version, and deleting it doesn't help.

1. When the release published a secret, revoke or rotate the credential first, before any other step. Yanking or deleting the release doesn't take back the copies that people, mirrors and caches have already downloaded. The secret stays exposed until the credential is dead. GitHub's page on [removing sensitive data](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) covers the rest of the cleanup.
2. Yank the version on PyPI, with a reason. Pinned installs keep working, and `pip install bbcodex` skips the version.
3. Fix `main`, bump the patch version and release again.
4. Edit the notes of the bad GitHub release to say that it was yanked, and why.
5. When an upload stops halfway, re-run the failed `publish-pypi` job. It skips the files PyPI already has. When PyPI has the files but the GitHub release is missing, re-run the failed `github-release` job. When the build fails after a merge, it creates no tag. Fix `main`, then tag the fixed commit and push the tag yourself: the fix doesn't change the version, so merging it doesn't start a release. When the build fails on a tag you pushed, delete the tag with `git push --delete origin vX.Y.Z`, fix the problem and tag again.
6. When the files hold a secret, revoke the credential first, as in step 1. Then delete the release from its management page on PyPI, so the files don't stay online. The filenames stay used, so the fixed release still needs a new version.
