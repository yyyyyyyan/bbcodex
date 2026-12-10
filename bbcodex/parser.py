"""Tokenize and parse BBCode using a two-phase, stack-based parser.

Two-phase design: tokenize the raw BBCode string into a flat list of
tokens, then parse the token stream into an AST using an iterative
stack-based parser with lenient error recovery.
"""

from __future__ import annotations

import itertools
import re
from bisect import bisect_left, bisect_right
from collections import Counter, deque
from dataclasses import dataclass, field, replace
from enum import auto, Enum, Flag
from typing import Literal, NamedTuple, TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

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
    """Return the length of the tags that opening a tag again adds, at most."""
    return 2 * len(name) + len(attr or "") + _REOPEN_TAG_OVERHEAD


_TRAILING_WHITESPACE = " \t\r\n"
_CLOSING_TAG_OVERHEAD = len("[/]")

TAG_NAME_PATTERN = r"[a-zA-Z0-9*#][a-zA-Z0-9_*#]*"
"""The name of a tag in brackets, as in ``[b]`` or ``[font_size=24]``."""
ATTR_NAME_PATTERN = r"[a-zA-Z_][a-zA-Z0-9_]*"
"""The name of a named pair in an attribute, as in ``[img alt=x]``."""
QUOTES = frozenset("\"'")
"""The characters that quote a value in an attribute."""
_NAMED_PAIR_START_RE = re.compile(rf"{ATTR_NAME_PATTERN}=")
_QUOTED_PAIR_START_RE = re.compile(rf"({ATTR_NAME_PATTERN})=[\"']")
_SINGLE_QUOTED_KEY_RE = re.compile(rf"(?<!\S){ATTR_NAME_PATTERN}='")
_VALUE_CLOSER_RE = re.compile(r"'(?!\S)")
_SPACE_RE = re.compile(r"\s")
_NON_SPACE_RE = re.compile(r"\S")

_TAG_HEAD_RE = re.compile(
    rf"\[(?P<close>/)?(?P<name>{TAG_NAME_PATTERN})(?:(?P<separator>[= ])|\])"
)


_BRACKET_RE = re.compile(r"[\[\]]")
_VALUE_END_RE = re.compile(r"[\[\]\r\n]")
_WORD_GAP_RE = re.compile(r"[ \t]+")


def split_words(value: str) -> list[str]:
    """Split a value after a space into its words, at spaces and tabs only."""
    return [word for word in _WORD_GAP_RE.split(value) if word]


_LINE_END_RE = re.compile(r"[\r\n]")
_BLANK_LINE_RE = re.compile(r"(?>\r\n|\r|\n)[ \t]*+(?>\r\n|\r|\n)")
_CLOSER_RE = re.compile(r"\]")

_CLOSE_RE = re.compile(rf"\[/(?P<name>{TAG_NAME_PATTERN})\]")

_BRACKET_IN_ATTR_RE = re.compile(rf"\[/?{TAG_NAME_PATTERN}[= ][^\[\]]*\[")


@dataclass(frozen=True, slots=True)
class _TagMatch:
    """A tag found in the source text, as ``[name]``, ``[/name]`` or ``[name=attr]``."""

    start: int
    end: int
    closing: bool
    name: str
    attr: str | None
    spaced: bool = False
    whole: bool = False

    named: bool = False


@dataclass(frozen=True, slots=True)
class Delimiters:
    """The strings that write a tag in place of ``[name]`` and ``[/name]``.

    The tag holds what is between them, on one line, and the content is not
    only whitespace. It holds no character of either string, outside the
    content of a raw tag that closes on the line. A raw tag's content holds
    text only, so there only the closing string's characters end it, and
    the content may not hold the whole opening string. When both are the
    same run of one character, as ``==`` is, a run of that character
    delimits the tag only when it is the whole run, so ``===x===`` is not a
    ``==`` tag.

    :param open: The string that opens the tag, such as ``==`` or ``[[``.
    :param close: The string that closes it, such as ``==`` or ``]]``.
    """

    open: str
    close: str

    @property
    def run(self) -> str | None:
        """The character that both strings repeat, or ``None``."""
        if self.open == self.close and len(set(self.open)) == 1:
            return self.open[0]
        return None


@dataclass(frozen=True, slots=True)
class _Delimited:
    """A delimited tag found in the text: where it opens, its content, and its end."""

    name: str
    start: int
    content_start: int
    content_end: int
    end: int


class _DelimitedScanner:
    """Find the delimited tags of one text, as ``Delimiters`` says they are written.

    A scan from an opener stops at the first character of either string,
    or at the line break, so a failed opener costs the distance to it, and
    each stretch of a line is read once per kind of opener. The content of a
    raw tag in the way is skipped when the raw tag closes on the line. The
    content of a raw delimited tag stops only at the closing string's
    characters, and where that scan ended is kept, so that the openers
    before it don't scan the same stretch again. The next tag found is
    kept, and a later search that starts before it returns it again
    without a scan.
    """

    __slots__ = (
        "_closes",
        "_found",
        "_from",
        "_kinds",
        "_line",
        "_next_close",
        "_opener_re",
        "_parent_ends",
        "_raw",
        "_raw_ends",
        "_raw_re",
        "_stops",
        "_tags",
        "_text",
    )

    def __init__(
        self,
        text: str,
        delimited: Mapping[str, Delimiters],
        raw_tags: set[str],
        tags: _TagScanner,
        *,
        raw_ends_at_parent: bool = False,
    ) -> None:
        self._text = text
        self._tags = tags
        self._parent_ends = raw_ends_at_parent
        self._line = (len(text) + 1, len(text))
        self._next_close = (len(text) + 1, -1)
        self._kinds = {d.open: (name, d) for name, d in delimited.items()}
        openers = sorted(self._kinds, key=len, reverse=True)
        self._opener_re = re.compile("|".join(map(re.escape, openers)))
        self._raw = frozenset(name for name in delimited if name in raw_tags)
        self._stops = {
            name: _char_class(d.close if name in self._raw else d.open + d.close)
            for name, d in delimited.items()
        }
        self._raw_ends: dict[str, tuple[int, int | None]] = {}
        names = "|".join(re.escape(name) for name in sorted(raw_tags))
        self._raw_re = (
            re.compile(rf"\[(?:{names})[\]= ]", re.IGNORECASE) if raw_tags else None
        )
        self._closes: dict[str, tuple[int, int]] = {}
        self._found: _Delimited | None = None
        self._from = len(text) + 1

    def search_within(self, pos: int, limit: int) -> _Delimited | None:
        """Find the first delimited tag from ``pos`` that ends by ``limit``."""
        found = self.search(pos)
        while found is not None and found.start < limit and found.end > limit:
            found = self.search(found.start + 1)
        return found if found is not None and found.start < limit else None

    def search(self, pos: int) -> _Delimited | None:
        """Find the first delimited tag that starts at or after ``pos``."""
        found = self._found
        if not (self._from <= pos and (found is None or found.start >= pos)):
            self._found = found = self._find(pos)
            self._from = pos
        return found

    def _find(self, pos: int) -> _Delimited | None:
        """Scan for the first delimited tag from ``pos``."""
        text = self._text
        while (m := self._opener_re.search(text, pos)) is not None:
            start = m.start()
            name, delimiters = self._kinds[m.group()]
            char = delimiters.run
            next_pos = start + 1
            if char is not None:
                run_end = _run_end(text, start, char)
                next_pos = run_end
                kind = self._kinds.get(text[start:run_end])
                if (start and text[start - 1] == char) or kind is None:
                    pos = next_pos
                    continue
                name, delimiters = kind
            content_start = start + len(delimiters.open)
            stop = (
                self._raw_stop(name, content_start)
                if name in self._raw
                else self._stop(name, content_start)
            )
            if (
                stop is not None
                and _NON_SPACE_RE.search(text, content_start, stop) is not None
                and self._closes_at(delimiters, stop)
                and (
                    name not in self._raw
                    or text.find(delimiters.open, content_start, stop) == -1
                )
            ):
                return _Delimited(
                    name, start, content_start, stop, stop + len(delimiters.close)
                )
            pos = next_pos
        return None

    def _closes_at(self, delimiters: Delimiters, pos: int) -> bool:
        """Tell whether the closing string starts at ``pos``, as a whole run if one."""
        char = delimiters.run
        if char is None:
            return self._text.startswith(delimiters.close, pos)
        return _run_end(self._text, pos, char) - pos == len(delimiters.close)

    def _stop(self, name: str, start: int) -> int | None:
        """Return where the content from ``start`` meets a delimiter character.

        Return ``None`` when the line ends first, or when a raw tag on the
        line is not closed on it. With ``raw_ends_at_parent``, a raw tag's
        content ends at the first closing tag after it, as on such a
        platform it ends at the closing tag of a tag around it, and the
        scan goes on from there.
        """
        text = self._text
        eol = self._line_end(start)
        stops = self._stops[name]
        pos = start
        while True:
            stop = stops.search(text, pos, eol)
            limit = eol if stop is None else stop.start()
            raw = (
                None if self._raw_re is None else self._raw_re.search(text, pos, limit)
            )
            if raw is None:
                return limit if stop is not None else None
            tag = self._tags.match(raw.start())
            if tag is None or tag.closing or tag.named:
                pos = raw.start() + 1
                continue
            raw_name = tag.name.lower()
            if self._parent_ends:
                close = self._closing_tag(tag.end)
                if close == -1 or close >= eol:
                    return None
                own = text[close : close + len(raw_name) + _CLOSING_TAG_OVERHEAD]
                if own.lower() != f"[/{raw_name}]":
                    pos = close
                    continue
            else:
                close = self._raw_close(raw_name, tag.end)
                if close == -1 or close >= eol:
                    return None
            pos = close + len(raw_name) + _CLOSING_TAG_OVERHEAD

    def _raw_stop(self, name: str, start: int) -> int | None:
        """Return where a raw delimited tag's content from ``start`` meets its closer.

        Return ``None`` when the line ends first. A search that starts
        inside the stretch that the last one read gives the same answer.
        """
        cached = self._raw_ends.get(name)
        if cached is not None and cached[0] <= start:
            last = cached[1]
            if last is not None and start <= last:
                return last
            if last is None and start <= self._line_end(cached[0]):
                return None
        text = self._text
        found = self._stops[name].search(text, start, self._line_end(start))
        stop = None if found is None else found.start()
        self._raw_ends[name] = (start, stop)
        return stop

    def _line_end(self, start: int) -> int:
        """Return where the line that holds ``start`` ends, at a CR or LF or the end.

        ``validate`` and ``fix`` read the text before ``convert`` turns each
        CR into a line break, so a CR ends a line here too. The last line
        found is kept, so the openers on one line don't search it again.
        """
        line_start, line_end = self._line
        if not (line_start <= start <= line_end):
            found = _LINE_END_RE.search(self._text, start)
            line_end = len(self._text) if found is None else found.start()
            self._line = (start, line_end)
        return line_end

    def _closing_tag(self, start: int) -> int:
        """Find the first closing tag from ``start``, or ``-1``, reusing the last."""
        searched, found = self._next_close
        if not (searched <= start and (found == -1 or start <= found)):
            m = _CLOSE_RE.search(self._text, start)
            found = -1 if m is None else m.start()
            self._next_close = (start, found)
        return found

    def _raw_close(self, name: str, start: int) -> int:
        """Find a raw tag's closing tag from ``start``, reusing the last search."""
        cached = self._closes.get(name)
        if (
            cached is not None
            and cached[0] <= start
            and (cached[1] == -1 or start <= cached[1])
        ):
            return cached[1]
        found = _find_raw_close(self._text, name, start)
        self._closes[name] = (start, found)
        return found


def _char_class(chars: str) -> re.Pattern[str]:
    """Return a pattern that matches any one of ``chars``."""
    return re.compile(f"[{re.escape(''.join(sorted(set(chars))))}]")


def _run_end(text: str, start: int, char: str) -> int:
    """Return where the run of ``char`` that starts at ``start`` ends."""
    end = start
    while end < len(text) and text[end] == char:
        end += 1
    return end


@dataclass(frozen=True, slots=True)
class ItemRule:
    """Say where an item tag, which needs no closing tag, ends.

    An item ends where the next item of the same container opens, unless a
    container of the same kind opened after it is still open, as a nested
    ``[list]`` is. Items and containers of another kind don't scope it. It
    also ends where a tag around it closes, and at its own closing tag if
    the text has one.

    :param container: The tag that holds the item, as ``list`` holds ``*``.
    :param line: Whether the item is complete without its container, as a
        Gazelle ``[*]`` line is, so one outside it is not reported. Any item
        outside its container ends at the first line break in its own text,
        so that a stray one doesn't hold the rest of the text.
    :param also: The other tags that hold the item, as ``ol`` holds ``li``
        beside ``ul``. They count as one container: an item ends at the
        next item whichever of them it is in, and a nested one of any of
        them scopes it.
    """

    container: str
    line: bool = False
    also: tuple[str, ...] = ()

    @property
    def containers(self) -> tuple[str, ...]:
        """The names of every tag that holds the item."""
        return (self.container, *self.also)


class _EndedTags:
    """Remember the tags that a closing tag ended early and that stay closed.

    Each one waits for its own closing tag, which then closes nothing. It is
    kept with its depth, the number of open tags around it, and its depth
    drops when they close. A closing tag takes an ended tag of its name
    only if that tag is deeper than the innermost open tag of the name, so a
    tag opened after the misnest, or one that holds the ended tag, takes the
    closing tag that is its own. Each name has a list of ``[depth, count]``
    runs, deepest last, and only the names that have one are kept, so each
    step costs no more than the few names that a profile keeps closed.
    """

    __slots__ = ("_runs",)

    def __init__(self) -> None:
        self._runs: dict[str, list[list[int]]] = {}

    def add(self, name: str, depth: int) -> None:
        """Record a tag that stays closed, with ``depth`` open tags around it."""
        runs = self._runs.setdefault(name, [])
        if runs and runs[-1][0] == depth:
            runs[-1][1] += 1
        else:
            runs.append([depth, 1])

    def shrink(self, depth: int) -> None:
        """Bring the ended tags deeper than ``depth`` up to it, as their tags closed."""
        for runs in self._runs.values():
            if runs[-1][0] > depth:
                count = 0
                while runs and runs[-1][0] >= depth:
                    count += runs.pop()[1]
                runs.append([depth, count])

    def waits(self, name: str, live: int) -> bool:
        """Tell whether an ended tag ``name`` is deeper than the open one at ``live``.

        ``live`` is ``-1`` when no tag ``name`` is open. Its closing tag
        would then go to the ended tag and close nothing.
        """
        runs = self._runs.get(name)
        return bool(runs) and runs[-1][0] > live

    def take(self, name: str, live: int) -> bool:
        """Take an ended tag ``name`` deeper than the open one at index ``live``.

        Return whether there was one to take (see ``waits``).
        """
        if not self.waits(name, live):
            return False
        runs = self._runs[name]
        runs[-1][1] -= 1
        if not runs[-1][1]:
            runs.pop()
            if not runs:
                del self._runs[name]
        return True

    def clear(self) -> None:
        """Forget every ended tag."""
        self._runs.clear()


class _ItemScopes:
    """Track the open items and containers, to find the item that a new one ends.

    Each container has its own stack of the stack indices of its open
    items and of its own open tags, so the innermost one is found in
    constant time however many other tags, items or containers are open
    above it. Only a container of the same kind scopes an item. A container
    that several kinds of item name, as ``list`` does for ``*`` and ``#``
    in Gazelle, is in the stack of each kind, so it bounds the items of every
    kind.
    """

    __slots__ = ("_kinds", "_members", "_scopes", "containers", "rules")

    def __init__(self, rules: Mapping[str, ItemRule]) -> None:
        self.rules = rules
        self._kinds: dict[str, str] = {}
        for rule in rules.values():
            for name in rule.containers:
                self._kinds.setdefault(name, rule.container)
        self.containers = frozenset(self._kinds)
        self._scopes: dict[str, list[int]] = {kind: [] for kind in self._kinds.values()}
        kinds_of: dict[str, set[str]] = {}
        for item, rule in rules.items():
            kind = self._kinds[rule.container]
            for name in (*rule.containers, item):
                kinds_of.setdefault(name, set()).add(kind)
        self._members = {
            name: tuple(self._scopes[kind] for kind in sorted(kinds))
            for name, kinds in kinds_of.items()
        }

    def _scopes_of(self, name: str) -> tuple[list[int], ...]:
        """Return the stacks that a tag named ``name`` belongs to."""
        return self._members.get(name, ())

    def pushed(self, name: str, index: int) -> None:
        """Record a tag pushed at ``index``, if it is an item or a container."""
        for scope in self._scopes_of(name):
            scope.append(index)

    def popped(self, name: str, index: int) -> None:
        """Forget the tag ``name`` that was at ``index``, which has been popped."""
        for scope in self._scopes_of(name):
            if scope and scope[-1] == index:
                scope.pop()

    def sibling(self, name: str, names: Callable[[int], str]) -> int | None:
        """Return the index of the open item that an opening item ``name`` ends.

        ``names`` gives the name of the tag at a stack index.
        """
        rule = self.rules[name]
        scope = self._scopes[self._kinds[rule.container]]
        if not scope or names(scope[-1]) in rule.containers:
            return None
        return scope[-1]


class AttrReader:
    """Split the attributes of one text into tokens, as ``parse_attrs`` reads them.

    Tokens are split on unquoted whitespace. A double quote closes at the
    next double quote, or at the end of the attribute. A single quote closes
    only at a single quote that ends a token, and never past the ``key='``
    of a later named pair; a single quote that nothing closes is plain text.
    A quoted value is one token, quotes stripped, and so is ``key="value"``.

    The single quotes that can close a value and that open a key's value are
    found once for the whole text, so reading the attribute between any two
    positions costs a bisection per quote, not a scan of the rest of the text.
    """

    __slots__ = ("_closers", "_openers", "_text")

    def __init__(self, text: str) -> None:
        self._text = text
        self._closers = [m.start() for m in _VALUE_CLOSER_RE.finditer(text)]
        self._openers = [m.end() - 1 for m in _SINGLE_QUOTED_KEY_RE.finditer(text)]

    def tokens(self, start: int, end: int) -> Iterator[tuple[int, int, str]]:
        """Yield ``(start, end, token)`` for each token of the attribute."""
        pos = self.skip_space(start, end)
        while pos < end:
            token_end, token = self.token(pos, end)
            yield pos, token_end, token
            pos = self.skip_space(token_end, end)

    def skip_space(self, pos: int, end: int) -> int:
        """Return the first position from ``pos`` that is not whitespace, or ``end``."""
        found = _NON_SPACE_RE.search(self._text, pos, end)
        return end if found is None else found.start()

    def token(self, pos: int, end: int) -> tuple[int, str]:
        """Read the token at ``pos``; return where it ends and its text, unquoted."""
        text = self._text
        if text[pos] in QUOTES and (quoted := self.quoted(pos, end)) is not None:
            return quoted[1], quoted[0]
        key = _QUOTED_PAIR_START_RE.match(text, pos, end)
        if key is not None and (quoted := self.quoted(key.end() - 1, end)) is not None:
            return quoted[1], f"{key.group(1)}={quoted[0]}"
        space = _SPACE_RE.search(text, pos, end)
        token_end = end if space is None else space.start()
        return token_end, text[pos:token_end]

    def quoted(self, start: int, end: int) -> tuple[str, int] | None:
        """Read the value quoted at ``start``; return it and where it ends.

        Return ``None`` for a single quote that nothing closes before ``end``.
        """
        text = self._text
        if text[start] == '"':
            close = text.find('"', start + 1, end)
            if close == -1:
                return text[start + 1 : end], end
            return text[start + 1 : close], close + 1
        index = bisect_right(self._closers, start)
        close = self._closers[index] if index < len(self._closers) else end
        if close >= end:
            if end - 1 <= start or text[end - 1] != "'":
                return None
            close = end - 1
        index = bisect_right(self._openers, start)
        if index < len(self._openers) and self._openers[index] < close:
            return None
        return text[start + 1 : close], close + 1


class _TagScanner:
    """Find the tags of one text, scanning each stretch of it a bounded number of times.

    A tag whose attribute never ends would scan to the end of the text, once
    for each tag left open. The scanner finds the next ``]`` from a sorted
    list of their positions, and remembers every position from which no
    attribute ends, so the work stays linear however many tags are left open.
    """

    __slots__ = (
        "_after_space",
        "_attr_words",
        "_attrs",
        "_closers",
        "_dead",
        "_name_text",
        "_pairless",
        "_text",
    )

    def __init__(
        self,
        text: str,
        after_space: Mapping[str, re.Pattern[str]] | None = None,
        name_text: tuple[str, re.Pattern[str]] | None = None,
        attr_words: Mapping[str, frozenset[str]] | None = None,
    ) -> None:
        self._text = text
        self._after_space = after_space or {}
        self._name_text = name_text
        self._attr_words = attr_words or {}
        self._closers = [m.start() for m in _CLOSER_RE.finditer(text)]
        self._dead: set[int] = set()
        self._attrs: AttrReader | None = None
        self._pairless: dict[int, int] = {}

    def search(self, pos: int) -> _TagMatch | None:
        """Find the first tag that starts at or after ``pos``, or return ``None``."""
        while (start := self._text.find("[", pos)) != -1:
            if (tag := self.match(start)) is not None:
                return tag
            pos = start + 1
        return None

    def match(self, pos: int) -> _TagMatch | None:
        """Match the tag that starts at ``pos``, or return ``None``.

        An attribute after a space must hold a named pair that
        ``parse_attrs`` reads, as in ``[img alt=x]``. Without one, as in
        ``[MP3 / 320]`` or ``[MP3 "x y=z"]``, the brackets are text, as
        Gazelle and most forums read them. A tag in ``after_space`` is read
        first as ``[name value]``, when the value runs to the ``]`` with no
        ``[`` or line break and its pattern matches all of it, as Godot's
        ``[method Node3D.hide]``. Before any tag, the text between ``[`` and
        the next ``[``, ``]`` or line break is the ``name_text`` tag when it
        ends at a ``]`` and its pattern matches all of it, as Godot's
        ``[Sprite2D]``: the match is ``named``, and its ``name`` is that
        tag's.
        """
        named = self._named(pos)
        return named if named is not None else self._tag(pos)

    def _tag(self, pos: int) -> _TagMatch | None:
        """Match the ``[name]`` tag that starts at ``pos``, or return ``None``."""
        head = _TAG_HEAD_RE.match(self._text, pos)
        if head is None:
            return None
        closing = head.group("close") is not None
        name = head.group("name")
        separator = head.group("separator")
        if separator is None:
            return _TagMatch(pos, head.end(), closing, name, None)
        if separator == " " and not closing:
            value = self._value_after_space(name, head.end())
            if value is not None:
                end, whole = value
                attr = self._text[head.end() : end]
                return _TagMatch(
                    pos, end + 1, closing, name, attr, spaced=True, whole=whole
                )
        end = self._attr_end(head.end())
        if end is None:
            return None
        if separator == " " and not self._holds_named_pair(head.end(), end):
            return None
        return _TagMatch(
            pos, end + 1, closing, name, self._text[head.end() : end], separator == " "
        )

    def _named(self, pos: int) -> _TagMatch | None:
        """Match the ``name_text`` tag at the ``[`` at ``pos``, or return ``None``.

        The search from each ``[`` stops at the next bracket or line break,
        so the stretches that it reads never overlap. The text can't be
        empty, so ``[]`` stays text. The pattern matches the text as a
        string of its own, so an anchor or a lookbehind reads it alone.
        """
        if self._name_text is None:
            return None
        name, pattern = self._name_text
        stop = _VALUE_END_RE.search(self._text, pos + 1)
        if (
            stop is None
            or stop.group() != "]"
            or stop.start() == pos + 1
            or pattern.fullmatch(self._text[pos + 1 : stop.start()]) is None
        ):
            return None
        return _TagMatch(
            pos, stop.end(), closing=False, name=name, attr=None, named=True
        )

    def _value_after_space(self, name: str, start: int) -> tuple[int, bool] | None:
        """Return where a value after a space that the tag reads ends, or ``None``.

        The value runs from ``start`` to the next ``[``, ``]`` or line
        break, which must be a ``]``. With the tag's ``after_space``
        pattern, a value that holds no named pair and that the pattern
        matches as a string of its own is the tag's text, so the tag is
        whole. Otherwise, a value whose every word is one of the tag's
        ``attr_words``, compared without regard to case, is its attribute.
        Every tag starts at a ``[``, so the stretches that two tags read
        never overlap, and all of them together read the text once.

        :param name: The tag's name, as written.
        :param start: Where the value starts, after the space.
        :returns: Where the value ends, and whether the tag is whole.
        """
        pattern = self._after_space.get(name.lower())
        words = self._attr_words.get(name.lower())
        if pattern is None and words is None:
            return None
        stop = _VALUE_END_RE.search(self._text, start)
        if stop is None or stop.group() != "]":
            return None
        end = stop.start()
        value = self._text[start:end]
        if (
            pattern is not None
            and not self._holds_named_pair(start, end)
            and pattern.fullmatch(value) is not None
        ):
            return end, True
        found = split_words(value)
        if words is not None and found and all(w.lower() in words for w in found):
            return end, False
        return None

    def _holds_named_pair(self, start: int, end: int) -> bool:
        """Say whether the attribute from ``start`` to ``end`` holds a named pair.

        Each token that starts a pairless stretch is remembered with the end
        of its attribute. A later attribute that reaches the same token and
        ends no later stops there: its tokens from that one on are the same,
        but for a single quote that the earlier end left open or closed, so
        the answer never accepts a pair that ``parse_attrs`` would not read.
        The attributes that reach a token end no later than the earlier
        ones, as each starts inside them, so every token is read once, and
        ``[a "[b x" "[b x" ...]`` costs no more than its length.
        """
        if self._attrs is None:
            self._attrs = AttrReader(self._text)
        attrs = self._attrs
        read: list[int] = []
        pos = attrs.skip_space(start, end)
        while pos < end and self._pairless.get(pos, -1) < end:
            token_end, token = attrs.token(pos, end)
            if _NAMED_PAIR_START_RE.match(token):
                return True
            read.append(pos)
            pos = attrs.skip_space(token_end, end)
        self._pairless.update(dict.fromkeys(read, end))
        return False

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
    the cap a closing tag that lost its tag stays an orphan. A tag in
    ``TagEnds.no_reopen``, a container and an item are not opened again, and the
    late closing tag of such a tag is dropped, so ``[b][url=u]x[/b]y[/url]``
    parses as ``[b][url=u]x[/url][/b]y``.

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
    LITERAL = "literal"
    OPEN = "open"
    CLOSE = "close"
    END = "end"


@dataclass(frozen=True, slots=True)
class Token:
    """Store a tokenized segment of BBCode source text.

    :param kind: The token classification. ``LITERAL`` is text kept as
        written that is not the post's own text: a tag outside
        ``known_tags``, a closing tag with an attribute, or the content of a
        raw tag.
    :param name: Tag name (lowercase) for OPEN/CLOSE/END, or text content
        for TEXT. An END token ends the raw tag of that name, which has no
        closing tag, at a closing tag that is text.
    :param attr: Attribute for OPEN tokens with one, otherwise ``None``.
    :param position: Character offset in the source text.
    :param spaced: Whether the attribute follows a space, as in
        ``[img alt=x]``, instead of ``=``.
    :param whole: Whether an OPEN token is a whole tag because its attribute
        is its text (see ``TagEnds.attr_texts``), so that it has no content
        and no closing tag.
    :param end: Character offset in the source text where the token ends,
        so that ``text[position:end]`` is the token as written. An END
        token takes no text. Equality ignores it, as the kind, name and
        position already tell two tokens of one text apart. It is ``-1``
        when not given, and ``source`` then raises.
    """

    kind: TokenKind
    name: str
    attr: str | None
    position: int
    spaced: bool = False
    whole: bool = False
    end: int = field(default=-1, compare=False)

    def source(self, text: str) -> str:
        """Return the token as the source text writes it.

        :param text: The source text that the token was read from.
        :returns: ``text[position:end]``.
        :raises ValueError: If the token was built without its ``end``.
        """
        if self.end < self.position:
            msg = f"Token {self!r} has no end in the source text"
            raise ValueError(msg)
        return text[self.position : self.end]


@dataclass(frozen=True, slots=True)
class TagEnds:
    """Say where a tag that its own closing tag doesn't end stops.

    :param paragraph: Names of the tags that cannot span paragraphs, such
        as a link. One left unclosed ends at the first blank line in its
        text instead of at the end of the text.
    :param regex_spans: Sorted, separate stretches of the text that a regex
        tag wrote, as ``apply_regex_tags`` reports them. A blank line that
        touches one is the regex tag's output, not a paragraph end.
    :param no_reopen: Names of the tags that ``Repair.REOPEN`` doesn't open
        again after the closing tag of a tag around them ends them, such as
        a link, whose target would spread to text that was never in it. The
        late closing tag of such a tag is dropped. Containers, items and raw
        tags aren't opened again either.
    :param raw_ends_at_parent: Whether the content of a raw tag also ends at
        the closing tag of a tag open around it, when that comes before its
        own closing tag, as on a platform that parses the content of each
        tag on its own. The raw tag is then unclosed.
    :param attr_texts: The tags that end at their own opening tag when their
        attribute matches a pattern in full, as Gazelle's ``[img=URL]`` does,
        each with its pattern. The attribute is then the tag's text.
    :param delimited: The tags written between two strings in place of
        ``[name]`` and ``[/name]``, such as Gazelle's ``==Heading==``, each
        with its strings. The closing string ends such a tag, and the tags
        left open in it, so it is never opened again after a misnest.
    :param regex_names: The names of the regex tags. A pattern matches such
        a tag, so ``[name]`` with one of these names is text, as it is for a
        delimited tag, whatever the policy for unknown tags.
    :param after_space: The tags in ``attr_texts`` whose text can also
        follow a space, as in Godot's ``[method Node3D.hide]``, when it
        holds no ``[``, ``]`` or line break.
    :param attr_words: The tags that read a value after a space made of
        words alone, such as Godot's ``[code skip-lint]``, each with its
        words in lowercase. The value holds no ``[``, ``]`` or line break.
    :param name_text: The tag written as its text alone in brackets, as
        Godot's ``[Sprite2D]``, with the pattern that the text between
        ``[`` and ``]`` matches in full, or ``None``. It is tried at a ``[``
        before a tag, and its own name in brackets is text.
    """

    paragraph: frozenset[str] = frozenset()
    regex_spans: tuple[tuple[int, int], ...] = ()
    no_reopen: frozenset[str] = frozenset()
    raw_ends_at_parent: bool = False
    attr_texts: Mapping[str, re.Pattern[str]] = field(default_factory=dict, hash=False)

    delimited: Mapping[str, Delimiters] = field(default_factory=dict, hash=False)
    regex_names: frozenset[str] = frozenset()

    after_space: frozenset[str] = frozenset()
    name_text: tuple[str, re.Pattern[str]] | None = None
    attr_words: Mapping[str, frozenset[str]] = field(default_factory=dict, hash=False)


@dataclass(frozen=True, slots=True)
class _Gap:
    """Locate the first blank line in an open tag's own text.

    :param index: The index of the text among the tag's children.
    :param text: The text that holds the line.
    :param start: Where the line starts in the text.
    :param end: Where the line ends in the text.
    """

    index: int
    text: TextNode
    start: int
    end: int


@dataclass(slots=True)
class _StackEntry:
    """Represent an open tag on the parser stack.

    :param name: Tag name (lowercase).
    :param attr: Attribute value, or ``None``.
    :param position: Character offset of the opening tag.
    :param spaced: Whether the attribute follows a space instead of ``=``.
    :param children: Child nodes accumulated so far.
    :param reopened: Whether the tag was opened again after a closing tag
        ended it early, so an empty one is dropped instead of emitted. Its
        ``position`` is that of the closing tag that ended it.
    :param gap: The first blank line in the tag's own text, recorded only
        while a tag that cannot span paragraphs is open.
    """

    name: str
    attr: str | None
    position: int
    spaced: bool = False
    children: list[Node] = field(default_factory=list)
    reopened: bool = False
    gap: _Gap | None = None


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
    :param ends: Which unclosed tags end at a blank line, which blank
        lines count, and which tags are never opened again. A container is
        never opened again either, as reopening it makes a container with
        no items.
    :param items: How each item tag ends. An item is never opened again,
        since ending where a tag around it closes is how it ends.
    :param reopens: Whether the tags that a closing tag ends early are
        opened again, as ``Repair.REOPEN`` asks.
    """

    __slots__ = (
        "_counts",
        "_ended",
        "_entries",
        "_no_reopen",
        "_open_paragraphs",
        "_regex_ends",
        "_regex_starts",
        "delimited",
        "paragraph_tags",
        "raw_tags",
        "reopen_budget",
        "reopens",
        "scopes",
    )

    def __init__(
        self,
        reopen_budget: int = 0,
        raw_tags: frozenset[str] = frozenset(),
        ends: TagEnds | None = None,
        items: Mapping[str, ItemRule] | None = None,
        *,
        reopens: bool = False,
    ) -> None:
        ends = ends or TagEnds()
        self._entries: list[_StackEntry] = []
        self._counts: Counter[str] = Counter()
        self._ended = _EndedTags()
        self._open_paragraphs = 0
        self._regex_starts = [start for start, _ in ends.regex_spans]
        self._regex_ends = [end for _, end in ends.regex_spans]
        self.reopen_budget = reopen_budget
        self.raw_tags = raw_tags
        self.paragraph_tags = frozenset(tag.lower() for tag in ends.paragraph)
        self.scopes = _ItemScopes(items or {})
        self.delimited = ends.delimited
        self._no_reopen = (
            frozenset(tag.lower() for tag in ends.no_reopen)
            | self.scopes.containers
            | frozenset(ends.delimited)
        )
        self.reopens = reopens

    def __len__(self) -> int:
        """Return the number of open tags."""
        return len(self._entries)

    def __getitem__(self, index: int) -> _StackEntry:
        """Return the open tag at a position, counted from the top if negative."""
        return self._entries[index]

    def push(self, entry: _StackEntry) -> None:
        """Push an open tag."""
        self.scopes.pushed(entry.name, len(self._entries))
        self._entries.append(entry)
        self._counts[entry.name] += 1
        self._open_paragraphs += self.ends_at_paragraph(entry)

    def pop(self) -> _StackEntry:
        """Pop the innermost open tag."""
        entry = self._entries.pop()
        self.scopes.popped(entry.name, len(self._entries))
        self._ended.shrink(len(self._entries))
        self._counts[entry.name] -= 1
        self._open_paragraphs -= self.ends_at_paragraph(entry)
        return entry

    def ends_at_paragraph(self, entry: _StackEntry) -> bool:
        """Report whether a tag, left unclosed, ends at its first blank line.

        A tag opened again after a misnested closing tag counts too, so a
        reopened link does not take in the rest of the text either.
        """
        return entry.name in self.paragraph_tags and entry.name not in self.raw_tags

    def add_text(self, node: TextNode, root: list[Node], *, prose: bool) -> None:
        """Add text to the innermost open tag, noting its first blank line.

        :param node: The text to add.
        :param root: The top-level nodes, which get the text when no tag
            is open.
        :param prose: Whether the text is the post's own text. A tag kept as
            text is not, so a blank line inside it never ends a paragraph.
        """
        if not self._entries:
            root.append(node)
            return
        entry = self._entries[-1]
        if (
            prose
            and self._open_paragraphs
            and entry.gap is None
            and entry.name not in self.raw_tags
        ):
            for match in _BLANK_LINE_RE.finditer(node.text):
                start, end = match.span()
                if not self._touches_regex_output(
                    node.position + start, node.position + end
                ):
                    entry.gap = _Gap(len(entry.children), node, start, end)
                    break
        entry.children.append(node)

    def _touches_regex_output(self, start: int, end: int) -> bool:
        """Report whether a stretch of the text overlaps a regex tag's output."""
        i = bisect_right(self._regex_starts, end - 1) - 1
        return i >= 0 and self._regex_ends[i] > start

    def sibling(self, name: str) -> int | None:
        """Return the index of the open item that an opening item ``name`` ends."""
        return self.scopes.sibling(name, lambda index: self._entries[index].name)

    def item_rule(self, name: str) -> ItemRule | None:
        """Return how a tag ends if it is an item, else ``None``."""
        return self.scopes.rules.get(name)

    def closer(self, name: str) -> str:
        """Return the string that closes a tag: its ``[/name]``, or its delimiter."""
        delimiters = self.delimited.get(name)
        return f"[/{name}]" if delimiters is None else delimiters.close

    def reopen_after(
        self, name: str, attr: str | None, position: int, *, spaced: bool = False
    ) -> None:
        """Open a tag again after a closing tag ended it early, if it may be.

        A tag in ``no_reopen`` stays closed, and its own closing tag, when
        one comes, is dropped (see ``drop_ended``). A raw tag and an item
        stay closed too, with no closing tag of their own to come.
        """
        if not self.reopens or name in self.raw_tags or name in self.scopes.rules:
            return
        if name in self._no_reopen:
            self._ended.add(name, len(self._entries))
            return
        cost = _reopen_cost(name, attr)
        if self.reopen_budget >= cost:
            self.reopen_budget -= cost
            self.push(_StackEntry(name, attr, position, spaced, reopened=True))

    def drop_ended(self, name: str, live: int | None) -> bool:
        """Report whether a closing tag belongs to a tag ended early and kept closed.

        Each such tag takes one closing tag, which is then not an orphan,
        if it is deeper than ``live``, the index of the innermost open tag
        with the name (see ``_EndedTags``).
        """
        return self._ended.take(name, -1 if live is None else live)

    def children_or(self, root: list[Node]) -> list[Node]:
        """Return the child list of the innermost open tag, or ``root`` if none."""
        entries = self._entries
        return entries[-1].children if entries else root

    def count(self, name: str) -> int:
        """Count the open tags with a name."""
        return self._counts[name]

    def inside(self, rule: ItemRule) -> bool:
        """Tell whether a tag that holds an item of ``rule`` is open."""
        return any(self._counts[name] for name in rule.containers)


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

    :param items: How each item tag ends, so that ``end_sibling`` and
        ``end_line`` find the items that end.

    """

    __slots__ = ("_entries", "_positions", "ended", "scopes")

    def __init__(self, items: Mapping[str, ItemRule] | None = None) -> None:
        self._entries: list[tuple[str, int]] = []
        self._positions: dict[str, list[int]] = {}
        self.scopes = _ItemScopes(items or {})
        self.ended = _EndedTags()

    def __contains__(self, name: object) -> bool:
        """Report whether a tag with this name is on the stack."""
        return isinstance(name, str) and bool(self._positions.get(name))

    def __len__(self) -> int:
        """Return the number of names on the stack."""
        return len(self._entries)

    def innermost(self, name: str) -> int:
        """Return the index of the innermost tag with a name, or ``-1``."""
        positions = self._positions.get(name, [])
        return positions[-1] if positions else -1

    def __reversed__(self) -> Iterator[str]:
        """Iterate over the names, innermost first."""
        return (name for name, _ in reversed(self._entries))

    def push(self, name: str, cost: int = 0) -> None:
        """Push a tag name, and what it costs to open the tag again."""
        self.scopes.pushed(name, len(self._entries))
        self._positions.setdefault(name, []).append(len(self._entries))
        self._entries.append((name, cost))

    def _pop(self) -> tuple[str, int]:
        """Pop the innermost tag name and its cost."""
        top = self._entries.pop()
        self.scopes.popped(top[0], len(self._entries))
        self._positions[top[0]].pop()
        self.ended.shrink(len(self._entries))
        return top

    def close(self, name: str) -> list[tuple[str, int]] | None:
        """Pop the innermost tag with a name, and the tags opened inside it.

        Return the name and cost of each tag that was opened inside it,
        outermost first, or ``None`` if no tag has that name.
        """
        if name not in self:
            return None
        above: list[tuple[str, int]] = []
        while True:
            top = self._pop()
            if top[0] == name:
                above.reverse()
                return above
            above.append(top)

    def end_sibling(self, name: str) -> None:
        """Pop the open item that an opening item ``name`` ends, if there is one."""
        index = self.scopes.sibling(name, lambda i: self._entries[i][0])
        if index is not None:
            for _ in range(len(self._entries) - index):
                self._pop()

    def end_line(self) -> None:
        """Pop the innermost tags while each is an item that a line break ends."""
        while self._entries:
            rule = self.scopes.rules.get(self._entries[-1][0])
            if rule is None or any(name in self for name in rule.containers):
                return
            self._pop()

    def clear(self) -> None:
        """Forget every tag."""
        self._entries.clear()
        self._positions.clear()
        self.ended.clear()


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
    :param items: How each item tag ends, as for the parser.
    :param no_reopen: The tags that the parser never opens again, as for
        the parser. Containers aren't opened again either.
    :param raw_ends_at_parent: Whether the content of a raw tag ends at the
        closing tag of a tag open around it even when its own closing tag
        comes later (see ``TagEnds``).
    :param attr_texts: The tags whose attribute can be their text, with the
        pattern it must match (see ``TagEnds``).
    :param delimited: The names of the tags written between two strings,
        which have no ``[name]`` form and are never opened again.
    :param bracketless: The names of the other tags that have no
        ``[name]`` form: the regex tags, and the tag written as its text
        alone in brackets.
    """

    __slots__ = (
        "_missing_close",
        "_no_reopen",
        "_open",
        "_reopens",
        "_unknown",
        "attr_texts",
        "bracketless",
        "delimited",
        "known_tags",
        "raw_ends_at_parent",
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
        items: Mapping[str, ItemRule] | None = None,
        no_reopen: frozenset[str] = frozenset(),
        *,
        raw_ends_at_parent: bool = False,
        attr_texts: Mapping[str, re.Pattern[str]] | None = None,
        delimited: frozenset[str] = frozenset(),
        bracketless: frozenset[str] = frozenset(),
    ) -> None:
        self._open = _NameStack(items)
        self.attr_texts = attr_texts or {}
        self.delimited = delimited
        self.bracketless = delimited | {name.lower() for name in bracketless}
        self._no_reopen = no_reopen | self._open.scopes.containers | delimited
        self._reopens = reopen_budget > 0
        self.raw_ends_at_parent = raw_ends_at_parent
        self._unknown: Counter[str] = Counter()
        self._missing_close: dict[str, int] = {}
        self.reopen_budget = reopen_budget
        self.raw_tags = raw_tags
        self.self_closing_tags = self_closing_tags
        self.known_tags = (
            None if known_tags is None else {tag.lower() for tag in known_tags}
        )

    def __contains__(self, name: object) -> bool:
        """Report whether a tag with this name is open."""
        return isinstance(name, str) and (name in self._open or self._unknown[name] > 0)

    def encloses(self, name: str) -> bool:
        """Report whether the parser has a tag with this name open."""
        return name in self._open

    def ends_raw(self, name: str) -> bool:
        """Tell whether a closing tag ``name`` ends the content of an unclosed raw tag.

        It does when a tag of that name is open around the raw tag. A tag
        that stays closed and takes the closing tag keeps it from ending the
        content, unless ``raw_ends_at_parent`` is set: then the content ends
        there whatever takes the closing tag, so that ``fix``, which closes
        that tag where it ended, gives text that parses the same.
        """
        if name not in self:
            return False
        return self.raw_ends_at_parent or not self._taken_by_ended(name)

    def closes_open_tag(self, name: str) -> bool:
        """Tell whether the parser's closing tag ``name`` closes a tag that is open.

        It doesn't when the tag is unknown, so that its closing tag stays
        text, or when a tag that stays closed takes it.
        """
        return self.encloses(name) and not self._taken_by_ended(name)

    def _taken_by_ended(self, name: str) -> bool:
        """Tell whether a tag that stays closed takes a closing tag ``name`` now."""
        return self._open.ended.waits(name, self._open.innermost(name))

    def note_unknown(self, name: str, *, closing: bool) -> None:
        """Record an unknown tag, which stays text but still ends a raw tag.

        An unknown tag opened around a raw tag ends the raw content at its
        closing tag. It is not on the parser's stack, so a closing tag does
        not end the known tags opened inside it, and none is opened again.
        """
        if not closing:
            self._unknown[name] += 1
        elif self._unknown[name]:
            self._unknown[name] -= 1

    def open(self, name: str, attr: str | None) -> None:
        """Record an opening tag, which ends the item that it is a sibling of."""
        if name in self._open.scopes.rules:
            self._open.end_sibling(name)
        self._open.push(name, _reopen_cost(name, attr))

    def text(self, text: str) -> None:
        """Record text outside tags, whose line break ends a stray item."""
        if "\n" in text:
            self._open.end_line()

    def find_raw_close(self, text: str, name: str, start: int) -> int:
        """Find the closing tag of a raw tag, searching each stretch once.

        ``start``, where the raw content begins, never decreases from one
        call to the next. Return ``-1`` if there is no closing tag.
        """
        if start >= self._missing_close.get(name, len(text) + 1):
            return -1
        close_pos = _find_raw_close(text, name, start)
        if close_pos == -1:
            self._missing_close[name] = start
        return close_pos

    def close(self, name: str) -> None:
        """Record a closing tag, which also ends the tags opened inside it.

        The parser's rules decide which of those tags open again and which
        stay closed, and a closing tag that a tag kept closed takes closes
        nothing.
        """
        if self._open.ended.take(name, self._open.innermost(name)):
            return
        for above, cost in self._open.close(name) or ():
            if not self._reopens or above in self._open.scopes.rules:
                continue
            if above in self._no_reopen:
                self._open.ended.add(above, len(self._open))
            elif self.reopen_budget >= cost:
                self.reopen_budget -= cost
                self._open.push(above, cost)


def _find_raw_close(text: str, name: str, start: int) -> int:
    """Find the position of a closing tag, ignoring case, or ``-1``."""
    close_re = re.compile(rf"\[/{re.escape(name)}\]", re.IGNORECASE)
    m = close_re.search(text, start)
    return m.start() if m is not None else -1


def _find_parent_close(
    text: str, start: int, state: _TagState, limit: int
) -> tuple[int, str | None]:
    """Find the first closing tag before ``limit`` that ends a tag around a raw tag.

    Return where it starts and its name, or ``limit`` and ``None``.
    """
    for m in _CLOSE_RE.finditer(text, start, limit):
        closer = str(m.group("name")).lower()
        if state.ends_raw(closer):
            return m.start(), closer
    return limit, None


def _find_raw_end(
    text: str, name: str, start: int, state: _TagState, limit: int
) -> tuple[int, int, str | None]:
    """Find the first closing tag before ``limit`` of a raw tag or of a tag around it.

    Return the position of the raw tag's own closing tag, or ``-1`` when
    another tag's comes first or there is none, and then where the content
    ends and the name of the closing tag that ends it, as
    ``_find_parent_close`` does.
    """
    for m in _CLOSE_RE.finditer(text, start, limit):
        closer = str(m.group("name")).lower()
        if closer == name:
            return m.start(), m.start(), None
        if state.ends_raw(closer):
            return -1, m.start(), closer
    return -1, limit, None


def _emit_raw_content(
    tokens: list[Token],
    text: str,
    name: str,
    content_start: int,
    state: _TagState,
    around: Sequence[_Delimited],
) -> int:
    """Append the content of a raw tag to ``tokens``, and return where it ends.

    The content is a LITERAL token and then a CLOSE token. A raw tag that is
    never closed gets no CLOSE token. Its content runs to the closing tag
    of the first tag that is open around it, or to the end of the text, as
    an unclosed Markdown code fence ends where its enclosing block quote
    ends. When that tag is unknown, so that its closing tag stays text, an
    END token ends the raw tag instead, as it does when a tag that stays
    closed takes the closing tag. With ``state.raw_ends_at_parent``,
    the closing tag of a tag open around it ends the content even when the
    raw tag's own closing tag comes later, and the raw tag is unclosed.
    In a delimited tag that is still open, the content ends at its closing
    string at the latest, as at a closing tag, and the raw tag is unclosed.
    ``around`` holds the delimited tags around the raw tag, innermost last,
    and those that a closing tag has already ended don't end the content.
    """
    inside = next((d for d in reversed(around) if state.closes_open_tag(d.name)), None)
    limit = len(text) if inside is None else inside.content_end
    if state.raw_ends_at_parent:
        close_pos, end, closer = _find_raw_end(text, name, content_start, state, limit)
    else:
        close_pos = state.find_raw_close(text, name, content_start)
        end, closer = limit, None
        if close_pos == -1:
            end, closer = _find_parent_close(text, content_start, state, limit)
    close_end = close_pos + len(name) + _CLOSING_TAG_OVERHEAD
    if close_pos != -1 and close_end > limit:
        close_pos = -1
    if close_pos == -1:
        if content_start < end:
            tokens.append(
                Token(
                    TokenKind.LITERAL,
                    text[content_start:end],
                    None,
                    content_start,
                    end=end,
                )
            )
        if closer is not None and not state.closes_open_tag(closer):
            tokens.append(Token(TokenKind.END, name, None, end, end=end))
        return end
    if content_start < close_pos:
        tokens.append(
            Token(
                TokenKind.LITERAL,
                text[content_start:close_pos],
                None,
                content_start,
                end=close_pos,
            )
        )
    tokens.append(Token(TokenKind.CLOSE, name, None, close_pos, end=close_end))
    return close_end


def _tokenize_tag(
    m: _TagMatch,
    text: str,
    tokens: list[Token],
    state: _TagState,
    around: Sequence[_Delimited],
) -> int:
    """Append the tokens of one tag, and of the raw content after a raw tag.

    Return the position where tokenizing goes on. A ``named`` match is
    its tag around the text between the brackets. The content of a raw
    tag goes no further than the closing string of the innermost delimited
    tag in ``around`` that is still open.
    """
    if m.named:
        tokens.append(Token(TokenKind.OPEN, m.name, None, m.start, end=m.start + 1))
        state.open(m.name, None)
        _add_text_token(tokens, state, text, m.start + 1, m.end - 1)
        tokens.append(Token(TokenKind.CLOSE, m.name, None, m.end - 1, end=m.end))
        state.close(m.name)
        return m.end
    name = m.name.lower()
    if (
        state.known_tags is not None and name not in state.known_tags
    ) or name in state.bracketless:
        tokens.append(
            Token(TokenKind.LITERAL, text[m.start : m.end], None, m.start, end=m.end)
        )
        if not m.closing or m.attr is None:
            state.note_unknown(name, closing=m.closing)
        return m.end
    if m.closing:
        if m.attr is not None:
            tokens.append(
                Token(
                    TokenKind.LITERAL, text[m.start : m.end], None, m.start, end=m.end
                )
            )
        else:
            tokens.append(Token(TokenKind.CLOSE, name, None, m.start, end=m.end))
            state.close(name)
        return m.end

    pattern = state.attr_texts.get(name)
    whole = m.whole or (
        pattern is not None
        and m.attr is not None
        and not m.spaced
        and pattern.fullmatch(m.attr) is not None
    )
    tokens.append(
        Token(TokenKind.OPEN, name, m.attr, m.start, m.spaced, whole, end=m.end)
    )
    if whole or name in state.self_closing_tags:
        return m.end
    if name in state.raw_tags:
        return _emit_raw_content(tokens, text, name, m.end, state, around)
    state.open(name, m.attr)
    return m.end


def _tokenize(
    text: str,
    raw_tags: set[str] | None = None,
    self_closing_tags: set[str] | None = None,
    reopen_budget: int = 0,
    known_tags: set[str] | None = None,
    items: Mapping[str, ItemRule] | None = None,
    no_reopen: frozenset[str] = frozenset(),
    *,
    ends: TagEnds | None = None,
) -> list[Token]:
    """Tokenize BBCode source text into a flat list of tokens.

    When a tag name appears in ``raw_tags``, the tokenizer scans forward
    for the matching close tag and emits all content between as a single
    TEXT token, without parsing inner BBCode. If there is no close tag, the
    content runs to the closing tag of a tag open around it, or to the end
    of the text. A tag that is also self-closing has no content, so it is
    never raw. A tag that is not in ``known_tags`` is kept as text, and
    ``reopen_budget``, ``items`` and ``no_reopen`` are the parser's, so that
    the tags it opens again count as open here too, and the items it ends
    do not. ``ends`` gives the rest of what the parser knows, and its
    ``no_reopen`` is ignored for the ``no_reopen`` given here. With its
    ``raw_ends_at_parent``, the closing tag of a tag open around a raw tag
    ends its content even before its own closing tag. A tag in its
    ``attr_texts`` whose attribute matches its pattern in full is whole at
    its opening tag, as a self-closing tag is. A name in its
    ``regex_names`` is text in brackets, and so is the name of its
    ``name_text`` tag, which is read from the text alone in brackets
    before any tag. A tag in its ``after_space``
    takes that attribute after a space too, as ``[method Node3D.hide]``,
    when it holds no ``[``, ``]`` or line break.

    A tag in its ``delimited`` is written between its two strings (see
    ``Delimiters``). Its opening string is read before a tag that starts at
    the same place. Its closing string ends it, and a tag inside it that
    would run past that string is text. The content of a raw tag inside
    it that is not closed before that string ends there, unless a closing
    tag has already ended the delimited tag: then the content runs on, and
    holds the closing string. A raw one is read whole, as its content
    can't hold a tag.
    """
    if raw_tags is None:
        raw_tags = set()
    if self_closing_tags is None:
        self_closing_tags = set()
    ends = ends or TagEnds()
    delimited = ends.delimited
    raw_ends_at_parent = ends.raw_ends_at_parent

    tokens: list[Token] = []
    state = _TagState(
        reopen_budget,
        raw_tags,
        self_closing_tags,
        known_tags,
        items,
        no_reopen,
        raw_ends_at_parent=raw_ends_at_parent,
        attr_texts=ends.attr_texts,
        delimited=frozenset(delimited),
        bracketless=ends.regex_names
        | ({ends.name_text[0]} if ends.name_text is not None else frozenset()),
    )
    last_end = 0
    scanner = _TagScanner(
        text,
        {
            name: state.attr_texts[name]
            for name in ends.after_space
            if name in state.attr_texts
        },
        ends.name_text,
        ends.attr_words,
    )
    found = (
        None
        if not delimited
        else _DelimitedScanner(
            text, delimited, raw_tags, scanner, raw_ends_at_parent=raw_ends_at_parent
        )
    )
    closers: list[_Delimited] = []

    ahead: _TagMatch | None = None
    searched = len(text) + 1
    while True:
        limit = closers[-1].content_end if closers else len(text)
        if not (searched <= last_end and (ahead is None or ahead.start >= last_end)):
            ahead = scanner.search(last_end)
            searched = last_end
        m = ahead if ahead is not None and ahead.end <= limit else None
        d = None if found is None else found.search_within(last_end, limit)
        if d is not None and (m is None or d.start <= m.start):
            _add_text_token(tokens, state, text, last_end, d.start)
            last_end = _open_delimited(d, text, tokens, state, raw_tags)
            if last_end == d.content_start:
                closers.append(d)
        elif m is not None:
            _add_text_token(tokens, state, text, last_end, m.start)
            last_end = _tokenize_tag(m, text, tokens, state, closers)
            while closers and closers[-1].content_end < last_end:
                closers.pop()
        elif closers:
            closer = closers.pop()
            _add_text_token(tokens, state, text, last_end, closer.content_end)
            tokens.append(
                Token(
                    TokenKind.CLOSE,
                    closer.name,
                    None,
                    closer.content_end,
                    end=closer.end,
                )
            )
            state.close(closer.name)
            last_end = closer.end
        else:
            break

    _add_text_token(tokens, state, text, last_end, len(text))
    return tokens


def _add_text_token(
    tokens: list[Token], state: _TagState, text: str, start: int, end: int
) -> None:
    """Append the text from ``start`` to ``end`` as a token, if there is any."""
    if start < end:
        tokens.append(Token(TokenKind.TEXT, text[start:end], None, start, end=end))
        state.text(text[start:end])


def _open_delimited(
    d: _Delimited, text: str, tokens: list[Token], state: _TagState, raw_tags: set[str]
) -> int:
    """Append the opening of a delimited tag, and return where tokenizing goes on.

    A raw one is appended whole, with its content and its closing string,
    and tokenizing goes on after it. Any other one is opened, and its
    content is tokenized next.
    """
    tokens.append(Token(TokenKind.OPEN, d.name, None, d.start, end=d.content_start))
    if d.name not in raw_tags:
        state.open(d.name, None)
        return d.content_start
    tokens.append(
        Token(
            TokenKind.LITERAL,
            text[d.content_start : d.content_end],
            None,
            d.content_start,
            end=d.content_end,
        )
    )
    tokens.append(Token(TokenKind.CLOSE, d.name, None, d.content_end, end=d.end))
    return d.end


class RawContent(NamedTuple):
    """Locate the content of one raw tag, as ``parse`` keeps it.

    :param start: Where the content starts in the text.
    :param end: Where the content ends in the text.
    :param name: The raw tag's name, in lowercase.
    :param end_kind: What ends the content: ``own`` for the raw tag's own
        closing tag, ``parent`` for the closing tag of a tag open around
        it, and ``text`` for the end of the text.
    """

    start: int
    end: int
    name: str
    end_kind: Literal["own", "parent", "text"]


def raw_contents(
    text: str,
    raw_tags: set[str],
    self_closing_tags: set[str] | None = None,
    items: Mapping[str, ItemRule] | None = None,
    known_tags: set[str] | None = None,
    ends: TagEnds | None = None,
) -> list[RawContent]:
    """Return the content of each raw tag, in order, as ``parse`` finds it.

    The text is tokenized as ``parse`` tokenizes it with
    ``Repair.REOPEN``, which ``convert``, ``validate`` and ``fix`` all use,
    so a raw tag ends where the parser ends it. A raw tag that is never
    closed runs to the closing tag of a tag open around it, or to the end
    of the text, and with ``ends.raw_ends_at_parent`` that closing tag ends
    it even before its own.

    The whole text is tokenized only when it must be: when an attribute
    holds a ``[``, when a raw tag is never closed, or, with
    ``raw_ends_at_parent``, when a raw content holds a closing tag.
    Otherwise each raw tag is found by its name and ended by its closing
    tag. A raw tag with empty content that its own closing tag ends is
    left out.

    :param text: The BBCode source text.
    :param raw_tags: Tag names whose content is not parsed as BBCode. None
        of them may be self-closing.
    :param self_closing_tags: Tag names that have no closing tag, as passed
        to ``parse``. They are never open around a raw tag.
    :param items: How each item tag ends, as passed to ``parse``. An item
        that has ended is not open around a raw tag.
    :param known_tags: The tags that structure the text, as passed to
        ``parse``.
    :param ends: Where tags end, as passed to ``parse``.
    :returns: The content of each raw tag.
    """
    names = "|".join(re.escape(name) for name in sorted(raw_tags))
    opener_re = re.compile(rf"\[(?:{names})[\]= ]", re.IGNORECASE)
    delimited = {} if ends is None else ends.delimited
    raw_delimited = any(
        name in raw_tags and d.open in text for name, d in delimited.items()
    )
    if opener_re.search(text) is None and not raw_delimited:
        return []
    if _BRACKET_IN_ATTR_RE.search(text) is None and not raw_delimited:
        contents = _closed_raw_contents(text, opener_re, ends)
        if contents is not None and not (
            ends is not None
            and ends.raw_ends_at_parent
            and any(_CLOSE_RE.search(text, c.start, c.end) for c in contents)
        ):
            return contents
    tokens = _tokenize_for_parse(
        text,
        raw_tags,
        {tag.lower() for tag in self_closing_tags or ()},
        len(text) + _REOPEN_ALLOWANCE,
        known_tags,
        items,
        ends,
    )
    return _raw_contents_of(tokens, raw_tags)


def raw_content_spans(
    text: str,
    raw_tags: set[str],
    self_closing_tags: set[str] | None = None,
    items: Mapping[str, ItemRule] | None = None,
    *,
    ends: TagEnds | None = None,
) -> list[tuple[int, int]]:
    """Return the source spans of the non-empty raw-tag contents, in order.

    The spans are the regions that ``parse`` keeps as literal text, as
    ``raw_contents`` finds them.

    :param text: The BBCode source text.
    :param raw_tags: Tag names whose content is not parsed as BBCode.
    :param self_closing_tags: Tag names that have no closing tag.
    :param items: How each item tag ends, as passed to ``parse``.
    :param ends: Where tags end, as passed to ``parse``.
    :returns: ``(start, end)`` offsets of each non-empty raw content.
    """
    return [
        (content.start, content.end)
        for content in raw_contents(text, raw_tags, self_closing_tags, items, ends=ends)
        if content.end > content.start
    ]


def _raw_contents_of(tokens: list[Token], raw_tags: set[str]) -> list[RawContent]:
    """Read the content of each raw tag, and what ends it, from the tokens."""
    contents: list[RawContent] = []
    for index, opening in enumerate(tokens):
        if opening.kind is not TokenKind.OPEN or opening.name not in raw_tags:
            continue
        after = tokens[index + 1] if index + 1 < len(tokens) else None
        if after is not None and after.kind is TokenKind.LITERAL:
            start, end = after.position, after.position + len(after.name)
            after = tokens[index + 2] if index + 2 < len(tokens) else None
        elif after is None:
            continue
        else:
            start = end = after.position
        if after is None:
            kind: Literal["own", "parent", "text"] = "text"
        elif after.kind is TokenKind.CLOSE and after.name == opening.name:
            kind = "own"
        else:
            kind = "parent"
        if end > start or kind == "parent":
            contents.append(RawContent(start, end, opening.name, kind))
    return contents


def _closed_raw_contents(
    text: str, opener_re: re.Pattern[str], ends: TagEnds | None = None
) -> list[RawContent] | None:
    """Find raw contents from the raw tags alone, or ``None`` if one is never closed.

    The result matches the tokenizer's only when no attribute holds a
    ``[``. Then no tag covers a ``[`` past its first character, so every
    raw opening tag that the tokenizer finds starts at a match of
    ``opener_re`` outside the content of an earlier raw tag.
    """
    scanner = _TagScanner(
        text,
        name_text=None if ends is None else ends.name_text,
        attr_words=None if ends is None else ends.attr_words,
    )
    contents: list[RawContent] = []
    pos = 0
    while (candidate := opener_re.search(text, pos)) is not None:
        tag = scanner.match(candidate.start())
        if tag is None or tag.named:
            pos = candidate.start() + 1
            continue
        name = tag.name.lower()
        close = _find_raw_close(text, name, tag.end)
        if close == -1:
            return None
        if close > tag.end:
            contents.append(RawContent(tag.end, close, name, "own"))
        pos = close + len(name) + _CLOSING_TAG_OVERHEAD
    return contents


def _tokenize_for_parse(
    text: str,
    raw_tags: set[str] | None,
    self_closing_tags: set[str],
    reopen_budget: int,
    known_tags: set[str] | None,
    items: Mapping[str, ItemRule] | None,
    ends: TagEnds | None,
) -> list[Token]:
    """Tokenize the text with the settings that ``parse`` gives the parser."""
    return _tokenize(
        text,
        raw_tags,
        self_closing_tags,
        reopen_budget,
        known_tags,
        items,
        frozenset(tag.lower() for tag in ends.no_reopen) if ends else frozenset(),
        ends=ends,
    )


def _close_top(
    stack: _OpenTags,
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None = None,
) -> None:
    """Pop the top tag and add it to its parent, unless it was reopened and is empty.

    ``on_recovery`` hears of an item with no content, and of content in a
    container that sits outside its items.
    """
    entry = stack.pop()
    if entry.reopened and not entry.children:
        return
    if on_recovery is not None:
        _check_items(entry, stack.scopes, on_recovery)
    stack.children_or(root).append(
        TagNode(
            entry.name,
            entry.attr,
            tuple(entry.children),
            position=entry.position,
            spaced=entry.spaced,
        )
    )


def _check_items(
    entry: _StackEntry,
    scopes: _ItemScopes,
    on_recovery: Callable[[RecoveryInfo], None],
) -> None:
    """Report an empty item, and each run of a container's content outside its items."""
    if entry.name in scopes.rules:
        if all(_is_blank(child) for child in entry.children):
            on_recovery(RecoveryInfo(entry.name, "Empty item", entry.position))
        return
    if entry.name not in scopes.containers:
        return
    outside = False
    for child in entry.children:
        stray = not _is_blank(child) and not (
            isinstance(child, TagNode)
            and (rule := scopes.rules.get(child.name)) is not None
            and entry.name in rule.containers
        )
        if stray and not outside:
            on_recovery(
                RecoveryInfo(entry.name, "Content outside an item", child.position)
            )
        outside = stray


def _is_blank(node: Node) -> bool:
    """Tell whether a node is text that holds only whitespace."""
    return isinstance(node, TextNode) and not node.text.strip()


def _find_matching_open(stack: _OpenTags, name: str) -> int | None:
    """Find the index of the innermost open tag with a name, or ``None``."""
    if not stack.count(name):
        return None
    return next(i for i in reversed(range(len(stack))) if stack[i].name == name)


def _ends_in_open_bracket(children: list[Node]) -> bool:
    """Tell whether the last child is text with a ``[`` after its last ``]``."""
    if not children or not isinstance(children[-1], TextNode):
        return False
    text = children[-1].text
    return text.rfind("[") > text.rfind("]")


def _auto_close_above(
    stack: _OpenTags,
    match_index: int,
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None = None,
) -> list[tuple[str, str | None, bool]]:
    """Close the tags above ``match_index``, and return their names and attributes.

    The result is outermost first.
    """
    closed: list[tuple[str, str | None, bool]] = []
    while len(stack) - 1 > match_index:
        closed.append((stack[-1].name, stack[-1].attr, stack[-1].spaced))
        _close_top(stack, root, on_recovery)
    closed.reverse()
    return closed


def _notify_mismatched(
    stack: _OpenTags,
    match_index: int,
    closing_name: str,
    on_recovery: Callable[[RecoveryInfo], None],
) -> None:
    """Report each tag above ``match_index``, which a closing tag is about to end.

    An item is not reported, since it ends where a tag around it closes.
    """
    for i in range(len(stack) - 1, match_index, -1):
        entry = stack[i]
        if stack.item_rule(entry.name) is not None:
            continue
        message = (
            "Unclosed tag"
            if entry.name in stack.raw_tags
            else f"Misnested tag: closed by {stack.closer(closing_name)}"
        )
        on_recovery(RecoveryInfo(entry.name, message, entry.position))


def _handle_close_token(
    token: Token,
    text: str,
    stack: _OpenTags,
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> bool:
    """Close the tag that a CLOSE token ends, and return whether it closed one.

    An orphan closing tag is kept as text and returns ``False``. The closing
    tag of a tag that an earlier closing tag ended and that was not opened
    again is dropped, and returns ``False`` too. It is kept as an orphan
    instead when the text before it ends inside a ``[`` that is not closed,
    since dropping it would join that text and the text after it into a tag.
    """
    match_index = _find_matching_open(stack, token.name)

    if stack.drop_ended(token.name, match_index):
        if not _ends_in_open_bracket(stack.children_or(root)):
            return False
        match_index = None
    if match_index is None:
        if on_recovery is not None:
            on_recovery(RecoveryInfo(token.name, "Orphan closing tag", token.position))
        stack.children_or(root).append(_closing_tag_text(token, text))
        return False

    if on_recovery is not None:
        _notify_mismatched(stack, match_index, token.name, on_recovery)
    closed = _auto_close_above(stack, match_index, root, on_recovery)
    _close_top(stack, root, on_recovery)
    for name, attr, spaced in closed:
        stack.reopen_after(name, attr, token.position, spaced=spaced)
    return True


def _drain_stack(
    stack: _OpenTags,
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None,
    *,
    cut_paragraphs: bool,
) -> None:
    """Close the tags left open, and report each one that the text opened.

    An item is not reported, since the end of the text ends it.

    With ``cut_paragraphs``, an unclosed tag that cannot span paragraphs, such as a
    link, ends at the first blank line in its text or in the text of the
    unclosed tags inside it, and so do those tags. What follows the line
    moves out after the link, so an unclosed link does not take in the rest
    of the text.
    """
    cuts = _paragraph_cuts(stack) if cut_paragraphs else [None] * len(stack)
    moved: deque[list[Node]] = deque()
    while stack:
        entry = stack[-1]
        if (
            on_recovery is not None
            and not entry.reopened
            and stack.item_rule(entry.name) is None
        ):
            on_recovery(RecoveryInfo(entry.name, "Unclosed tag", entry.position))
        cut = cuts[len(stack) - 1]
        if isinstance(cut, _Gap):
            moved.appendleft(_close_at_gap(stack, root, cut, on_recovery))
        else:
            _close_top(stack, root, on_recovery)
        if moved and (not stack or cuts[len(stack) - 1] is None):
            stack.children_or(root).extend(itertools.chain.from_iterable(moved))
            moved.clear()


def _paragraph_cuts(stack: _OpenTags) -> list[_Gap | Literal["inside"] | None]:
    """Mark the open tags that end at a blank line, from the outermost in.

    From an unclosed tag that cannot span paragraphs up to the first tag
    above it whose own text holds a blank line, every tag ends at that line:
    that tag is cut at its gap, and the tags between end with it
    (``"inside"``).
    """
    cuts: list[_Gap | Literal["inside"] | None] = []
    active = False
    for i in range(len(stack)):
        entry = stack[i]
        active = active or stack.ends_at_paragraph(entry)
        if not active:
            cuts.append(None)
        elif entry.gap is not None:
            cuts.append(entry.gap)
            active = False
        else:
            cuts.append("inside")
    return cuts


def _close_at_gap(
    stack: _OpenTags,
    root: list[Node],
    gap: _Gap,
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> list[Node]:
    """Pop the top tag, ending it at its gap, and return what follows the gap.

    ``on_recovery`` hears of an item left with no content.
    """
    entry = stack.pop()
    index, text, start, end = gap.index, gap.text, gap.start, gap.end
    children = entry.children
    before = [*children[:index]]
    if start:
        before.append(TextNode(text.text[:start], text.position))
    after: list[Node] = [TextNode(text.text[start:end], text.position + start)]
    if end < len(text.text):
        after.append(TextNode(text.text[end:], text.position + end))
    after.extend(children[index + 1 :])
    if before or not entry.reopened:
        if on_recovery is not None:
            _check_items(replace(entry, children=before), stack.scopes, on_recovery)
        stack.children_or(root).append(
            TagNode(
                entry.name,
                entry.attr,
                tuple(before),
                position=entry.position,
                spaced=entry.spaced,
            )
        )
    return after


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
        *,
        item: bool = False,
    ) -> TextNode:
        """Record an opening tag past the cap, and return its source as text.

        ``on_recovery`` is called when the nesting first goes past the cap.
        An ``item`` is not recorded, as it needs no closing tag.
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
        if not item:
            self.stack.push(token.name)
        return TextNode(token.source(text), token.position)

    def close_as_text(self, token: Token, text: str) -> TextNode | None:
        """Return a closing tag as text if it matches a recorded opening tag.

        Tags recorded after the match are dropped, as a closing tag closes
        the tags opened inside it.
        """
        if self.stack.close(token.name) is None:
            return None
        return _closing_tag_text(token, text)

    def clear(self) -> None:
        """Forget every recorded tag, as the nesting dropped below the cap."""
        self.stack.clear()
        self.reported = False

    def closing_tags(self, position: int) -> list[TextNode]:
        """Return ``[/name]`` text nodes for the recorded tags, innermost first."""
        return [TextNode(f"[/{name}]", position) for name in reversed(self.stack)]


def _closing_tag_text(token: Token, text: str) -> TextNode:
    """Return a closing tag as the text that the source has."""
    return TextNode(token.source(text), token.position)


def _close_tag(
    token: Token,
    text: str,
    stack: _OpenTags,
    root: list[Node],
    overflow: _Overflow,
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> None:
    """Handle a closing tag, which may close a real tag or a text one."""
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
    """
    if not len(stack) or stack[-1].name != token.name:
        return
    if on_recovery is not None:
        on_recovery(RecoveryInfo(token.name, "Unclosed tag", stack[-1].position))
    _close_top(stack, root, on_recovery)


def _split_trailing_whitespace(
    tokens: list[Token], raw_tags: set[str] | None, self_closing_tags: set[str]
) -> str:
    """Cut the whitespace that ends the text off the last text token.

    The caller puts it back after the tags are closed, so that a closing
    tag added there goes in front of it. The content of a raw tag that is
    never closed keeps it, as the whitespace belongs to the content. The
    whitespace is cut off ``tokens``, which is changed in place, and returned.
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
        tokens[-1] = replace(last, name=kept, end=last.position + len(kept))
    elif trailing:
        tokens.pop()
    return trailing


def _add_text(
    token: Token,
    stack: _OpenTags,
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> None:
    """Add a text token, ending the innermost stray items at a line break in it.

    An item outside its container ends there too. Only a line break that is
    an item's own text ends it, not one in a child tag that is not an item,
    nor one in text that is not the post's own, such as a tag kept as text.
    """
    prose = token.kind is TokenKind.TEXT
    cut = token.name.find("\n") if prose else -1
    if cut == -1 or not _ends_at_line(stack):
        stack.add_text(TextNode(token.name, token.position), root, prose=prose)
        return
    if cut:
        stack.add_text(TextNode(token.name[:cut], token.position), root, prose=True)
    while _ends_at_line(stack):
        _close_top(stack, root, on_recovery)
    stack.add_text(TextNode(token.name[cut:], token.position + cut), root, prose=True)


def _ends_at_line(stack: _OpenTags) -> bool:
    """Tell whether the innermost tag is an item that a line break ends."""
    if not stack:
        return False
    rule = stack.item_rule(stack[-1].name)
    return rule is not None and not stack.inside(rule)


def _open_item(
    token: Token,
    rule: ItemRule,
    stack: _OpenTags,
    root: list[Node],
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> None:
    """End the item that an opening item is a sibling of, and check where it opens.

    The tags left open in the item that ends are closed with it, and are
    not opened again in the new item.
    """
    sibling = stack.sibling(token.name)
    if sibling is not None:
        while len(stack) - 1 > sibling:
            entry = stack[-1]
            if (
                on_recovery is not None
                and not entry.reopened
                and stack.item_rule(entry.name) is None
            ):
                on_recovery(RecoveryInfo(entry.name, "Unclosed tag", entry.position))
            _close_top(stack, root, on_recovery)
        _close_top(stack, root, on_recovery)
    if on_recovery is not None and not rule.line and not stack.inside(rule):
        holders = " or ".join(f"[{name}]" for name in rule.containers)
        on_recovery(RecoveryInfo(token.name, f"Item outside {holders}", token.position))


def _open_tag(
    token: Token,
    text: str,
    stack: _OpenTags,
    root: list[Node],
    overflow: _Overflow,
    on_recovery: Callable[[RecoveryInfo], None] | None,
) -> None:
    """Open a tag that has content, past the cap as text, ending its item sibling."""
    rule = stack.item_rule(token.name)
    if rule is not None:
        _open_item(token, rule, stack, root, on_recovery)
    if len(stack) >= MAX_NESTING_DEPTH:
        stack.children_or(root).append(
            overflow.open_as_text(token, text, on_recovery, item=rule is not None)
        )
    else:
        stack.push(_StackEntry(token.name, token.attr, token.position, token.spaced))


def parse(
    text: str,
    self_closing_tags: set[str] | None = None,
    on_recovery: Callable[[RecoveryInfo], None] | None = None,
    raw_tags: set[str] | None = None,
    *,
    repair: Repair = Repair.NONE,
    known_tags: set[str] | None = None,
    ends: TagEnds | None = None,
    items: Mapping[str, ItemRule] | None = None,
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
    :param ends: Which unclosed tags end at the first blank line in their
        text, such as a link, which blank lines count, which tags are not
        opened again after a misnest, and which are whole when their
        attribute is their text. Tags past the nesting cap that are
        kept as text and left open turn the blank line ends off, so that
        ``fix`` closes them where it always has.
    :param items: The tags that need no closing tag, such as ``*``, and how
        each one ends (see ``ItemRule``). An item that ends is never
        reported, but ``on_recovery`` hears of an item with no content, of
        one outside its container, of the tags left open in one, and of the
        content of a container that sits outside its items.
    :returns: A tuple of top-level AST nodes.
    """
    self_closing_tags = {tag.lower() for tag in self_closing_tags or ()}
    reopens = Repair.REOPEN in repair
    reopen_budget = len(text) + _REOPEN_ALLOWANCE if reopens else 0
    tokens = _tokenize_for_parse(
        text, raw_tags, self_closing_tags, reopen_budget, known_tags, items, ends
    )
    trailing = _split_trailing_whitespace(tokens, raw_tags, self_closing_tags)

    stack = _OpenTags(
        reopen_budget=reopen_budget,
        raw_tags=frozenset(raw_tags or ()),
        ends=ends,
        items=items,
        reopens=reopens,
    )
    root: list[Node] = []
    close_text_tags = Repair.CLOSE_TEXT in repair
    overflow = _Overflow(close_text_tags=close_text_tags)

    for token in tokens:
        match token.kind:
            case TokenKind.TEXT | TokenKind.LITERAL:
                _add_text(token, stack, root, on_recovery)

            case TokenKind.OPEN if token.whole or token.name in self_closing_tags:
                stack.children_or(root).append(
                    TagNode(
                        token.name,
                        token.attr,
                        (),
                        self_closing=True,
                        position=token.position,
                        spaced=token.spaced,
                    )
                )

            case TokenKind.OPEN:
                _open_tag(token, text, stack, root, overflow, on_recovery)

            case TokenKind.CLOSE:
                _close_tag(token, text, stack, root, overflow, on_recovery)

            case TokenKind.END:
                _end_raw_tag(token, stack, root, on_recovery)

    text_closers = overflow.closing_tags(len(text))
    if close_text_tags:
        stack.children_or(root).extend(text_closers)
    _drain_stack(stack, root, on_recovery, cut_paragraphs=not text_closers)
    if trailing:
        root.append(TextNode(trailing, len(text) - len(trailing)))
    return tuple(root)
