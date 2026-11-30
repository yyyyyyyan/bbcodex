"""Test the post-processing module for Markdown block spacing."""

from __future__ import annotations

import pytest

from bbcodex.postprocess import normalize_block_spacing
from tests.conftest import assert_scales_linearly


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
                "> line 1\n> line 2\n> line 3",
                "> line 1\n> line 2\n> line 3",
                id="blockquote-lines-stay-together",
            ),
            pytest.param(
                "> [!NOTE]\n>\n> body",
                "> [!NOTE]\n>\n> body",
                id="bare-quote-line-inside-blockquote",
            ),
            pytest.param(
                ">\n> a\n>\ntext",
                ">\n> a\n>\n\ntext",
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
                "- > a\n  > b", "- > a\n  > b", id="blockquote-in-item-stays-one-quote"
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
