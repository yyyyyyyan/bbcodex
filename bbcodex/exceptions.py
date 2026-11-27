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


class OutputTooLargeError(BBCodexError):
    """Signal that converting would produce more output than the limit allows.

    ``BBCode.convert`` sets the limit from the length of its input and the
    instance's ``max_output_ratio``.

    :param limit: The limit, in characters.
    """

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"Output exceeds the limit of {limit:,} characters")


class ProfileNotFoundError(BBCodexError):
    """Signal that a profile cannot be found in any search path.

    :param name: The profile name that was not found.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Profile not found: {name}")


class InvalidNameError(BBCodexError):
    """Signal that a profile, preset, or layer name is not a plain name.

    A plain name cannot reach a file outside the profile directories: it is
    not empty, does not start with ``.``, contains no slash, backslash or
    colon and no control character, and is not a Windows device name.

    :param name: The rejected name.
    :param kind: What the name identifies: ``profile``, ``preset`` or
        ``layer``.
    """

    def __init__(self, name: str, kind: str = "profile") -> None:
        self.name = name
        self.kind = kind
        super().__init__(
            f"Invalid {kind} name {name!r}: a name must not be empty, start "
            "with '.', contain '/', '\\' or ':' or a control character, or be "
            "a Windows device name such as 'nul'"
        )


class CircularLayerError(BBCodexError):
    """Signal that a circular layer dependency was detected.

    :param layer: The layer name that caused the cycle.
    :param chain: The layer resolution chain that led to the cycle.
    """

    def __init__(self, layer: str, chain: tuple[str, ...]) -> None:
        self.layer = layer
        self.chain = chain
        path = " -> ".join((*chain, layer))
        super().__init__(f"Circular layer dependency: {path}")


class PresetNotFoundError(BBCodexError):
    """Signal that a markdown preset cannot be found.

    :param name: The preset name that was not found.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Preset not found: {name}")
