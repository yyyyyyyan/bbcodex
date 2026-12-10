"""Escape plain text, and encode the values that templates put into URLs and HTML."""

from __future__ import annotations

import bisect
import html
import re
import sys
import unicodedata
from typing import get_args, Literal, TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:
    from collections.abc import Callable

PlaceholderFilter = Literal["url", "image", "query", "html", "raw", "codepoint"]
PLACEHOLDER_FILTERS = frozenset(get_args(PlaceholderFilter))
GROUP_FILTERS = frozenset({"url", "query"})
URL_FILTERS = frozenset({"url", "image"})

_HEX_CODE_POINT_RE = re.compile(r"[0-9A-Fa-f]{1,6}")
_BIDI_CONTROLS = frozenset(
    {0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)}
)
"""The code points that change the direction of the text around them."""
_SURROGATES = range(0xD800, 0xE000)
_LONGEST_REFERENCE = len("&#x10FFFF;")

Syntax = Literal[
    "autolinks",
    "strikethrough",
    "tables",
    "math",
    "superscript",
    "reddit_spoiler",
    "highlight",
    "obsidian_comments",
    "obsidian_tags",
    "obsidian_block_ids",
]
SYNTAX_EXTENSIONS = frozenset(get_args(Syntax))
"""Flavor extensions a preset can name in ``syntax``, each with an escaping rule."""

UNSAFE_SCHEMES = ("javascript:", "vbscript:", "data:")
SAFE_IMAGE_TYPES = ("png", "jpeg", "gif", "webp")

PROTECT_OPEN = "\ufdd0"
PROTECT_CLOSE = "\ufdd1"
TEXT_OPEN = "\ufdd2"
TEXT_CLOSE = "\ufdd3"
VERBATIM_OPEN = "\ufdd4"
VERBATIM_CLOSE = "\ufdd5"
SPAN_MARKS = TEXT_OPEN + TEXT_CLOSE + VERBATIM_OPEN + VERBATIM_CLOSE
"""Markers around the text of the input: still to escape, or kept as written."""
MARKERS = PROTECT_OPEN + PROTECT_CLOSE + SPAN_MARKS
"""Unicode noncharacters that mark generated Markdown and plain text in a render.

Noncharacters are never valid in interchanged text, so ``convert`` removes
them from its input, and no input can forge a mark.
"""
EDGE_WHITESPACE = " \t\u00a0"
"""Whitespace that keeps an inline delimiter such as ``**`` from opening or closing."""

_ASCII_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_PROTECT_SPLIT_RE = re.compile(f"([{PROTECT_OPEN}{PROTECT_CLOSE}])")
_TEXT_SPAN_RE = re.compile(f"{TEXT_OPEN}([^{SPAN_MARKS}\n]*){TEXT_CLOSE}")
_VERBATIM_SPAN_RE = re.compile(f"{VERBATIM_OPEN}([^{SPAN_MARKS}\n]*){VERBATIM_CLOSE}")
_MARKED_SPACES_ONLY_RE = re.compile(f"{TEXT_OPEN}[ \t]*{TEXT_CLOSE}")
_RAW_START_RE = re.compile(f"[ \t>]*{VERBATIM_OPEN}")
_SPAN_SPLIT_RE = re.compile(
    f"([{TEXT_OPEN}{VERBATIM_OPEN}][^{SPAN_MARKS}\n]*[{TEXT_CLOSE}{VERBATIM_CLOSE}])"
)
_SPAN_PIECE_RE = re.compile(
    f"[{TEXT_OPEN}{VERBATIM_OPEN}][^{SPAN_MARKS}\n]*[{TEXT_CLOSE}{VERBATIM_CLOSE}]|[^{SPAN_MARKS}]+"
)
_ANY_SPAN_RE = re.compile(
    f"[{TEXT_OPEN}{VERBATIM_OPEN}]([^{SPAN_MARKS}\n]*)[{TEXT_CLOSE}{VERBATIM_CLOSE}]"
)
_CONTAINER_PREFIX_RE = re.compile(
    r"(?:[ \t]*(?:>|[-+*](?=[ \t])|\d{1,9}[.)](?=[ \t])))*[ \t]*"
)
_DELIMITER_ROW_RE = re.compile(
    r"\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*"
)
_BLOCK_ID_RE = re.compile(r"\^[A-Za-z0-9-]+[ \t]*$")
_TAG_START_RE = re.compile(r"#(?=[\w/-]*(?:[^\W\d]|[/-]))")
_MATH_BREAKS_RE = re.compile(r"\$(?=\$)|<(?! )|\](?=\()")
_LINE_BREAK_RE = re.compile(r"[ \t]*\n\s*")
_HTML_GROWTH = {"&": 4, "<": 3, ">": 3}
"""Characters that HTML escaping adds for ``&``, ``<`` and ``>``."""
_FLAVOR_RULES: dict[
    str, tuple[tuple[str, Callable[[str, int, str, str], bool]], ...]
] = {
    "~": (("strikethrough", lambda _l, _i, b, a: not (b.isspace() and a.isspace())),),
    "$": (("math", lambda _l, _i, _b, _a: True),),
    "^": (
        ("superscript", lambda _l, _i, _b, _a: True),
        (
            "obsidian_block_ids",
            lambda line, i, b, _a: (
                (not b or b.isspace()) and bool(_BLOCK_ID_RE.match(line, i))
            ),
        ),
    ),
    ">": (("reddit_spoiler", lambda _l, _i, _b, a: a == "!"),),
    "=": (("highlight", lambda _l, _i, _b, a: a == "="),),
    "%": (("obsidian_comments", lambda _l, _i, _b, a: a == "%"),),
    "#": (
        (
            "obsidian_tags",
            lambda line, i, b, _a: (
                (not b or b.isspace()) and bool(_TAG_START_RE.match(line, i))
            ),
        ),
    ),
}
"""Each flavor extension's rule: the characters it escapes, and where."""
_QUOTE_PREFIX_RE = re.compile(r"(?:[ ]{0,3}>[ ]?)*")
_HTML_TAG_LINE_RE = re.compile(
    r"[ ]{0,3}(?:<[A-Za-z][A-Za-z0-9-]*"
    r"(?:\s+[A-Za-z_:][\w.:-]*(?:\s*=\s*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)*"
    r"\s*/?>|</[A-Za-z][A-Za-z0-9-]*\s*>)\s*"
)
"""A line of one complete open or closing tag, which can open an HTML block."""
HTML_BLOCK_RE = re.compile(
    r"[ ]{0,3}<(?:/?(?:address|article|aside|base|basefont|blockquote|body"
    r"|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset"
    r"|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html"
    r"|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup"
    r"|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead"
    r"|title|tr|track|ul)(?:[\s/>]|$)|(?:pre|script|style|textarea)(?:[\s>]|$))",
    re.IGNORECASE,
)
"""The start of a line that opens an HTML block, where Markdown is not read."""
_ESCAPABLE = "\\`[]*_<&" + "".join(_FLAVOR_RULES)
"""Every character that escaping can change, by a CommonMark or a flavor rule."""
_SPECIAL_RE = re.compile(f"[{re.escape(_ESCAPABLE)}]")
_SPAN_SPECIAL_RE = re.compile(
    f"{TEXT_OPEN}[^{SPAN_MARKS}\\n]*[{re.escape(_ESCAPABLE)}|!]"
)
_URL_CHECK_LENGTH = 32
"""Visible characters that ``is_unsafe_url`` reads, more than its longest prefix."""
_URL_UNSAFE_RE = re.compile(r"[\x00-\x20\x7f<>()\\\"']")
_QUERY_ASCII = {
    chr(code): f"%{code:02X}"
    for code in range(128)
    if not (chr(code).isalnum() or chr(code) in "-._~")
}
"""Maps each ASCII character that a query component encodes to its escape."""
_SAFE_IMAGE_DATA_RE = re.compile(rf"data:image/(?:{'|'.join(SAFE_IMAGE_TYPES)})[;,]")
_INVISIBLE_CATEGORIES = frozenset({"Cc", "Cf", "Zs", "Zl", "Zp"})
_ENTITY_RE = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]*);")
_MAX_BLOCK_INDENT = 3
_ALWAYS_ESCAPED = frozenset("`[]*")
"""Characters that open or close inline syntax wherever they are."""
_CONTEXT_RE = re.compile(
    f"[{re.escape(''.join(c for c in _ESCAPABLE if c not in _ALWAYS_ESCAPED))}]"
)
"""The characters that escaping decides on by their neighbours."""
_LINE_START_BLANKS = " \t" + MARKERS
_OTHER_BLOCK_STARTS = frozenset("-+0123456789")
"""The first characters of block markers that ``_SPECIAL_RE`` does not find."""
_CONTAINER_STARTS = _OTHER_BLOCK_STARTS | {">", "*"}
"""The first characters of a quote or list marker."""
_BLOCK_STARTS = tuple(
    re.compile(pattern)
    for pattern in (
        r"(?P<marker>#)#{0,5}(?:[ \t]|$)",
        r"(?P<marker>>)",
        r"(?P<marker>[-+*])(?:[ \t]|$)",
        r"\d{1,9}(?P<marker>[.)])(?:[ \t]|$)",
        r"(?P<marker>[-=_*])(?:[ \t]*(?P=marker))*[ \t]*$",
        r"(?P<marker>~)~~",
    )
)


def encode(
    value: str,
    how: str | None,
    *,
    line_start: bool,
    syntax: frozenset[str] = frozenset(),
) -> str:
    """Encode a one-line value for the place that ``how`` names.

    :param value: The value, on one line.
    :param how: A filter from ``PLACEHOLDER_FILTERS``, or ``None`` for
        Markdown text.
    :param line_start: Whether the value starts a line of the output.
    :param syntax: The flavor extensions that Markdown text must not form.
    :returns: The encoded value.
    """
    if how is None:
        return escape_markdown(value, line_start=line_start, syntax=syntax)
    if how == "raw":
        return value
    if how == "html":
        return html.escape(value, quote=True)
    if how == "query":
        return encode_query(value)
    if how == "codepoint":
        return encode_code_point(value, line_start=line_start, syntax=syntax)
    return encode_url(value)


def encode_code_point(
    value: str, *, line_start: bool, syntax: frozenset[str] = frozenset()
) -> str:
    """Write a hexadecimal code point as a numeric character reference.

    A value of one to six hexadecimal digits that names a Unicode scalar
    value other than U+0000 becomes ``&#xHHHH;``, which Markdown shows as
    the character. One that names a control of the text's direction, such
    as U+202E, becomes nothing: it is invisible, and text that hides it can
    look different from what it holds. Any other value is Markdown text.

    :param value: The value, on one line.
    :param line_start: Whether the value starts a line of the output.
    :param syntax: The flavor extensions that Markdown text must not form.
    :returns: The reference, nothing, or the value escaped as text.
    """
    if _HEX_CODE_POINT_RE.fullmatch(value) is not None:
        point = int(value, 16)
        if point in _BIDI_CONTROLS:
            return ""
        if 0 < point <= sys.maxunicode and point not in _SURROGATES:
            return f"&#x{point:X};"
    return escape_markdown(value, line_start=line_start, syntax=syntax)


def escape_entity_ampersands(value: str) -> str:
    """Write each ``&`` that starts an entity reference as ``&amp;``.

    A Markdown link destination, like an HTML attribute, decodes entity
    references, so ``?a=1&amp;b=2`` there links to ``?a=1&b=2``. With the
    ``&`` written as ``&amp;``, the destination keeps the URL as written.
    An autolink and code decode none, so a URL there is left as it is.

    :param value: An encoded URL.
    :returns: The URL with the ``&`` of each entity reference escaped.
    """
    return _ENTITY_RE.sub(lambda m: f"&amp;{m.group()[1:]}", value)


def encoded_length(value: str, how: str | None) -> int:
    """Bound the length of ``encode(value, how, …)`` without building it.

    :param value: The value, on one line.
    :param how: A filter from ``PLACEHOLDER_FILTERS``, or ``None`` for
        Markdown text.
    :returns: At least the length of the encoded value, at either line
        position. A ``query`` value is bounded by its length alone, three
        times for ASCII text and twelve times otherwise, so that no pass
        reads the value.
    """
    if how == "raw":
        return len(value)
    if how == "codepoint":
        return max(_LONGEST_REFERENCE, encoded_length(value, None))
    if how == "query":
        return len(value) * (3 if value.isascii() else 12)
    if how == "html":
        grown = {"&": 4, "<": 3, ">": 3, '"': 5, "'": 5}
    elif how is None:
        grown = dict.fromkeys(_ESCAPABLE, 1) | {"&": 4, "<": 3}
    else:
        unsafe = sum(1 for _ in _URL_UNSAFE_RE.finditer(value))
        return len(value) + 2 * unsafe + 4 * value.count("&")
    extra = sum(growth * value.count(char) for char, growth in grown.items())
    return len(value) + extra + (how is None)


def encode_url(value: str) -> str:
    r"""Percent-encode the characters that would end a link destination or attribute.

    :param value: The URL.
    :returns: The URL with spaces, control characters, ``<``, ``>``,
        ``(``, ``)``, ``\``, ``"`` and ``'`` percent-encoded.
    """
    return _URL_UNSAFE_RE.sub(lambda m: f"%{ord(m.group()):02X}", value)


def encode_query(value: str) -> str:
    """Percent-encode a value for one component of a URL's query string.

    Every character but a letter, a digit, ``-``, ``.``, ``_`` and ``~`` is
    encoded, as UTF-8, so a ``&``, ``#``, ``+``, ``=`` or ``/`` in the value
    can't end the component or start another one.

    :param value: The text of the component, such as a name to search for.
    :returns: The value, percent-encoded.
    """
    if not value.isascii():
        return quote(value, safe="", errors="replace")
    present = set(value) & _QUERY_ASCII.keys()
    if "%" in present:
        value = value.replace("%", "%25")
        present.discard("%")
    for char in present:
        value = value.replace(char, _QUERY_ASCII[char])
    return value


def is_unsafe_url(value: str, *, image: bool) -> bool:
    """Tell whether a URL uses a scheme that can run code or embed a document.

    The check reads the URL as a Markdown renderer and a browser do: it
    decodes HTML entities, ignores case, and drops every whitespace,
    control and format character, Unicode ones included. Renderers strip
    Unicode spaces from the ends of a link target, and browsers remove
    tabs and line breaks anywhere in it.
    Only the first ``_URL_CHECK_LENGTH`` visible characters are read, which
    hold every prefix that the check compares.

    :param value: The URL.
    :param image: Whether the URL is an image source, where a raster
        ``data:image/`` URL is allowed.
    :returns: ``True`` for a ``javascript:``, ``vbscript:`` or ``data:``
        URL, other than a PNG, JPEG, GIF or WebP ``data:`` URL in an image.
    """
    visible: list[str] = []
    for char in html.unescape(value):
        if unicodedata.category(char) not in _INVISIBLE_CATEGORIES:
            visible.append(char)
            if len(visible) == _URL_CHECK_LENGTH:
                break
    url = "".join(visible).lower()
    if image and _SAFE_IMAGE_DATA_RE.match(url):
        return False
    return url.startswith(UNSAFE_SCHEMES)


def encode_regex_url(value: str) -> str:
    """Percent-encode a regex group for a URL, making an unsafe one inert.

    Regex output has no tag whose link could be dropped, so an unsafe URL
    gets its ``:`` and ``&`` percent-encoded instead. A browser then reads
    it as a relative path, and no entity can bring the ``:`` back.

    :param value: The captured group.
    :returns: The group, percent-encoded like ``encode_url``.
    """
    encoded = encode_url(value)
    if is_unsafe_url(value, image=False):
        return encoded.replace("&", "%26").replace(":", "%3A")
    return encoded


_ALWAYS_ESCAPES = tuple((char, "\\" + char) for char in sorted(_ALWAYS_ESCAPED))
"""Each character that is escaped wherever it is, with its escape."""


def _escape_always(text: str) -> str:
    """Put a backslash before each character that is escaped wherever it is."""
    if not text:
        return text
    for char, escaped in _ALWAYS_ESCAPES:
        if char in text:
            text = text.replace(char, escaped)
    return text


def escape_markdown(
    value: str, *, line_start: bool, syntax: frozenset[str] = frozenset()
) -> str:
    r"""Escape a one-line value so that Markdown shows it as written.

    A character gets a backslash, or ``<`` and ``&`` an entity, only
    where CommonMark or a flavor extension in ``syntax`` could read it as
    syntax. Constructs that only open a block, such as ``#`` or ``1.``,
    are escaped only at line start. The template text after the value is
    unknown, so a ``\``, ``*``, ``_``, ``<`` or ``!`` at its end is escaped:
    a ``!`` and a link's ``[`` after it would make an image.

    :param value: The value, on one line.
    :param line_start: Whether the value starts a line of the output.
    :param syntax: The flavor extensions that the value must not form.
    :returns: The escaped value.
    """
    marker: int | None = None
    if line_start:
        value, marker = _block_marker(value)
    positions = [m.start() for m in _CONTEXT_RE.finditer(value)]
    if marker is not None and marker not in positions:
        bisect.insort(positions, marker)
    final_bang = len(value) - 1 if value.endswith("!") else None
    if final_bang is not None and final_bang not in positions:
        positions.append(final_bang)
    out: list[str] = []
    cursor = 0
    for index in positions:
        out.append(_escape_always(value[cursor:index]))
        out.append(
            "\\" + value[index]
            if index in (marker, final_bang)
            else _escape_char(value, index, syntax)
        )
        cursor = index + 1
    out.append(_escape_always(value[cursor:]))
    return "".join(out)


def protect(literal: str) -> str:
    """Mark Markdown that a regex tag wrote, so that it is not escaped."""
    return f"{PROTECT_OPEN}{literal}{PROTECT_CLOSE}" if literal else ""


_GAZELLE_ENTITY_RE = re.compile(r"&(?:[A-Za-z]{0,4}\w{2,3}|#[0-9]{2,5});")
_URL_SYNTAX_RE = re.compile("[\\[\\]\ue000-\uf8ff]")
_LINE_BREAKS = frozenset("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")
"""The characters that ``str.splitlines`` ends a line at."""


def decode_html_entities(text: str, *, protected: bool = False) -> str:
    """Decode the HTML entities that a Gazelle site shows as characters.

    Gazelle keeps a named entity of 2 to 7 characters and a decimal one of
    2 to 5 digits, both with their semicolon, and escapes every other ``&``,
    so the browser shows only those as characters. A hex entity, an entity
    without its semicolon and a bare ``&`` stay as written, as the site
    shows them. Each entity decodes as ``html.unescape`` decodes it, which
    drops a noncharacter such as U+FDD0, so decoding never makes one of the
    marks that bbcodex puts in text. An entity for a line break decodes to a
    space, as a browser shows it, so it never adds a line to the Markdown.

    Text marked with ``protect`` is left as it is: a regex tag wrote it as
    Markdown, which is not escaped, so an entity there must stay one.

    :param text: Text from a site that stores it HTML-escaped once.
    :param protected: Whether the text starts inside a protected span, as
        when a BBCode tag in a regex tag's output split the span.
    :returns: The text with those entities decoded, marks kept.
    """
    if "&" not in text:
        return text
    if PROTECT_OPEN not in text and PROTECT_CLOSE not in text:
        return text if protected else _GAZELLE_ENTITY_RE.sub(_decoded_entity, text)
    pieces: list[str] = []
    for piece in map(str, _PROTECT_SPLIT_RE.split(text)):
        if piece in (PROTECT_OPEN, PROTECT_CLOSE):
            protected = piece == PROTECT_OPEN
            pieces.append(piece)
        elif protected:
            pieces.append(piece)
        else:
            pieces.append(_GAZELLE_ENTITY_RE.sub(_decoded_entity, piece))
    return "".join(pieces)


def _decoded_entity(entity: re.Match[str]) -> str:
    """Return what an entity shows as, with a line break shown as a space."""
    decoded = html.unescape(entity.group())
    return " " if _LINE_BREAKS.intersection(decoded) else decoded


def decode_url_entities(text: str) -> str:
    """Decode the entities of a URL, as ``decode_html_entities`` does, for a URL.

    A decoded character that bbcodex could read as its own syntax, a
    square bracket or a private-use character such as U+E000, is
    percent-encoded, as a browser sends it. So ``&#91;b&#93;`` in a link
    opens no tag. A bracket written as itself, as in an IPv6 host, stays.

    :param text: A URL from a site that stores it HTML-escaped once.
    :returns: The URL with its entities decoded.
    """
    if "&" not in text:
        return text
    return _GAZELLE_ENTITY_RE.sub(
        lambda m: _URL_SYNTAX_RE.sub(_percent_encoded, _decoded_entity(m)), text
    )


def _percent_encoded(char: re.Match[str]) -> str:
    """Percent-encode a character as UTF-8."""
    return "".join(f"%{byte:02X}" for byte in char.group().encode())


def strip_markers(text: str) -> str:
    """Remove every protection and text marker, keeping what they enclose.

    Every mark is outside ASCII, so ASCII text holds none.
    """
    if text.isascii():
        return text
    for mark in MARKERS:
        text = text.replace(mark, "")
    return text


def mark_text(text: str, *, protected: bool = False) -> str:
    """Mark a text node's plain text, one line at a time, for ``escape_marked_line``.

    A protected span loses its markers and stays as written. Every other
    line, its whitespace included, is wrapped in text markers, so the final
    pass knows each character that the input wrote.

    :param text: The text, which may hold spans that ``protect`` made.
    :param protected: Whether the text starts inside a protected span, as
        when a BBCode tag in a regex tag's output split the span.
    :returns: The text with each line of plain text marked.
    """
    if PROTECT_OPEN not in text and PROTECT_CLOSE not in text:
        return text if protected else _mark_lines(text)
    out: list[str] = []
    for piece in map(str, _PROTECT_SPLIT_RE.split(text)):
        if piece in (PROTECT_OPEN, PROTECT_CLOSE):
            protected = piece == PROTECT_OPEN
        elif protected:
            out.append(piece)
        else:
            out.append(_mark_lines(piece))
    return "".join(out)


def _mark_lines(text: str) -> str:
    """Wrap each non-empty line of unprotected text in text markers."""
    if "\n" not in text:
        return f"{TEXT_OPEN}{text}{TEXT_CLOSE}" if text else ""
    return "\n".join(
        f"{TEXT_OPEN}{line}{TEXT_CLOSE}" if line else "" for line in text.split("\n")
    )


def protected_after(text: str, *, protected: bool) -> bool:
    """Tell whether a protected span is still open at the end of the text."""
    opened, closed = text.rfind(PROTECT_OPEN), text.rfind(PROTECT_CLOSE)
    return protected if opened == closed else opened > closed


def to_verbatim(text: str) -> str:
    """Mark the text as kept as written, as in code, where Markdown is not read.

    An enclosing HTML block still escapes it, since HTML reads it there.
    """
    return text.replace(TEXT_OPEN, VERBATIM_OPEN).replace(TEXT_CLOSE, VERBATIM_CLOSE)


def marked_size(text: str) -> int:
    """Count the characters of marked text that reach the output, markers aside."""
    return len(text) - 2 * (text.count(TEXT_OPEN) + text.count(VERBATIM_OPEN))


def html_length_bound(text: str) -> int:
    """Bound the length of ``escape_marked_html(text)`` without building it."""
    size = marked_size(text)
    for m in _ANY_SPAN_RE.finditer(text):
        span = str(m.group(1))
        size += sum(growth * span.count(char) for char, growth in _HTML_GROWTH.items())
    return size


def math_length_bound(text: str) -> int:
    """Bound the length of ``escape_math(text)``: a space per break, two at the ends."""
    return marked_size(text) + sum(text.count(char) for char in "$<]") + len("  ")


def escape_marked_line(line: str, syntax: frozenset[str]) -> str:
    r"""Escape the marked text of one rendered line, so Markdown shows it as written.

    Each character is escaped with the whole line in view, so a ``\``
    before a closing ``**`` is doubled, and a block marker is escaped only
    where the line really starts, after any quote or list markers. Verbatim
    text is copied as written. A line that opens an HTML block is raw HTML
    to its end, where a backslash shows as written, so its text, verbatim
    text included, is escaped for HTML instead.

    :param line: One line of rendered Markdown, with its text marked.
    :param syntax: The flavor extensions that the text must not form.
    :returns: The line, with its text escaped and every marker removed.
    """
    if not needs_escape(line):
        return strip_markers(line)
    if HTML_BLOCK_RE.match(line, _prefix_end(line)):
        return strip_markers(escape_marked_html(line))
    line = line.replace(VERBATIM_OPEN, "").replace(VERBATIM_CLOSE, "")
    spans: list[tuple[int, int]] = []
    pieces: list[str] = []
    pos = 0
    size = 0
    for m in _TEXT_SPAN_RE.finditer(line):
        pieces.append(line[pos : m.start()])
        size += m.start() - pos
        spans.append((size, size + len(m.group(1))))
        pieces.append(m.group(1))
        size += len(m.group(1))
        pos = m.end()
    pieces.append(line[pos:])
    plain = strip_markers("".join(pieces))
    if not spans:
        return plain
    escapes = _line_escapes(plain, spans, syntax)
    return _escape_at(
        plain,
        _escape_positions(plain, spans, escapes),
        lambda index: (
            escapes[index]
            if index in escapes
            else _escape_char(plain, index, syntax, end="\n")
        ),
    )


def _escape_at(text: str, positions: list[int], escape: Callable[[int], str]) -> str:
    """Rebuild text with the character at each of the increasing positions escaped."""
    out: list[str] = []
    cursor = 0
    for index in positions:
        out.append(text[cursor:index])
        out.append(escape(index))
        cursor = index + 1
    out.append(text[cursor:])
    return "".join(out)


def _escape_positions(
    plain: str, spans: list[tuple[int, int]], escapes: dict[int, str]
) -> list[int]:
    """List in order the special characters in the spans and the line-level escapes.

    One search runs over the whole line, and a pointer follows the spans,
    so a line of many spans is read once.
    """
    found: list[int] = []
    span = 0
    for m in _SPECIAL_RE.finditer(plain, spans[0][0], spans[-1][1]):
        index = m.start()
        while spans[span][1] <= index:
            span += 1
        if index >= spans[span][0]:
            found.append(index)
    return sorted(set(found).union(escapes)) if escapes else found


def escape_marked_html(text: str) -> str:
    """Escape the marked text for an HTML block, where backslashes show as written."""
    return _ANY_SPAN_RE.sub(lambda m: html.escape(m.group(1), quote=False), text)


def escape_verbatim_html(text: str) -> str:
    """Escape only the verbatim text for HTML, and keep the other text marked.

    Content that starts in an HTML block and goes on as Markdown is escaped
    for Markdown at the end, but verbatim text would pass as written, and
    on the block's line HTML reads it. The escaped text loses its marks, so
    an enclosing block does not escape it twice.
    """
    return _VERBATIM_SPAN_RE.sub(lambda m: html.escape(m.group(1), quote=False), text)


def escape_math(text: str) -> str:
    r"""Keep TeX inside one ``$$`` block, so it can't close the block or start HTML.

    TeX ignores spaces in math, so spaces can break up what Markdown would
    read without changing the math. The TeX goes on one line, since a line
    break in the Markdown would end the paragraph. A space splits each run
    of ``$`` and follows each ``<`` and each ``]`` before ``(``, so no
    delimiter, HTML tag or link forms. A ``$`` at either end is moved off
    the delimiter, and so is a ``\`` at the end, which would escape it.

    :param text: The content of a ``$$`` math block.
    :returns: The content, with every marker removed.
    """
    tex = _LINE_BREAK_RE.sub(" ", strip_markers(text))
    tex = _MATH_BREAKS_RE.sub(r"\g<0> ", tex)
    lead = " " if tex.startswith("$") else ""
    trail = " " if tex.endswith(("$", "\\")) else ""
    return f"{lead}{tex}{trail}"


def is_line_start(prefix: str) -> bool:
    """Tell whether only spaces and quote or list markers come before a value."""
    return _CONTAINER_PREFIX_RE.fullmatch(prefix) is not None


def _line_escapes(
    line: str, spans: list[tuple[int, int]], syntax: frozenset[str]
) -> dict[int, str]:
    """Map positions in a line's spans to their line-level escapes.

    These are an indent that would make code, which becomes three spaces,
    the marker that would open a block, the pipes of a table delimiter
    row, and a ``!`` that ends a span right before the ``[`` of a link that
    a template wrote, which would make an image. The indent and the marker
    may run across adjacent spans.
    """
    escapes: dict[int, str] = {
        end - 1: "\\!" for _, end in spans if line[end - 1 : end + 1] == "!["
    }
    if is_line_start(line[: spans[0][0]]):
        indent = _leading_indent(line, spans)
        if _is_code_indent("".join(line[i] for i in indent)):
            escapes.update(dict.fromkeys(indent, ""))
            escapes[indent[0]] = " " * _MAX_BLOCK_INDENT
        after = indent[-1] + 1 if indent else spans[0][0]
        starts = [start for start, _ in spans]
        for pattern in _BLOCK_STARTS:
            match = pattern.match(line, after)
            if match:
                marker = match.start("marker")
                if _in_spans(spans, starts, marker):
                    escapes[marker] = "\\" + line[marker]
                break
    closing = _heading_closing_run(line, spans)
    if closing is not None:
        escapes[closing] = "\\#"
    if (
        "tables" in syntax
        and "|" in line
        and _DELIMITER_ROW_RE.fullmatch(line, _prefix_end(line))
    ):
        escapes.update(
            (i, "\\|") for s, e in spans for i in range(s, e) if line[i] == "|"
        )
    return escapes


def _heading_closing_run(line: str, spans: list[tuple[int, int]]) -> int | None:
    """Find the first ``#`` of text that would close a template's heading.

    Markdown drops a run of ``#`` at the end of a heading's line, after a
    space or tab, so text such as ``Title #`` would lose its ``#``. Any
    whitespace may follow the run, since the end of a line loses it later.
    A heading marker that the input wrote is escaped, so its line is no
    heading and needs nothing more. A marker more than three spaces after
    the quote and list markers may be indented code, where a backslash
    shows, so it is left alone, though in a nested list item it is a
    heading.
    """
    markers = _CONTAINER_MARKERS_RE.match(line)
    opening = _HEADING_RE.match(line, markers.end() if markers else 0)
    if opening is None:
        return None
    starts = [start for start, _ in spans]
    marker = line.index("#", opening.start())
    closing = _HEADING_CLOSE_RE.search(line, opening.end() - 1)
    if (
        closing is None
        or _in_spans(spans, starts, marker)
        or not _in_spans(spans, starts, closing.start("run"))
    ):
        return None
    return closing.start("run")


def needs_escape(line: str) -> bool:
    """Tell whether an escape may apply on a marked line, in one search.

    Every escape falls in a text span, so a line without one needs none,
    unless it holds verbatim text, which a line that opens an HTML block
    escapes. ``_SPAN_SPECIAL_RE`` finds a text span that holds a character
    that an inline rule escapes, one of the block markers ``#``, ``>``,
    ``*``, ``_``, ``=`` and ``~``, the ``<`` of an HTML tag, or a ``|`` of a
    table delimiter row. The rest are read where a block starts, after the
    quote and list markers, when the input wrote what is there: ``-``, ``+``
    and a digit, which start a list or a thematic break, and an indent that
    makes code. Each check reads the line in C, and the cheaper ones come
    first.
    """
    if VERBATIM_OPEN in line:
        return True
    if TEXT_OPEN not in line:
        return False
    if ("|" in line or _SPECIAL_RE.search(line)) and _SPAN_SPECIAL_RE.search(line):
        return True
    head = line.lstrip(_LINE_START_BLANKS)
    lead = line[: len(line) - len(head)]
    if (
        head[:1] not in _CONTAINER_STARTS
        and "\t" not in lead
        and lead.count(" ") <= _MAX_BLOCK_INDENT
    ):
        return False
    rest = line[_prefix_end(line) :]
    head = rest.lstrip(_LINE_START_BLANKS)
    lead = rest[: len(rest) - len(head)]
    return TEXT_OPEN in lead and (
        head[:1] in _OTHER_BLOCK_STARTS
        or "\t" in lead
        or lead.count(" ") > _MAX_BLOCK_INDENT
    )


def opens_html_block(line: str) -> bool:
    """Tell whether a line, without marks, may open a CommonMark HTML block.

    A block tag, or ``pre``, ``script``, ``style`` or ``textarea``, opens one,
    and so does any other complete tag alone on its line, unless it would
    interrupt a paragraph. That depends on the line before it, so a lone tag
    counts here wherever it is. The block runs to the next blank line, and
    Markdown is not read inside it.

    :param line: The line, without marks.
    :returns: Whether the line may open an HTML block.
    """
    start = _prefix_end(line)
    return bool(HTML_BLOCK_RE.match(line, start)) or (
        _HTML_TAG_LINE_RE.fullmatch(line, start) is not None
    )


def is_blank_line(line: str) -> bool:
    """Tell whether a line, without marks, is blank after its quote markers.

    A list marker is not blank: it starts an item.
    """
    return not line[next(_QUOTE_PREFIX_RE.finditer(line)).end() :].strip()


_QUOTE_START_RE = re.compile(r"[ ]{0,3}>[ ]?")
_ITEM_MARKER_RE = re.compile(
    r"(?P<lead>[ ]{0,3})(?P<marker>[-*+]|[0-9]{1,9}[.)])(?P<gap>[ ]+)"
)
_FENCE_LINE_RE = re.compile(r"[ ]{0,3}(?P<fence>`{3,}|~{3,})(?P<info>[^\n]*)")
_THEMATIC_BREAK_RE = re.compile(
    r"[ ]{0,3}(?:(?:-[ ]*){3,}|(?:\*[ ]*){3,}|(?:_[ ]*){3,})$"
)
_HEADING_RE = re.compile(r"[ ]{0,3}#{1,6}(?:[ \t]|$)")
_HEADING_CLOSE_RE = re.compile(r"[ \t](?P<run>#+)\s*$")
_CONTAINER_MARKERS_RE = re.compile(
    r"(?:[ \t]*(?:>|[-+*](?=[ \t])|\d{1,9}[.)](?=[ \t])))*"
)
"""The quote and list markers at a line's start, without the space after the last."""
_HTML_START_RE = re.compile(r"[ ]{0,3}<[A-Za-z/!?]")
_HTML_ENDS = (
    (
        re.compile(
            r"[ ]{0,3}<(?:script|pre|style|textarea)(?=[ \t>]|$)", re.IGNORECASE
        ),
        ("</script>", "</pre>", "</style>", "</textarea>"),
    ),
    (re.compile(r"[ ]{0,3}<!--"), ("-->",)),
    (re.compile(r"[ ]{0,3}<\?"), ("?>",)),
    (re.compile(r"[ ]{0,3}<!\[CDATA\["), ("]]>",)),
    (re.compile(r"[ ]{0,3}<![A-Za-z]"), (">",)),
)
_INDENTED_CODE_RE = re.compile(r"[ ]{4}")
_FENCE_RUN_ANY_RE = re.compile(r"`{3,}|~{3,}")
_BACKTICK_RUN_RE = re.compile(r"`+")
_LEADING_MARKED_SPACES_RE = re.compile(f"(?:[ >]|{TEXT_OPEN}[ \\t]*{TEXT_CLOSE})+")
_LEADING_BLOCK_SPACE_RE = re.compile(r"[ >]*")
_MAX_BLOCK_INDENT_STRICT = 3
_MAX_ITEM_GAP = 4
_INTERRUPTING_MARKERS = frozenset(("-", "*", "+", "1.", "1)"))


def guard_raw_content(lines: list[str]) -> list[str]:
    """Keep raw content as written only where a code block or a code span holds it.

    The raw content of a code tag is not escaped: it is safe only inside a
    code fence that really opens, or a code span that really closes. Each
    fence is checked as CommonMark reads it: inside the quotes and list
    items open around it, in their order, at most three ASCII spaces in,
    then the fence, with nothing else before it on the line, such as a tab,
    a no-break space, a heading marker or text. Raw content anywhere else
    is marked as text, so it is escaped, and the fences of such a block are
    escaped too, so neither opens a block that swallows what follows. So
    whatever puts a block where Markdown can't read it, its raw content
    never renders as Markdown or HTML.

    :param lines: The lines of a render, with their text and raw content
        marked.
    :returns: The lines, with each unprotected stretch of raw content marked
        as text, and a blank line wherever a block opens right under a line
        that may open an HTML block that a blank line ends.
    """
    guard = _RawGuard()
    out: list[str] = []
    for index, line in enumerate(lines):
        following = lines[index + 1] if index + 1 < len(lines) else ""
        out.extend(guard.line(line, following))
    return out


class _RawGuard:
    """Follow the containers and code fences of a render, a line at a time.

    The containers are the open quotes and list items, outermost first: a
    quote is ``None``, and a list item is the width of its marker and the
    spaces after it, which each line inside it starts with.
    """

    __slots__ = ("containers", "degraded", "fence", "html", "html_ends", "paragraph")

    def __init__(self) -> None:
        self.containers: list[int | None] = []
        self.fence: tuple[str, int] | None = None
        self.degraded: tuple[str, int] | None = None
        self.html = False
        self.html_ends: tuple[str, ...] = ()
        self.paragraph = False

    def line(self, line: str, following: str) -> list[str]:
        """Return a line with its unprotected raw content marked as text.

        A blank line comes before it when it opens a block right under an
        HTML block that a blank line ends, so the HTML block ends there.

        Spaces that the input wrote at the start of the line are kept when a
        fence there opens with them. When it opens only without them, enough
        are kept to line it up with the line after it, as far as it still
        opens: they mean nothing to a block that starts there.
        """
        cleaned = _unmark_leading_spaces(line)
        if self.fence is None and not self._would_open(cleaned):
            dropped = _drop_leading_marked_spaces(line)
            if dropped != cleaned and self._would_open(dropped):
                cleaned = self._fit(dropped, len(cleaned) - len(dropped), following)
        matched, position = self._match(cleaned)
        if self.fence is not None:
            if matched == len(self.containers):
                self._close_fence(cleaned, position)
                return [line]
            self.fence = None
        return self._outside(line, cleaned, matched, position, following)

    def _match(self, text: str) -> tuple[int, int]:
        """Match a line against the open containers, in order.

        :param text: The line, with the input's leading spaces settled.
        :returns: How many containers the line continues, and where its
            content starts after them.
        """
        position = 0
        matched = 0
        for container in self.containers:
            if container is None:
                quote = _QUOTE_START_RE.match(text, position)
                if quote is None:
                    break
                position = quote.end()
            elif not _is_blank_text(text[position:]):
                if not text.startswith(" " * container, position):
                    break
                position += container
            matched += 1
        return matched, position

    def _starts(
        self, text: str, position: int, *, interrupts: bool
    ) -> tuple[list[int | None], int]:
        """Read the quotes and list items that a line opens, in order.

        A list item counts only if it has content. While it would end a
        paragraph, only a bullet or the number 1 starts one, as in
        CommonMark; a later number of a list that is already open is not
        held back.

        :param text: The line, with the input's leading spaces settled.
        :param position: Where the line's open containers end.
        :param interrupts: Whether a list item there would end a paragraph.
        :returns: The new containers, and where the line's content starts.
        """
        opened: list[int | None] = []
        while _THEMATIC_BREAK_RE.match(text, position) is None:
            quote = _QUOTE_START_RE.match(text, position)
            if quote is not None:
                opened.append(None)
                position = quote.end()
                continue
            item = _ITEM_MARKER_RE.match(text, position)
            if item is None or _is_blank_text(text[item.end() :]):
                break
            if (
                interrupts
                and not opened
                and item["marker"] not in _INTERRUPTING_MARKERS
            ):
                break
            end = item.end()
            if len(item["gap"]) > _MAX_ITEM_GAP:
                end = item.start("gap") + 1
            opened.append(end - position)
            position = end
        return opened, position

    def _opener(
        self, text: str, matched: int, position: int
    ) -> tuple[list[int | None], int, re.Match[str] | None]:
        """Read the containers a line opens, and the fence after them, if any."""
        interrupts = self.paragraph and matched == len(self.containers)
        opened, start = self._starts(text, position, interrupts=interrupts)
        fence = _FENCE_LINE_RE.fullmatch(text, start)
        if fence is not None and (
            (self.html and bool(self.html_ends))
            or (fence["fence"][0] == "`" and "`" in strip_markers(fence["info"]))
        ):
            fence = None
        return opened, start, fence

    def _close_fence(self, text: str, position: int) -> None:
        """Close the open fence if a line inside it is its closing fence."""
        char, length = self.fence or ("", 0)
        closer = re.fullmatch(
            rf"[ ]{{0,{_MAX_BLOCK_INDENT_STRICT}}}{re.escape(char)}{{{length},}}[ \t]*",
            text[position:],
        )
        if closer is not None:
            self.fence = None

    def _outside(
        self, line: str, cleaned: str, matched: int, position: int, following: str
    ) -> list[str]:
        """Check the fence a line outside fences opens, or guard its raw content."""
        before, (opened, start, fence) = self._opener_in_html(
            cleaned, matched, position
        )
        content = cleaned[start:]
        blank = _is_blank_text(content)
        starts_block = (
            fence is not None
            or _HEADING_RE.match(content) is not None
            or _THEMATIC_BREAK_RE.match(content) is not None
            or _HTML_START_RE.match(content) is not None
        )
        lazy = self.paragraph and not opened and not blank and not starts_block
        if not lazy:
            self.containers = [*self.containers[:matched], *opened]
        self._follow_html(content, blank=blank, starts_block=starts_block)
        self.paragraph = (
            not blank
            and not self.html
            and (
                lazy or (not starts_block and _INDENTED_CODE_RE.match(content) is None)
            )
        )
        return [*before, self._guard(line, cleaned, fence, following)]

    def _opener_in_html(
        self, text: str, matched: int, position: int
    ) -> tuple[list[str], tuple[list[int | None], int, re.Match[str] | None]]:
        """Read what a line opens, where an HTML block may be open above it.

        A line inside an HTML block opens no container: a ``>`` there is
        the block's text, and doesn't make the line blank. An HTML block
        ends where its containers do. One that a blank line ends gets one
        before a line that opens a fence or a container, which a blank line
        would have to end it anyway.

        :param text: The line, with the input's leading spaces settled.
        :param matched: How many open containers the line continues.
        :param position: Where those containers end on the line.
        :returns: The blank line to write before the line, if any, and what
            the line opens, as ``_opener`` reads it.
        """
        if self.html and matched < len(self.containers):
            self.html = False
        if self.html and self.html_ends:
            return [], ([], position, None)
        opener = self._opener(text, matched, position)
        if not self.html:
            return [], opener
        if opener[2] is None and not opener[0]:
            return [], ([], position, None)
        self.html = False
        return [text[:position].rstrip()], opener

    def _guard(
        self, line: str, cleaned: str, fence: re.Match[str] | None, following: str
    ) -> str:
        """Keep the fence that a line opens, or guard the line's raw content."""
        if self.degraded is not None and _closes_degraded(line, self.degraded):
            self.degraded = None
            return _mark_fence_run(line)
        if fence is not None:
            self.fence = (fence["fence"][0], len(fence["fence"]))
            self.degraded = None
            return cleaned
        raw_next = _starts_raw(following)
        if VERBATIM_OPEN not in line and not raw_next:
            return line
        if raw_next:
            run = _first_template_fence_run(line)
            if run is not None:
                self.degraded = (run[0], len(run))
                return _unprotected_as_text(_mark_fence_run(line))
        return _unprotected_as_text(line)

    def _follow_html(self, content: str, *, blank: bool, starts_block: bool) -> None:
        """Follow the HTML blocks that a line may open or close.

        Any line that starts with a tag may open one, as fences can't open
        inside it. Most end at a blank line; a few end where their end
        marker is, on the same line or a later one.
        """
        plain = strip_markers(content).lower()
        if self.html:
            ends = self.html_ends
            if (blank and not ends) or any(end in plain for end in ends):
                self.html = False
            return
        if not starts_block or _HTML_START_RE.match(content) is None:
            return
        self.html = True
        self.html_ends = ()
        for start, ends in _HTML_ENDS:
            opener = start.match(content)
            if opener is not None:
                rest = strip_markers(content[opener.end() :]).lower()
                self.html = not any(end in rest for end in ends)
                self.html_ends = ends
                return

    def _would_open(self, cleaned: str) -> bool:
        """Tell whether a line outside fences opens one, without moving on."""
        matched, position = self._match(cleaned)
        return self._opener(cleaned, matched, position)[2] is not None

    def _fit(self, dropped: str, spaces: int, following: str) -> str:
        """Give a line that opens a fence back spaces, up to the next line's indent."""
        at = next(_LEADING_BLOCK_SPACE_RE.finditer(dropped)).end()
        below = next(_LEADING_BLOCK_SPACE_RE.finditer(following)).end()
        for extra in range(min(spaces, _MAX_BLOCK_INDENT_STRICT, below - at), 0, -1):
            fitted = f"{dropped[:at]}{' ' * extra}{dropped[at:]}"
            if self._would_open(fitted):
                return fitted
        return dropped


def _is_blank_text(text: str) -> bool:
    """Tell whether the rest of a marked line holds nothing but whitespace."""
    return not strip_markers(text).strip()


def _unmark_leading_spaces(line: str) -> str:
    """Drop the text marks around the spaces that start a line, keeping the spaces."""
    if TEXT_OPEN not in line:
        return line
    prefix = _LEADING_MARKED_SPACES_RE.match(line)
    if prefix is None:
        return line
    head = _MARKED_SPACES_ONLY_RE.sub(
        lambda m: strip_markers(m.group()), prefix.group()
    )
    return head + line[prefix.end() :]


def _drop_leading_marked_spaces(line: str) -> str:
    """Drop the text marks around the spaces that start a line, and those spaces.

    Spaces that the input wrote at the start of a line mean nothing to a
    block that starts there, and their marks would hide the block.
    """
    if TEXT_OPEN not in line:
        return line
    prefix = _LEADING_MARKED_SPACES_RE.match(line)
    if prefix is None:
        return line
    head = _MARKED_SPACES_ONLY_RE.sub("", prefix.group())
    return head + line[prefix.end() :]


def _starts_raw(line: str) -> bool:
    """Tell whether a line starts with raw content, as a code block's lines do."""
    return _RAW_START_RE.match(line) is not None


def _first_template_fence_run(line: str) -> str | None:
    """Return the first run of three backticks or tildes that a template wrote."""
    for piece in _SPAN_SPLIT_RE.split(line):
        if piece and piece[0] not in SPAN_MARKS:
            run = _FENCE_RUN_ANY_RE.search(piece)
            if run is not None:
                return run.group()
    return None


def _mark_fence_run(line: str) -> str:
    """Mark the first fence run that a template wrote as text, so it is escaped."""
    pieces = _SPAN_SPLIT_RE.split(line)
    for index, piece in enumerate(pieces):
        if piece and piece[0] not in SPAN_MARKS:
            run = _FENCE_RUN_ANY_RE.search(piece)
            if run is not None:
                pieces[index] = (
                    f"{piece[: run.start()]}{TEXT_OPEN}{run.group()}{TEXT_CLOSE}"
                    f"{piece[run.end() :]}"
                )
                break
    return "".join(pieces)


def _closes_degraded(line: str, fence: tuple[str, int]) -> bool:
    """Tell whether a line is the closing fence of a block that was degraded."""
    plain = strip_markers(line).strip(" \t>")
    char, length = fence
    return len(plain) >= length and plain == char * len(plain)


def _unprotected_as_text(line: str) -> str:
    """Mark as text each stretch of raw content that no code span on the line holds.

    Raw content marked as text loses its backticks, which are escaped, and
    a backtick run that took part in pairing the spans would then pair them
    differently. So when a stretch with a backtick is marked, every stretch
    of raw content on the line is marked, as no pairing can be trusted.
    """
    if VERBATIM_OPEN not in line:
        return line
    spans = list(_VERBATIM_SPAN_RE.finditer(line))
    covered = _code_span_ranges(line)
    inside: list[bool] = []
    index = 0
    for span in spans:
        while index < len(covered) and covered[index][1] < span.end():
            index += 1
        inside.append(
            index < len(covered)
            and covered[index][0] <= span.start()
            and span.end() <= covered[index][1]
        )
    if any(
        "`" in span.group(1)
        for span, kept in zip(spans, inside, strict=True)
        if not kept
    ):
        inside = [False] * len(spans)
    out: list[str] = []
    cursor = 0
    for span, kept in zip(spans, inside, strict=True):
        out.append(line[cursor : span.start()])
        out.append(span.group() if kept else f"{TEXT_OPEN}{span.group(1)}{TEXT_CLOSE}")
        cursor = span.end()
    out.append(line[cursor:])
    return "".join(out)


def _code_span_ranges(line: str) -> list[tuple[int, int]]:
    """Find the code spans of a marked line, as positions in the line.

    Backticks of the input's text are escaped, so only those that a
    template or raw content wrote make runs. A run opens a span that the
    next run of the same length closes; a run that nothing closes is text.
    """
    runs: list[tuple[int, int]] = []
    for piece in _SPAN_PIECE_RE.finditer(line):
        if piece.group().startswith(TEXT_OPEN):
            continue
        runs.extend(
            (piece.start() + m.start(), piece.start() + m.end())
            for m in _BACKTICK_RUN_RE.finditer(piece.group())
        )
    following: list[int | None] = [None] * len(runs)
    last: dict[int, int] = {}
    for index in range(len(runs) - 1, -1, -1):
        width = runs[index][1] - runs[index][0]
        following[index] = last.get(width)
        last[width] = index
    ranges: list[tuple[int, int]] = []
    index = 0
    while index < len(runs):
        closer = following[index]
        if closer is None:
            index += 1
            continue
        ranges.append((runs[index][1], runs[closer][0]))
        index = closer + 1
    return ranges


def _prefix_end(line: str) -> int:
    """Find where a line's blocks start, after its quote and list markers.

    The prefix pattern matches the empty string, so its first match is at
    the start of every line.
    """
    return next(_CONTAINER_PREFIX_RE.finditer(line)).end()


def _leading_indent(line: str, spans: list[tuple[int, int]]) -> list[int]:
    """List the positions of the spaces and tabs that the input wrote at a line start.

    The run starts with the first span and goes on into the next span only
    when that span follows with nothing between them.
    """
    indent: list[int] = []
    previous_end: int | None = None
    for start, end in spans:
        if previous_end is not None and start != previous_end:
            break
        index = start
        while index < end and line[index] in " \t":
            indent.append(index)
            index += 1
        if index < end:
            break
        previous_end = end
    return indent


def _in_spans(spans: list[tuple[int, int]], starts: list[int], index: int) -> bool:
    """Tell whether a position of a line holds text that the input wrote."""
    at = bisect.bisect_right(starts, index) - 1
    return at >= 0 and spans[at][0] <= index < spans[at][1]


def _is_code_indent(indent: str) -> bool:
    """Tell whether an indent at a line start makes an indented code block."""
    return "\t" in indent or len(indent) > _MAX_BLOCK_INDENT


def _block_marker(line: str) -> tuple[str, int | None]:
    """Drop an indent that makes code, and find the character that opens a block."""
    stripped = line.lstrip(" \t")
    indent = line[: len(line) - len(stripped)]
    if _is_code_indent(indent):
        line, indent = stripped, ""
    for pattern in _BLOCK_STARTS:
        match = pattern.match(line, len(indent))
        if match:
            return line, match.start("marker")
    return line, None


def _escape_char(
    line: str, index: int, syntax: frozenset[str], *, end: str = ""
) -> str:
    """Escape one character by its neighbours, taking an unknown ``end`` at worst."""
    char = line[index]
    if char in _ALWAYS_ESCAPED:
        return "\\" + char
    before = line[index - 1] if index else ""
    after = line[index + 1] if index + 1 < len(line) else end
    if char == "<":
        return "&lt;" if not after.isspace() else char
    if char == "&":
        return "&amp;" if _ENTITY_RE.match(line, index) else char
    if char == "\\":
        needed = after in ("", "\n") or after in _ASCII_PUNCTUATION
    elif char == "_":
        needed = not (before.isalnum() and after.isalnum())
    else:
        needed = any(
            name in syntax and applies(line, index, before, after)
            for name, applies in _FLAVOR_RULES.get(char, ())
        )
    return "\\" + char if needed else char
