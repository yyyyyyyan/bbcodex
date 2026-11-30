"""Post-process Markdown output to normalize block-level spacing."""

from __future__ import annotations

import re

from bbcodex.transform import LIST_MARKER_PATTERN, MIN_FENCE_LENGTH

_FENCED_RE = re.compile(rf"^(`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}})")
_FENCE_OPENER_RE = re.compile(
    rf"^(?P<lead>{LIST_MARKER_PATTERN}|[ ]*)"
    rf"(?P<fence>`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}})"
)
_LIST_PREFIX_RE = re.compile(rf"^{LIST_MARKER_PATTERN}")
_BLOCKQUOTE_RE = re.compile(r"^>( |$)")
_LIST_ITEM_RE = re.compile(r"^(?:- |\d+\. )")
_TABLE_DELIMITER_RE = re.compile(r"\|(?:[ \t]*:?-+:?[ \t]*\|)+")

# CommonMark allows up to 3 spaces of indentation before a closing fence.
_MAX_FENCE_INDENT = 3

_MAX_CONSECUTIVE_BLANKS = 1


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
    :param base_indent: The column where the content of the opening
        fence's list item starts, or 0 outside a list item.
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
    stripped: str,
    result: list[str],
    blank_count: int,
) -> int:
    """Insert a blank line between consecutive non-blank lines.

    In BBCode, single newlines are paragraph breaks, so every line
    transition gets a blank line. Consecutive list items and consecutive
    blockquote lines stay together.
    """
    if not result or blank_count > 0:
        return blank_count

    previous = result[-1].lstrip()
    both_list_items = _is_list_item(stripped) and _is_list_item(previous)
    both_blockquotes = bool(
        _BLOCKQUOTE_RE.match(stripped)
        and _BLOCKQUOTE_RE.match(_LIST_PREFIX_RE.sub("", previous))
    )
    if both_list_items or both_blockquotes:
        return blank_count

    return _append_blank(result, blank_count)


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


def _process_line(
    line: str,
    result: list[str],
    blank_count: int,
) -> tuple[int, str, int]:
    """Add one line outside a fence to ``result`` with the spacing it needs.

    Return the new blank count, the marker of the fence that the line opens
    (empty when it opens none), and the column where that fence's container
    starts its content.
    """
    lstripped = line.lstrip()

    opener = _FENCE_OPENER_RE.match(line)
    if opener and not _is_code_span(opener, line):
        lead = opener.group("lead")
        if lead.strip():
            blank_count = _ensure_blank_before(lstripped, result, blank_count)
        elif result and blank_count == 0:
            blank_count = _append_blank(result, blank_count)
        result.append(line)
        return (
            0,
            str(opener.group("fence")),
            len(lead.expandtabs(4)) if lead.strip() else 0,
        )

    if not line:
        return _append_blank(result, blank_count), "", 0

    blank_count = _ensure_blank_before(lstripped, result, blank_count)
    result.append(line)

    return 0, "", 0


def normalize_block_spacing(
    text: str,
    *,
    trailing_newline: bool = False,
    tables: bool = False,
) -> str:
    """Normalize blank lines around block-level Markdown elements.

    Treat every single newline as a paragraph break by inserting blank
    lines between consecutive non-blank lines. Consecutive list items
    and consecutive blockquote lines are kept together. Strip trailing
    whitespace from lines outside fenced code blocks. Collapse runs of
    multiple consecutive blank lines to one.

    :param text: The raw Markdown text.
    :param trailing_newline: Whether to preserve a trailing newline.
    :param tables: Whether the flavor has pipe tables, whose rows stay
        together from the header row on.
    :returns: The normalized Markdown text.
    """
    lines = text.split("\n")
    result: list[str] = []
    fence_marker = ""
    fence_indent = 0
    blank_count = 0
    in_table = False

    for index, line in enumerate(lines):
        if fence_marker:
            blank_count = 0
            result.append(line)
            if _is_closing_fence(line, fence_marker, fence_indent):
                fence_marker = ""
                following = lines[index + 1 : index + 2]
                if fence_indent and following and _is_list_item(following[0].lstrip()):
                    blank_count = _MAX_CONSECUTIVE_BLANKS
                else:
                    blank_count = _append_blank(result, blank_count)
            continue

        row = line.rstrip()
        in_table = tables and _continues_table(
            row, result, blank_count, in_table=in_table
        )
        if in_table:
            result.append(row)
            continue
        blank_count, fence_marker, fence_indent = _process_line(
            row, result, blank_count
        )

    while result and result[-1] == "":
        result.pop()

    if not result:
        return ""

    output = "\n".join(result)

    if trailing_newline:
        output += "\n"

    return output
