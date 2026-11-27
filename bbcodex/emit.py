"""Emit BBCode text from an AST."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode

if TYPE_CHECKING:
    from collections.abc import Iterator


def emit_bbcode(nodes: tuple[Node, ...]) -> str:
    """Reconstruct BBCode source text from AST nodes.

    Emit a canonical form: attributes are always written with ``=``
    syntax (e.g. ``[tag=value]``), even if the original source used
    space-separated attributes. The tree is walked with an explicit
    stack, so input nested thousands of levels deep is emitted without
    exhausting Python's recursion limit.

    :param nodes: The AST nodes to emit.
    :returns: The BBCode text.
    """
    parts: list[str] = []
    stack: list[tuple[Iterator[Node], TagNode | None]] = [(iter(nodes), None)]
    while stack:
        children, parent = stack[-1]
        node = next(children, None)
        if node is None:
            stack.pop()
            if parent is not None:
                parts.append(f"[/{parent.name}]")
        elif isinstance(node, TextNode):
            parts.append(node.text)
        elif isinstance(node, TagNode):
            parts.append(_open_tag(node))
            if not node.self_closing:
                stack.append((iter(node.children), node))
    return "".join(parts)


def _open_tag(node: TagNode) -> str:
    """Emit the opening tag of a tag node.

    :param node: The tag node.
    :returns: ``[name]`` or ``[name=attr]``.
    """
    if node.attr is not None:
        return f"[{node.name}={node.attr}]"
    return f"[{node.name}]"
