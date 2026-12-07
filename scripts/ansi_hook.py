"""Show terminal output with its colors on the documentation site.

A fenced block marked ``ansi`` holds the output of a command as a terminal
prints it, with its escape codes. This MkDocs hook registers the fence with
``pymdownx.superfences``, which turns the block into HTML. The stylesheet gives
each class its color, for the light and the dark scheme. The copy button of
the site copies the text without the codes.

The hook reads the codes that Rich writes: bold, dim, italic, underline and
the sixteen foreground colors. It drops any other escape sequence.

``README.md`` can't hold escape codes, because GitHub and PyPI would show
them as text. So an output block of the README is a ``text`` block that names
a colored copy of the same output: ``{ data-ansi="docs/readme/fix.ansi" }``,
with the path relative to the repository. ``make docs-examples`` writes the
copy, and the site shows the copy in place of the block. A block whose copy
can't be read shows its plain text, and ``make test`` reports the copy.
"""

from __future__ import annotations

import html
import re
from functools import partial
from itertools import islice
from pathlib import Path
from typing import Protocol

ANSI = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_]|)"
)
SGR = re.compile(r"\x1b\[([0-9;]*)m")
ATTRIBUTE_CLASSES = {
    "1": "ansi-bold",
    "2": "ansi-dim",
    "3": "ansi-italic",
    "4": "ansi-underline",
}
COLORS = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
FOREGROUND_BASE = 30
BRIGHT_FOREGROUND_BASE = 90
EXTENDED_COLORS = frozenset({"38", "48", "58"})
EXTENDED_COLOR_ARGUMENTS = {"5": 1, "2": 3}
ATTRIBUTE_OFF = {"22": ("1", "2"), "23": ("3",), "24": ("4",)}
COPY_ATTRIBUTE = "data-ansi"


def strip_ansi(text: str) -> str:
    """Remove every escape sequence from a text.

    :param text: Terminal output.
    :returns: The text as a reader sees it, without color.
    """
    return ANSI.sub("", text)


def _color_class(code: int) -> str | None:
    """Return the class of a foreground color code, or ``None`` for another code."""
    for base, prefix in (
        (FOREGROUND_BASE, "ansi-"),
        (BRIGHT_FOREGROUND_BASE, "ansi-bright-"),
    ):
        if base <= code < base + len(COLORS):
            return prefix + COLORS[code - base]
    return None


def _apply(codes: list[str], state: dict[str, str]) -> None:
    """Update the active styles with the codes of one escape sequence.

    :param codes: The numbers of the sequence, as text.
    :param state: The active styles by kind, changed in place.
    """
    remaining = iter(codes or ["0"])
    for code in remaining:
        if code in EXTENDED_COLORS:
            list(
                islice(remaining, EXTENDED_COLOR_ARGUMENTS.get(next(remaining, ""), 0))
            )
        elif code in ("0", ""):
            state.clear()
        elif code in ATTRIBUTE_CLASSES:
            state[code] = ATTRIBUTE_CLASSES[code]
        elif code in ATTRIBUTE_OFF:
            for kind in ATTRIBUTE_OFF[code]:
                state.pop(kind, None)
        elif code == "39":
            state.pop("color", None)
        elif code.isdigit():
            color = _color_class(int(code))
            if color is not None:
                state["color"] = color


def to_html(text: str) -> str:
    """Turn terminal output into escaped HTML with a span for each style.

    :param text: Output with escape codes.
    :returns: HTML for the inside of a ``code`` element.
    """
    parts: list[str] = []
    state: dict[str, str] = {}
    is_open = False
    position = 0
    for match in ANSI.finditer(text):
        parts.append(html.escape(text[position : match.start()]))
        position = match.end()
        sgr = SGR.fullmatch(match.group())
        if sgr is None:
            continue
        _apply(sgr.group(1).split(";") if sgr.group(1) else [], state)
        if is_open:
            parts.append("</span>")
        is_open = bool(state)
        if is_open:
            parts.append(f'<span class="{" ".join(state.values())}">')
    parts.append(html.escape(text[position:]))
    if is_open:
        parts.append("</span>")
    return "".join(parts)


def format_fence(source: str, *_: object, **__: object) -> str:
    """Format the source of an ``ansi`` fence (a superfences ``format``).

    :param source: The terminal output of the fence.
    :returns: A ``highlight`` block that holds the output as colored HTML.
    """
    return (
        f'<div class="highlight ansi"><pre><code>{to_html(source)}</code></pre></div>'
    )


def read_copy(
    _language: str,
    inputs: dict[str, str],
    options: dict[str, str],
    *_: object,
    root: Path,
) -> bool:
    """Accept a ``text`` fence that names a colored copy (a superfences validator).

    :param _language: The language of the fence.
    :param inputs: The ``key="value"`` pairs of the fence.
    :param options: The options for the formatter, filled in place with the
        ``source`` that the copy holds.
    :param root: The directory that the path of the copy starts from.
    :returns: ``True`` when the fence names a copy, so that ``format_copy``
        renders it. ``False`` leaves the fence to the default formatter.
    """
    if COPY_ATTRIBUTE not in inputs:
        return False
    copy = root / inputs[COPY_ATTRIBUTE]
    options["source"] = copy.read_text(encoding="utf-8").removesuffix("\n")
    return True


def format_copy(
    _source: str,
    _language: str,
    _class_name: str,
    options: dict[str, str],
    *_: object,
    **__: object,
) -> str:
    """Format the colored copy of a ``text`` fence (a superfences ``format``).

    :param _source: The plain text of the fence, which the copy replaces.
    :param _language: The language of the fence.
    :param _class_name: The class of the fence.
    :param options: The options that ``read_copy`` filled.
    :returns: A ``highlight`` block that holds the copy as colored HTML.
    """
    return format_fence(options["source"])


class _FenceOptions(Protocol):
    """The part of the MkDocs configuration that holds the extension options."""

    config_file_path: str
    mdx_configs: dict[str, dict[str, list[dict[str, object]]]]


def on_config[ConfigT: _FenceOptions](config: ConfigT) -> ConfigT:
    """Register the fences of terminal output with superfences (MkDocs hook).

    The ``ansi`` fence shows its own text with color. The ``text`` fence
    shows the colored copy that it names, and any other ``text`` block stays
    as it was.

    :param config: The MkDocs configuration, which lists
        ``pymdownx.superfences``.
    :returns: The configuration with the fences added.
    """
    root = Path(config.config_file_path).parent
    options = config.mdx_configs.setdefault("pymdownx.superfences", {})
    options.setdefault("custom_fences", []).extend(
        [
            {"name": "ansi", "class": "ansi", "format": format_fence},
            {
                "name": "text",
                "class": "ansi",
                "format": format_copy,
                "validator": partial(read_copy, root=root),
            },
        ]
    )
    return config
