"""Test the post-processing module for Markdown block spacing."""

from __future__ import annotations

from bbcodex.postprocess import normalize_block_spacing


class TestNormalizeBlockSpacing:
    """Normalize blank lines around block-level Markdown elements."""

    def test_single_newline_becomes_paragraph_break(self) -> None:
        """Insert blank line between consecutive non-blank lines."""
        text = "line one\nline two\nline three"
        result = normalize_block_spacing(text)
        assert result == "line one\n\nline two\n\nline three"

    def test_existing_blank_line_preserved(self) -> None:
        """Do not double existing blank lines."""
        text = "line one\n\nline two"
        result = normalize_block_spacing(text)
        assert result == "line one\n\nline two"

    def test_heading_gets_blank_lines(self) -> None:
        """Insert blank lines before and after headings."""
        text = "paragraph\n# Heading\nparagraph"
        result = normalize_block_spacing(text)
        assert result == "paragraph\n\n# Heading\n\nparagraph"

    def test_fenced_code_block_gets_blank_lines(self) -> None:
        """Insert blank lines before and after fenced code blocks."""
        text = "paragraph\n```\ncode\n```\nparagraph"
        result = normalize_block_spacing(text)
        assert result == "paragraph\n\n```\ncode\n```\n\nparagraph"

    def test_code_block_content_preserved(self) -> None:
        """Preserve content inside fenced code blocks without inserting blanks."""
        text = "```\n    indented\n  also indented\n```"
        result = normalize_block_spacing(text)
        assert "    indented\n  also indented" in result

    def test_blockquote_gets_blank_line_before(self) -> None:
        """Insert blank line before blockquote."""
        text = "paragraph\n> quote"
        result = normalize_block_spacing(text)
        assert result == "paragraph\n\n> quote"

    def test_blockquote_gets_blank_line_after(self) -> None:
        """Insert blank line after blockquote followed by paragraph."""
        text = "> quote\nparagraph"
        result = normalize_block_spacing(text)
        assert result == "> quote\n\nparagraph"

    def test_consecutive_blockquote_lines_no_extra_blank(self) -> None:
        """Do not insert blank lines between consecutive blockquote lines."""
        text = "> line 1\n> line 2\n> line 3"
        result = normalize_block_spacing(text)
        assert result == "> line 1\n> line 2\n> line 3"

    def test_empty_quote_line_stays_inside_the_blockquote(self) -> None:
        """Keep a bare ``>`` line between quote lines with no blank line around it."""
        text = "> [!NOTE]\n>\n> body"
        assert normalize_block_spacing(text) == text

    def test_bare_quote_line_gets_blank_line_before_a_paragraph(self) -> None:
        """Separate a quote that ends in a bare ``>`` line from the next paragraph."""
        assert normalize_block_spacing(">\n> a\n>\ntext") == ">\n> a\n>\n\ntext"

    def test_bare_quote_line_gets_blank_line_after_a_paragraph(self) -> None:
        """Separate a paragraph from a quote that starts with a bare ``>`` line."""
        assert normalize_block_spacing("text\n>\n> a") == "text\n\n>\n> a"

    def test_html_block_gets_blank_lines(self) -> None:
        """Insert blank lines around HTML detail blocks."""
        text = "paragraph\n<details>\ncontent\n</details>\nparagraph"
        result = normalize_block_spacing(text)
        assert "\n\n<details>\n" in result
        assert "\n</details>\n\n" in result

    def test_list_after_non_list_gets_blank_line(self) -> None:
        """Insert blank line before list items preceded by non-list content."""
        text = "paragraph\n- item 1\n- item 2"
        result = normalize_block_spacing(text)
        assert result == "paragraph\n\n- item 1\n- item 2"

    def test_consecutive_list_items_no_extra_blank(self) -> None:
        """Do not insert blank lines between consecutive list items."""
        text = "- item 1\n- item 2\n- item 3"
        result = normalize_block_spacing(text)
        assert result == "- item 1\n- item 2\n- item 3"

    def test_preserves_leading_whitespace(self) -> None:
        """Preserve leading whitespace from non-code lines."""
        text = "    some text\n  more text"
        result = normalize_block_spacing(text)
        assert "    some text" in result
        assert "  more text" in result

    def test_strips_trailing_whitespace(self) -> None:
        """Strip trailing whitespace from all lines."""
        text = "some text   \nmore text  "
        result = normalize_block_spacing(text)
        assert result == "some text\n\nmore text"

    def test_collapses_excess_blank_lines(self) -> None:
        """Collapse multiple consecutive blank lines to one."""
        text = "a\n\n\n\n\nb"
        result = normalize_block_spacing(text)
        assert result == "a\n\nb"

    def test_empty_input(self) -> None:
        """Return empty string for empty input."""
        assert normalize_block_spacing("") == ""

    def test_ordered_list_after_paragraph(self) -> None:
        """Insert blank line before ordered list preceded by paragraph."""
        text = "paragraph\n1. first\n1. second"
        result = normalize_block_spacing(text)
        assert result == "paragraph\n\n1. first\n1. second"

    def test_heading_levels(self) -> None:
        """Handle all heading levels."""
        for level in range(1, 7):
            prefix = "#" * level
            text = f"text\n{prefix} Heading\ntext"
            result = normalize_block_spacing(text)
            assert f"\n\n{prefix} Heading\n\n" in result

    def test_preserves_trailing_newline(self) -> None:
        """Preserve trailing newline when requested."""
        text = "paragraph\n# Heading"
        result = normalize_block_spacing(text, trailing_newline=True)
        assert result.endswith("\n")

    def test_no_trailing_newline_by_default(self) -> None:
        """Do not add trailing newline by default."""
        text = "paragraph\n# Heading"
        result = normalize_block_spacing(text)
        assert not result.endswith("\n")

    def test_preserves_interior_spaces(self) -> None:
        """Preserve trailing spaces that separate inline content."""
        text = "**Cell1** **Cell2** "
        result = normalize_block_spacing(text)
        assert result == "**Cell1** **Cell2**"

    def test_preserves_fenced_content_verbatim(self) -> None:
        """Preserve fenced code block content without any stripping."""
        text = "```\n  code with trailing   \n```"
        result = normalize_block_spacing(text)
        assert "  code with trailing   " in result

    def test_bold_inside_fenced_code_not_separated(self) -> None:
        """Do not insert blank lines inside fenced code blocks."""
        text = "```\n**bold**\n```"
        result = normalize_block_spacing(text)
        assert result == "```\n**bold**\n```"

    def test_indented_fence_inside_code_block(self) -> None:
        """Do not close fence on indented fence marker inside code block."""
        text = "```\n    ```\n    code\n```"
        result = normalize_block_spacing(text)
        assert "    ```\n    code" in result


class TestFenceInListItem:
    """Keep a fenced block that opens on a list item line as one block."""

    def test_content_lines_get_no_paragraph_breaks(self) -> None:
        """Leave the lines of a fence that opens after a list marker as they are."""
        text = "- one\n- ```\n  a\n  b\n  ```\n- two"
        result = normalize_block_spacing(text)
        assert result == "- one\n- ```\n  a\n  b\n  ```\n- two"

    def test_ordered_item_fence_is_closed_by_the_indented_fence(self) -> None:
        """Close the block at the fence indented under the item."""
        text = "1. ```\n   a\n   ```\nafter"
        result = normalize_block_spacing(text)
        assert result == "1. ```\n   a\n   ```\n\nafter"

    def test_text_before_the_item_gets_a_blank_line(self) -> None:
        """Separate a list that opens with a fence from the paragraph before it."""
        text = "intro\n- ```\n  a\n  ```"
        result = normalize_block_spacing(text)
        assert result == "intro\n\n- ```\n  a\n  ```"

    def test_backtick_span_at_line_start_is_not_a_fence(self) -> None:
        """Keep paragraph breaks after a code span that starts with three backticks."""
        text = "```a``b```\nx\ny"
        assert normalize_block_spacing(text) == "```a``b```\n\nx\n\ny"

    def test_backtick_span_after_a_list_marker_is_not_a_fence(self) -> None:
        """Keep paragraph breaks after a list item that opens with a long span."""
        text = "- ```a``b```\nx\ny"
        assert normalize_block_spacing(text) == "- ```a``b```\n\nx\n\ny"

    def test_fence_line_with_text_does_not_close_a_fence(self) -> None:
        """Close a fence only on a line that holds nothing but the fence."""
        text = "```\na\n```b\nc\n```\nafter"
        assert normalize_block_spacing(text) == "```\na\n```b\nc\n```\n\nafter"

    def test_blockquote_in_a_list_item_stays_one_quote(self) -> None:
        """Keep the lines of a quote that opens a list item together."""
        text = "- > a\n  > b"
        assert normalize_block_spacing(text) == "- > a\n  > b"

    def test_fence_in_an_item_leaves_the_next_item_tight(self) -> None:
        """Add no blank line between a fenced item and the item after it."""
        text = "- ```\n  a\n  ```\n- two"
        assert normalize_block_spacing(text) == "- ```\n  a\n  ```\n- two"

    def test_fence_in_an_item_still_separates_other_text(self) -> None:
        """Add a blank line after a fenced item when a paragraph follows."""
        text = "- ```\n  a\n  ```\nafter"
        assert normalize_block_spacing(text) == "- ```\n  a\n  ```\n\nafter"
