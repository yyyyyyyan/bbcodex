"""Tokenize and parse BBCode using a two-phase, stack-based parser.

Two-phase design: tokenize the raw BBCode string into a flat list of
tokens, then parse the token stream into an AST using an iterative
stack-based parser with lenient error recovery.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode

if TYPE_CHECKING:
    from collections.abc import Callable

_TAG_RE = re.compile(
    r"\[(?P<close>/)?(?P<name>[a-zA-Z0-9*#]+)"
    r"(?:[= ](?P<attr>(?:[^\[\]]*|\[[^\]]*\])*))?\]"
)


class TokenKind(Enum):
    """Classify a tokenized BBCode segment."""

    TEXT = "text"
    OPEN = "open"
    CLOSE = "close"


@dataclass(frozen=True, slots=True)
class Token:
    """Store a tokenized segment of BBCode source text.

    :param kind: The token classification.
    :param name: Tag name (lowercase) for OPEN/CLOSE, or text content for TEXT.
    :param attr: Attribute value for OPEN tokens with ``=``, otherwise ``None``.
    :param position: Character offset in the source text.
    """

    kind: TokenKind
    name: str
    attr: str | None
    position: int


@dataclass(slots=True)
class _StackEntry:
    """Represent an open tag on the parser stack.

    :param name: Tag name (lowercase).
    :param attr: Attribute value, or ``None``.
    :param position: Character offset of the opening tag.
    :param children: Child nodes accumulated so far.
    """

    name: str
    attr: str | None
    position: int
    children: list[Node] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class RecoveryInfo:
    """Describe a parser recovery event.

    :param tag: The tag name involved in the recovery.
    :param message: A human-readable description of the issue.
    :param position: Character offset in the source text.
    """

    tag: str
    message: str
    position: int


def _find_raw_close(text: str, name: str, start: int) -> int:
    """Find the position of a case-insensitive close tag in source text.

    :param text: The full source text.
    :param name: The tag name (lowercase) to match.
    :param start: Position to start searching from.
    :returns: Position of the close tag, or ``-1`` if not found.
    """
    close_re = re.compile(rf"\[/{re.escape(name)}\]", re.IGNORECASE)
    m = close_re.search(text, start)
    return m.start() if m is not None else -1


def _emit_raw_content(
    tokens: list[Token],
    text: str,
    name: str,
    content_start: int,
) -> int:
    """Scan for the close tag and emit raw content as TEXT + CLOSE tokens.

    :param tokens: Token list to append to (mutated in place).
    :param text: The full source text.
    :param name: The raw tag name (lowercase).
    :param content_start: Position where the raw content begins.
    :returns: Position after the close tag, or ``-1`` if no close tag found.
    """
    close_pos = _find_raw_close(text, name, content_start)
    if close_pos == -1:
        return -1
    raw_content = text[content_start:close_pos]
    if raw_content:
        tokens.append(Token(TokenKind.TEXT, raw_content, None, content_start))
    tokens.append(Token(TokenKind.CLOSE, name, None, close_pos))
    return close_pos + len(name) + 3  # [/name]


def _tokenize(text: str, raw_tags: set[str] | None = None) -> list[Token]:
    """Tokenize BBCode source text into a flat list of tokens.

    When a tag name appears in ``raw_tags``, the tokenizer scans forward
    for the matching close tag and emits all content between as a single
    TEXT token, without parsing inner BBCode.

    :param text: The raw BBCode string.
    :param raw_tags: Tag names whose content should not be parsed.
    :returns: A list of tokens in source order.
    """
    if raw_tags is None:
        raw_tags = set()

    tokens: list[Token] = []
    last_end = 0

    for m in _TAG_RE.finditer(text):
        start = m.start()
        if start < last_end:
            continue

        if start > last_end:
            tokens.append(Token(TokenKind.TEXT, text[last_end:start], None, last_end))

        name = m.group("name").lower()
        if m.group("close"):
            if m.group("attr") is not None:
                tokens.append(Token(TokenKind.TEXT, m.group(), None, start))
            else:
                tokens.append(Token(TokenKind.CLOSE, name, None, start))
        else:
            tokens.append(Token(TokenKind.OPEN, name, m.group("attr"), start))

            if name in raw_tags:
                end = _emit_raw_content(tokens, text, name, m.end())
                if end != -1:
                    last_end = end
                    continue

        last_end = m.end()

    if last_end < len(text):
        tokens.append(Token(TokenKind.TEXT, text[last_end:], None, last_end))

    return tokens


def _current_children(stack: list[_StackEntry], root: list[Node]) -> list[Node]:
    """Return the child list that new nodes should be appended to.

    :param stack: The current parser stack.
    :param root: The root node list (used when stack is empty).
    :returns: The active child list.
    """
    return stack[-1].children if stack else root


def _pop_as_tag(stack: list[_StackEntry]) -> TagNode:
    """Pop the top stack entry and return it as a ``TagNode``.

    :param stack: The current parser stack (mutated in place).
    :returns: A ``TagNode`` built from the popped entry.
    """
    entry = stack.pop()
    return TagNode(
        entry.name, entry.attr, tuple(entry.children), position=entry.position
    )


def _find_matching_open(
    stack: list[_StackEntry],
    name: str,
) -> int | None:
    """Find the index of the innermost matching open tag on the stack.

    :param stack: The current parser stack.
    :param name: The tag name to match (lowercase).
    :returns: The stack index of the match, or ``None`` if not found.
    """
    for i in range(len(stack) - 1, -1, -1):
        if stack[i].name == name:
            return i
    return None


def _auto_close_above(
    stack: list[_StackEntry],
    match_index: int,
    root: list[Node],
) -> None:
    """Auto-close all stack entries above ``match_index``.

    Each popped entry becomes a child of the entry below it (or root).

    :param stack: The current parser stack (mutated in place).
    :param match_index: The index of the target matching tag.
    :param root: The root node list (used when stack becomes empty).
    """
    while len(stack) - 1 > match_index:
        tag = _pop_as_tag(stack)
        _current_children(stack, root).append(tag)


def _notify_mismatched(
    stack: list[_StackEntry],
    match_index: int,
    on_recovery: Callable[[RecoveryInfo], None],
) -> None:
    """Notify the recovery callback about auto-closed entries above ``match_index``.

    :param stack: The current parser stack.
    :param match_index: The index of the matching open tag.
    :param on_recovery: Callback to invoke for each mismatched entry.
    """
    for i in range(len(stack) - 1, match_index, -1):
        entry = stack[i]
        on_recovery(
            RecoveryInfo(
                entry.name, "Auto-closed due to nesting mismatch", entry.position
            )
        )


def _handle_close_token(
    token: Token,
    text: str,
    stack: list[_StackEntry],
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> None:
    """Handle a CLOSE token during parsing.

    :param token: The close token to process.
    :param text: The full source text (for extracting raw substrings).
    :param stack: The current parser stack (mutated in place).
    :param root: The root node list (mutated in place).
    :param on_recovery: Optional callback invoked at each recovery point.
    """
    match_index = _find_matching_open(stack, token.name)

    if match_index is None:
        if on_recovery is not None:
            on_recovery(RecoveryInfo(token.name, "Orphan closing tag", token.position))
        raw = text[token.position : token.position + len(token.name) + 3]
        _current_children(stack, root).append(TextNode(raw, token.position))
    else:
        if on_recovery is not None:
            _notify_mismatched(stack, match_index, on_recovery)
        _auto_close_above(stack, match_index, root)
        tag = _pop_as_tag(stack)
        _current_children(stack, root).append(tag)


def _drain_stack(
    stack: list[_StackEntry],
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> None:
    """Drain remaining stack entries as unclosed tags.

    :param stack: The current parser stack (mutated in place).
    :param root: The root node list (mutated in place).
    :param on_recovery: Optional callback invoked for each unclosed tag.
    """
    if on_recovery is not None:
        while stack:
            entry = stack[-1]
            on_recovery(RecoveryInfo(entry.name, "Unclosed tag", entry.position))
            tag = _pop_as_tag(stack)
            _current_children(stack, root).append(tag)
    else:
        while stack:
            tag = _pop_as_tag(stack)
            _current_children(stack, root).append(tag)


def parse(
    text: str,
    self_closing_tags: set[str] | None = None,
    on_recovery: Callable[[RecoveryInfo], None] | None = None,
    raw_tags: set[str] | None = None,
) -> tuple[Node, ...]:
    """Parse BBCode text into an AST.

    Orphan close tags (no matching open tag) are preserved as ``TextNode``
    using the original source substring to keep the user's exact input.

    :param text: The BBCode source text.
    :param self_closing_tags: Tag names that are self-closing (e.g. ``{"hr", "*"}``).
    :param on_recovery: Optional callback invoked at each recovery point.
    :param raw_tags: Tag names whose content should not be parsed as BBCode.
    :returns: A tuple of top-level AST nodes.
    """
    if self_closing_tags is None:
        self_closing_tags = set()
    else:
        self_closing_tags = {tag.lower() for tag in self_closing_tags}

    tokens = _tokenize(text, raw_tags)

    stack: list[_StackEntry] = []
    root: list[Node] = []

    for token in tokens:
        match token.kind:
            case TokenKind.TEXT:
                _current_children(stack, root).append(
                    TextNode(token.name, token.position)
                )

            case TokenKind.OPEN:
                if token.name in self_closing_tags:
                    _current_children(stack, root).append(
                        TagNode(
                            token.name,
                            token.attr,
                            (),
                            self_closing=True,
                            position=token.position,
                        )
                    )
                else:
                    stack.append(_StackEntry(token.name, token.attr, token.position))

            case TokenKind.CLOSE:
                _handle_close_token(token, text, stack, root, on_recovery)

    _drain_stack(stack, root, on_recovery)

    return tuple(root)
