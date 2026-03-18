"""Emit BBCode text from an AST."""

from __future__ import annotations

from bbcodex.ast import Node, TagNode, TextNode


def emit_bbcode(nodes: tuple[Node, ...]) -> str:
    """Reconstruct BBCode source text from AST nodes.

    Emit a canonical form: attributes are always written with ``=``
    syntax (e.g. ``[tag=value]``), even if the original source used
    space-separated attributes.

    :param nodes: The AST nodes to emit.
    :returns: The BBCode text.
    """
    parts: list[str] = []

    for node in nodes:
        if isinstance(node, TextNode):
            parts.append(node.text)
        elif isinstance(node, TagNode):
            parts.append(_emit_tag(node))

    return "".join(parts)


def _emit_tag(node: TagNode) -> str:
    """Emit a single tag node as BBCode text.

    :param node: The tag node to emit.
    :returns: The BBCode text for this tag.
    """
    if node.attr is not None:
        open_tag = f"[{node.name}={node.attr}]"
    else:
        open_tag = f"[{node.name}]"

    if node.self_closing:
        return open_tag

    content = emit_bbcode(node.children)
    return f"{open_tag}{content}[/{node.name}]"
