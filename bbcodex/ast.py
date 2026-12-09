"""Define AST node types for parsed BBCode."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TextNode:
    """Represent a plain text segment.

    :param text: The raw text content.
    :param position: Character offset in the source text.
    """

    text: str
    position: int


@dataclass(frozen=True, slots=True)
class TagNode:
    """Represent a BBCode tag with optional attribute and children.

    :param name: Tag name (lowercase, e.g. ``b``, ``url``).
    :param attr: Attribute text after the ``=`` or the space, or ``None``.
    :param children: Child nodes (empty tuple for self-closing tags).
    :param self_closing: Whether this tag is self-closing (e.g. ``[hr]``, ``[*]``).
    :param position: Character offset of the opening ``[`` in the source text.
    :param spaced: Whether the attribute follows a space, as in
        ``[img alt=x]``, instead of ``=``. ``emit_bbcode`` writes it back
        the same way.
    """

    name: str
    attr: str | None
    children: tuple[Node, ...]
    self_closing: bool = False
    position: int = 0
    spaced: bool = False


type Node = TextNode | TagNode
