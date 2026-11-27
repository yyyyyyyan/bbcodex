"""Check that built distributions contain exactly what a release should ship.

The list of git-tracked files comes from ``git ls-files -z``, passed with
``--tracked``. Everything that ships must be tracked, apart from the
``PKG-INFO`` the build generates, and everything tracked under a shipped
location must ship.
"""

from __future__ import annotations

import argparse
import re
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

PACKAGE = "bbcodex"
GENERATED_SDIST_FILES = frozenset({"PKG-INFO"})
REQUIRED_WHEEL_FILES = frozenset({f"{PACKAGE}/py.typed"})
SDIST_TOP_LEVEL = frozenset(
    {
        ".gitignore",
        "CHANGELOG.md",
        "COPYING",
        "CONTRIBUTING.md",
        "PKG-INFO",
        "README.md",
        "bbcodex",
        "docs",
        "mkdocs.yml",
        "pyproject.toml",
        "scripts",
        "tests",
    }
)
SDIST_ROOT = re.compile(rf"{PACKAGE}-[^/]+")
WHEEL_ALLOWED = re.compile(rf"{PACKAGE}/|{PACKAGE}-[^/]+\.dist-info/")
FORBIDDEN = re.compile(
    r"(^|/)(\.claude[^/]*|\.worktrees|\.venv|\.idea|\.env|\.git|__pycache__"
    r"|\.pytest_cache|\.ruff_cache|\.mypy_cache|\.hypothesis|\.tox|\.nox"
    r"|\.coverage[^/]*)(/|$)"
    r"|/home/"
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)


def read_tracked(text: str) -> set[str]:
    """Parse the output of ``git ls-files -z``.

    :param text: NUL-separated tracked paths.
    :returns: The set of tracked paths.
    """
    return {path for path in text.split("\0") if path}


def expected_sdist_files(tracked: set[str]) -> set[str]:
    """Collect the files every sdist must contain.

    :param tracked: Tracked paths relative to the repository root.
    :returns: Tracked files under an allowlisted top-level entry, plus the
        generated ``PKG-INFO``.
    """
    shipped = {path for path in tracked if path.split("/", 1)[0] in SDIST_TOP_LEVEL}
    return shipped | GENERATED_SDIST_FILES


def expected_wheel_files(tracked: set[str]) -> set[str]:
    """Collect the files every wheel must contain.

    :param tracked: Tracked paths relative to the repository root.
    :returns: Every tracked file in the package, which covers the built-in
        TOML files, plus ``py.typed``, which must also be tracked.
    """
    package_files = {path for path in tracked if path.startswith(f"{PACKAGE}/")}
    return package_files | REQUIRED_WHEEL_FILES


def forbidden_paths(members: Iterable[str], label: str) -> list[str]:
    """Report members whose path matches a forbidden pattern.

    :param members: Archive member paths.
    :param label: Artifact name used as the error prefix.
    :returns: One error message per offending member.
    """
    return [
        f"{label}: forbidden path {name}" for name in members if FORBIDDEN.search(name)
    ]


def missing_paths(members: Iterable[str], expected: set[str], label: str) -> list[str]:
    """Report expected files that are absent from an archive.

    :param members: Archive member paths.
    :param expected: Paths that must be present.
    :param label: Artifact name used as the error prefix.
    :returns: One error message per missing file.
    """
    return [f"{label}: missing {name}" for name in sorted(expected - set(members))]


def untracked_paths(
    members: Iterable[str], tracked: set[str], allowed: frozenset[str], label: str
) -> list[str]:
    """Report archive files that git does not track.

    :param members: Archive member paths.
    :param tracked: Tracked paths relative to the repository root.
    :param allowed: Untracked paths the build is allowed to generate.
    :param label: Artifact name used as the error prefix.
    :returns: One error message per untracked member.
    """
    return [
        f"{label}: untracked file {name}"
        for name in members
        if name not in tracked and name not in allowed
    ]


def check_sdist(names: Sequence[str], tracked: set[str]) -> list[str]:
    """Validate the file names of an sdist.

    :param names: Every file name in the archive, including the root directory.
    :param tracked: Tracked paths relative to the repository root.
    :returns: Error messages, empty when the sdist is acceptable.
    """
    roots = {name.split("/", 1)[0] for name in names}
    valid = sorted(root for root in roots if SDIST_ROOT.fullmatch(root))
    if len(valid) != 1:
        found = sorted(roots)
        return [
            f"sdist: expected one {PACKAGE}-<version> root directory, found {found}"
        ]
    errors = [
        f"sdist: file outside the root directory {name}"
        for name in names
        if name.split("/", 1)[0] != valid[0]
    ]
    members = [
        name.split("/", 1)[1] for name in names if name.startswith(f"{valid[0]}/")
    ]
    top_level = {name.split("/", 1)[0] for name in members}
    errors += [
        f"sdist: unexpected top-level entry {name}"
        for name in sorted(top_level - SDIST_TOP_LEVEL)
    ]
    errors += forbidden_paths(members, "sdist")
    errors += untracked_paths(members, tracked, GENERATED_SDIST_FILES, "sdist")
    errors += missing_paths(members, expected_sdist_files(tracked), "sdist")
    return errors


def check_wheel(names: Sequence[str], tracked: set[str]) -> list[str]:
    """Validate the file names of a wheel.

    :param names: Every file name in the wheel.
    :param tracked: Tracked paths relative to the repository root.
    :returns: Error messages, empty when the wheel is acceptable.
    """
    errors = [
        f"wheel: unexpected path {name}"
        for name in names
        if not WHEEL_ALLOWED.match(name)
    ]
    errors += forbidden_paths(names, "wheel")
    package_files = [name for name in names if name.startswith(f"{PACKAGE}/")]
    errors += untracked_paths(package_files, tracked, frozenset(), "wheel")
    errors += missing_paths(names, expected_wheel_files(tracked), "wheel")
    return errors


def check_dist(dist: Path, tracked: set[str]) -> list[str]:
    """Validate the single sdist and wheel found in a directory.

    :param dist: Directory containing the built artifacts.
    :param tracked: Tracked paths relative to the repository root.
    :returns: Error messages, empty when both artifacts are acceptable.
    """
    sdists = sorted(dist.glob("*.tar.gz"))
    wheels = sorted(dist.glob("*.whl"))
    if len(sdists) != 1 or len(wheels) != 1:
        found = f"{len(sdists)} sdists and {len(wheels)} wheels"
        return [f"expected one sdist and one wheel in {dist}, found {found}"]
    with tarfile.open(sdists[0]) as sdist:
        sdist_names = [member.name for member in sdist.getmembers() if member.isfile()]
    with zipfile.ZipFile(wheels[0]) as wheel:
        wheel_names = [name for name in wheel.namelist() if not name.endswith("/")]
    return check_sdist(sdist_names, tracked) + check_wheel(wheel_names, tracked)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the distribution check and report problems on stderr.

    :param argv: Command-line arguments, defaulting to ``sys.argv[1:]``.
    :returns: Process exit status, ``1`` when any problem was found.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path, help="directory with the built artifacts")
    parser.add_argument(
        "--tracked",
        type=Path,
        required=True,
        help="file holding the output of 'git ls-files -z'",
    )
    args = parser.parse_args(argv)
    tracked = read_tracked(args.tracked.read_text(encoding="utf-8"))
    errors = check_dist(args.dist, tracked)
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
