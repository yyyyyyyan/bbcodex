"""Post-process Markdown output to normalize block-level spacing."""

from __future__ import annotations

import re

_HEADING_RE = re.compile(r"^#{1,6} ")
_FENCED_RE = re.compile(r"^(`{3,}|~{3,})")
_BLOCKQUOTE_RE = re.compile(r"^> ")
_HTML_BLOCK_RE = re.compile(r"^</?(?:details|summary)\b")  # converter-emitted only
_UNORDERED_LIST_RE = re.compile(r"^- ")
_ORDERED_LIST_RE = re.compile(r"^\d+\. ")

# CommonMark allows up to 3 spaces of indentation before a closing fence.
_MAX_FENCE_INDENT = 3

# Maximum consecutive blank lines allowed in output.
_MAX_CONSECUTIVE_BLANKS = 2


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


def _is_block_start(line: str) -> bool:
    """Check whether a line starts a block element needing a blank line before.

    Headings, fenced code blocks, and HTML blocks always need a blank
    before them (unless they are the first line).

    :param line: The line to check.
    :returns: Whether the line is a block-level start.
    """
    return bool(
        _HEADING_RE.match(line) or _FENCED_RE.match(line) or _HTML_BLOCK_RE.match(line)
    )


def _needs_blank_after(line: str) -> bool:
    """Check whether a line needs a blank line after it.

    :param line: The line to check.
    :returns: Whether the line needs a blank line after it.
    """
    return bool(_HEADING_RE.match(line) or _HTML_BLOCK_RE.match(line))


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


def _is_closing_fence(line: str, fence_marker: str) -> bool:
    """Check whether a line closes a fenced code block.

    Per CommonMark, a closing fence must have at most 3 spaces of
    indentation and use the same fence character as the opening.

    :param line: The raw line to check.
    :param fence_marker: The opening fence marker string.
    :returns: Whether the line closes the fence.
    """
    indent = len(line) - len(line.lstrip())
    if indent > _MAX_FENCE_INDENT:
        return False
    fence_match = _FENCED_RE.match(line.lstrip())
    return bool(fence_match and fence_match.group(1).startswith(fence_marker))


def _ensure_blank_before(
    stripped: str,
    result: list[str],
    blank_count: int,
) -> int:
    """Insert a blank line at block-level transitions if needed.

    :param stripped: The stripped line to check.
    :param result: The result list built so far.
    :param blank_count: Current consecutive blank line count.
    :returns: Updated blank count.
    """
    if not result or blank_count > 0:
        return blank_count

    if _is_block_start(stripped):
        return _append_blank(result, blank_count)

    prev = result[-1].lstrip()

    if _is_blockquote(stripped) and not _is_blockquote(prev):
        return _append_blank(result, blank_count)

    if not _is_blockquote(stripped) and _is_blockquote(prev):
        return _append_blank(result, blank_count)

    if _is_list_item(stripped) and not _is_list_item(prev):
        return _append_blank(result, blank_count)

    return blank_count


def _process_line(
    line: str,
    result: list[str],
    blank_count: int,
    fence_marker: str,
) -> tuple[int, str, bool]:
    """Process a single non-fenced line and update state.

    :param line: The right-stripped line content.
    :param result: The result list built so far.
    :param blank_count: Current consecutive blank line count.
    :param fence_marker: Current fence marker (empty if not in fence).
    :returns: Tuple of (blank_count, fence_marker, in_fence).
    """
    lstripped = line.lstrip()

    fence_match = _FENCED_RE.match(lstripped)
    if fence_match:
        new_marker = fence_match.group(1)
        if result and blank_count == 0:
            blank_count = _append_blank(result, blank_count)
        result.append(line)
        return 0, new_marker, True

    if not line:
        return _append_blank(result, blank_count), fence_marker, False

    blank_count = _ensure_blank_before(lstripped, result, blank_count)
    result.append(line)
    blank_count = 0

    if _needs_blank_after(lstripped):
        blank_count = _append_blank(result, blank_count)

    return blank_count, fence_marker, False


def normalize_block_spacing(
    text: str,
    *,
    trailing_newline: bool = False,
) -> str:
    """Normalize blank lines around block-level Markdown elements.

    Ensure blank lines before headings, fenced code blocks, blockquotes,
    HTML blocks (``<details>``/``<summary>``), and list transitions.
    Insert blank lines after headings and HTML blocks. Strip trailing
    whitespace from lines outside fenced code blocks. Collapse runs of
    3+ blank lines to 2.

    :param text: The raw Markdown text.
    :param trailing_newline: Whether to preserve a trailing newline.
    :returns: The normalized Markdown text.
    """
    lines = text.split("\n")
    result: list[str] = []
    in_fence = False
    fence_marker = ""
    blank_count = 0

    for line in lines:
        if in_fence:
            blank_count = 0
            result.append(line)
            if _is_closing_fence(line, fence_marker):
                in_fence = False
                fence_marker = ""
                blank_count = _append_blank(result, blank_count)
            continue

        stripped = line.rstrip()
        blank_count, fence_marker, in_fence = _process_line(
            stripped,
            result,
            blank_count,
            fence_marker,
        )
        if in_fence:
            continue

    # Strip trailing blank lines
    while result and result[-1] == "":
        result.pop()

    if not result:
        return ""

    output = "\n".join(result)

    if trailing_newline:
        output += "\n"

    return output
