"""Provide shared fixture helpers for end-to-end tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import bbcodex

FIXTURES_DIR = Path(__file__).parent / "fixtures"
PRESET_FIXTURES = "presets"
MATRIX_NAME = "matrix"

_BUILTINS_DIR = Path(bbcodex.__file__).parent / "builtins"
ALL_PROFILES = sorted(p.stem for p in (_BUILTINS_DIR / "profiles").glob("*.toml"))
ALL_PRESETS = sorted(p.stem for p in (_BUILTINS_DIR / "presets").glob("*.toml"))


def read_fixture(profile: str, name: str, ext: str) -> str:
    """Read a fixture file from ``tests/fixtures/<profile>/<name>.<ext>``.

    :param profile: Subdirectory name under fixtures.
    :param name: Base filename without extension.
    :param ext: File extension without the leading dot.
    :returns: File contents as a string.
    """
    return (FIXTURES_DIR / profile / f"{name}.{ext}").read_text(encoding="utf-8")


def golden_cases() -> list[tuple[str, str]]:
    """Find every profile fixture that needs a ``<name>.md`` golden file.

    Walk each subdirectory of ``tests/fixtures`` except the preset
    fixtures, so a new profile's fixtures run without touching the tests.
    The matrix input ``matrix.bbcode`` is left to the matrix test.

    :returns: Sorted ``(profile, name)`` pairs, one per ``.bbcode`` file.
    """
    return [
        (directory.name, source.stem)
        for directory in sorted(FIXTURES_DIR.iterdir())
        if directory.is_dir() and directory.name != PRESET_FIXTURES
        for source in sorted(directory.glob("*.bbcode"))
        if source.stem != MATRIX_NAME
    ]


def assert_golden(path: Path, actual: str) -> None:
    """Compare ``actual`` with a golden file, or rewrite the file to match.

    Set ``UPDATE_GOLDENS=1`` to write ``actual`` to ``path`` instead of
    comparing. A rewrite fails the test, so a run that changed a golden
    file can never pass: review the diff, then run again without the flag.

    :param path: The golden file.
    :param actual: The text the code produced.
    """
    if os.environ.get("UPDATE_GOLDENS") == "1":
        if path.is_file() and path.read_text(encoding="utf-8") == actual:
            return
        path.write_text(actual, encoding="utf-8")
        pytest.fail(
            f"rewrote {path.relative_to(FIXTURES_DIR)}; review it and run again"
        )
    assert path.is_file(), f"{path} is missing; create it with UPDATE_GOLDENS=1"
    assert actual == path.read_text(encoding="utf-8")
