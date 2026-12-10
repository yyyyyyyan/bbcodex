"""Post-process Markdown output to normalize block-level spacing."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from bbcodex.escape import encode_url, HTML_BLOCK_RE
from bbcodex.parser import MAX_NESTING_DEPTH
from bbcodex.transform import LIST_MARKER_PATTERN, MIN_FENCE_LENGTH, TAB_WIDTH

_FENCED_RE = re.compile(rf"^(`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}})")
_FENCE_OPENER_RE = re.compile(
    rf"^(?P<lead>(?:(?>{LIST_MARKER_PATTERN}))++|[ ]*+)"
    rf"(?P<fence>`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}})"
)
_LIST_PREFIX_RE = re.compile(rf"^{LIST_MARKER_PATTERN}")
_LIST_MARKER_RE = re.compile(LIST_MARKER_PATTERN)
_BLOCKQUOTE_RE = re.compile(r"^>( |$)")
_QUOTE_LINE_RE = re.compile(rf"^(?P<lead>(?:(?>{LIST_MARKER_PATTERN}))*+[ ]*+)>(?: |$)")
"""A line of a block quote, after the indentation and list markers it starts with."""
_QUOTE_MARKERS_RE = re.compile(rf"(?:(?>{LIST_MARKER_PATTERN}))*+(?:[ ]*+>[ ]?)+")
_LIST_ITEM_RE = re.compile(r"^(?:- |\d+\. )")
_CALLOUT_RE = re.compile(r"\[![A-Za-z]+\]")
"""The type that starts a GitHub alert or an Obsidian callout, on its first line."""
_PAREN_OR_BACKSLASH_RE = re.compile(r"[\\()]")
_TABLE_DELIMITER_RE = re.compile(r"\|(?:[ \t]*:?-+:?[ \t]*\|)+")
_BLOCK_LINE_RE = re.compile(
    r"#{1,6}(?:[ \t]|$)|>|\$\$|`{3,}+(?![^\n]*`)|~~~|\[![A-Za-z]+\]"
    r"|(?:[-*_][ \t]*){3,}$|=+[ \t]*$"
)
"""Content that is no line of a paragraph: a heading, quote, math, fence,
callout type, thematic break or setext underline.

A run of backticks followed by another backtick on its line opens a code
span, not a fence, as a backtick fence's info string holds no backtick.

A table row is told by the table it belongs to, since a line of text may
start with ``|`` too.
"""

# CommonMark allows up to 3 spaces of indentation before a closing fence.
_MAX_FENCE_INDENT = 3

_MAX_CONSECUTIVE_BLANKS = 1

_CONTENT_START_RE = re.compile(rf"(?:(?>{LIST_MARKER_PATTERN}))*+[ ]*+")
"""The indentation and list markers before the content of a line."""
_URL_MARK_RE = re.compile(
    r"[\\`<\[\]]|(?<![A-Za-z])(?:[Hh][Tt][Tt][Pp][Ss]?|[Ff][Tt][Pp])://|www\."
)
"""What the URL guard stops at: an escape, a code span, ``<``, a bracket, or a URL.

A scheme counts only with no letter before it, since GFM reads the letters
before ``://`` as the scheme.
"""
_ASCII_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_ANGLE_RE = re.compile(
    r"<(?:[A-Za-z][A-Za-z0-9+.-]{1,31}:[^\x00-\x20<>]*"
    r"|/?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?|!--.*?--)>"
)
"""An autolink, an HTML tag or an HTML comment, which GFM reads no URL in."""
_RUN_END_RE = re.compile(r"[ \t\n\v\f\r<]")
"""Where GFM stops reading a bare URL."""
_ENTITY_RE = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]*);")
_URL_CUT_RE = re.compile(rf"[\x00-\x20\x7f<>\[\]`|]|{_ENTITY_RE.pattern}")
"""Where a URL that the guard wraps ends at the latest.

These are characters that no URL holds as written, and an entity, which
renderers read differently inside ``<…>``. ``_read_url`` decides on
backslashes.
"""
_URL_BREAK_RE = re.compile(rf"[\\>]|{_ENTITY_RE.pattern}")
"""What GFM would wrongly take into a bare URL's link.

That is a backslash, an entity, and a ``>``, which ends an autolink whose
``<`` is escaped.
"""
_HOST_END_RE = re.compile(r"[^\w.-]")
"""The first character after a domain: one that no host name holds."""
_URL_TRAILING = frozenset("?!.,:*_~'\"")
_URL_ESCAPED = frozenset("!#$%'()*+,-./:;=?@^_~")
"""The characters that a URL holds as written, which Markdown may escape."""
_WWW_BEFORE = frozenset("*_~(")
"""The characters other than a space that GFM links a ``www.`` URL after."""
_MAX_UNDERSCORE_DOTS = 10
"""More dots than this let a domain's last segments hold ``_``, as in cmark-gfm."""


@dataclass(frozen=True, slots=True)
class _Flavor:
    """What the Markdown flavor reads, for spacing out its lines.

    :param tables: Whether the flavor has pipe tables.
    :param autolinks: Whether the flavor links bare URLs, as GFM does.
    :param guard_text: Whether to keep escapes out of every bare URL, with
        ``guard_bare_urls``, which reads the Markdown that escaping wrote.
    :param hard_break: What ends the first of two lines of a paragraph, or
        ``""`` for a blank line between them.
    """

    tables: bool = False
    autolinks: bool = False
    guard_text: bool = False
    hard_break: str = ""


def _is_list_item(line: str) -> bool:
    """Report whether a line starts a Markdown list item."""
    return bool(_LIST_ITEM_RE.match(line))


def _append_blank(result: list[str], blank_count: int) -> int:
    """Count a blank line and append it to ``result`` while the run is short enough."""
    blank_count += 1
    if blank_count <= _MAX_CONSECUTIVE_BLANKS:
        result.append("")
    return blank_count


def _is_closing_fence(line: str, fence_marker: str, base_indent: int = 0) -> bool:
    """Check whether a line closes a fenced code block.

    Per CommonMark, a closing fence must have at most 3 spaces of
    indentation, counted from the column where the opening fence's
    container starts its content, and use the same fence character as the
    opening.

    :param line: The raw line to check.
    :param fence_marker: The opening fence marker string.
    :param base_indent: The column where the content of the list item
        that holds the opening fence starts, or 0 outside a list item.


    :returns: Whether the line closes the fence.
    """
    indent = len(line) - len(line.lstrip()) - base_indent
    if indent > _MAX_FENCE_INDENT:
        return False
    stripped = line.lstrip()
    fence_match = _FENCED_RE.match(stripped)
    return bool(
        fence_match
        and fence_match.group(1).startswith(fence_marker)
        and not stripped[fence_match.end() :].strip()
    )


def _ensure_blank_before(
    line: str,
    result: list[str],
    blank_count: int,
    flavor: _Flavor | None = None,
    *,
    item_column: int = 0,
    table_edge: bool = False,
) -> int:
    """Separate a line from the non-blank line before it.

    Consecutive list items and consecutive blockquote lines stay together,
    unless a numbered item follows a bullet at the same indentation, or the
    reverse: the two lists stay apart. Two lines of one paragraph are
    joined by the flavor's hard break at the end of the first. On a flavor
    that links bare URLs, a bare URL that a backslash break would end is
    wrapped first, so GFM doesn't take the backslash into its link. Any
    other two lines get a blank line between them, and so do two lines of
    a paragraph when the flavor has no hard break.

    :param line: The line to add.
    :param result: The lines so far, of which the last may get the break.
    :param blank_count: How many blank lines end ``result``.
    :param flavor: What the flavor reads, or ``None`` for a blank line.
    :param item_column: The content column of the innermost list item that
        holds the line before, or 0 outside a list.
    :param table_edge: Whether a table ends before the line or starts at
        it, where a blank line is needed.
    :returns: The new blank count.
    """
    if not result or blank_count > 0:
        return blank_count

    stripped = line.lstrip()
    previous = result[-1].lstrip()
    both_list_items = (
        _is_list_item(stripped)
        and _is_list_item(previous)
        and not _starts_another_list(line, result[-1])
    )
    both_blockquotes = bool(
        _BLOCKQUOTE_RE.match(stripped)
        and _BLOCKQUOTE_RE.match(_LIST_PREFIX_RE.sub("", previous))
    )
    if both_list_items or both_blockquotes:
        return blank_count
    if (
        flavor is not None
        and flavor.hard_break
        and not table_edge
        and _continues_paragraph(result[-1], line, item_column)
    ):
        if flavor.autolinks and flavor.hard_break == "\\":
            result[-1] = _guard_url_at_end(result[-1])
        result[-1] += flavor.hard_break
        return blank_count

    return _append_blank(result, blank_count)


def _continues_paragraph(previous: str, line: str, item_column: int) -> bool:
    """Tell whether a line goes on the paragraph of the line before it.

    Both lines hold text that is no block of its own, and the line starts
    no list item. Inside a list item, the line must start at or right of
    the item's content column: a line further left ends the item, and a
    hard break would pull it in. Outside a list, any indent goes on the
    paragraph, as Markdown reads it.
    """
    lead = _CONTENT_START_RE.match(previous)
    text = previous[lead.end() :] if lead else previous
    next_text = line.lstrip(" \t")
    indent = line[: len(line) - len(next_text)]
    return bool(
        text
        and next_text
        and _LIST_PREFIX_RE.match(line) is None
        and _columns(indent) >= item_column
        and not _is_block_line(text)
        and not _is_block_line(next_text)
    )


def _is_block_line(text: str) -> bool:
    """Tell whether the content of a line starts a block other than a paragraph."""
    return bool(_BLOCK_LINE_RE.match(text) or HTML_BLOCK_RE.match(text))


def _starts_table(row: str, following: str) -> bool:
    """Tell whether a line is the header row of a pipe table, above its delimiter."""
    return _LIST_PREFIX_RE.sub("", row.lstrip()).startswith("|") and bool(
        _TABLE_DELIMITER_RE.fullmatch(following.strip())
    )


def _guard_url_at_end(line: str) -> str:
    """Wrap a bare URL that runs to the end of a line, before a backslash goes after it.

    GFM would take the backslash of a hard break into the URL's link. Only
    that URL changes, so Markdown that the input wrote, with escaping off,
    keeps its form.
    """
    if "://" not in line and "www." not in line:
        return line
    tail = max(line.rfind(" "), line.rfind("\t"), line.rfind("<")) + 1
    scan = _InlineScan(line)
    while (start := scan.next_url()) is not None:
        if start < tail:
            continue
        replacement, end = _wrap_url(
            line + "\\",
            start,
            len(line) + 1,
            www=line.startswith("www.", start),
            broken=True,
        )
        if replacement is None or end > len(line):
            return line
        before = "\\" if start and scan.literal_backslash == start - 1 else ""
        return line[:start] + before + replacement + line[end:]
    return line


def _starts_another_list(line: str, previous: str) -> bool:
    """Tell whether a list item line changes between bullets and numbers."""
    indent = len(line) - len(line.lstrip())
    previous_indent = len(previous) - len(previous.lstrip())
    numbered = line.lstrip()[0].isdigit()
    return indent == previous_indent and numbered != previous.lstrip()[0].isdigit()


def _continues_table(
    row: str, result: list[str], blank_count: int, *, in_table: bool
) -> bool:
    """Tell whether a line is the next row of a pipe table, with no blank line first.

    A table starts at a delimiter row right after a line that starts with
    ``|``, inside a list item too, and goes on while its lines start with
    ``|``. A blank line ends it.
    """
    stripped = row.lstrip()
    if blank_count or not result or not stripped.startswith("|"):
        return False
    previous = _LIST_PREFIX_RE.sub("", result[-1].lstrip())
    return previous.startswith("|") and (
        in_table or bool(_TABLE_DELIMITER_RE.fullmatch(stripped))
    )


def _is_code_span(opener: re.Match[str], line: str) -> bool:
    """Report whether a line that starts with backticks opens a code span.

    CommonMark does not let the info string of a backtick fence hold a
    backtick, so such a line starts an inline code span.
    """
    return bool(opener.group("fence")[0] == "`" and "`" in line[opener.end() :])


def _columns(text: str, column: int = 0) -> int:
    """Return the column where text that starts at ``column`` ends.

    A tab moves to the next tab stop.
    """
    for char in text:
        column += TAB_WIDTH - column % TAB_WIDTH if char == "\t" else 1
    return column


def _track_list_items(line: str, columns: list[int]) -> int:
    """Track the list items open at a line, and return the innermost content column.

    A line ends every item whose content starts right of its indentation,
    and each list marker that starts it opens an item whose content starts
    after the marker. ``columns`` holds the open items' content columns,
    outermost first, and is changed in place.
    """
    indent = len(line) - len(line.lstrip(" "))
    while columns and columns[-1] > indent:
        columns.pop()
    position = 0
    column = 0
    while (marker := _LIST_MARKER_RE.match(line, position)) is not None:
        position = marker.end()
        column = _columns(marker.group(), column)
        columns.append(column)
    return columns[-1] if columns else 0


def guard_bare_urls(line: str) -> str:
    r"""Keep backslashes and entities out of the bare URLs that GFM links.

    GFM's autolink extension links a bare ``http://``, ``https://``,
    ``ftp://`` or ``www.`` URL as the Markdown writes it, up to the next
    space or ``<``. A backslash, such as that of the ``\[`` in
    ``\[/url\]``, an entity or a ``>`` in that run would become part of
    the link. A URL whose run holds one is written as an autolink,
    ``<https://…>``, which holds no escapes, and a ``www.`` URL as a link
    to ``http://`` and the URL, as ``_read_url`` reads it. A ``www.`` that
    no valid domain follows gets its dot escaped, so GFM does not link it.
    GFM links no URL in a code span, in ``<…>``, in a link's text or
    destination, or after a letter, and neither does the guard.

    :param line: One line of Markdown, outside code blocks.
    :returns: The line, with each such URL wrapped.
    """
    if "://" not in line and "www." not in line:
        return line
    if "\\" not in line and "&" not in line and ">" not in line:
        return line
    out: list[str] = []
    cursor = 0
    scan = _InlineScan(line)
    run_end = broken_at = -1
    while (start := scan.next_url()) is not None:
        if start >= run_end:
            run = _RUN_END_RE.search(line, start)
            run_end = run.start() if run else len(line)
            broken_at = -1
        if broken_at < start:
            found = _URL_BREAK_RE.search(line, start, run_end)
            broken_at = found.start() if found else run_end
        www = line.startswith("www.", start)
        replacement, end = _wrap_url(
            line, start, run_end, www=www, broken=broken_at < run_end
        )
        if replacement is None:
            scan.index = max(scan.index, end)
            continue
        out.append(line[cursor:start])
        if start and scan.literal_backslash == start - 1:
            out.append("\\")
        out.append(replacement)
        cursor = scan.index = end
    out.append(line[cursor:])
    return "".join(out)


class _InlineScan:
    """Find, left to right, the bare URLs that GFM would link in a line.

    The scan steps over escapes, code spans, ``<…>`` and link
    destinations, and counts the open link brackets, since GFM links no URL
    in a link's text.

    :param line: The line of Markdown.
    """

    def __init__(self, line: str) -> None:
        self.line = line
        self.index = 0
        self.depth = 0
        self.literal_backslash = -1

    def next_url(self) -> int | None:
        """Return where the next bare URL starts, or ``None`` when no other follows."""
        line = self.line
        while (m := _URL_MARK_RE.search(line, self.index)) is not None:
            start, self.index = m.span()
            mark = m.group()
            if mark in ("\\", "`", "<", "[", "]"):
                self._step_over(mark, start)
            elif self.depth == 0 and (mark != "www." or _starts_www_link(line, start)):
                return start
        return None

    def _step_over(self, mark: str, start: int) -> None:
        """Move past the escape, code span, ``<…>`` or bracket at ``start``."""
        line = self.line
        if mark == "\\":
            if self.index < len(line) and line[self.index] in _ASCII_PUNCTUATION:
                self.index += 1
            else:
                self.literal_backslash = start
        elif mark == "`":
            self.index = _code_span_end(line, start)
        elif mark == "<":
            angle = _ANGLE_RE.match(line, start)
            self.index = angle.end() if angle else self.index
        elif mark == "[":
            self.depth += 1
        else:
            self.depth = max(self.depth - 1, 0)
            if line.startswith("(", self.index):
                self.index = _destination_end(line, self.index)


def _starts_www_link(line: str, start: int) -> bool:
    """Tell whether GFM links a ``www.`` URL after the character before it."""
    return not start or line[start - 1].isspace() or line[start - 1] in _WWW_BEFORE


def _wrap_url(
    line: str, start: int, run_end: int, *, www: bool, broken: bool
) -> tuple[str | None, int]:
    """Write the bare URL at ``start`` so that GFM takes no escape into its link.

    :param line: The line.
    :param start: Where the URL starts.
    :param run_end: Where GFM stops reading the URL.
    :param www: Whether the URL starts with ``www.``.
    :param broken: Whether the run from ``start`` to ``run_end`` holds a
        character of ``_URL_BREAK_RE``.
    :returns: What replaces the line from ``start``, and where the
        replaced part ends. With ``None``, the line stays as it is up to
        that point.
    """
    if not broken:
        return None, _trim_url(line, start, run_end)
    url, end = _read_url(line, start, run_end, www=www)
    if end is None:
        if www:
            return "www\\", start + len("www")
        return None, start + 1
    if www:
        return f"[{line[start:end]}]({encode_url('http://' + url)})", end
    return f"<{url}>", end


def _guard_line(row: str) -> str:
    """Guard the bare URLs of a line, unless it opens an HTML block."""
    lead = _CONTENT_START_RE.match(row)
    if lead is not None and HTML_BLOCK_RE.match(row, lead.end()):
        return row
    return guard_bare_urls(row)


def _code_span_end(line: str, start: int) -> int:
    """Find where a code span that starts at a backtick run ends.

    :param line: The line.
    :param start: Where the opening backtick run starts.
    :returns: The end of the closing run of as many backticks, or of the
        opening run when no such run follows, as CommonMark reads it.
    """
    end = start
    while end < len(line) and line[end] == "`":
        end += 1
    ticks = end - start
    search = end
    while (close := line.find("`" * ticks, search)) != -1:
        after = close + ticks
        if (close == 0 or line[close - 1] != "`") and (
            after == len(line) or line[after] != "`"
        ):
            return after
        while after < len(line) and line[after] == "`":
            after += 1
        search = after
    return end


def _destination_end(line: str, start: int) -> int:
    """Find the end of a link destination that starts at ``(``.

    Its parentheses are balanced, as CommonMark reads them.
    """
    depth = 0
    index = start
    while (found := _PAREN_OR_BACKSLASH_RE.search(line, index)) is not None:
        index = found.start()
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char == "(":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return len(line)


def _read_url(
    line: str, start: int, run_end: int, *, www: bool
) -> tuple[str, int | None]:
    r"""Read the URL that a bare URL in Markdown means, as GFM would link it.

    An escaped character that a URL holds, such as the ``~`` of ``\~``,
    is read without its backslash. The URL ends before an escaped
    character that no URL holds as written, a backslash that escapes
    nothing, and the characters of ``_URL_CUT_RE``. Then the trailing
    punctuation that GFM leaves out of a link is dropped.

    :param line: The line.
    :param start: Where ``http://``, ``https://``, ``ftp://`` or ``www.``
        starts.
    :param run_end: Where GFM stops reading the URL.
    :param www: Whether the URL starts with ``www.``.
    :returns: The URL, and where it ends in the line, or ``None`` for the
        end when the URL holds no valid domain.
    """
    domain = start if www else line.index("://", start) + len("://")
    if domain >= run_end or not (www or _is_host_char(line[domain])):
        return "", None
    host = _HOST_END_RE.search(line, domain + 1, run_end)
    host_end = host.start() + 1 if host else run_end
    if not _valid_domain(line[domain:host_end], short=not www):
        return "", None
    chars: list[str] = []
    ends: list[int] = []
    index = start
    while index < run_end:
        char = line[index]
        if char == "\\":
            if index + 1 >= run_end or line[index + 1] not in _URL_ESCAPED:
                break
            char = line[index + 1]
            index += 1
        elif _URL_CUT_RE.match(line, index):
            break
        chars.append(char)
        index += 1
        ends.append(index)
    url = "".join(chars)
    domain -= start
    size = _trim_url(url, 0, len(url))
    if size <= (domain + len("www.") if www else domain):
        return url, None
    return url[:size], ends[size - 1]


def _valid_domain(domain: str, *, short: bool) -> bool:
    """Tell whether GFM reads a valid domain at the start of the text.

    The domain's last two segments hold no ``_``, and a ``www.`` domain
    has a dot, as cmark-gfm's ``check_domain`` reads them.
    """
    dots = underscores = last_underscores = 0
    index = 1
    while index < len(domain) - 1:
        char = domain[index]
        if char == "_":
            underscores += 1
        elif char == ".":
            last_underscores, underscores = underscores, 0
            dots += 1
        elif char != "-" and not _is_host_char(char):
            break
        index += 1
    if (last_underscores or underscores) and dots <= _MAX_UNDERSCORE_DOTS:
        return False
    return short or dots > 0


def _trim_url(line: str, start: int, end: int) -> int:
    """Drop the end of a URL that GFM leaves out of its autolink.

    That is trailing ``?!.,:*_~'"``, a ``)`` that no ``(`` opens, and an
    entity such as ``&amp;``.
    """
    opened = line.count("(", start, end)
    closed = line.count(")", start, end)
    while end > start:
        char = line[end - 1]
        if char == ")":
            if closed <= opened:
                break
            closed -= 1
            end -= 1
        elif char in _URL_TRAILING:
            end -= 1
        elif char == ";":
            index = end - 2
            while index > start and line[index].isascii() and line[index].isalpha():
                index -= 1
            end = index if index < end - 2 and line[index] == "&" else end - 1
        else:
            break
    return end


def _is_host_char(char: str) -> bool:
    """Tell whether a character can be part of a host name, as GFM reads one."""
    if char.isascii():
        return char.isalnum()
    return unicodedata.category(char)[0] not in "CPSZ"


def _process_line(
    line: str,
    result: list[str],
    blank_count: int,
    columns: list[int],
    flavor: _Flavor,
    *,
    table_edge: bool,
) -> tuple[int, str, int]:
    """Add one line outside a fence to ``result`` with the spacing it needs.

    Return the new blank count, the marker of the fence that the line opens
    (empty when it opens none), and the column where that fence's container
    starts its content. ``columns`` holds the content columns of the open
    list items, as ``_track_list_items`` keeps them, ``flavor`` says how
    two lines of a paragraph are joined, and ``table_edge`` whether a table
    ends before the line or starts at it.
    """
    if not line:
        return _append_blank(result, blank_count), "", 0
    item_column = columns[-1] if columns else 0
    column = _track_list_items(line, columns)
    opener = _FENCE_OPENER_RE.match(line)
    if opener and not _is_code_span(opener, line):
        lead = opener.group("lead")
        if lead.strip():
            blank_count = _ensure_blank_before(line, result, blank_count)
        elif result and blank_count == 0:
            blank_count = _append_blank(result, blank_count)
        result.append(line)
        return 0, str(opener.group("fence")), column

    blank_count = _ensure_blank_before(
        line,
        result,
        blank_count,
        flavor,
        item_column=item_column,
        table_edge=table_edge,
    )
    result.append(line)

    return 0, "", 0


def _outdent_block_opener(line: str, columns: list[int]) -> str:
    """Cut the spaces that would turn a code fence or a quote into indented code.

    A block may start at most three spaces right of the content of the list
    item around it, or of the line start outside a list. With four, a code
    fence, or a quote or list item that opens with one, is indented code,
    or text of the paragraph above, and the code under it is read as
    Markdown. However the spaces got there, from the input, a template or
    the indent of a container, such a line gets the item's indent instead.
    Escaped text never starts with a fence or ``>``, so only a block that a
    template wrote is moved.

    :param line: A line outside a code fence.
    :param columns: The content columns of the open list items, as
        ``_track_list_items`` keeps them before the line.
    :returns: The line, with no more than three spaces before its block.
    """
    spaces = len(line) - len(line.lstrip(" "))
    if spaces <= _MAX_FENCE_INDENT:
        return line
    rest = line[spaces:]
    quote = _QUOTE_MARKERS_RE.match(rest)
    inner = rest[quote.end() :] if quote is not None else rest
    fence = _FENCE_OPENER_RE.match(inner)
    if fence is None or _is_code_span(fence, inner):
        return line
    parent = max((column for column in columns if column <= spaces), default=0)
    if spaces - parent <= _MAX_FENCE_INDENT:
        return line
    return " " * parent + rest


def _match_quote(line: str) -> re.Match[str] | None:
    """Match the start of a block quote line, ignoring the spaces that end it.

    A ``>`` followed by nothing but spaces or tabs is a quote line with no
    content.
    """
    return _QUOTE_LINE_RE.match(line.rstrip())


def _quote_run(
    lines: list[str],
    start: int,
    first: re.Match[str],
    *,
    flavor: _Flavor,
    depth: int,
) -> tuple[list[str], int]:
    """Space out the lines of one block quote as the lines outside it.

    The quote starts at ``lines[start]``, which ``first`` matched, after its
    lead: the indentation, and the list markers that put the quote in an
    item. Its later lines start in the same column, after spaces only, and
    a line without that, or an empty line, ends the quote. Columns count a
    tab up to the next tab stop. Its content, without the ``>``, is spaced
    out as the lines outside it are, so a blank line between two of its
    lines becomes a ``>`` line. The quote always holds its first line, so
    the caller moves on.

    :param lines: The lines that hold the quote.
    :param start: The index of the quote's first line.
    :param first: The match of ``_match_quote`` on the first line.
    :param flavor: What the flavor reads.
    :param depth: How many quotes hold this one.
    :returns: The quote's lines, and the index of the line after it.
    """
    lead = str(first.group("lead"))
    width = _columns(lead)
    content = [lines[start][first.end() :]]
    end = start + 1
    while end < len(lines):
        line = lines[end]
        quote = _match_quote(line)
        if quote is None:
            break
        indent = quote.group("lead")
        if indent.strip() or _columns(indent) != width:
            break
        content.append(line[quote.end() :])
        end += 1
    spaced = _space_lines(content, flavor=flavor, depth=depth + 1) or [""]
    indent = " " * width
    quoted = [
        (lead if number == 0 else indent) + ("> " + line if line else ">")
        for number, line in enumerate(spaced)
    ]
    return quoted, end


def _space_lines(lines: list[str], *, flavor: _Flavor, depth: int) -> list[str]:
    """Space out lines as ``normalize_block_spacing`` describes.

    A quote nested deeper than ``MAX_NESTING_DEPTH`` keeps its lines as
    they are. The parser builds no deeper tags, so only text that is not
    escaped can nest further, and spacing it out at every level would take
    time that grows with its depth times its length.

    :param lines: The lines to space out.
    :param flavor: What the flavor reads.
    :param depth: How many quotes hold the lines.
    :returns: The spaced lines, with no blank line at the end.
    """
    result = _space_blocks(lines, flavor=flavor, depth=depth)
    while result and result[-1] == "":
        result.pop()
    if (
        depth
        and len(lines) > 1
        and lines[1].strip()
        and _CALLOUT_RE.match(lines[0])
        and result[1:2] == [""]
    ):
        del result[1]
    return result


def _space_blocks(lines: list[str], *, flavor: _Flavor, depth: int) -> list[str]:
    """Space out lines as ``_space_lines`` does, before its last touches.

    ``_space_lines`` drops the blank lines at the end, and the blank line
    between the type line of a quoted GitHub alert or Obsidian callout and
    the content right under it, where GitHub and Obsidian read the content
    from.

    :param lines: The lines to space out.
    :param flavor: What the flavor reads.
    :param depth: How many quotes hold the lines.
    :returns: The spaced lines.
    """
    lines = list(lines)
    result: list[str] = []
    fence_marker = ""
    fence_indent = 0
    blank_count = 0
    in_table = False
    was_table = False
    columns: list[int] = []

    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if fence_marker:
            blank_count = 0
            was_table = False
            result.append(line)
            if _is_closing_fence(line, fence_marker, fence_indent):
                fence_marker = ""
                following = lines[index : index + 1]
                if fence_indent and following and _is_list_item(following[0].lstrip()):
                    blank_count = _MAX_CONSECUTIVE_BLANKS
                else:
                    blank_count = _append_blank(result, blank_count)
            continue

        row = _outdent_block_opener(line.rstrip(), columns)
        if len(row) != len(line.rstrip()):
            lines[index - 1] = row
        quote = _match_quote(row)
        if flavor.guard_text and not (quote and depth < MAX_NESTING_DEPTH):
            row = _guard_line(row)
        in_table = flavor.tables and _continues_table(
            row, result, blank_count, in_table=in_table
        )
        if in_table:
            result.append(row)
            was_table = True
            continue
        table_edge = was_table or (
            flavor.tables and index < len(lines) and _starts_table(row, lines[index])
        )
        was_table = False
        if quote and depth < MAX_NESTING_DEPTH:
            quoted, index = _quote_run(
                lines, index - 1, quote, flavor=flavor, depth=depth
            )
            _track_list_items(quoted[0], columns)
            _ensure_blank_before(quoted[0], result, blank_count)
            result.extend(quoted)
            blank_count = 0
            continue
        blank_count, fence_marker, fence_indent = _process_line(
            row, result, blank_count, columns, flavor, table_edge=table_edge
        )
    return result


def normalize_block_spacing(
    text: str,
    *,
    trailing_newline: bool = False,
    tables: bool = False,
    autolinks: bool = False,
    escaped: bool = True,
    hard_break: str = "",
) -> str:
    r"""Normalize blank lines around block-level Markdown elements.

    Keep every single newline as a line break, which Markdown would join
    with the next line. Two lines of a paragraph are joined by
    ``hard_break``, a Markdown hard break, at the end of the first. Any
    other two non-blank lines, and every two lines when ``hard_break`` is
    empty, get a blank line between them. Consecutive list items and
    consecutive blockquote lines are kept together, and the lines inside a
    block quote are spaced out by the same rules. Strip trailing
    whitespace from lines outside fenced code blocks. Collapse runs of
    multiple consecutive blank lines to one. Give a code fence or a quote
    at most three spaces past the list item around it, so it never becomes
    indented code that leaves the code under it as Markdown. With ``autolinks`` and
    ``escaped``, keep escapes out of the bare URLs that GFM links, with
    ``guard_bare_urls``, on every line outside a code block or an HTML
    block. With ``autolinks`` alone, only a bare URL that a backslash break
    would end is wrapped.

    :param text: The raw Markdown text.
    :param trailing_newline: Whether to preserve a trailing newline.
    :param tables: Whether the flavor has pipe tables, whose rows stay
        together from the header row on.
    :param autolinks: Whether the flavor links bare URLs, as GFM does.
    :param escaped: Whether the text was escaped, so that every bare URL
        can be guarded.
    :param hard_break: What ends the first of two lines of a paragraph:
        ``\`` or two spaces.
    :returns: The normalized Markdown text.
    """
    flavor = _Flavor(
        tables=tables,
        autolinks=autolinks,
        guard_text=autolinks and escaped,
        hard_break=hard_break,
    )
    result = _space_lines(text.split("\n"), flavor=flavor, depth=0)
    if not result:
        return ""

    output = "\n".join(result)

    if trailing_newline:
        output += "\n"

    return output
