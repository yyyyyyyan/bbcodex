"""Tokenize and parse BBCode using a two-phase, stack-based parser.

Two-phase design: tokenize the raw BBCode string into a flat list of
tokens, then parse the token stream into an AST using an iterative
stack-based parser with lenient error recovery.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode

if TYPE_CHECKING:
    from collections.abc import Callable

MAX_NESTING_DEPTH = 100
"""Deepest tag nesting the parser builds; deeper opening tags stay text.

Rendering copies, and for quotes re-prefixes, each level's content into
its parent, so time and output size grow with depth times content size.
The cap bounds that factor, and real posts never nest this deep.
"""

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


class _OpenTags:
    """Hold the parser stack of open tags and count them by name.

    The counts let ``_find_matching_open`` reject a closing tag that
    matches no open tag in constant time instead of scanning the stack.
    """

    __slots__ = ("_counts", "_entries")

    def __init__(self) -> None:
        self._entries: list[_StackEntry] = []
        self._counts: Counter[str] = Counter()

    def __len__(self) -> int:
        """Return the number of open tags.

        :returns: The stack depth.
        """
        return len(self._entries)

    def __getitem__(self, index: int) -> _StackEntry:
        """Return the open tag at a stack position.

        :param index: Position from the bottom, or negative from the top.
        :returns: The open tag.
        """
        return self._entries[index]

    def push(self, entry: _StackEntry) -> None:
        """Push an open tag.

        :param entry: The open tag.
        """
        self._entries.append(entry)
        self._counts[entry.name] += 1

    def pop(self) -> _StackEntry:
        """Pop the innermost open tag.

        :returns: The popped tag.
        """
        entry = self._entries.pop()
        self._counts[entry.name] -= 1
        return entry

    def children_or(self, root: list[Node]) -> list[Node]:
        """Return the child list of the innermost open tag.

        :param root: The root node list, returned when no tag is open.
        :returns: The list that new nodes belong in.
        """
        entries = self._entries
        return entries[-1].children if entries else root

    def count(self, name: str) -> int:
        """Count the open tags with a name.

        :param name: Tag name (lowercase).
        :returns: How many open tags have that name.
        """
        return self._counts[name]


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


def _pop_as_tag(stack: _OpenTags) -> TagNode:
    """Pop the top stack entry and return it as a ``TagNode``.

    :param stack: The current parser stack (mutated in place).
    :returns: A ``TagNode`` built from the popped entry.
    """
    entry = stack.pop()
    return TagNode(
        entry.name, entry.attr, tuple(entry.children), position=entry.position
    )


def _find_matching_open(
    stack: _OpenTags,
    name: str,
) -> int | None:
    """Find the index of the innermost matching open tag on the stack.

    :param stack: The current parser stack.
    :param name: The tag name to match (lowercase).
    :returns: The stack index of the match, or ``None`` if not found.
    """
    if not stack.count(name):
        return None
    for i in range(len(stack) - 1, -1, -1):
        if stack[i].name == name:
            return i
    return None


def _auto_close_above(
    stack: _OpenTags,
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
        stack.children_or(root).append(tag)


def _notify_mismatched(
    stack: _OpenTags,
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
    stack: _OpenTags,
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> bool:
    """Handle a CLOSE token during parsing.

    :param token: The close token to process.
    :param text: The full source text (for extracting raw substrings).
    :param stack: The current parser stack (mutated in place).
    :param root: The root node list (mutated in place).
    :param on_recovery: Optional callback invoked at each recovery point.
    :returns: Whether the token closed an open tag (``False`` for an
        orphan closing tag).
    """
    match_index = _find_matching_open(stack, token.name)

    if match_index is None:
        if on_recovery is not None:
            on_recovery(RecoveryInfo(token.name, "Orphan closing tag", token.position))
        raw = text[token.position : token.position + len(token.name) + 3]
        stack.children_or(root).append(TextNode(raw, token.position))
        return False

    if on_recovery is not None:
        _notify_mismatched(stack, match_index, on_recovery)
    _auto_close_above(stack, match_index, root)
    tag = _pop_as_tag(stack)
    stack.children_or(root).append(tag)
    return True


def _drain_stack(
    stack: _OpenTags,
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
            stack.children_or(root).append(tag)
    else:
        while stack:
            tag = _pop_as_tag(stack)
            stack.children_or(root).append(tag)


@dataclass(slots=True)
class _Overflow:
    """Keep opening tags past ``MAX_NESTING_DEPTH`` and their closing tags as text.

    :param names: Names of the opening tags kept as text, outermost first.
    :param counts: How many times each name occurs in ``names``, so a
        closing tag that matches none of them is rejected in constant time.
    :param reported: Whether the cap was reported since the nesting last
        dropped below it.
    """

    names: list[str] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    reported: bool = False

    def open_as_text(
        self,
        token: Token,
        text: str,
        on_recovery: Callable[[RecoveryInfo], None] | None,
    ) -> TextNode:
        """Record an opening tag past the cap and return it as text.

        :param token: The opening tag token.
        :param text: The full source text.
        :param on_recovery: Optional callback, called when the nesting first
            goes past the cap.
        :returns: The tag's original source as a ``TextNode``.
        """
        if not self.reported and on_recovery is not None:
            self.reported = True
            on_recovery(
                RecoveryInfo(
                    token.name,
                    f"Nesting deeper than {MAX_NESTING_DEPTH} levels; tag kept as text",
                    token.position,
                )
            )
        self.names.append(token.name)
        self.counts[token.name] += 1
        match = _TAG_RE.match(text, token.position)
        raw = match.group() if match else f"[{token.name}]"
        return TextNode(raw, token.position)

    def close_as_text(self, token: Token, text: str) -> TextNode | None:
        """Return a closing tag as text if it matches a recorded opening tag.

        Tags recorded after the match are dropped, as a closing tag closes
        the tags opened inside it.

        :param token: The closing tag token.
        :param text: The full source text.
        :returns: The tag's original source as a ``TextNode``, or ``None``
            if no recorded tag matches.
        """
        if not self.counts[token.name]:
            return None
        while True:
            name = self.names.pop()
            self.counts[name] -= 1
            if name == token.name:
                break
        raw = text[token.position : token.position + len(token.name) + 3]
        return TextNode(raw, token.position)

    def clear(self) -> None:
        """Forget every recorded tag, as the nesting dropped below the cap."""
        self.names.clear()
        self.counts.clear()
        self.reported = False

    def closing_tags(self, position: int) -> list[TextNode]:
        """Return text closing tags for the recorded tags still open.

        :param position: Source offset to give the closing tags.
        :returns: ``[/name]`` text nodes, innermost tag first.
        """
        return [TextNode(f"[/{name}]", position) for name in reversed(self.names)]


def parse(
    text: str,
    self_closing_tags: set[str] | None = None,
    on_recovery: Callable[[RecoveryInfo], None] | None = None,
    raw_tags: set[str] | None = None,
    *,
    close_text_tags: bool = False,
) -> tuple[Node, ...]:
    """Parse BBCode text into an AST.

    Orphan close tags (no matching open tag) are preserved as ``TextNode``
    using the original source substring to keep the user's exact input.

    Nesting is capped at ``MAX_NESTING_DEPTH`` levels. A deeper opening
    tag, and the closing tag that matches it, are kept as text using
    their original source substrings. ``on_recovery`` is called once each
    time the nesting goes past the cap, and again only after it has
    dropped below the cap.

    :param text: The BBCode source text.
    :param self_closing_tags: Tag names that are self-closing (e.g. ``{"hr", "*"}``).
    :param on_recovery: Optional callback invoked at each recovery point.
    :param raw_tags: Tag names whose content should not be parsed as BBCode.
    :param close_text_tags: Add text closing tags for opening tags past the
        cap that are never closed, so the result re-parses with every
        real closing tag matching a real tag.
    :returns: A tuple of top-level AST nodes.
    """
    self_closing_tags = {tag.lower() for tag in self_closing_tags or ()}

    tokens = _tokenize(text, raw_tags)

    stack = _OpenTags()
    root: list[Node] = []
    overflow = _Overflow()

    for token in tokens:
        match token.kind:
            case TokenKind.TEXT:
                stack.children_or(root).append(TextNode(token.name, token.position))

            case TokenKind.OPEN:
                if token.name in self_closing_tags:
                    stack.children_or(root).append(
                        TagNode(
                            token.name,
                            token.attr,
                            (),
                            self_closing=True,
                            position=token.position,
                        )
                    )
                elif len(stack) >= MAX_NESTING_DEPTH:
                    stack.children_or(root).append(
                        overflow.open_as_text(token, text, on_recovery)
                    )
                else:
                    stack.push(_StackEntry(token.name, token.attr, token.position))

            case TokenKind.CLOSE:
                kept = overflow.close_as_text(token, text)
                if kept is not None:
                    stack.children_or(root).append(kept)
                elif _handle_close_token(token, text, stack, root, on_recovery):
                    overflow.clear()

    if close_text_tags:
        stack.children_or(root).extend(overflow.closing_tags(len(text)))
    _drain_stack(stack, root, on_recovery)
    return tuple(root)
