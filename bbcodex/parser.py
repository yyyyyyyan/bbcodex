"""Tokenize and parse BBCode using a two-phase, stack-based parser.

Two-phase design: tokenize the raw BBCode string into a flat list of
tokens, then parse the token stream into an AST using an iterative
stack-based parser with lenient error recovery.
"""

from __future__ import annotations

import itertools
import re
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, field
from enum import auto, Enum, Flag
from typing import TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

MAX_NESTING_DEPTH = 100
"""Deepest tag nesting the parser builds; deeper opening tags stay text.

Rendering copies, and for quotes re-prefixes, each level's content into
its parent, so time and output size grow with depth times content size.
The cap bounds that factor, and real posts never nest this deep.
"""

_REOPEN_TAG_OVERHEAD = 6
"""Characters a reopened tag adds beyond its name and attribute.

``[``, ``]``, ``=``, ``[/`` and ``]`` come to six at most.
"""

_REOPEN_ALLOWANCE = MAX_NESTING_DEPTH**2
"""Characters of reopened tags allowed on top of the length of the text.

A single closing tag can end up to ``MAX_NESTING_DEPTH - 1`` tags and open
each of them again, so the allowance covers a few such crossings in any
text, however short. The part that grows with the text keeps crafted input
linear.
"""


def _reopen_cost(name: str, attr: str | None) -> int:
    """Return how many characters opening a tag again adds to the output.

    :param name: Tag name (lowercase).
    :param attr: The tag's attribute, if any.
    :returns: The length of its opening and closing tag, at most.
    """
    return 2 * len(name) + len(attr or "") + _REOPEN_TAG_OVERHEAD


_TRAILING_WHITESPACE = " \t\r\n"

_NAME_PATTERN = r"[a-zA-Z0-9*#]+"

_TAG_HEAD_RE = re.compile(
    rf"\[(?P<close>/)?(?P<name>{_NAME_PATTERN})(?:(?P<separator>[= ])|\])"
)


_BRACKET_RE = re.compile(r"[\[\]]")
_CLOSER_RE = re.compile(r"\]")

_CLOSE_RE = re.compile(rf"\[/(?P<name>{_NAME_PATTERN})\]")

_BRACKET_IN_ATTR_RE = re.compile(rf"\[/?{_NAME_PATTERN}[= ][^\[\]]*\[")


@dataclass(frozen=True, slots=True)
class _TagMatch:
    """A tag found in the source text, as ``[name]``, ``[/name]`` or ``[name=attr]``."""

    start: int
    end: int
    closing: bool
    name: str
    attr: str | None


class _TagScanner:
    """Find the tags of one text, scanning each stretch of it a bounded number of times.

    A tag whose attribute never ends would scan to the end of the text, once
    for each tag left open. The scanner finds the next ``]`` from a sorted
    list of their positions, and remembers every position from which no
    attribute ends, so the work stays linear however many tags are left open.
    """

    __slots__ = ("_closers", "_dead", "_text")

    def __init__(self, text: str) -> None:
        self._text = text
        self._closers = [m.start() for m in _CLOSER_RE.finditer(text)]
        self._dead: set[int] = set()

    def search(self, pos: int) -> _TagMatch | None:
        """Find the first tag that starts at or after ``pos``.

        :param pos: Where to start looking.
        :returns: The tag, or ``None`` if there is none.
        """
        while (start := self._text.find("[", pos)) != -1:
            if (tag := self.match(start)) is not None:
                return tag
            pos = start + 1
        return None

    def match(self, pos: int) -> _TagMatch | None:
        """Match the tag that starts at ``pos``.

        :param pos: Where the tag would start.
        :returns: The tag, or ``None`` if no tag starts there.
        """
        head = _TAG_HEAD_RE.match(self._text, pos)
        if head is None:
            return None
        closing = head.group("close") is not None
        name = head.group("name")
        if head.group("separator") is None:
            return _TagMatch(pos, head.end(), closing, name, None)
        end = self._attr_end(head.end())
        if end is None:
            return None
        return _TagMatch(pos, end + 1, closing, name, self._text[head.end() : end])

    def _attr_end(self, pos: int) -> int | None:
        """Return the position of the ``]`` that ends the attribute from ``pos``.

        An attribute ends at the first ``]`` that is not inside a ``[...]``
        pair. The positions that a scan passes in a tag that never ends go
        into ``_dead``, so the next unclosed tag stops at the first of them.
        """
        passed: list[int] = []
        while pos not in self._dead:
            passed.append(pos)
            bracket = _BRACKET_RE.search(self._text, pos)
            if bracket is None:
                break
            if bracket.group() == "]":
                return bracket.start()
            index = bisect_left(self._closers, bracket.end())
            if index == len(self._closers):
                break
            pos = self._closers[index] + 1
        self._dead.update(passed)
        return None


class Repair(Flag):
    """Choose how ``parse`` shapes the tree around misnested and deep tags.

    ``REOPEN`` opens again the tags that a closing tag ended early, so
    ``[b][i]x[/b]y[/i]`` parses as ``[b][i]x[/i][/b][i]y[/i]`` and the late
    ``[/i]`` is not an orphan. A tag reopened but left empty is dropped. The
    characters that the reopened tags add are capped at the length of the
    text plus a fixed allowance for the nesting depth, so crafted input
    cannot multiply the output by the depth or the attribute length; past
    the cap a closing tag that lost its tag stays an orphan.

    ``CLOSE_TEXT`` adds text closing tags for opening tags past the nesting
    cap that are never closed, or that a closing tag of an enclosing tag
    ends, so that emitting the tree gives text in which every real closing
    tag matches a real tag.
    """

    NONE = 0
    REOPEN = auto()
    CLOSE_TEXT = auto()


class TokenKind(Enum):
    """Classify a tokenized BBCode segment."""

    TEXT = "text"
    OPEN = "open"
    CLOSE = "close"
    END = "end"


@dataclass(frozen=True, slots=True)
class Token:
    """Store a tokenized segment of BBCode source text.

    :param kind: The token classification.
    :param name: Tag name (lowercase) for OPEN/CLOSE/END, or text content
        for TEXT. An END token ends the raw tag of that name, which has no
        closing tag, at a closing tag that is text.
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
    :param reopened: Whether the tag was opened again after a closing tag
        ended it early, so an empty one is dropped instead of emitted. Its
        ``position`` is that of the closing tag that ended it.
    """

    name: str
    attr: str | None
    position: int
    children: list[Node] = field(default_factory=list)
    reopened: bool = False


class _OpenTags:
    """Hold the parser stack of open tags and count them by name.

    The counts let ``_find_matching_open`` reject a closing tag that
    matches no open tag in constant time instead of scanning the stack.

    :param reopen_budget: How many characters the tags opened again after
        a closing tag ended them early may still add to the output. A
        reopening costs the length of its opening and closing tag, so the
        output and the work stay proportional to the input instead of
        growing with the nesting depth and the attribute length.
    :param raw_tags: Names of the raw tags, which are never opened again:
        a raw tag that a closing tag ended early had no closing tag of its
        own, and what follows it is not its content.
    """

    __slots__ = ("_counts", "_entries", "raw_tags", "reopen_budget")

    def __init__(
        self, reopen_budget: int = 0, raw_tags: frozenset[str] = frozenset()
    ) -> None:
        self._entries: list[_StackEntry] = []
        self._counts: Counter[str] = Counter()
        self.reopen_budget = reopen_budget
        self.raw_tags = raw_tags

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


class _NameStack:
    """Hold tag names in the order they were opened, with a count of each.

    The counts let ``close`` reject a closing tag that matches no open
    name in constant time instead of scanning the stack.
    """

    __slots__ = ("_counts", "_entries")

    def __init__(self) -> None:
        self._entries: list[tuple[str, int]] = []
        self._counts: Counter[str] = Counter()

    def __contains__(self, name: object) -> bool:
        """Report whether a tag with this name is on the stack.

        :param name: Tag name (lowercase).
        :returns: ``True`` if a tag with that name is on the stack.
        """
        return isinstance(name, str) and self._counts[name] > 0

    def __reversed__(self) -> Iterator[str]:
        """Iterate over the names, innermost first.

        :returns: An iterator over the tag names.
        """
        return (name for name, _ in reversed(self._entries))

    def push(self, name: str, cost: int = 0) -> None:
        """Push a tag name.

        :param name: Tag name (lowercase).
        :param cost: What it costs to open the tag again, kept for ``close``.
        """
        self._entries.append((name, cost))
        self._counts[name] += 1

    def close(self, name: str) -> list[tuple[str, int]] | None:
        """Pop the innermost tag with a name, and the tags opened inside it.

        :param name: Tag name (lowercase).
        :returns: The name and cost of each tag that was opened inside it,
            outermost first, or ``None`` if no tag has that name.
        """
        if not self._counts[name]:
            return None
        above: list[tuple[str, int]] = []
        while True:
            top = self._entries.pop()
            self._counts[top[0]] -= 1
            if top[0] == name:
                above.reverse()
                return above
            above.append(top)

    def clear(self) -> None:
        """Forget every tag."""
        self._entries.clear()
        self._counts.clear()


class _TagState:
    """Track the tags open at this point of the source text, for raw tags.

    The tokenizer uses it to find where an unclosed raw tag must end: at
    the closing tag of a tag that is open around it. It also remembers
    where a search for a raw tag's closing tag came up empty, so that no
    later raw tag of that name searches the same text again.

    :param reopen_budget: The reopening budget of the parser (see
        ``_OpenTags``), or ``0`` when the parser opens no tag again. A
        closing tag that ends the tags opened inside it leaves those tags
        open here as well, as far as the budget goes, because the parser
        opens them again and a later closing tag ends them.
    :param raw_tags: Tag names whose content should not be parsed.
    :param self_closing_tags: Tag names that have no closing tag.
    :param known_tags: Tag names that structure the text, or ``None`` if
        every tag does. Any other tag stays text, as written.
    """

    __slots__ = (
        "_missing_close",
        "_open",
        "_unknown",
        "known_tags",
        "raw_tags",
        "reopen_budget",
        "self_closing_tags",
    )

    def __init__(
        self,
        reopen_budget: int,
        raw_tags: set[str],
        self_closing_tags: set[str],
        known_tags: set[str] | None,
    ) -> None:
        self._open = _NameStack()
        self._unknown: Counter[str] = Counter()
        self._missing_close: dict[str, int] = {}
        self.reopen_budget = reopen_budget
        self.raw_tags = raw_tags
        self.self_closing_tags = self_closing_tags
        self.known_tags = (
            None if known_tags is None else {tag.lower() for tag in known_tags}
        )

    def __contains__(self, name: object) -> bool:
        """Report whether a tag with this name is open.

        :param name: Tag name (lowercase).
        :returns: ``True`` if a tag with that name is open.
        """
        return isinstance(name, str) and (name in self._open or self._unknown[name] > 0)

    def encloses(self, name: str) -> bool:
        """Report whether a tag that the parser has open has this name.

        :param name: Tag name (lowercase).
        :returns: ``True`` if such a tag is open, ``False`` if it is unknown
            or not open.
        """
        return name in self._open

    def note_unknown(self, name: str, *, closing: bool) -> None:
        """Record an unknown tag, which stays text but still ends a raw tag.

        An unknown tag opened around a raw tag ends the raw content at its
        closing tag. It is not on the parser's stack, so a closing tag does
        not end the known tags opened inside it, and none is opened again.

        :param name: Tag name (lowercase).
        :param closing: ``True`` for a closing tag, ``False`` for an opening one.
        """
        if not closing:
            self._unknown[name] += 1
        elif self._unknown[name]:
            self._unknown[name] -= 1

    def open(self, name: str, attr: str | None) -> None:
        """Record an opening tag.

        :param name: Tag name (lowercase).
        :param attr: The tag's attribute, if any.
        """
        self._open.push(name, _reopen_cost(name, attr))

    def find_raw_close(self, text: str, name: str, start: int) -> int:
        """Find the closing tag of a raw tag, searching each stretch once.

        :param text: The full source text.
        :param name: The raw tag name (lowercase).
        :param start: Position where the raw content begins, which never
            decreases from one call to the next.
        :returns: Position of the closing tag, or ``-1`` if there is none.
        """
        if start >= self._missing_close.get(name, len(text) + 1):
            return -1
        close_pos = _find_raw_close(text, name, start)
        if close_pos == -1:
            self._missing_close[name] = start
        return close_pos

    def close(self, name: str) -> None:
        """Record a closing tag, which also ends the tags opened inside it.

        :param name: Tag name (lowercase).
        """
        for above, cost in self._open.close(name) or ():
            if self.reopen_budget >= cost:
                self.reopen_budget -= cost
                self._open.push(above, cost)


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
    state: _TagState,
) -> int:
    """Scan for the close tag and emit raw content as TEXT + CLOSE tokens.

    A raw tag that is never closed gets no CLOSE token. Its content runs
    to the closing tag of the first tag that is open around it, or to the
    end of the text, as an unclosed Markdown code fence ends where its
    enclosing block quote ends. When that tag is unknown, so that its
    closing tag stays text, an END token ends the raw tag instead.

    :param tokens: Token list to append to (mutated in place).
    :param text: The full source text.
    :param name: The raw tag name (lowercase).
    :param content_start: Position where the raw content begins.
    :param state: The tags open around the raw tag.
    :returns: Position after the close tag, or where the content of an
        unclosed raw tag ends.
    """
    close_pos = state.find_raw_close(text, name, content_start)
    if close_pos == -1:
        end = len(text)
        closer = None
        for m in _CLOSE_RE.finditer(text, content_start):
            if m.group("name").lower() in state:
                end = m.start()
                closer = m.group("name").lower()
                break
        if content_start < end:
            tokens.append(
                Token(TokenKind.TEXT, text[content_start:end], None, content_start)
            )
        if closer is not None and not state.encloses(closer):
            tokens.append(Token(TokenKind.END, name, None, end))
        return end
    raw_content = text[content_start:close_pos]
    if raw_content:
        tokens.append(Token(TokenKind.TEXT, raw_content, None, content_start))
    tokens.append(Token(TokenKind.CLOSE, name, None, close_pos))
    return close_pos + len(name) + 3  # [/name]


def _tokenize_tag(
    m: _TagMatch,
    text: str,
    tokens: list[Token],
    state: _TagState,
) -> int:
    """Tokenize one matched tag, and the raw content that follows a raw tag.

    :param m: The match of the tag.
    :param text: The full source text.
    :param tokens: Token list to append to (mutated in place).
    :param state: The tokenizer settings and the tags open so far (mutated
        in place).
    :returns: Position where tokenizing goes on.
    """
    name = m.name.lower()
    if state.known_tags is not None and name not in state.known_tags:
        tokens.append(Token(TokenKind.TEXT, text[m.start : m.end], None, m.start))
        if not m.closing or m.attr is None:
            state.note_unknown(name, closing=m.closing)
        return m.end
    if m.closing:
        if m.attr is not None:
            tokens.append(Token(TokenKind.TEXT, text[m.start : m.end], None, m.start))
        else:
            tokens.append(Token(TokenKind.CLOSE, name, None, m.start))
            state.close(name)
        return m.end

    tokens.append(Token(TokenKind.OPEN, name, m.attr, m.start))
    if name in state.self_closing_tags:
        return m.end
    if name in state.raw_tags:
        return _emit_raw_content(tokens, text, name, m.end, state)
    state.open(name, m.attr)
    return m.end


def _tokenize(
    text: str,
    raw_tags: set[str] | None = None,
    self_closing_tags: set[str] | None = None,
    reopen_budget: int = 0,
    known_tags: set[str] | None = None,
) -> list[Token]:
    """Tokenize BBCode source text into a flat list of tokens.

    When a tag name appears in ``raw_tags``, the tokenizer scans forward
    for the matching close tag and emits all content between as a single
    TEXT token, without parsing inner BBCode. If there is no close tag, the
    content runs to the closing tag of a tag open around it, or to the end
    of the text. A tag that is also self-closing has no content, so it is
    never raw.

    :param text: The raw BBCode string.
    :param raw_tags: Tag names whose content should not be parsed.
    :param self_closing_tags: Tag names that have no closing tag.
    :param reopen_budget: The reopening budget of the parser, so that the
        tags it opens again count as open here too.
    :param known_tags: Tag names that structure the text. Any other tag is
        kept as text, exactly as written, and never gains a closing tag.
        ``None`` means that every tag structures the text.
    :returns: A list of tokens in source order.
    """
    if raw_tags is None:
        raw_tags = set()
    if self_closing_tags is None:
        self_closing_tags = set()

    tokens: list[Token] = []
    state = _TagState(reopen_budget, raw_tags, self_closing_tags, known_tags)
    last_end = 0
    scanner = _TagScanner(text)

    while (m := scanner.search(last_end)) is not None:
        start = m.start
        if start > last_end:
            tokens.append(Token(TokenKind.TEXT, text[last_end:start], None, last_end))

        last_end = _tokenize_tag(m, text, tokens, state)

    if last_end < len(text):
        tokens.append(Token(TokenKind.TEXT, text[last_end:], None, last_end))

    return tokens


def raw_content_spans(
    text: str, raw_tags: set[str], self_closing_tags: set[str] | None = None
) -> list[tuple[int, int]]:
    """Return the source spans of raw-tag contents, in order.

    The spans are the regions that ``parse`` keeps as literal text: the
    content of each raw tag, which for a raw tag that is never closed runs
    to the closing tag of a tag open around it, or to the end of the text.

    The whole text is tokenized only when it must be: when an attribute
    holds a ``[``, or when a raw tag is never closed. Otherwise each raw
    tag is found by its name and ended by its closing tag.

    :param text: The BBCode source text.
    :param raw_tags: Tag names whose content is not parsed as BBCode. None
        of them may be self-closing.
    :param self_closing_tags: Tag names that have no closing tag, as passed
        to ``parse``. They are never open around a raw tag.
    :returns: ``(start, end)`` offsets of each non-empty raw content.
    """
    names = "|".join(re.escape(name) for name in sorted(raw_tags))
    opener_re = re.compile(rf"\[(?:{names})[\]= ]", re.IGNORECASE)
    if opener_re.search(text) is None:
        return []
    if _BRACKET_IN_ATTR_RE.search(text) is None:
        spans = _closed_raw_spans(text, opener_re)
        if spans is not None:
            return spans
    tokens = _tokenize(text, raw_tags, self_closing_tags)
    return [
        (content.position, content.position + len(content.name))
        for opening, content in itertools.pairwise(tokens)
        if opening.kind is TokenKind.OPEN
        and opening.name in raw_tags
        and content.kind is TokenKind.TEXT
    ]


def _closed_raw_spans(
    text: str, opener_re: re.Pattern[str]
) -> list[tuple[int, int]] | None:
    """Find raw contents from the raw tags alone, or ``None`` if one is never closed.

    The result matches the tokenizer's only when no attribute holds a
    ``[``. Then no tag covers a ``[`` past its first character, so every
    raw opening tag that the tokenizer finds starts at a match of
    ``opener_re`` outside the content of an earlier raw tag.
    """
    scanner = _TagScanner(text)
    spans: list[tuple[int, int]] = []
    pos = 0
    while (candidate := opener_re.search(text, pos)) is not None:
        tag = scanner.match(candidate.start())
        if tag is None:
            pos = candidate.start() + 1
            continue
        name = tag.name.lower()
        close = _find_raw_close(text, name, tag.end)
        if close == -1:
            return None
        if close > tag.end:
            spans.append((tag.end, close))
        pos = close + len(name) + len("[/]")
    return spans


def _close_top(stack: _OpenTags, root: list[Node]) -> None:
    """Pop the top stack entry and add it to its parent as a ``TagNode``.

    A reopened tag that gathered no content is dropped.

    :param stack: The current parser stack (mutated in place).
    :param root: The root node list (used when the stack becomes empty).
    """
    entry = stack.pop()
    if entry.reopened and not entry.children:
        return
    stack.children_or(root).append(
        TagNode(entry.name, entry.attr, tuple(entry.children), position=entry.position)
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
) -> list[tuple[str, str | None]]:
    """Auto-close all stack entries above ``match_index``.

    Each popped entry becomes a child of the entry below it (or root).

    :param stack: The current parser stack (mutated in place).
    :param match_index: The index of the target matching tag.
    :param root: The root node list (used when stack becomes empty).
    :returns: The name and attribute of each closed entry, outermost first.
    """
    closed: list[tuple[str, str | None]] = []
    while len(stack) - 1 > match_index:
        closed.append((stack[-1].name, stack[-1].attr))
        _close_top(stack, root)
    closed.reverse()
    return closed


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
        message = (
            "Unclosed tag"
            if entry.name in stack.raw_tags
            else "Auto-closed due to nesting mismatch"
        )
        on_recovery(RecoveryInfo(entry.name, message, entry.position))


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
    closed = _auto_close_above(stack, match_index, root)
    _close_top(stack, root)
    for name, attr in closed:
        cost = _reopen_cost(name, attr)
        if name not in stack.raw_tags and stack.reopen_budget >= cost:
            stack.reopen_budget -= cost
            stack.push(_StackEntry(name, attr, token.position, reopened=True))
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
            if not entry.reopened:
                on_recovery(RecoveryInfo(entry.name, "Unclosed tag", entry.position))
            _close_top(stack, root)
    else:
        while stack:
            _close_top(stack, root)


@dataclass(slots=True)
class _Overflow:
    """Keep opening tags past ``MAX_NESTING_DEPTH`` and their closing tags as text.

    :param stack: The opening tags kept as text, outermost first.
    :param reported: Whether the cap was reported since the nesting last
        dropped below it.
    :param close_text_tags: Whether a real closing tag that ends tags holding
        these text openings closes them first, so the result re-parses with
        each of them still closed by its own closing tag.
    """

    stack: _NameStack = field(default_factory=_NameStack)
    reported: bool = False
    close_text_tags: bool = False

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
        self.stack.push(token.name)
        length = len(token.name) + 2
        if token.attr is not None:
            length += len(token.attr) + 1
        raw = text[token.position : token.position + length]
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
        if self.stack.close(token.name) is None:
            return None
        raw = text[token.position : token.position + len(token.name) + 3]
        return TextNode(raw, token.position)

    def clear(self) -> None:
        """Forget every recorded tag, as the nesting dropped below the cap."""
        self.stack.clear()
        self.reported = False

    def closing_tags(self, position: int) -> list[TextNode]:
        """Return text closing tags for the recorded tags still open.

        :param position: Source offset to give the closing tags.
        :returns: ``[/name]`` text nodes, innermost tag first.
        """
        return [TextNode(f"[/{name}]", position) for name in reversed(self.stack)]


def _close_tag(
    token: Token,
    text: str,
    stack: _OpenTags,
    root: list[Node],
    overflow: _Overflow,
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> None:
    """Handle a closing tag, which may close a real tag or a text one.

    :param token: The closing tag token.
    :param text: The full source text.
    :param stack: The current parser stack (mutated in place).
    :param root: The root node list (mutated in place).
    :param overflow: The opening tags kept as text past the nesting cap.
    :param on_recovery: Optional callback invoked at each recovery point.
    """
    kept = overflow.close_as_text(token, text)
    if kept is not None:
        stack.children_or(root).append(kept)
        return
    if overflow.close_text_tags and stack.count(token.name):
        stack.children_or(root).extend(overflow.closing_tags(token.position))
    if _handle_close_token(token, text, stack, root, on_recovery):
        overflow.clear()


def _end_raw_tag(
    token: Token,
    stack: _OpenTags,
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> None:
    """End the raw tag that an unknown closing tag cuts off, as unclosed.

    A raw tag opened past the nesting cap is text and is not on the stack.

    :param token: The END token.
    :param stack: The current parser stack (mutated in place).
    :param root: The root node list (mutated in place).
    :param on_recovery: Optional callback invoked at each recovery point.
    """
    if not len(stack) or stack[-1].name != token.name:
        return
    if on_recovery is not None:
        on_recovery(RecoveryInfo(token.name, "Unclosed tag", stack[-1].position))
    _close_top(stack, root)


def _split_trailing_whitespace(
    tokens: list[Token], raw_tags: set[str] | None, self_closing_tags: set[str]
) -> str:
    """Cut the whitespace that ends the text off the last text token.

    The caller puts it back after the tags are closed, so that a closing
    tag added there goes in front of it. The content of a raw tag that is
    never closed keeps it, as the whitespace belongs to the content.

    :param tokens: The tokens of the text (mutated in place).
    :param raw_tags: Tag names whose content should not be parsed.
    :param self_closing_tags: Tag names that have no closing tag.
    :returns: The whitespace that was cut off.
    """
    if not tokens or tokens[-1].kind is not TokenKind.TEXT:
        return ""
    if len(tokens) > 1:
        opening = tokens[-2]
        if (
            opening.kind is TokenKind.OPEN
            and opening.name in (raw_tags or ())
            and opening.name not in self_closing_tags
        ):
            return ""
    last = tokens[-1]
    kept = last.name.rstrip(_TRAILING_WHITESPACE)
    trailing = last.name[len(kept) :]
    if kept:
        tokens[-1] = Token(TokenKind.TEXT, kept, None, last.position)
    elif trailing:
        tokens.pop()
    return trailing


def parse(
    text: str,
    self_closing_tags: set[str] | None = None,
    on_recovery: Callable[[RecoveryInfo], None] | None = None,
    raw_tags: set[str] | None = None,
    *,
    repair: Repair = Repair.NONE,
    known_tags: set[str] | None = None,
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
    :param repair: How to shape the tree around misnested and deep tags.
    :param known_tags: Tag names that structure the text. Any other tag is
        kept as text, exactly as written, so it is never reported, closed or
        reordered. ``None`` means that every tag structures the text.
    :returns: A tuple of top-level AST nodes.
    """
    self_closing_tags = {tag.lower() for tag in self_closing_tags or ()}
    reopen_budget = len(text) + _REOPEN_ALLOWANCE if Repair.REOPEN in repair else 0
    tokens = _tokenize(text, raw_tags, self_closing_tags, reopen_budget, known_tags)
    trailing = _split_trailing_whitespace(tokens, raw_tags, self_closing_tags)

    stack = _OpenTags(
        reopen_budget=reopen_budget,
        raw_tags=frozenset(raw_tags or ()),
    )
    root: list[Node] = []
    close_text_tags = Repair.CLOSE_TEXT in repair
    overflow = _Overflow(close_text_tags=close_text_tags)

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
                _close_tag(token, text, stack, root, overflow, on_recovery)

            case TokenKind.END:
                _end_raw_tag(token, stack, root, on_recovery)

    if close_text_tags:
        stack.children_or(root).extend(overflow.closing_tags(len(text)))
    _drain_stack(stack, root, on_recovery)
    if trailing:
        root.append(TextNode(trailing, len(text) - len(trailing)))
    return tuple(root)
