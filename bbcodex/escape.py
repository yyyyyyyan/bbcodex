"""Encode the values that templates put into URLs, HTML and Markdown."""

from __future__ import annotations

import html
import re
import unicodedata
from typing import get_args, Literal

PlaceholderFilter = Literal["url", "image", "html", "raw"]
PLACEHOLDER_FILTERS = frozenset(get_args(PlaceholderFilter))
GROUP_FILTERS = frozenset({"url"})
URL_FILTERS = frozenset({"url", "image"})

UNSAFE_SCHEMES = ("javascript:", "vbscript:", "data:")
SAFE_IMAGE_TYPES = ("png", "jpeg", "gif", "webp")

_ASCII_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_URL_UNSAFE_RE = re.compile(r"[\x00-\x20\x7f<>()\\\"']")
_SAFE_IMAGE_DATA_RE = re.compile(rf"data:image/(?:{'|'.join(SAFE_IMAGE_TYPES)})[;,]")
_INVISIBLE_CATEGORIES = frozenset({"Cc", "Cf", "Zs", "Zl", "Zp"})
_ENTITY_RE = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]*);")
_MAX_BLOCK_INDENT = 3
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


def encode(value: str, how: str | None, *, line_start: bool) -> str:
    """Encode a one-line value for the place that ``how`` names.

    :param value: The value, on one line.
    :param how: A filter from ``PLACEHOLDER_FILTERS``, or ``None`` for
        Markdown text.
    :param line_start: Whether the value starts a line of the output.
    :returns: The encoded value.
    """
    if how is None:
        return escape_markdown(value, line_start=line_start)
    if how == "raw":
        return value
    if how == "html":
        return html.escape(value, quote=True)
    return encode_url(value)


def encoded_length(value: str, how: str | None) -> int:
    """Bound the length of ``encode(value, how, …)`` without building it.

    :param value: The value, on one line.
    :param how: A filter from ``PLACEHOLDER_FILTERS``, or ``None`` for
        Markdown text.
    :returns: At least the length of the encoded value, at either line
        position.
    """
    if how == "raw":
        return len(value)
    if how == "html":
        grown = {"&": 4, "<": 3, ">": 3, '"': 5, "'": 5}
    elif how is None:
        grown = {"&": 4, "<": 3, "\\": 1, "`": 1, "[": 1, "]": 1, "*": 1, "_": 1}
    else:
        return len(value) + 2 * sum(1 for _ in _URL_UNSAFE_RE.finditer(value))
    extra = sum(growth * value.count(char) for char, growth in grown.items())
    return len(value) + extra + (how is None)


def encode_url(value: str) -> str:
    r"""Percent-encode the characters that would end a link destination or attribute.

    :param value: The URL.
    :returns: The URL with spaces, control characters, ``<``, ``>``,
        ``(``, ``)``, ``\``, ``"`` and ``'`` percent-encoded.
    """
    return _URL_UNSAFE_RE.sub(lambda m: f"%{ord(m.group()):02X}", value)


def is_unsafe_url(value: str, *, image: bool) -> bool:
    """Tell whether a URL uses a scheme that can run code or embed a document.

    The check reads the URL as a Markdown renderer and a browser do: it
    decodes HTML entities, ignores case, and drops every whitespace,
    control and format character, Unicode ones included. Renderers strip
    Unicode spaces from the ends of a link target, and browsers remove
    tabs and line breaks anywhere in it.

    :param value: The URL.
    :param image: Whether the URL is an image source, where a raster
        ``data:image/`` URL is allowed.
    :returns: ``True`` for a ``javascript:``, ``vbscript:`` or ``data:``
        URL, other than a PNG, JPEG, GIF or WebP ``data:`` URL in an image.
    """
    url = "".join(
        char
        for char in html.unescape(value)
        if unicodedata.category(char) not in _INVISIBLE_CATEGORIES
    ).lower()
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


def escape_markdown(value: str, *, line_start: bool) -> str:
    r"""Escape a one-line value so that Markdown shows it as written.

    A character gets a backslash, or ``<`` and ``&`` an entity, only
    where CommonMark could read it as syntax. Constructs that only open
    a block, such as ``#`` or ``1.``, are escaped only at line start.
    The template text after the value is unknown, so a ``\``, ``*``,
    ``_`` or ``<`` at its end is escaped.

    :param value: The value, on one line.
    :param line_start: Whether the value starts a line of the output.
    :returns: The escaped value.
    """
    marker: int | None = None
    if line_start:
        value, marker = _block_marker(value)
    return "".join(
        "\\" + char if index == marker else _escape_char(value, index)
        for index, char in enumerate(value)
    )


def _block_marker(line: str) -> tuple[str, int | None]:
    """Drop an indent that makes code, and find the character that opens a block."""
    stripped = line.lstrip(" \t")
    indent = line[: len(line) - len(stripped)]
    if "\t" in indent or len(indent) > _MAX_BLOCK_INDENT:
        line, indent = stripped, ""
    for pattern in _BLOCK_STARTS:
        match = pattern.match(line, len(indent))
        if match:
            return line, match.start("marker")
    return line, None


def _escape_char(line: str, index: int) -> str:
    """Escape one character of a line, given its neighbours."""
    char = line[index]
    before = line[index - 1] if index else ""
    after = line[index + 1] if index + 1 < len(line) else ""
    if char == "\\":
        return "\\\\" if not after or after in _ASCII_PUNCTUATION else char
    if char in "`[]*":
        return "\\" + char
    if char == "_":
        return char if before.isalnum() and after.isalnum() else "\\_"
    if char == "<" and not after.isspace():
        return "&lt;"
    if char == "&" and _ENTITY_RE.match(line, index):
        return "&amp;"
    return char
