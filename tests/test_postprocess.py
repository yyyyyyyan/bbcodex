"""Test the post-processing module for Markdown block spacing."""

from __future__ import annotations

import contextlib
import multiprocessing
import resource
from typing import Any, TYPE_CHECKING

import pytest

from bbcodex import BBCode
from bbcodex.parser import MAX_NESTING_DEPTH
from bbcodex.postprocess import guard_bare_urls, normalize_block_spacing
from tests.conftest import assert_scales_linearly

if TYPE_CHECKING:
    from multiprocessing.queues import Queue


class TestNormalizeBlockSpacing:
    """Normalize blank lines around block-level Markdown elements."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "line one\nline two\nline three",
                "line one\n\nline two\n\nline three",
                id="single-newline-becomes-paragraph-break",
            ),
            pytest.param(
                "line one\n\nline two",
                "line one\n\nline two",
                id="existing-blank-line-kept",
            ),
            pytest.param("a\n\n\n\n\nb", "a\n\nb", id="excess-blank-lines-collapse"),
            pytest.param("", "", id="empty"),
            pytest.param(
                "paragraph\n# Heading\nparagraph",
                "paragraph\n\n# Heading\n\nparagraph",
                id="heading",
            ),
            *[
                pytest.param(
                    f"text\n{'#' * level} Heading\ntext",
                    f"text\n\n{'#' * level} Heading\n\ntext",
                    id=f"heading-level-{level}",
                )
                for level in range(2, 7)
            ],
            pytest.param(
                "paragraph\n```\ncode\n```\nparagraph",
                "paragraph\n\n```\ncode\n```\n\nparagraph",
                id="fenced-code-block",
            ),
            pytest.param(
                "```\n    indented\n  also indented\n```",
                "```\n    indented\n  also indented\n```",
                id="fenced-indentation-kept",
            ),
            pytest.param(
                "```\n  code with trailing   \n```",
                "```\n  code with trailing   \n```",
                id="fenced-trailing-spaces-kept",
            ),
            pytest.param(
                "```\n**bold**\n```", "```\n**bold**\n```", id="fenced-bold-kept"
            ),
            pytest.param(
                "```\n    ```\n    code\n```",
                "```\n    ```\n    code\n```",
                id="indented-fence-does-not-close",
            ),
            pytest.param(
                "paragraph\n> quote",
                "paragraph\n\n> quote",
                id="blank-line-before-blockquote",
            ),
            pytest.param(
                "> quote\nparagraph",
                "> quote\n\nparagraph",
                id="blank-line-after-blockquote",
            ),
            pytest.param(
                "> [!NOTE]\n>\n> body",
                "> [!NOTE]\n>\n> body",
                id="bare-quote-line-inside-blockquote",
            ),
            pytest.param(
                ">\n> a\n>\ntext",
                ">\n> a\n\ntext",
                id="bare-quote-line-then-paragraph",
            ),
            pytest.param(
                "text\n>\n> a",
                "text\n\n>\n> a",
                id="paragraph-then-bare-quote-line",
            ),
            pytest.param(
                "paragraph\n<details>\ncontent\n</details>\nparagraph",
                "paragraph\n\n<details>\n\ncontent\n\n</details>\n\nparagraph",
                id="html-block",
            ),
            pytest.param(
                "paragraph\n- item 1\n- item 2",
                "paragraph\n\n- item 1\n- item 2",
                id="blank-line-before-list",
            ),
            pytest.param(
                "paragraph\n1. first\n1. second",
                "paragraph\n\n1. first\n1. second",
                id="blank-line-before-ordered-list",
            ),
            pytest.param(
                "- item 1\n- item 2\n- item 3",
                "- item 1\n- item 2\n- item 3",
                id="list-items-stay-together",
            ),
            pytest.param(
                "    some text\n  more text",
                "    some text\n\n  more text",
                id="leading-whitespace-kept",
            ),
            pytest.param(
                "some text   \nmore text  ",
                "some text\n\nmore text",
                id="trailing-whitespace-stripped",
            ),
            pytest.param(
                "**Cell1** **Cell2** ",
                "**Cell1** **Cell2**",
                id="interior-spaces-kept",
            ),
        ],
    )
    def test_normalizes(self, text: str, expected: str) -> None:
        """Return the text with one blank line between blocks and none inside one."""
        assert normalize_block_spacing(text) == expected

    @pytest.mark.parametrize(
        ("trailing_newline", "expected"),
        [(True, "paragraph\n\n# Heading\n"), (False, "paragraph\n\n# Heading")],
        ids=["requested", "default"],
    )
    def test_trailing_newline(self, *, trailing_newline: bool, expected: str) -> None:
        """End the text with a newline only when the caller asks for one."""
        text = "paragraph\n# Heading"
        assert normalize_block_spacing(text, trailing_newline=trailing_newline) == (
            expected
        )


def _space_and_convert(text: str, results: Queue[Any]) -> None:
    """Put what spacing out and converting ``text`` give, under 1 GiB of memory."""
    with contextlib.suppress(ValueError, OSError):
        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    results.put([normalize_block_spacing(text), BBCode(escape=False).convert(text)])


def _run_limited(text: str) -> list[str]:
    """Space out ``text``, and convert it unescaped, in a child process with limits.

    The child may use 1 GiB of memory, and the results must come within 30
    seconds, or ``queue.Empty`` fails the test.

    :param text: The text to space out and convert.
    :returns: What ``normalize_block_spacing`` and ``convert`` returned.
    """
    context = multiprocessing.get_context("spawn")
    results = context.Queue()
    process = context.Process(target=_space_and_convert, args=(text, results))
    process.start()
    try:
        return [str(value) for value in results.get(timeout=30)]
    finally:
        process.kill()
        process.join()


class TestQuoteLines:
    """Space out the lines inside a block quote as the lines outside it."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "> line 1\n> line 2\n> line 3",
                "> line 1\n>\n> line 2\n>\n> line 3",
                id="lines-become-paragraphs",
            ),
            pytest.param(
                "> text\n> **b:**\n> > inner\n>\n> after",
                "> text\n>\n> **b:**\n>\n> > inner\n>\n> after",
                id="nested-quote-after-text",
            ),
            pytest.param("> > a\n> > b", "> > a\n> >\n> > b", id="nested-quote-lines"),
            pytest.param("> a\n>\n>\n>\n> b", "> a\n>\n> b", id="blank-lines-collapse"),
            pytest.param("> a\n>", "> a", id="trailing-blank-line-dropped"),
            pytest.param(">", ">", id="empty-quote"),
            pytest.param("> - a\n> - b", "> - a\n> - b", id="list-items-stay-together"),
            pytest.param(
                "> ```\n> x  \n>\n> y\n> ```\n> z",
                "> ```\n> x  \n>\n> y\n> ```\n>\n> z",
                id="fence-keeps-its-lines",
            ),
            pytest.param(
                "> [!NOTE]\n> a\n> b",
                "> [!NOTE]\n> a\n>\n> b",
                id="callout-type-stays-on-its-content",
            ),
            pytest.param(
                "> [!info]- Title\n> a",
                "> [!info]- Title\n> a",
                id="callout-with-title",
            ),
            pytest.param(
                "[!NOTE]\nbody", "[!NOTE]\n\nbody", id="callout-type-outside-a-quote"
            ),
            pytest.param(
                "> a\n> [!NOTE]\n> b",
                "> a\n>\n> [!NOTE]\n>\n> b",
                id="callout-type-later-in-a-quote",
            ),
            pytest.param(
                "> [!NOTE]\n> > a",
                "> [!NOTE]\n> > a",
                id="callout-type-then-a-nested-quote",
            ),
            pytest.param(
                "-\t> a\n    > b",
                "-\t> a\n    >\n    > b",
                id="tab-after-list-marker",
            ),
            pytest.param(
                "-\t> a\n  > b",
                "-\t> a\n  > b",
                id="narrower-indent-starts-a-quote",
            ),
            pytest.param(">!a\n>!b", ">!a\n\n>!b", id="spoiler-marker-is-not-a-quote"),
            pytest.param(
                "> a\n  > b", "> a\n  > b", id="other-indentation-starts-a-quote"
            ),
        ],
    )
    def test_normalizes(self, text: str, expected: str) -> None:
        """Put a ``>`` line between two lines of text in a quote."""
        assert normalize_block_spacing(text) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(">\t", ">", id="tab"),
            pytest.param("> \t", ">", id="space-and-tab"),
            pytest.param(">\t\t\n> b", ">\n> b", id="tabs-then-a-line"),
            pytest.param("-\t>\t", "-\t>", id="in-an-item"),
            pytest.param("  >\t", "  >", id="indented"),
        ],
    )
    def test_bare_marker_ends(self, text: str, expected: str) -> None:
        """Read a ``>`` with only spaces or tabs after it as an empty quote line.

        A child process runs the conversion with a time and a memory limit,
        so a loop that never moves on fails the test instead of hanging it.
        """
        assert _run_limited(text) == [expected, expected]

    def test_table_in_quote(self) -> None:
        """Keep the rows of a pipe table in a quote together."""
        text = "> | a |\n> | --- |\n> | b |"
        assert normalize_block_spacing(text, tables=True) == text

    def test_quotes_past_the_nesting_cap_keep_their_lines(self) -> None:
        """Leave the lines of a quote nested past the parser's cap as they are."""
        prefix = "> " * (MAX_NESTING_DEPTH + 1)
        text = f"{prefix}a\n{prefix}b"
        assert normalize_block_spacing(text) == text

    def test_nested_quotes_scale_linearly(self) -> None:
        """Space out quote markers that are not escaped in linear time."""
        assert_scales_linearly(
            lambda n: ("> " * n + "x\n") * 2,
            normalize_block_spacing,
            small=4_000,
            large=32_000,
        )


class TestPipeTableRows:
    """Keep the rows of a pipe table together when the flavor has tables."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "| a |\n| --- |\n| b |\n| c |",
                "| a |\n| --- |\n| b |\n| c |",
                id="rows-kept",
            ),
            pytest.param(
                "| a |\n| --- |\n| b |\ntext",
                "| a |\n| --- |\n| b |\n\ntext",
                id="text-after-ends-table",
            ),
            pytest.param(
                "| a |\n| --- |\n\n| b |",
                "| a |\n| --- |\n\n| b |",
                id="blank-line-ends-table",
            ),
            pytest.param(
                "| a |\n| b |",
                "| a |\n\n| b |",
                id="no-delimiter-row",
            ),
            pytest.param(
                "| a |\n| --- |\n| b |\n| --- |",
                "| a |\n| --- |\n| b |\n| --- |",
                id="delimiter-shaped-body-row",
            ),
            pytest.param(
                "- | a |\n  | --- |\n  | b |",
                "- | a |\n  | --- |\n  | b |",
                id="in-list-item",
            ),
        ],
    )
    def test_with_tables(self, text: str, expected: str) -> None:
        """Start a table at a delimiter row under a ``|`` line, and end it at text."""
        assert normalize_block_spacing(text, tables=True) == expected

    def test_without_tables(self) -> None:
        """Give each line its own paragraph when the flavor has no tables."""
        text = "| a |\n| --- |\n| b |"
        assert normalize_block_spacing(text) == "| a |\n\n| --- |\n\n| b |"


class TestFenceInListItem:
    """Keep a fenced block that opens on a list item line as one block."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "- one\n- ```\n  a\n  b\n  ```\n- two",
                "- one\n- ```\n  a\n  b\n  ```\n- two",
                id="content-lines-get-no-breaks",
            ),
            pytest.param(
                "1. ```\n   a\n   ```\nafter",
                "1. ```\n   a\n   ```\n\nafter",
                id="ordered-item-closed-by-indented-fence",
            ),
            pytest.param(
                "intro\n- ```\n  a\n  ```",
                "intro\n\n- ```\n  a\n  ```",
                id="text-before-the-item",
            ),
            pytest.param(
                "```a``b```\nx\ny",
                "```a``b```\n\nx\n\ny",
                id="span-at-line-start-is-not-a-fence",
            ),
            pytest.param(
                "- ```a``b```\nx\ny",
                "- ```a``b```\n\nx\n\ny",
                id="span-after-list-marker-is-not-a-fence",
            ),
            pytest.param(
                "```\na\n```b\nc\n```\nafter",
                "```\na\n```b\nc\n```\n\nafter",
                id="fence-line-with-text-does-not-close",
            ),
            pytest.param(
                "- > a\n  > b",
                "- > a\n  >\n  > b",
                id="blockquote-in-item-stays-one-quote",
            ),
            pytest.param(
                "- ```\n  a\n  ```\n- two",
                "- ```\n  a\n  ```\n- two",
                id="next-item-stays-tight",
            ),
            pytest.param(
                "- ```\n  a\n  ```\nafter",
                "- ```\n  a\n  ```\n\nafter",
                id="paragraph-after-item-is-separated",
            ),
            pytest.param(
                "- - ```\n    x\n    y\n    ```",
                "- - ```\n    x\n    y\n    ```",
                id="fence-opens-a-nested-item",
            ),
            pytest.param(
                "- a\n\n     ```\n     x\n     y\n     ```\nb",
                "- a\n\n     ```\n     x\n     y\n     ```\n\nb",
                id="indented-fence-in-an-item",
            ),
            pytest.param(
                "   ```\na\n    ```\nb\n```",
                "   ```\na\n    ```\nb\n```",
                id="top-level-closer-indented-four-is-code",
            ),
        ],
    )
    def test_normalizes(self, text: str, expected: str) -> None:
        """Treat the fence as one block that starts on the item's line."""
        assert normalize_block_spacing(text) == expected


class TestListMarkersStayLinear:
    """Read a line of many list markers in time linear in its length."""

    @pytest.mark.parametrize(
        "marker", ["-    ", "1.   ", "- "], ids=["wide-bullet", "number", "bullet"]
    )
    def test_marker_run_without_a_fence(self, marker: str) -> None:
        """Read markers that end in text, not a fence, without backtracking."""
        assert_scales_linearly(
            lambda n: marker * n + "x",
            normalize_block_spacing,
            small=4_000,
            large=32_000,
        )


class TestGuardBareUrls:
    """Keep backslashes and entities out of the bare URLs that GFM links."""

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            pytest.param(
                "\\[url\\]https://e.com\\[/url\\]",
                "\\[url\\]<https://e.com>\\[/url\\]",
                id="tag-after-a-url",
            ),
            pytest.param(
                "https://e.com/\\~u", "<https://e.com/~u>", id="escape-in-a-url"
            ),
            pytest.param(
                "https://e.com/a\\_", "<https://e.com/a>\\_", id="punctuation"
            ),
            pytest.param("see https://e.com\\*", "see <https://e.com>\\*", id="after"),
            pytest.param(
                "a\\https://e.com\\[", "a\\\\<https://e.com>\\[", id="backslash-before"
            ),
            pytest.param(
                "&lt;https://e.com>", "&lt;<https://e.com>>", id="angle-brackets"
            ),
            pytest.param(
                "https://e.com&lt;b", "<https://e.com>&lt;b", id="entity-after"
            ),
            pytest.param(
                "https://e.com/?a&amp;b x",
                "<https://e.com/?a>&amp;b x",
                id="entity-in-a-url",
            ),
            pytest.param("HTTPS://E.COM\\[", "<HTTPS://E.COM>\\[", id="upper-case"),
            pytest.param("ftp://e.com\\[", "<ftp://e.com>\\[", id="ftp"),
            pytest.param(
                "(https://e.com/a_(b))\\*",
                "(<https://e.com/a_(b)>)\\*",
                id="parentheses",
            ),
            pytest.param("https://e.com,|\\[", "<https://e.com>,|\\[", id="pipe"),
            pytest.param(
                "https://e.com\\[https://f.com\\]",
                "<https://e.com>\\[<https://f.com>\\]",
                id="two-urls",
            ),
            pytest.param(
                "**https://e.com**\\[",
                "**<https://e.com>**\\[",
                id="escape-after-markup",
            ),
            pytest.param(
                "www.e.com\\[x\\]", "[www.e.com](http://www.e.com)\\[x\\]", id="www"
            ),
            pytest.param(
                "www.e.com(\\_",
                "[www.e.com(](http://www.e.com%28)\\_",
                id="www-parenthesis",
            ),
            pytest.param(
                "a \\_www.e.com/\\_x",
                "a \\_[www.e.com/\\_x](http://www.e.com/_x)",
                id="www-after-an-escape",
            ),
            pytest.param("www.\\[x", "www\\.\\[x", id="www-without-a-domain"),
            pytest.param(
                "\\[www.e.com\\]", "\\[www.e.com\\]", id="www-after-a-bracket"
            ),
            pytest.param("awww.e.com\\[", "awww.e.com\\[", id="www-in-a-word"),
            pytest.param(
                "xhttps://e.com\\[", "xhttps://e.com\\[", id="scheme-in-a-word"
            ),
            pytest.param("https://a_b.c_d\\[", "https://a_b.c_d\\[", id="no-host"),
            pytest.param("https://.e.com\\[", "https://.e.com\\[", id="no-host-start"),
            pytest.param(
                "https://e.com/a_b. x", "https://e.com/a_b. x", id="no-escape"
            ),
            pytest.param(
                "[see https://e.com\\*](https://x)",
                "[see https://e.com\\*](https://x)",
                id="in-link-text",
            ),
            pytest.param(
                "![https://e.com\\*](https://x)",
                "![https://e.com\\*](https://x)",
                id="in-image-text",
            ),
            pytest.param(
                "[a](https://x/(b)) https://e.com\\*",
                "[a](https://x/(b)) <https://e.com>\\*",
                id="after-a-link",
            ),
            pytest.param(
                "`https://e.com\\[` x", "`https://e.com\\[` x", id="in-a-code-span"
            ),
            pytest.param(
                "``a`https://e.com\\[``",
                "``a`https://e.com\\[``",
                id="in-a-longer-code-span",
            ),
            pytest.param(
                "<https://e.com/a>\\[", "<https://e.com/a>\\[", id="in-an-autolink"
            ),
            pytest.param(
                '<a href="https://e.com\\[">',
                '<a href="https://e.com\\[">',
                id="in-a-tag",
            ),
        ],
    )
    def test_wraps_a_url_that_would_take_an_escape(
        self, line: str, expected: str
    ) -> None:
        """Write a bare URL that GFM would link with an escape as an autolink."""
        assert guard_bare_urls(line) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("> https://e.com\\[", "> <https://e.com>\\[", id="quote"),
            pytest.param("- https://e.com\\[", "- <https://e.com>\\[", id="list-item"),
            pytest.param(
                "```\nhttps://e.com\\[\n```",
                "```\nhttps://e.com\\[\n```",
                id="fence",
            ),
            pytest.param(
                "<td>https://e.com&amp;</td>",
                "<td>https://e.com&amp;</td>",
                id="html-block",
            ),
        ],
    )
    def test_guards_every_line_outside_code(self, text: str, expected: str) -> None:
        """Guard the lines of quotes and lists, and leave code and HTML blocks alone."""
        assert normalize_block_spacing(text, autolinks=True) == expected

    def test_needs_autolinks(self) -> None:
        """Leave bare URLs alone on a flavor that doesn't link them."""
        line = "https://e.com\\["
        assert normalize_block_spacing(line) == line

    @pytest.mark.parametrize(
        "unit",
        [
            "https://e.com\\[",
            "https://e.com>\\[",
            "www.e.com/\\_ ",
            "\\[https://e.com",
            "a.b/https://\\[",
            "[https://e.com\\*",
            "`https://e.com\\[",
            "https://a_b.c_d/",
            "https://e.com/x",
        ],
    )
    def test_time_is_linear(self, unit: str) -> None:
        """Guard a line of many URLs in time that grows linearly with its length."""
        assert_scales_linearly(
            lambda n: unit * n + "\\[", guard_bare_urls, small=2_000, large=16_000
        )
