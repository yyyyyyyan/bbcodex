"""Provide shared fixture helpers for end-to-end tests."""

from __future__ import annotations

from pathlib import Path

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def read_fixture(profile: str, name: str, ext: str) -> str:
    """Read a fixture file from ``tests/fixtures/<profile>/<name>.<ext>``.

    :param profile: Subdirectory name under fixtures.
    :param name: Base filename without extension.
    :param ext: File extension without the leading dot.
    :returns: File contents as a string.
    """
    return (FIXTURES_DIR / profile / f"{name}.{ext}").read_text(encoding="utf-8")


def golden_ids(subdir: str) -> list[str]:
    """Return fixture names for use as ``pytest.mark.parametrize`` ids.

    :param subdir: Subdirectory name under fixtures.
    :returns: Sorted list of fixture basenames.
    """
    directory = FIXTURES_DIR / subdir
    return [
        f.stem
        for f in sorted(directory.glob("*.bbcode"))
        if f.with_suffix(".md").exists()
    ]


def golden_pairs(subdir: str) -> list[tuple[str, str]]:
    """Find all ``.bbcode`` / ``.md`` pairs in a fixture subdirectory.

    Return ``(bbcode_input, markdown_expected)`` tuples for each pair.

    :param subdir: Subdirectory name under fixtures.
    :returns: List of ``(bbcode_input, markdown_expected)`` tuples.
    """
    directory = FIXTURES_DIR / subdir
    pairs = []
    for bbcode_file in sorted(directory.glob("*.bbcode")):
        md_file = bbcode_file.with_suffix(".md")
        if md_file.exists():
            pairs.append(
                (
                    bbcode_file.read_text(encoding="utf-8"),
                    md_file.read_text(encoding="utf-8"),
                )
            )
    return pairs
