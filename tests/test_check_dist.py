"""Test the distribution contents checker."""

from __future__ import annotations

import io
import tarfile
import zipfile
from typing import TYPE_CHECKING

import pytest

from scripts.check_dist import (
    check_dist,
    check_sdist,
    check_wheel,
    main,
    read_tracked,
)

if TYPE_CHECKING:
    from pathlib import Path

TOML = "bbcodex/builtins/profiles/common.toml"
TYPED = "bbcodex/py.typed"
UUID_NAME = "3f2b8c1e-9d4a-4b7e-8a61-0c5d2e7f9a10"
ROOT = "bbcodex-0.1.0"
TRACKED = {
    ".gitignore",
    "CHANGELOG.md",
    "COPYING",
    "CONTRIBUTING.md",
    "Makefile",
    "README.md",
    "bbcodex/__init__.py",
    "docs/index.md",
    "mkdocs.yml",
    "pyproject.toml",
    "scripts/check_dist.py",
    "tests/test_x.py",
    TOML,
    TYPED,
}
SDIST_MEMBERS = sorted((TRACKED - {"Makefile"}) | {"PKG-INFO"})
WHEEL_NAMES = [
    "bbcodex/__init__.py",
    TOML,
    TYPED,
    "bbcodex-0.1.0.dist-info/METADATA",
]


def _sdist(members: list[str]) -> list[str]:
    """Prefix member paths with the sdist root directory."""
    return [f"{ROOT}/{member}" for member in members]


def _write_sdist(path: Path, names: list[str]) -> None:
    """Write an sdist with empty files at the given archive names."""
    with tarfile.open(path, "w:gz") as archive:
        for name in names:
            archive.addfile(tarfile.TarInfo(name), io.BytesIO(b""))


def _write_wheel(path: Path, names: list[str]) -> None:
    """Write a wheel with empty files at the given archive names."""
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "")


@pytest.fixture
def tracked_file(tmp_path: Path) -> Path:
    """Write the tracked paths the way ``git ls-files -z`` prints them."""
    path = tmp_path / "tracked"
    path.write_text("\0".join(sorted(TRACKED)) + "\0", encoding="utf-8")
    return path


@pytest.fixture
def dist_dir(tmp_path: Path) -> Path:
    """Build a directory holding a correct sdist and wheel."""
    path = tmp_path / "dist"
    path.mkdir()
    _write_sdist(path / f"{ROOT}.tar.gz", _sdist(SDIST_MEMBERS))
    _write_wheel(path / f"{ROOT}-py3-none-any.whl", WHEEL_NAMES)
    return path


class TestReadTracked:
    """Parse the tracked-file list."""

    def test_splits_on_nul(self) -> None:
        """Return each NUL-terminated path once."""
        assert read_tracked("a\0b/c\0") == {"a", "b/c"}


class TestCheckSdist:
    """Validate sdist member lists."""

    def test_accepts_expected_layout(self) -> None:
        """Return no errors for the allowlisted, fully tracked layout."""
        assert check_sdist(_sdist(SDIST_MEMBERS), TRACKED) == []

    @pytest.mark.parametrize(
        ("extra", "message"),
        [
            (".claude/settings.local.json", "unexpected top-level entry .claude"),
            (".claude/settings.local.json", "forbidden path .claude/"),
            (".idea/workspace.xml", "forbidden path .idea/"),
            (".worktrees/x/file", "forbidden path .worktrees/"),
            (".venv/bin/python", "forbidden path .venv/"),
            ("env/notes.md", "unexpected top-level entry env"),
            ("Makefile", "unexpected top-level entry Makefile"),
            ("docs/home/user/notes.md", "forbidden path docs/home/user/notes.md"),
            (f"docs/{UUID_NAME}.md", f"forbidden path docs/{UUID_NAME}.md"),
            ("tests/__pycache__/x.pyc", "forbidden path tests/__pycache__/x.pyc"),
            ("docs/.env", "forbidden path docs/.env"),
            ("bbcodex/scratch.py", "untracked file bbcodex/scratch.py"),
            ("tests/tmp/data.txt", "untracked file tests/tmp/data.txt"),
        ],
    )
    def test_rejects_junk(self, extra: str, message: str) -> None:
        """Report each unexpected, forbidden or untracked path."""
        errors = check_sdist(_sdist([*SDIST_MEMBERS, extra]), TRACKED)
        assert any(message in error for error in errors)

    @pytest.mark.parametrize("name", ["docs/.ideas/x.md", "docs/.venvrc"])
    def test_forbidden_names_need_a_boundary(self, name: str) -> None:
        """Do not flag paths that merely start like a forbidden name."""
        errors = check_sdist(_sdist([*SDIST_MEMBERS, name]), TRACKED)
        assert not any("forbidden" in error for error in errors)

    @pytest.mark.parametrize(
        "stray",
        [".claude-settings.json", ".claude/bbcodex/private.txt", "notes.txt"],
    )
    def test_rejects_files_outside_the_root(self, stray: str) -> None:
        """Report archive members that sit beside the root directory."""
        errors = check_sdist([*_sdist(SDIST_MEMBERS), stray], TRACKED)
        assert f"sdist: file outside the root directory {stray}" in errors

    def test_rejects_a_missing_root(self) -> None:
        """Report an archive without a ``bbcodex-<version>`` directory."""
        errors = check_sdist(["other/README.md"], TRACKED)
        assert len(errors) == 1
        assert "root directory" in errors[0]

    def test_reports_missing_tracked_file(self) -> None:
        """Report a tracked, shipped file that the sdist lacks."""
        members = [name for name in SDIST_MEMBERS if name != TOML]
        assert check_sdist(_sdist(members), TRACKED) == [f"sdist: missing {TOML}"]

    def test_reports_missing_pkg_info(self) -> None:
        """Report the generated ``PKG-INFO`` when it is absent."""
        members = [name for name in SDIST_MEMBERS if name != "PKG-INFO"]
        assert check_sdist(_sdist(members), TRACKED) == ["sdist: missing PKG-INFO"]


class TestCheckWheel:
    """Validate wheel member lists."""

    def test_accepts_expected_layout(self) -> None:
        """Return no errors for a package-only wheel."""
        assert check_wheel(WHEEL_NAMES, TRACKED) == []

    @pytest.mark.parametrize(
        "name",
        [
            "tests/test_x.py",
            "bbcodex-private/notes.txt",
            "bbcodex-0.1.0.data/scripts/run",
            "bbcodex-0.1.0.dist-info",
        ],
    )
    def test_rejects_unexpected_paths(self, name: str) -> None:
        """Report paths outside the package and its dist-info directory."""
        assert f"wheel: unexpected path {name}" in check_wheel(
            [*WHEEL_NAMES, name], TRACKED
        )

    def test_rejects_forbidden_path(self) -> None:
        """Report forbidden paths even inside the package."""
        errors = check_wheel([*WHEEL_NAMES, "bbcodex/.claude/x"], TRACKED)
        assert "wheel: forbidden path bbcodex/.claude/x" in errors

    def test_rejects_untracked_package_file(self) -> None:
        """Report package files that git does not track."""
        errors = check_wheel([*WHEEL_NAMES, "bbcodex/scratch.py"], TRACKED)
        assert errors == ["wheel: untracked file bbcodex/scratch.py"]

    def test_reports_missing_tracked_file(self) -> None:
        """Report a tracked package file that the wheel lacks."""
        names = [name for name in WHEEL_NAMES if name != TOML]
        assert check_wheel(names, TRACKED) == [f"wheel: missing {TOML}"]

    @pytest.mark.parametrize(
        "tracked", [TRACKED, TRACKED - {TYPED}], ids=["tracked", "untracked"]
    )
    def test_requires_py_typed(self, tracked: set[str]) -> None:
        """Report a wheel without ``py.typed``, whether or not git tracks it."""
        names = [name for name in WHEEL_NAMES if name != TYPED]
        assert check_wheel(names, tracked) == [f"wheel: missing {TYPED}"]

    def test_rejects_untracked_py_typed(self) -> None:
        """Report a ``py.typed`` that the wheel ships but git does not track."""
        assert check_wheel(WHEEL_NAMES, TRACKED - {TYPED}) == [
            f"wheel: untracked file {TYPED}"
        ]


class TestCheckDist:
    """Validate artifacts read from a directory."""

    def test_requires_one_sdist_and_one_wheel(self, tmp_path: Path) -> None:
        """Report an empty dist directory."""
        errors = check_dist(tmp_path, TRACKED)
        assert len(errors) == 1
        assert "found 0 sdists and 0 wheels" in errors[0]

    def test_accepts_good_artifacts(self, dist_dir: Path) -> None:
        """Return no errors for a matching sdist and wheel."""
        assert check_dist(dist_dir, TRACKED) == []

    def test_ignores_directory_entries(self, tmp_path: Path) -> None:
        """Skip directory members in both archives."""
        dist = tmp_path / "dist"
        dist.mkdir()
        with tarfile.open(dist / f"{ROOT}.tar.gz", "w:gz") as archive:
            for name in _sdist(SDIST_MEMBERS):
                archive.addfile(tarfile.TarInfo(name), io.BytesIO(b""))
            directory = tarfile.TarInfo(f"{ROOT}/bbcodex")
            directory.type = tarfile.DIRTYPE
            archive.addfile(directory)
        _write_wheel(
            dist / f"{ROOT}-py3-none-any.whl", [*WHEEL_NAMES, "bbcodex/builtins/"]
        )
        assert check_dist(dist, TRACKED) == []


class TestMain:
    """Exercise the command-line entry point."""

    def test_exit_zero_on_good_artifacts(
        self, dist_dir: Path, tracked_file: Path
    ) -> None:
        """Return ``0`` when both artifacts pass."""
        assert main([str(dist_dir), "--tracked", str(tracked_file)]) == 0

    def test_exit_one_and_report_on_untracked_file(
        self,
        dist_dir: Path,
        tracked_file: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Return ``1`` and print each problem to stderr."""
        _write_sdist(
            dist_dir / f"{ROOT}.tar.gz",
            _sdist([*SDIST_MEMBERS, "bbcodex/scratch.py"]),
        )
        assert main([str(dist_dir), "--tracked", str(tracked_file)]) == 1
        assert "sdist: untracked file bbcodex/scratch.py" in capsys.readouterr().err
