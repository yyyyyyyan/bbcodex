"""Emit BBCode text from an AST."""

from __future__ import annotations

from collections import Counter
from types import MappingProxyType
from typing import TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode

if TYPE_CHECKING:
    from collections.abc import Mapping

    from bbcodex.parser import Delimiters, ItemRule

_NO_ITEMS: Mapping[str, ItemRule] = MappingProxyType({})
_NO_DELIMITERS: Mapping[str, Delimiters] = MappingProxyType({})


def emit_bbcode(
    nodes: tuple[Node, ...],
    items: Mapping[str, ItemRule] | None = None,
    delimited: Mapping[str, Delimiters] | None = None,
) -> str:
    """Reconstruct BBCode source text from AST nodes.

    An attribute is written as the source had it: after ``=`` in
    ``[tag=value]``, and after a space in ``[tag name=value]``. The tree
    is walked with an explicit stack, so input nested thousands of levels
    deep is emitted without exhausting Python's recursion limit.

    An item gets its closing tag only where the text needs it to end the
    item there: not before an item of the same container, nor at the end
    of its parent, nor before a line break for an item outside its
    container.

    A delimited tag is written between its strings, such as ``==x==``. One
    with no content is left out: it renders nothing, and its strings with
    nothing between them don't read back as the tag.

    :param nodes: The AST nodes to emit.
    :param items: How each item tag ends, as for ``parse``.
    :param delimited: The strings of each tag written between two of them,
        as ``TagEnds.delimited`` gives them to ``parse``.
    :returns: The BBCode text.
    """
    rules = _NO_ITEMS if items is None else items
    strings = _NO_DELIMITERS if delimited is None else delimited
    containers = {name for rule in rules.values() for name in rule.containers}
    open_containers: Counter[str] = Counter()
    parts: list[str] = []
    stack: list[tuple[tuple[Node, ...], int, TagNode | None]] = [(nodes, 0, None)]
    while stack:
        children, index, parent = stack.pop()
        if index == len(children):
            if parent is not None:
                delimiters = strings.get(parent.name)
                parts.append(
                    close_tag(parent) if delimiters is None else delimiters.close
                )
                open_containers[parent.name] -= parent.name in containers
            continue
        node = children[index]
        stack.append((children, index + 1, parent))
        if isinstance(node, TextNode):
            parts.append(node.text)
            continue
        delimiters = strings.get(node.name)
        if delimiters is not None and not node.children:
            continue
        parts.append(open_tag(node) if delimiters is None else delimiters.open)
        if node.self_closing:
            continue
        rule = rules.get(node.name)
        following = children[index + 1] if index + 1 < len(children) else None
        if rule is not None and _ends_by_itself(
            rule,
            following,
            rules,
            outside=not any(open_containers[name] for name in rule.containers),
        ):
            stack.append((node.children, 0, None))
        else:
            open_containers[node.name] += node.name in containers
            stack.append((node.children, 0, node))
    return "".join(parts)


def _ends_by_itself(
    rule: ItemRule,
    after: Node | None,
    items: Mapping[str, ItemRule],
    *,
    outside: bool,
) -> bool:
    """Tell whether an item ends without its closing tag before its next sibling.

    ``outside`` says that no tag of the item's container is open around it.
    """
    if after is None:
        return True
    if isinstance(after, TextNode):
        return outside and after.text.startswith("\n")
    sibling = items.get(after.name)
    return sibling is not None and sibling.container == rule.container


def open_tag(node: TagNode) -> str:
    """Return the opening tag of a tag node, with its attribute as written.

    The result is ``[name]``, ``[name=attr]`` or ``[name attr]``.
    """
    if node.attr is not None:
        return f"[{node.name}{' ' if node.spaced else '='}{node.attr}]"
    return f"[{node.name}]"


def close_tag(node: TagNode) -> str:
    """Return the closing tag of a tag node: ``[/name]``."""
    return f"[/{node.name}]"
