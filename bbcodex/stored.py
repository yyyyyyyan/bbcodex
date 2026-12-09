"""Turn the text that a platform stores back into the BBCode that its author typed.

A profile names the form its platform stores posts in with ``stored_form``.
``STORED_FORMS`` maps each such name to its decoder, which takes the stored
text and returns the text as typed, with every HTML entity decoded.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

_CLOSING_UID_RE = re.compile(r"\[/[^\[\]:\s]+(?::[mou])?:([0-9a-z]{5,})\]")
"""A closing tag as phpBB 3.0 and 3.1 store it, with the post's id last."""
_TAG_UID_RE = re.compile(r":([0-9a-z]{5,})\]")
"""The end of any tag that phpBB 3.0 and 3.1 store, opening or closing."""

_XML_RE = re.compile(r"<[rt][ >]")
"""The start of a post as phpBB 3.2 and later store it, as phpBB itself tells it."""
_TAG_STOP_RE = re.compile(r"""[>"']""")
"""What ends a tag, or starts a quoted value in which ``>`` doesn't end it."""

_LINE_BREAK = "<br />"
_COMMENT_OPEN = "<!-- "
_COMMENT_CLOSE = " -->"
_LINK_PREFIXES = MappingProxyType({"e": "mailto:", "l": "", "m": "", "w": "http://"})
"""What phpBB put before the typed address of each kind of link."""
_LOCAL_LINK = "l"
_SMILEY_PREFIX = "s"
_NBSP = "&nbsp;"
_LINK_RE = re.compile(r'<a (?:class="[\w-]+" )?href="([^"\n]*)">[^\n]*</a>')
_SMILEY_RE = re.compile(r'<img src="\{SMILIES_PATH\}/[^\n]* />')
_SESSION_ID_RE = re.compile(r"(?:&amp;|\?)sid=[0-9a-f]{32}\Z")


def _bbcode_uid(text: str) -> str | None:
    """Return the id that phpBB added to the post's tags, or ``None`` if it has none.

    Every tag of a post carries the same id. Text that looks like a
    closing tag with another id can only be typed text, so the id that
    the most closing tags carry wins. Between ids that as many closing
    tags carry, the one on the most tags in all wins, as phpBB puts the id
    on each opening tag too.
    """
    closing = Counter(str(match[1]) for match in _CLOSING_UID_RE.finditer(text))
    if not closing:
        return None
    tagged = Counter(str(match[1]) for match in _TAG_UID_RE.finditer(text))
    return max(closing, key=lambda uid: (closing[uid], tagged[uid]))


def _unhighlight_code(text: str, uid: str) -> str:
    """Turn the ``&nbsp;`` of each highlighted code block back into a space.

    phpBB 3.0 and 3.1 store ``[code=php]`` as highlighted HTML, with an
    ``&nbsp;`` for each space that the author typed.
    """
    opening = re.compile(rf"\[code=[a-z]+:{uid}\]")
    closing = f"[/code:{uid}]"
    parts: list[str] = []
    pos = 0
    while (match := opening.search(text, pos)) is not None:
        end = text.find(closing, match.end())
        if end == -1:
            break
        parts.extend(
            (text[pos : match.end()], text[match.end() : end].replace(_NBSP, " "))
        )
        pos = end
    parts.append(text[pos:])
    return "".join(parts)


def _special(kind: str, segment: str) -> str | None:
    """Return what the author typed for a link or smiley that phpBB put in comments.

    A link gives its address, as phpBB's edit box does: an e-mail address
    without its ``mailto:`` and a link to the forum without its session
    id. phpBB links a typed ``www.`` address to ``http://`` and the
    address, so that link gives the address without ``http://``, as it
    was typed, also when phpBB shortened the text it shows. A smiley
    gives its code, which the comment holds.

    :param kind: The text of the comments: ``e``, ``l``, ``m`` or ``w`` for
        a link, ``s`` and the code for a smiley.
    :param segment: The HTML between the two comments.
    :returns: The text, or ``None`` when ``segment`` is not what phpBB
        writes there.
    """
    if kind in _LINK_PREFIXES:
        link = _LINK_RE.fullmatch(segment)
        if link is None:
            return None
        href = str(link[1]).removeprefix(_LINK_PREFIXES[kind])
        return _SESSION_ID_RE.sub("", href) if kind == _LOCAL_LINK else href
    if kind.startswith(_SMILEY_PREFIX) and _SMILEY_RE.fullmatch(segment):
        return kind.removeprefix(_SMILEY_PREFIX)
    return None


def _strip_markup(text: str) -> str:
    """Remove the HTML that phpBB added, and keep what the author typed.

    The author's own ``<`` is stored as ``&lt;``, so each ``<`` starts
    markup: a comment, or a tag up to the next ``>``. A pair of comments
    around a link or a smiley gives the text that ``_special`` returns;
    any other comment or tag is removed. A comment that no `` -->`` ends
    is a tag, and so is every later one, as the search for its end has
    already failed. The searches don't overlap, so the work is linear in
    the length of the text.
    """
    parts: list[str] = []
    pos = 0
    close_exists = True
    while (start := text.find("<", pos)) != -1:
        parts.append(text[pos:start])
        key_start = start + len(_COMMENT_OPEN)
        key_end = -1
        if close_exists and text.startswith(_COMMENT_OPEN, start):
            key_end = text.find(_COMMENT_CLOSE, key_start)
            close_exists = key_end != -1
        if key_end != -1:
            pos = key_end + len(_COMMENT_CLOSE)
            kind = text[key_start:key_end]
            closing = f"{_COMMENT_OPEN}{kind}{_COMMENT_CLOSE}"
            next_comment = text.find(_COMMENT_OPEN, pos)
            if next_comment != -1 and text.startswith(closing, next_comment):
                typed = _special(kind, text[pos:next_comment])
                if typed is not None:
                    parts.append(typed)
                    pos = next_comment + len(closing)
            continue
        end = text.find(">", start + 1)
        if end == -1:
            pos = start
            break
        pos = end + 1
    parts.append(text[pos:])
    return "".join(parts)


def _tag_end(text: str, pos: int) -> int:
    """Return where the tag that runs on from ``pos`` ends, or -1 if it never does.

    A ``>`` in a quoted attribute value doesn't end the tag. Each quote
    and ``>`` is looked at once, so the work is linear.
    """
    while (stop := _TAG_STOP_RE.search(text, pos)) is not None:
        if stop[0] == ">":
            return stop.start()
        pos = text.find(stop[0], stop.end()) + 1
        if pos == 0:
            return -1
    return -1


def _strip_tags(text: str) -> str:
    """Remove the tags and keep the text between them, as PHP's ``strip_tags`` does.

    A ``<`` followed by whitespace is text. Any other ``<`` starts a tag,
    which ends at the next ``>`` outside a quoted attribute value, or at
    the end of the text.
    """
    parts: list[str] = []
    pos = 0
    while (start := text.find("<", pos)) != -1:
        if text[start + 1 : start + 2].isspace():
            parts.append(text[pos : start + 1])
            pos = start + 1
            continue
        parts.append(text[pos:start])
        end = _tag_end(text, start + 1)
        if end == -1:
            return "".join(parts)
        pos = end + 1
    parts.append(text[pos:])
    return "".join(parts)


def decode_phpbb(text: str) -> str:
    """Return the text that the author of a phpBB post typed.

    phpBB stores a post in one of two forms. A post that starts with an
    ``<r>`` or ``<t>`` tag is in the XML form, as phpBB itself tells them
    apart.

    phpBB 3.2 and later store XML, such as
    ``<r><B><s>[b]</s>bold<e>[/b]</e></B></r>``, that holds every
    character the author typed. The tags go, as PHP's ``strip_tags``
    reads them, and the entities are decoded once, as phpBB's edit box
    does it. The XML is not parsed, so a post that is not well-formed
    decodes too, as phpBB would show it.

    phpBB 3.0 and 3.1 store BBCode in which each tag carries the post's
    id, as in ``[b:1abcd2ef]``, the text is HTML-escaped, and smilies and
    links are HTML between comments. The id comes off the end of each
    tag, and only there, so typed text that holds it stays.
    ``[/list:u:1abcd2ef]`` becomes ``[/list]``, and the closing tag that
    phpBB added to a list item goes. A smiley becomes its code and a link
    its address, as phpBB's edit box shows them. Then the rest of the HTML
    goes and the entities are decoded once.

    :param text: A post as phpBB stores it.
    :returns: The post as its author typed it.
    """
    if _XML_RE.match(text):
        return html.unescape(_strip_tags(text))
    uid = _bbcode_uid(text)
    if uid is not None:
        text = _unhighlight_code(text, uid)
    text = text.replace(_LINE_BREAK, "\n")
    if uid is not None:
        text = text.replace(f"[/*:m:{uid}]", "")
        for added in (f":u:{uid}]", f":o:{uid}]", f":{uid}]"):
            text = text.replace(added, "]")
    return html.unescape(_strip_markup(text))


STORED_FORMS: MappingProxyType[str, Callable[[str], str]] = MappingProxyType(
    {"phpbb": decode_phpbb}
)
"""The decoder of each stored form that a profile's ``stored_form`` can name."""
