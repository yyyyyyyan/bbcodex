"""Provide exceptions for bbcodex."""

from __future__ import annotations


class BBCodexError(Exception):
    """Represent the base exception for all bbcodex errors."""


class UnknownTagError(BBCodexError):
    """Signal that an unknown tag was encountered and ``unknown_tags`` is ``error``.

    :param tag: The unknown tag name.
    :param position: Character offset of the tag in the source text.
    """

    def __init__(self, tag: str, position: int) -> None:
        self.tag = tag
        self.position = position
        super().__init__(f"Unknown tag: [{tag}] at position {position}")


class ProfileNotFoundError(BBCodexError):
    """Signal that a profile cannot be found in any search path.

    :param name: The profile name that was not found.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Profile not found: {name}")
