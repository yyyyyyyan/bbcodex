"""Verify package metadata."""

import bbcodex


def test_version_is_set() -> None:
    """Verify that the package exposes a version string."""
    assert isinstance(bbcodex.__version__, str)
    assert bbcodex.__version__ == "0.1.0"
