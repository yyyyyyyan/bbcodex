"""Post-process Markdown output to normalize block-level spacing."""

from __future__ import annotations

import re

from bbcodex.transform import LIST_MARKER_PATTERN, MIN_FENCE_LENGTH

_HEADING_RE = re.compile(r"^#{1,6} ")
_FENCED_RE = re.compile(rf"^(`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}})")
_FENCE_OPENER_RE = re.compile(
    rf"^(?P<lead>{LIST_MARKER_PATTERN}|[ ]*)"
    rf"(?P<fence>`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}})"
)
_LIST_PREFIX_RE = re.compile(rf"^{LIST_MARKER_PATTERN}")
_BLOCKQUOTE_RE = re.compile(r"^>( |$)")
_HTML_BLOCK_RE = re.compile(r"^</?(?:details|summary)\b")  # converter-emitted only
_UNORDERED_LIST_RE = re.compile(r"^- ")
_ORDERED_LIST_RE = re.compile(r"^\d+\. ")

# CommonMark allows up to 3 spaces of indentation before a closing fence.
_MAX_FENCE_INDENT = 3

# Maximum consecutive blank lines allowed in output.
_MAX_CONSECUTIVE_BLANKS = 1


def _is_list_item(line: str) -> bool:
    """Check whether a line starts a Markdown list item.

    :param line: The line to check.
    :returns: Whether the line is a list item.
    """
    return bool(_UNORDERED_LIST_RE.match(line) or _ORDERED_LIST_RE.match(line))


def _is_blockquote(line: str) -> bool:
    """Check whether a line starts a blockquote.

    :param line: The line to check.
    :returns: Whether the line is a blockquote.
    """
    return bool(_BLOCKQUOTE_RE.match(line))


def _is_block_continuation(current: str, previous: str) -> bool:
    """Check whether two consecutive lines belong to the same block context.

    Consecutive list items and consecutive blockquote lines are
    continuations and should not be separated by blank lines.

    :param current: The current stripped line.
    :param previous: The previous stripped line.
    :returns: Whether the current line continues the previous block.
    """
    if _is_list_item(current) and _is_list_item(previous):
        return True
    previous_body = _LIST_PREFIX_RE.sub("", previous)
    return bool(_is_blockquote(current) and _is_blockquote(previous_body))


def _append_blank(result: list[str], blank_count: int) -> int:
    """Append a blank line if under the collapse threshold.

    :param result: The result list to append to.
    :param blank_count: Current consecutive blank line count.
    :returns: Updated blank count.
    """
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

    In BBCode, single newlines are paragraph breaks. This function
    ensures every line transition gets a blank line, except between
    consecutive list items or consecutive blockquote lines.

    :param stripped: The stripped line to check.
    :param result: The result list built so far.
    :param blank_count: Current consecutive blank line count.
    :returns: Updated blank count.
    """
    if not result or blank_count > 0:
        return blank_count

    prev = result[-1].lstrip()

    if _is_block_continuation(stripped, prev):
        return blank_count

    return _append_blank(result, blank_count)


def _is_code_span(opener: re.Match[str], line: str) -> bool:
    """Check whether a line that starts with backticks is a code span.

    CommonMark does not let the info string of a backtick fence hold a
    backtick, so such a line starts an inline code span.

    :param opener: The match of the fence opener on the line.
    :param line: The line that was matched.
    :returns: Whether the line opens a code span, not a fence.
    """
    return bool(opener.group("fence")[0] == "`" and "`" in line[opener.end() :])


def _process_line(
    line: str,
    result: list[str],
    blank_count: int,
    fence_marker: str,
) -> tuple[int, str, int]:
    """Process a single non-fenced line and update state.

    :param line: The right-stripped line content.
    :param result: The result list built so far.
    :param blank_count: Current consecutive blank line count.
    :param fence_marker: Current fence marker (empty if not in fence).
    :returns: Tuple of (blank_count, fence_marker, fence_indent), where
        ``fence_indent`` is the column of the new fence's container content,
        or ``-1`` when the line does not open a fence.
    """
    lstripped = line.lstrip()

    opener = _FENCE_OPENER_RE.match(line)
    if opener and not _is_code_span(opener, line):
        new_marker = str(opener.group("fence"))
        lead = opener.group("lead")
        if lead.strip():
            blank_count = _ensure_blank_before(lstripped, result, blank_count)
        elif result and blank_count == 0:
            blank_count = _append_blank(result, blank_count)
        result.append(line)
        return 0, new_marker, len(lead.expandtabs(4)) if lead.strip() else 0

    if not line:
        return _append_blank(result, blank_count), fence_marker, -1

    blank_count = _ensure_blank_before(lstripped, result, blank_count)
    result.append(line)

    return 0, fence_marker, -1


def normalize_block_spacing(
    text: str,
    *,
    trailing_newline: bool = False,
) -> str:
    """Normalize blank lines around block-level Markdown elements.

    Treat every single newline as a paragraph break by inserting blank
    lines between consecutive non-blank lines. Consecutive list items
    and consecutive blockquote lines are kept together. Strip trailing
    whitespace from lines outside fenced code blocks. Collapse runs of
    multiple consecutive blank lines to one.

    :param text: The raw Markdown text.
    :param trailing_newline: Whether to preserve a trailing newline.
    :returns: The normalized Markdown text.
    """
    lines = text.split("\n")
    result: list[str] = []
    in_fence = False
    fence_marker = ""
    fence_indent = 0
    blank_count = 0

    for index, line in enumerate(lines):
        if in_fence:
            blank_count = 0
            result.append(line)
            if _is_closing_fence(line, fence_marker, fence_indent):
                in_fence = False
                fence_marker = ""
                following = lines[index + 1 : index + 2]
                if fence_indent and following and _is_list_item(following[0].lstrip()):
                    blank_count = _MAX_CONSECUTIVE_BLANKS
                else:
                    blank_count = _append_blank(result, blank_count)
            continue

        stripped = line.rstrip()
        blank_count, fence_marker, opened_indent = _process_line(
            stripped,
            result,
            blank_count,
            fence_marker,
        )
        if opened_indent >= 0:
            in_fence = True
            fence_indent = opened_indent

    # Strip trailing blank lines
    while result and result[-1] == "":
        result.pop()

    if not result:
        return ""

    output = "\n".join(result)

    if trailing_newline:
        output += "\n"

    return output
