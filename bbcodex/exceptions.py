"""Provide exceptions for bbcodex."""

from __future__ import annotations

from typing import Any, override


def _restore(cls: type[BBCodexError], args: tuple[object, ...]) -> BBCodexError:
    """Rebuild an exception from its message, without ``__init__``.

    :param cls: The exception class.
    :param args: The exception's ``args``, which hold its message.
    :returns: The new exception, without the attributes that ``__init__`` set.
    """
    error = cls.__new__(cls)
    Exception.__init__(error, *args)
    return error


class BBCodexError(Exception):
    """Base exception for bbcodex errors.

    An exception can be pickled, so one that a worker process raises reaches
    the parent process as it was, with its attributes.
    """

    @override
    def __reduce__(self) -> tuple[Any, ...]:
        """Describe how to rebuild the exception, for ``pickle``.

        Each subclass takes the parts of its message, not the message, so
        ``pickle`` can't call it with ``args`` as it does for other
        exceptions. The attributes come last, as the state that ``pickle``
        sets after it has stored the new exception, so an attribute that
        refers back to the exception rebuilds too.

        :returns: The function that rebuilds the exception, its arguments and
            the attributes.
        """
        return _restore, (type(self), self.args), self.__dict__


class UnknownTagError(BBCodexError):
    """Error for an unknown tag when ``unknown_tags`` is ``"error"``.

    :param tag: The unknown tag name.
    :param position: Character offset of the tag in the source text.
    """

    def __init__(self, tag: str, position: int) -> None:
        self.tag = tag
        self.position = position
        super().__init__(f"Unknown tag: [{tag}] at position {position}")


class OutputTooLargeError(BBCodexError):
    """Error for a conversion whose output would pass the limit.

    ``BBCode.convert`` sets the limit from the length of its input and the
    instance's ``max_output_ratio``. It checks the Markdown against the
    limit, and before that the text that the profile's regex tags leave.

    :param limit: The limit, in characters.
    """

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"Output exceeds the limit of {limit:,} characters")


class ProfileNotFoundError(BBCodexError):
    """Error for a profile name that bbcodex can't find.

    :param name: The profile name that was not found.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Profile not found: {name}")


class InvalidNameError(BBCodexError):
    """Error for a profile, preset or layer name that is not a plain name.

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
    """Error for a layer that builds on itself, directly or through other layers.

    :param layer: The layer name that caused the cycle.
    :param chain: The layer resolution chain that led to the cycle.
    """

    def __init__(self, layer: str, chain: tuple[str, ...]) -> None:
        self.layer = layer
        self.chain = chain
        path = " -> ".join((*chain, layer))
        super().__init__(f"Circular layer dependency: {path}")


class PresetNotFoundError(BBCodexError):
    """Error for a preset name that bbcodex can't find.

    :param name: The preset name that was not found.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Preset not found: {name}")
