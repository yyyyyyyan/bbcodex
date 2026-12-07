"""Test the MkDocs hook that shows terminal output with its colors."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING

import pytest

from scripts.ansi_hook import (
    format_copy,
    format_fence,
    on_config,
    read_copy,
    strip_ansi,
    to_html,
)

if TYPE_CHECKING:
    from pathlib import Path

ESC = "\x1b"


@dataclass
class FakeConfig:
    """The part of the MkDocs configuration that the hook changes."""

    config_file_path: str = "/repo/mkdocs.yml"
    mdx_configs: dict[str, dict[str, list[dict[str, object]]]] = field(
        default_factory=dict
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("plain", "plain", id="no-escape"),
        pytest.param(f"{ESC}[1;33mUsage:{ESC}[0m run", "Usage: run", id="color"),
        pytest.param(f"{ESC}[2K{ESC}[1Aup", "up", id="cursor-codes"),
        pytest.param(
            f"{ESC}]8;;https://example.com{ESC}\\link{ESC}]8;;{ESC}\\",
            "link",
            id="hyperlink-string-terminator",
        ),
        pytest.param(
            f"{ESC}]8;;https://example.com\x07link{ESC}]8;;\x07",
            "link",
            id="hyperlink-bell-terminator",
        ),
        pytest.param(f"a{ESC}cb", "acb", id="escape-and-a-letter-outside-the-sets"),
        pytest.param(f"a{ESC}", "a", id="lone-escape"),
    ],
)
def test_strip_ansi_leaves_the_text_a_reader_sees(text: str, expected: str) -> None:
    """Escape sequences of every kind leave no trace in the text."""
    assert strip_ansi(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("a < b & c", "a &lt; b &amp; c", id="escapes-html"),
        pytest.param(
            f"{ESC}[31m✗ {ESC}[0mError",
            '<span class="ansi-red">✗ </span>Error',
            id="color-then-reset",
        ),
        pytest.param(
            f"{ESC}[1;33mUsage:{ESC}[0m",
            '<span class="ansi-bold ansi-yellow">Usage:</span>',
            id="bold-and-color-in-one-sequence",
        ),
        pytest.param(
            f"{ESC}[1mA{ESC}[36mB{ESC}[0m",
            '<span class="ansi-bold">A</span>'
            '<span class="ansi-bold ansi-cyan">B</span>',
            id="styles-add-up-until-a-reset",
        ),
        pytest.param(
            f"{ESC}[1;31mA{ESC}[22mB{ESC}[39mC",
            '<span class="ansi-bold ansi-red">A</span><span class="ansi-red">B</span>C',
            id="bold-off-and-default-color",
        ),
        pytest.param(
            f"{ESC}[2;3;4mA{ESC}[23;24mB{ESC}[m",
            '<span class="ansi-dim ansi-italic ansi-underline">A</span>'
            '<span class="ansi-dim">B</span>',
            id="italic-and-underline-off-and-bare-reset",
        ),
        pytest.param(
            f"{ESC}[91mhot{ESC}[0m",
            '<span class="ansi-bright-red">hot</span>',
            id="bright-color",
        ),
        pytest.param(
            f"{ESC}[7m{ESC}[38;5;196mA{ESC}[0m",
            "A",
            id="unknown-codes-are-dropped",
        ),
        pytest.param(
            f"{ESC}[38;5;1mA{ESC}[0m", "A", id="256-color-arguments-are-skipped"
        ),
        pytest.param(
            f"{ESC}[38;2;0;31;4mA{ESC}[0m", "A", id="truecolor-arguments-are-skipped"
        ),
        pytest.param(
            f"{ESC}[48;5;32mA{ESC}[0m", "A", id="background-arguments-are-skipped"
        ),
        pytest.param(
            f"{ESC}[1;38;5;2;4mA{ESC}[0m",
            '<span class="ansi-bold ansi-underline">A</span>',
            id="codes-after-the-arguments-still-apply",
        ),
        pytest.param(f"{ESC}[38mA{ESC}[0m", "A", id="color-code-with-no-arguments"),
        pytest.param(
            f"{ESC}[38;9;31mA{ESC}[0m",
            '<span class="ansi-red">A</span>',
            id="unknown-color-mode-drops-only-the-mode",
        ),
        pytest.param(
            f"{ESC}[2K{ESC}[1;32mok",
            '<span class="ansi-bold ansi-green">ok</span>',
            id="unclosed-style-closes-at-the-end",
        ),
        pytest.param(
            f"{ESC}]8;;https://example.com{ESC}\\link",
            "link",
            id="hyperlink-is-dropped",
        ),
    ],
)
def test_to_html_gives_each_style_a_span(text: str, expected: str) -> None:
    """Text is escaped and each change of style opens a span of its own."""
    assert to_html(text) == expected


def test_format_fence_takes_the_arguments_that_superfences_passes() -> None:
    """The formatter takes the source, then four positional values and keywords."""
    html = format_fence(
        f"{ESC}[31mx{ESC}[0m",
        "ansi",
        "ansi",
        {},
        None,
        classes=[],
        id_value="",
        attrs={},
    )
    assert html == (
        '<div class="highlight ansi"><pre><code>'
        '<span class="ansi-red">x</span></code></pre></div>'
    )


@pytest.mark.parametrize(
    ("existing", "names"),
    [
        pytest.param({}, ["ansi", "text"], id="no-superfences-options"),
        pytest.param(
            {
                "pymdownx.superfences": {
                    "custom_fences": [{"name": "mermaid", "class": "mermaid"}]
                }
            },
            ["mermaid", "ansi", "text"],
            id="other-custom-fences",
        ),
    ],
)
def test_on_config_adds_the_fences_and_keeps_the_others(
    existing: dict[str, dict[str, list[dict[str, object]]]], names: list[str]
) -> None:
    """The ansi and text fences join the custom fences that the site already has."""
    config = on_config(FakeConfig(mdx_configs=existing))
    fences = config.mdx_configs["pymdownx.superfences"]["custom_fences"]
    assert [fence["name"] for fence in fences] == names
    assert fences[-2] == {"name": "ansi", "class": "ansi", "format": format_fence}


def test_on_config_reads_copies_from_the_directory_of_the_configuration(
    tmp_path: Path,
) -> None:
    """The path in ``data-ansi`` starts from the directory of ``mkdocs.yml``."""
    (tmp_path / "out.ansi").write_text("copy\n", encoding="utf-8")
    config = on_config(FakeConfig(config_file_path=str(tmp_path / "mkdocs.yml")))
    text_fence = config.mdx_configs["pymdownx.superfences"]["custom_fences"][-1]
    validator = text_fence["validator"]
    assert isinstance(validator, partial)
    options: dict[str, str] = {}
    assert validator("text", {"data-ansi": "out.ansi"}, options, {}, None)
    assert options == {"source": "copy"}


def test_read_copy_leaves_a_text_fence_without_a_copy_alone(tmp_path: Path) -> None:
    """A text block that names no copy goes to the default formatter."""
    options: dict[str, str] = {}
    assert not read_copy("text", {"title": "x"}, options, {}, None, root=tmp_path)
    assert options == {}


def test_read_copy_gives_the_formatter_the_text_of_the_copy(tmp_path: Path) -> None:
    """The copy's text, without the line end of the file, becomes the source."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "out.ansi").write_text(
        f"{ESC}[32m✓ {ESC}[0mDone\n", encoding="utf-8"
    )
    options: dict[str, str] = {}
    inputs = {"data-ansi": "docs/out.ansi"}
    assert read_copy("text", inputs, options, {}, None, root=tmp_path)
    assert options == {"source": f"{ESC}[32m✓ {ESC}[0mDone"}


def test_format_copy_shows_the_copy_in_place_of_the_plain_text() -> None:
    """The plain text of the fence gives way to the colored copy."""
    html = format_copy(
        "✓ Done",
        "text",
        "ansi",
        {"source": f"{ESC}[32m✓ {ESC}[0mDone"},
        None,
        classes=[],
        id_value="",
        attrs={},
    )
    assert html == (
        '<div class="highlight ansi"><pre><code>'
        '<span class="ansi-green">✓ </span>Done</code></pre></div>'
    )
