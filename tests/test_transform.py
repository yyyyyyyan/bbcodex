"""Test transform engine (AST to Markdown)."""

from __future__ import annotations

import dataclasses
import itertools
import re
import sys
from types import MappingProxyType
from typing import Any, cast, TYPE_CHECKING

import pytest

from bbcodex import BBCode, PresetDef, ValidationIssue
from bbcodex.ast import TagNode, TextNode
from bbcodex.escape import PROTECT_CLOSE, PROTECT_OPEN, TEXT_CLOSE, TEXT_OPEN
from bbcodex.exceptions import OutputTooLargeError, UnknownTagError
from bbcodex.parser import ItemRule, parse, TagEnds
from bbcodex.profiles import _parse_role_def, load_profile
from bbcodex.transform import (
    _literal_head,
    _parse_template,
    apply_regex_tags,
    item_rules,
    mask_regex_tags,
    parse_attrs,
    regex_role_replacement,
    restore_regex_tags,
    TagDef,
    transform,
)
from tests.conftest import (
    ALL_PRESETS,
    assert_scales_linearly,
    COMMON_PROFILES,
    golden_cases,
    read_fixture,
    SITE_PROFILE,
)

transform_module = sys.modules["bbcodex.transform"]

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from bbcodex.ast import Node
    from bbcodex.transform import UnknownTagStrategy


def _wrap(name: str, text: str, attr: str | None = None) -> tuple[Node, ...]:
    """Build one tag around one piece of text."""
    return (TagNode(name, attr, (TextNode(text, 3),), position=0),)


_NOTE_TAGS = {
    "note": TagDef(
        template="> **Note:**\n{content}",
        template_inline="**{content}**",
        content_prefix="> ",
    )
}
_CODE_TAGS = {
    "code": TagDef(template="`{content}`", template_block="```\n{content}\n```")
}
_URL_TAGS = {
    "url": TagDef(
        template_with_attr="[{content}]({attr})", template_no_attr="<{content}>"
    )
}
_BOLD = TagDef(template="**{content}**")
_BOLD_DISTRIBUTED = TagDef(template="**{content}**", distribute=True)


class TestTemplates:
    """Pick a tag's template, and fill it with its content and attribute."""

    @pytest.mark.parametrize(
        ("tags", "nodes", "expected"),
        [
            pytest.param({"b": _BOLD}, _wrap("b", "hello"), "**hello**", id="bold"),
            pytest.param(
                {"i": TagDef(template="*{content}*")},
                _wrap("i", "hello"),
                "*hello*",
                id="italic",
            ),
            pytest.param(
                {"hr": TagDef(template="---", self_closing=True)},
                (TagNode("hr", None, (), self_closing=True, position=0),),
                "---",
                id="self-closing",
            ),
            pytest.param(
                {"url": TagDef(template="[{content}]({attr})")},
                _wrap("url", "link", "https://x.com"),
                "[link](https://x.com)",
                id="content-and-attribute",
            ),
            pytest.param(
                {"b": _BOLD},
                (TagNode("b", None, (), position=0),),
                "****",
                id="empty-content",
            ),
            pytest.param(
                {"url": TagDef(template="[{content}]({attr})")},
                _wrap("url", "link"),
                "[link]()",
                id="missing-attribute-is-empty",
            ),
            pytest.param(
                {"img": TagDef(template="![img]({attr})", self_closing=True)},
                (TagNode("img", "photo.png", (), self_closing=True, position=0),),
                "![img](photo.png)",
                id="self-closing-with-attribute",
            ),
            pytest.param({}, (TextNode("hello world", 0),), "hello world", id="text"),
            pytest.param(
                {"b": TagDef()},
                _wrap("b", "text"),
                "[b]text[/b]",
                id="no-template-is-unknown",
            ),
            pytest.param(
                {
                    "url": TagDef(
                        template="DEFAULT", template_with_attr="[{content}]({attr})"
                    )
                },
                _wrap("url", "link", "https://x.com"),
                "[link](https://x.com)",
                id="with-attribute-when-attribute-present",
            ),
            pytest.param(
                {"url": TagDef(template="DEFAULT", template_no_attr="<{content}>")},
                _wrap("url", "https://x.com"),
                "<https://x.com>",
                id="no-attribute-when-attribute-absent",
            ),
            pytest.param(
                {"url": TagDef(template="<{content}>")},
                _wrap("url", "https://x.com"),
                "<https://x.com>",
                id="default-when-no-attribute-template-is-set",
            ),
            pytest.param(
                _CODE_TAGS,
                _wrap("code", "line1\nline2"),
                "```\nline1\nline2\n```",
                id="block-when-content-has-newlines",
            ),
            pytest.param(
                _CODE_TAGS,
                _wrap("code", "alone"),
                "```\nalone\n```",
                id="block-for-a-tag-alone-on-its-line",
            ),
            pytest.param(
                _CODE_TAGS,
                (
                    TextNode("a ", 0),
                    TagNode("code", None, (TextNode("inline", 8),), position=2),
                ),
                "a `inline`",
                id="no-block-in-a-line",
            ),
            pytest.param(
                {
                    "code": TagDef(
                        template_with_attr="```{attr}\n{content}\n```",
                        template_block="```\n{content}\n```",
                    )
                },
                _wrap("code", "x=1\ny=2", "python"),
                "```\nx=1\ny=2\n```",
                id="block-overrides-with-attribute",
            ),
            pytest.param(
                {
                    "code": TagDef(
                        template_no_attr="NOATTR", template_block="```\n{content}\n```"
                    )
                },
                _wrap("code", "a\nb"),
                "```\na\nb\n```",
                id="block-overrides-no-attribute",
            ),
            pytest.param(
                _URL_TAGS,
                _wrap("url", "link", "https://x.com"),
                "[link](https://x.com)",
                id="url-with-attribute",
            ),
            pytest.param(
                _URL_TAGS,
                _wrap("url", "https://x.com"),
                "<https://x.com>",
                id="url-without-attribute",
            ),
            pytest.param(
                {
                    "b": _BOLD,
                    "i": TagDef(template="*{content}*"),
                },
                (
                    TagNode(
                        "b",
                        None,
                        (TagNode("i", None, (TextNode("hello", 6),), position=3),),
                        position=0,
                    ),
                ),
                "***hello***",
                id="nested-bold-and-italic",
            ),
            pytest.param(
                {"url": TagDef(template="[{content}]({attr})"), "b": _BOLD},
                (
                    TagNode(
                        "url",
                        "x",
                        (TagNode("b", None, (TextNode("link", 10),), position=6),),
                        position=0,
                    ),
                ),
                "[**link**](x)",
                id="nested-bold-in-url",
            ),
        ],
    )
    def test_renders(
        self, tags: dict[str, TagDef], nodes: tuple[Node, ...], expected: str
    ) -> None:
        """Render the nodes as exactly this Markdown."""
        assert transform(nodes, tags) == expected


class TestFenceLength:
    """Test that a fenced block outlasts every backtick run in its content."""

    _FENCED = TagDef(
        template="`{content}`", template_block="```{attr}\n{content}\n```", raw=True
    )

    @pytest.mark.parametrize(
        ("attr", "content", "expected"),
        [
            pytest.param(None, "a\nb", "```\na\nb\n```", id="no-backticks"),
            pytest.param(None, "a\n``\nb", "```\na\n``\nb\n```", id="short-run"),
            pytest.param(
                None, "a\n```\nb", "````\na\n```\nb\n````", id="three-backticks"
            ),
            pytest.param(
                None, "a\n````\nb", "`````\na\n````\nb\n`````", id="four-backticks"
            ),
            pytest.param(
                None, "a ``` b\nc", "````\na ``` b\nc\n````", id="inside-a-line"
            ),
            pytest.param(
                "py", "x\n```\ny", "````py\nx\n```\ny\n````", id="info-string"
            ),
        ],
    )
    def test_fence_is_longer_than_any_backtick_run(
        self, attr: str | None, content: str, expected: str
    ) -> None:
        """Keep the content inside the block, whatever backticks it holds."""
        nodes = (TagNode("code", attr, (TextNode(content, 6),), position=0),)
        assert transform(nodes, {"code": self._FENCED}) == expected

    @pytest.mark.parametrize(
        ("template", "attr", "content", "expected"),
        [
            pytest.param(
                "> ```\n> {content}\n> ```",
                None,
                "a\n```\nb",
                "> ````\n> a\n```\nb\n> ````",
                id="blockquote",
            ),
            pytest.param(
                "  ```\n{content}\n  ```",
                None,
                "a\n```\nb",
                "  ````\na\n```\nb\n  ````",
                id="indented",
            ),
            pytest.param(
                "```\n{content}\n  ```",
                None,
                "a\n```\nb",
                "````\na\n```\nb\n  ````",
                id="indented-closing-only",
            ),
            pytest.param(
                "- ```\n  {content}\n  ```",
                None,
                "x ``` y",
                "- ````\n  x ``` y\n  ````",
                id="list-item",
            ),
            pytest.param(
                "~~~\n{content}\n~~~",
                None,
                "a\n~~~\nb",
                "~~~~\na\n~~~\nb\n~~~~",
                id="tilde",
            ),
            pytest.param(
                "~~~\n{content}\n~~~",
                None,
                "a\n```\nb",
                "~~~\na\n```\nb\n~~~",
                id="tilde-fence-ignores-backticks",
            ),
            pytest.param(
                "```\n{content}\n```",
                None,
                "a\n~~~\nb",
                "```\na\n~~~\nb\n```",
                id="backtick-fence-ignores-tildes",
            ),
            pytest.param(
                "```{content}```",
                None,
                "a ```` b",
                "`````a ```` b`````",
                id="inline-span-is-lengthened-as-a-span",
            ),
            pytest.param(
                "```\n{attr}\n{content}\n```",
                "```",
                "x",
                "````\n```\nx\n````",
                id="attribute-run",
            ),
        ],
    )
    def test_fence_follows_the_template_shape(
        self, template: str, attr: str | None, content: str, expected: str
    ) -> None:
        """Keep the content in the block for the fence shapes a template can use."""
        tags = {"c": TagDef(template=template, template_with_attr=template, raw=True)}
        nodes = (TagNode("c", attr, (TextNode(content, 6),), position=0),)
        assert transform(nodes, tags) == expected

    def test_single_line_code_span_is_not_a_fence(self) -> None:
        """Treat a single-line code span as a span, not as a fence."""
        nodes = (
            TextNode("x ", 0),
            TagNode("code", None, (TextNode("a```b", 8),), position=2),
        )
        assert transform(nodes, {"code": self._FENCED}) == "x ````a```b````"


class TestInlineCodeSpan:
    """Test that an inline code span outlasts every backtick run in its content."""

    _SPAN = TagDef(template="`{content}`", raw=True)

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param("x", "`x`", id="no-backticks"),
            pytest.param("a`b", "``a`b``", id="single-backtick"),
            pytest.param("a`` b", "```a`` b```", id="double-backtick"),
            pytest.param("a` **b** `c", "``a` **b** `c``", id="breakout"),
            pytest.param("`a", "`` `a ``", id="leading-backtick"),
            pytest.param("a`", "`` a` ``", id="trailing-backtick"),
            pytest.param("`a`", "`` `a` ``", id="both-ends"),
            pytest.param(" a ", "`  a  `", id="spaces-at-both-ends"),
            pytest.param(" a", "` a`", id="space-at-one-end"),
            pytest.param("   ", "`   `", id="only-spaces"),
            pytest.param(" a` ", "``  a`  ``", id="spaces-and-backtick"),
        ],
    )
    def test_delimiter_is_longer_than_any_backtick_run(
        self, content: str, expected: str
    ) -> None:
        """Keep the content inside the span, whatever backticks it holds."""
        nodes = (TagNode("code", None, (TextNode(content, 6),), position=0),)
        assert transform(nodes, {"code": self._SPAN}) == expected


class TestCodeSpanWithFixedText:
    """Test a code span that holds fixed text beside ``{content}``."""

    _CALL = TagDef(template="`{content}()`")

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param("a_b", "`a_b()`", id="not-escaped"),
            pytest.param("", "`()`", id="empty"),
            pytest.param("a`", "``a`()``", id="trailing-backtick"),
            pytest.param("a`b", "``a`b()``", id="backtick-lengthens"),
            pytest.param("`a", "`` `a() ``", id="leading-backtick"),
            pytest.param(" a", "` a()`", id="space-at-one-end"),
            pytest.param("a`<b>`c", "``a`<b>`c()``", id="html-stays-code"),
        ],
    )
    def test_the_content_is_code(self, content: str, expected: str) -> None:
        """Keep the content and the fixed text in one code span, as code."""
        nodes = (TagNode("call", None, (TextNode(content, 6),), position=0),)
        assert transform(nodes, {"call": self._CALL}) == expected

    @pytest.mark.parametrize(
        ("template", "source", "expected"),
        [
            pytest.param("`{content}()`", "a\n\nb", "`a b()`", id="lines-joined"),
            pytest.param("` {content} `", "x", "` x `", id="padding-kept"),
            pytest.param("` {content} `", "*a*", "` *a* `", id="padding-and-code"),
            pytest.param("`` {content} ``", "`x", "`` `x ``", id="padding-backtick"),
            pytest.param("` {content}() `", "`a", "`` `a() ``", id="padding-lengthens"),
            pytest.param(
                "`x{content}`", "a`", "`` xa` ``", id="text-ends-with-backtick"
            ),
            pytest.param("`{content} `", " x", "`  x  `", id="space-from-fixed-text"),
        ],
    )
    def test_one_span_template(self, template: str, source: str, expected: str) -> None:
        """Read a template that is one code span as Markdown reads it."""
        bb = BBCode(extra_tags={"t": TagDef(template=template)})
        assert bb.convert(f"[t]{source}[/t]") == expected

    def test_a_three_backtick_span_keeps_its_paragraph(self) -> None:
        """Join the next line to a span whose delimiter grows to three backticks."""
        bb = BBCode(extra_tags={"t": TagDef(template="`{content}()`")})
        assert bb.convert("[t]a``b[/t]\n*x*") == "```a``b()```\\\n\\*x\\*"

    @pytest.mark.parametrize(
        ("template", "source", "expected"),
        [
            pytest.param(
                "\\`{content}()`",
                "*a* <b>",
                "\\`\\*a\\* &lt;b>()`",
                id="escaped-backtick-before",
            ),
            pytest.param(
                "\\`literal `{content}`",
                "a\n\nb",
                "\\`literal `a b`",
                id="escaped-backtick-then-a-span",
            ),
            pytest.param(
                "`x\n` {content} `y`",
                "*a* [l](javascript:x)",
                "`x\\\n` \\*a\\* \\[l\\](javascript:x) `y`",
                id="span-across-lines",
            ),
            pytest.param(
                "```\nfoo `{content}()`\n```",
                "a`b",
                "```\nfoo `a`b()`\n```",
                id="in-a-fence",
            ),
            pytest.param(
                "```\nfoo `{content}()`\n```",
                "a\nb",
                "```\nfoo `a\nb()`\n```",
                id="in-a-fence-lines-kept",
            ),
            pytest.param("`` `{content}` ``", "*a*", "`` `*a*` ``", id="nested-span"),
            pytest.param(
                "`x\r\r{content}`", "*a*", "`x\r\r\\*a\\*`", id="carriage-returns"
            ),
            pytest.param(
                "`a` {content} `b`", "x`y", "`a` x\\`y `b`", id="between-spans"
            ),
            pytest.param(
                "`a` {content} `b`", "a\n\nb", "`a` a\n\nb `b`", id="between-lines"
            ),
            pytest.param(
                "`a` `{content}()`", "x`y", "`a` `x\\`y()`", id="span-after-text"
            ),
        ],
    )
    def test_longer_templates_read_only_a_bare_span_as_code(
        self, template: str, source: str, expected: str
    ) -> None:
        """Read the content as code only in a span that holds it alone.

        This holds in a template that is more than one code span, or that
        has text or a line break around its span.
        """
        bb = BBCode(extra_tags={"t": TagDef(template=template)})
        assert bb.convert(f"[t]{source}[/t]") == expected


class TestInlineCodeSpanTemplates:
    """Test that every template path that holds a code span is hardened."""

    def test_inline_template_is_lengthened(self) -> None:
        """Harden ``template_inline``, which skips the default template."""
        tags = {"code": TagDef(template="`{content}`", template_inline="`{content}`")}
        nodes = (
            TextNode("x ", 0),
            TagNode("code", None, (TextNode("a`b", 4),), position=2),
        )
        assert transform(nodes, tags) == "x ``a`b``"

    def test_distributed_template_is_lengthened(self) -> None:
        """Harden a template applied line by line."""
        tags = {"code": TagDef(template="`{content}`", distribute=True)}
        nodes = (TagNode("code", None, (TextNode("a`b\nc", 4),), position=0),)
        assert transform(nodes, tags) == "``a`b``\n`c`"


class TestFenceInfoString:
    """Test that an attribute in a fence's info string cannot break the fence."""

    @pytest.mark.parametrize(
        ("fence", "attr", "expected"),
        [
            pytest.param("```", "py", "```py\nx\n```", id="plain"),
            pytest.param("```", "py extra", "```py extra\nx\n```", id="metadata"),
            pytest.param("```", "a`b", "```ab\nx\n```", id="backtick"),
            pytest.param("```", "```", "```\nx\n```", id="only-backticks"),
            pytest.param("```", "a\n```", "```a\nx\n```", id="newline"),
            pytest.param("~~~", "a`b", "~~~a`b\nx\n~~~", id="tilde-keeps-backtick"),
            pytest.param("~~~", "a\n~~~", "~~~a ~~~\nx\n~~~", id="tilde-newline"),
            pytest.param("~~~", " ~py", "~~~ ~py\nx\n~~~", id="tilde-leading-tilde"),
        ],
    )
    def test_info_string_is_one_line_without_backticks(
        self, fence: str, attr: str, expected: str
    ) -> None:
        """Keep the opening fence a fence, so the block closes where it should."""
        template = f"{fence}{{attr}}\n{{content}}\n{fence}"
        tags = {"c": TagDef(template=template, raw=True)}
        nodes = (TagNode("c", attr, (TextNode("x", 6),), position=0),)
        assert transform(nodes, tags) == expected

    def test_attribute_elsewhere_in_the_template_is_not_cut(self) -> None:
        """Substitute the whole attribute on a line that is not a fence."""
        tags = {"c": TagDef(template="```\n{attr}\n{content}\n```", raw=True)}
        nodes = (TagNode("c", "a b", (TextNode("x", 6),), position=0),)
        assert transform(nodes, tags) == "```\na b\nx\n```"


class TestListItemBlock:
    """Test that a block at the start of a list item stays inside the item."""

    _CODE = TagDef(
        template="`{content}`", template_block="```\n{content}\n```", raw=True
    )

    @pytest.mark.parametrize(
        ("marker", "expected"),
        [
            pytest.param("- ", "- ```\n  a\n\n  b\n  ```", id="unordered"),
            pytest.param("1. ", "1. ```\n   a\n\n   b\n   ```", id="ordered"),
            pytest.param("x\n- ", "x\n- ```\n  a\n\n  b\n  ```", id="after-a-line"),
        ],
    )
    def test_continuation_lines_are_indented_under_the_marker(
        self, marker: str, expected: str
    ) -> None:
        """Indent the lines after the first by the width of the list marker."""
        nodes = (
            TextNode(marker, 0),
            TagNode("code", None, (TextNode("a\n\nb", 3),), position=2),
        )
        assert transform(nodes, {"code": self._CODE}) == expected

    @pytest.mark.parametrize(
        ("before", "expected"),
        [
            pytest.param("see ", "see\n\n```\na\nb\n```", id="plain-text"),
            pytest.param(
                "- text ", "- text\n\n  ```\n  a\n  b\n  ```", id="after-item-text"
            ),
            pytest.param(
                "1. text ", "1. text\n\n   ```\n   a\n   b\n   ```", id="ordered"
            ),
            pytest.param(
                "- a\n    - ",
                "- a\n    - ```\n      a\n      b\n      ```",
                id="nested-four-spaces",
            ),
            pytest.param("-\t", "-\t```\n    a\n    b\n    ```", id="tab-after-marker"),
            pytest.param(
                "- a\n  b ",
                "- a\n  b\n\n  ```\n  a\n  b\n  ```",
                id="second-line-of-item",
            ),
        ],
    )
    def test_block_starts_on_its_own_line(self, before: str, expected: str) -> None:
        """Start a block on a new line, under the item when it follows item text."""
        nodes = (
            TextNode(before, 0),
            TagNode("code", None, (TextNode("a\nb", 3),), position=4),
        )
        assert transform(nodes, {"code": self._CODE}) == expected

    def test_many_siblings_before_a_block_stay_linear(self) -> None:
        """Walk back over a long line once, so a hostile flat input stays fast."""

        def build(n: int) -> tuple[Node, ...]:
            return (
                *(TextNode("x", i) for i in range(n)),
                TagNode("code", None, (TextNode("a\nb", 3),), position=n),
            )

        def render(nodes: tuple[Node, ...]) -> str:
            return transform(nodes, {"code": self._CODE})

        assert render(build(10)).endswith("\n```\na\nb\n```")
        assert_scales_linearly(build, render, small=50_000, large=400_000)


class TestAttributeLineBreaks:
    """Test that a line break in an attribute cannot start a new Markdown line."""

    @pytest.mark.parametrize(
        ("template", "attr", "expected"),
        [
            pytest.param("[{content}]({attr})", "u\n# H", "[x](u # H)", id="attr"),
            pytest.param("[{content}]({attr})", "u\r\n# H", "[x](u # H)", id="crlf"),
            pytest.param("{attr.0}|{content}", '"a\n# H"', "a # H|x", id="positional"),
            pytest.param("{attr.k}|{content}", 'k="a\n# H"', "a # H|x", id="named"),
            pytest.param("{attr}|{content}", "a  b", "a  b|x", id="spaces-kept"),
            pytest.param("{attr}|{content}", "u  \n  # H", "u # H|x", id="padded"),
            pytest.param(
                "{attr}|{content}", " " * 100_000 + "\nb", "b|x", id="long-padding"
            ),
        ],
    )
    def test_line_break_in_attribute_becomes_a_space(
        self, template: str, attr: str, expected: str
    ) -> None:
        """Keep an attribute on the line of the template that holds it."""
        tags = {"t": TagDef(template_with_attr=template)}
        nodes = (TagNode("t", attr, (TextNode("x", 6),), position=0),)
        assert transform(nodes, tags) == expected


class TestRawBlockFraming:
    """Test the newlines that frame the content of a raw fenced block."""

    _FENCED = TagDef(template="```\n{content}\n```", raw=True)

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param(
                "\nline1\nline2\n", "```\nline1\nline2\n```", id="one-newline"
            ),
            pytest.param("\r\nline1\r\n", "```\nline1\n```", id="windows-newline"),
            pytest.param("\r\nA\r\nB\r\n", "```\nA\r\nB\n```", id="inner-windows"),
            pytest.param("\n\nline1\n\n", "```\n\nline1\n\n```", id="blank-lines"),
            pytest.param("line1\nline2", "```\nline1\nline2\n```", id="no-framing"),
        ],
    )
    def test_drops_one_framing_newline_per_side(
        self, content: str, expected: str
    ) -> None:
        """Keep the content between the fences as written, minus the tag-line breaks."""
        nodes = (TagNode("pre", None, (TextNode(content, 5),), position=0),)
        assert transform(nodes, {"pre": self._FENCED}) == expected

    def test_drops_the_framing_newlines_before_the_content_prefix(self) -> None:
        """Keep the prefix off the blank line that the tag line breaks leave."""
        tags = {
            "pre": TagDef(template="```\n{content}\n```", raw=True, content_prefix="> ")
        }
        nodes = (TagNode("pre", None, (TextNode("\nfoo\n", 5),), position=0),)
        assert transform(nodes, tags) == "```\n> foo\n```\n\n"

    def test_keeps_the_newlines_of_a_tag_that_is_not_raw(self) -> None:
        """Only raw tags lose framing newlines; parsed tags keep their input."""
        tags = {"pre": TagDef(template="```\n{content}\n```")}
        nodes = (TagNode("pre", None, (TextNode("\nline1\n", 5),), position=0),)
        assert transform(nodes, tags) == "```\n\nline1\n\n```"

    def test_keeps_the_newlines_of_a_template_without_own_lines(self) -> None:
        """A raw tag whose template is not a fence passes its content through whole."""
        tags = {"plain": TagDef(template="{content}", raw=True)}
        nodes = (TagNode("plain", None, (TextNode("\nline1\n", 7),), position=0),)
        assert transform(nodes, tags) == "\nline1\n"


class TestContentPrefix:
    """Test ``content_prefix`` line prefixing."""

    def test_single_line_prefix(self) -> None:
        """Apply prefix to single-line content."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (TagNode("quote", None, (TextNode("text", 7),), position=0),)
        assert transform(nodes, tags) == "> text\n\n"

    def test_multiline_prefix(self) -> None:
        """Apply prefix to each line of multi-line content."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (TagNode("quote", None, (TextNode("line1\nline2", 7),), position=0),)
        assert transform(nodes, tags) == "> line1\n> line2\n\n"

    def test_trailing_newline_not_prefixed(self) -> None:
        """Avoid adding a stray prefix to a trailing empty line."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (TagNode("quote", None, (TextNode("line1\n", 7),), position=0),)
        assert transform(nodes, tags) == "> line1\n\n"

    def test_framing_newlines_do_not_become_empty_quote_lines(self) -> None:
        """Drop the line breaks around the content, which would be empty ``>`` lines."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (
            TagNode("quote", None, (TextNode("\nline1\n\nline2\n", 7),), position=0),
        )
        assert transform(nodes, tags) == "> line1\n> \n> line2\n\n"

    def test_sibling_quotes_are_separated_by_a_blank_line(self) -> None:
        """End each block quote with a blank line, so two quotes stay two."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (
            TagNode("quote", None, (TextNode("a", 7),), position=0),
            TagNode("quote", None, (TextNode("b", 20),), position=13),
        )
        assert transform(nodes, tags) == "> a\n\n> b\n\n"

    def test_quote_after_text_starts_a_paragraph(self) -> None:
        """Put a quote that follows text on its own paragraph, with breaks around it."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (
            TextNode("text ", 0),
            TagNode("quote", None, (TextNode("q", 12),), position=5),
            TextNode("more", 20),
        )
        assert transform(nodes, tags) == "text\n\n> q\n\nmore"

    @pytest.mark.parametrize("marker", ["- ", "> ", "1. ", "> - "])
    def test_quote_after_a_block_marker_stays_on_its_line(self, marker: str) -> None:
        """Keep a quote that follows only a list or quote marker inside that item."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (
            TextNode(marker, 0),
            TagNode("quote", None, (TextNode("q", 12),), position=5),
        )
        assert transform(nodes, tags) == f"{marker}> q"

    def test_quote_after_text_in_a_list_item_keeps_the_item_indent(self) -> None:
        """Indent a quote that follows text in a list item to the item's text."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (
            TextNode("- text ", 0),
            TagNode("quote", None, (TextNode("q", 12),), position=5),
        )
        assert transform(nodes, tags) == "- text\n\n  > q\n\n  "

    def test_text_after_a_quote_in_a_list_item_stays_in_the_item(self) -> None:
        """Indent the text that follows a quote to the item, without its own space."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (
            TextNode("- item ", 0),
            TagNode("quote", None, (TextNode("q", 12),), position=7),
            TextNode(" tail", 20),
        )
        assert transform(nodes, tags) == "- item\n\n  > q\n\n  tail"

    def test_text_after_a_quote_loses_its_leading_spaces(self) -> None:
        """Drop the spaces after the break that a quote ends with."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (
            TagNode("quote", None, (TextNode("q", 7),), position=0),
            TextNode("   tail", 20),
        )
        assert transform(nodes, tags) == "> q\n\ntail"

    @pytest.mark.parametrize(
        ("template", "expected"),
        [
            pytest.param("**{content}**", "**x > q y**", id="bold"),
            pytest.param("[{content}](u)", "[x > q y](u)", id="link"),
            pytest.param("# {content}", "# x > q y", id="heading"),
        ],
    )
    def test_quote_inside_inline_markup_is_not_broken_out(
        self, template: str, expected: str
    ) -> None:
        """Keep a quote in the line when a tag around it renders inline markup."""
        tags = {
            "quote": TagDef(template="{content}", content_prefix="> "),
            "outer": TagDef(template=template),
        }
        inner = TagNode("quote", None, (TextNode("q", 12),), position=9)
        nodes = (
            TagNode(
                "outer",
                None,
                (TextNode("x ", 3), inner, TextNode(" y", 30)),
                position=0,
            ),
        )
        assert transform(nodes, tags) == expected

    def test_quote_inside_a_block_tag_is_broken_out(self) -> None:
        """Break a quote out of the line when every tag around it holds blocks."""
        tags = {
            "quote": TagDef(template="{content}", content_prefix="> "),
            "box": TagDef(template="<div>\n\n{content}\n\n</div>"),
        }
        inner = TagNode("quote", None, (TextNode("q", 12),), position=9)
        nodes = (TagNode("box", None, (TextNode("x ", 3), inner), position=0),)
        assert transform(nodes, tags) == "<div>\n\nx\n\n> q\n\n\n\n</div>"

    def test_trimmed_spaces_do_not_count_toward_the_output_limit(self) -> None:
        """Credit the budget with the spaces that a paragraph break removes."""
        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}
        nodes = (
            TextNode("a ", 0),
            TagNode("quote", None, (TextNode("q", 12),), position=2),
            TextNode(" " + "x" * 92, 20),
        )
        assert len(transform(nodes, tags)) == 100
        assert transform(nodes, tags, max_output=100) == transform(nodes, tags)

    def test_markers_before_many_quotes_are_not_read_again_for_each(self) -> None:
        """Keep the time linear for many quotes on a line of block markers."""

        def build(n: int) -> tuple[Node, ...]:
            quote = TagNode("quote", None, (TextNode(">", 1),), position=0)
            return (TextNode("- ", 0), *(quote for _ in range(n)))

        tags = {"quote": TagDef(template="{content}", content_prefix="> ")}

        def render(nodes: tuple[Node, ...]) -> str:
            return transform(nodes, tags)

        assert render(build(3)) == "- > >> >> >"
        assert_scales_linearly(build, render, small=1_000, large=8_000)

    def test_no_prefix_by_default(self) -> None:
        """Skip prefixing when ``content_prefix`` is ``None``."""
        tags = {"quote": TagDef(template="{content}")}
        nodes = (TagNode("quote", None, (TextNode("text", 7),), position=0),)
        assert transform(nodes, tags) == "text"


class TestQuoteTag:
    """Test quote tag with attr and block variants."""

    def test_quote_no_attr(self) -> None:
        """Render quote without attribution."""
        tags = {
            "quote": TagDef(
                template_no_attr="{content}",
                template_with_attr="**{attr}:**\n{content}",
                content_prefix="> ",
            )
        }
        nodes = (TagNode("quote", None, (TextNode("text", 7),), position=0),)
        assert transform(nodes, tags) == "> text\n\n"

    def test_quote_with_attr(self) -> None:
        """Render quote with author attribution."""
        tags = {
            "quote": TagDef(
                template_no_attr="{content}",
                template_with_attr="**{attr}:**\n{content}",
                content_prefix="> ",
            )
        }
        nodes = (TagNode("quote", "Author", (TextNode("text", 14),), position=0),)
        assert transform(nodes, tags) == "**Author:**\n> text\n\n"


class TestRegexTags:
    """Test ``apply_regex_tags`` pre-processing."""

    def test_simple_strip(self) -> None:
        """Strip size tags, keeping only content."""
        tags = {
            "size": TagDef(
                pattern=r"\[size=\d+\](.*?)\[/size\]",
                replace="{1}",
            )
        }
        result = apply_regex_tags("[size=14]hello[/size]", tags)
        assert result == "hello"

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("[size=14]hi[/size]", "hi", id="lowercase"),
            pytest.param("[SIZE=14]hi[/SIZE]", "hi", id="uppercase"),
            pytest.param("[Size=14]hi[/sIZE]", "hi", id="mixed"),
        ],
    )
    def test_tag_names_ignore_case(self, text: str, expected: str) -> None:
        """Match a regex tag whatever the case of the tag name, as the parser does."""
        tags = {"size": TagDef(pattern=r"\[size=\d+\](.*?)\[/size\]", replace="{1}")}
        assert apply_regex_tags(text, tags) == expected

    def test_captured_text_keeps_its_case(self) -> None:
        """Keep the case of the captured text, as an id is case-sensitive."""
        tags = {"yt": TagDef(pattern=r"\[youtube=([^\]]+)\]", replace="id:{1}")}
        assert apply_regex_tags("[YouTube=dQw4w9WgXcQ]", tags) == "id:dQw4w9WgXcQ"

    def test_inline_flag_restores_case_sensitivity(self) -> None:
        """Let a pattern match part of the text case-sensitively with ``(?-i:...)``."""
        tags = {"t": TagDef(pattern=r"\[t\](?-i:A)\[/t\]", replace="x")}
        assert apply_regex_tags("[T]A[/T] [t]a[/t]", tags) == "x [t]a[/t]"

    def test_multi_group(self) -> None:
        """Replace using multiple capture groups."""
        tags = {
            "quote": TagDef(
                pattern=r"\[quote=([^|]+)\|(\d+)\](.*?)\[/quote\]",
                replace="> **{1}** (post #{2}):\n> {3}",
            )
        }
        result = apply_regex_tags("[quote=Alice|42]hi[/quote]", tags)
        assert result == "> **Alice** (post #42):\n> hi"

    @pytest.mark.parametrize(
        ("pattern", "replace", "text", "expected"),
        [
            pytest.param(
                r"\[q\](a)(b)?\[/q\]", "<{1}|{2}>", "[q]a[/q]", "<a|>", id="trailing"
            ),
            pytest.param(
                r"\[q\](a)(x)?(b)\[/q\]",
                "{1}-{2}-{3}",
                "[q]ab[/q]",
                "a--b",
                id="middle",
            ),
        ],
    )
    def test_unmatched_group_becomes_empty(
        self, pattern: str, replace: str, text: str, expected: str
    ) -> None:
        """Replace the placeholder of a group that did not match with nothing."""
        tags = {"q": TagDef(pattern=pattern, replace=replace)}
        assert apply_regex_tags(text, tags) == expected

    @pytest.mark.parametrize(
        ("replace", "text", "expected"),
        [
            pytest.param("{1}|{2}", "[q]{2}|z[/q]", "{2}|z", id="group-1-text"),
            pytest.param("{2}|{1}", "[q]a|{1}[/q]", "{1}|a", id="group-2-text"),
        ],
    )
    def test_group_text_that_looks_like_a_placeholder_is_kept(
        self, replace: str, text: str, expected: str
    ) -> None:
        """Keep a placeholder literal when it comes from the text of a group."""
        tags = {"q": TagDef(pattern=r"\[q\](.*?)\|(.*?)\[/q\]", replace=replace)}
        assert apply_regex_tags(text, tags) == expected

    @pytest.mark.parametrize("placeholder", ["{01}", "{0}", "{9}", "{\u0661}"])
    def test_placeholder_without_a_group_stays_as_written(
        self, placeholder: str
    ) -> None:
        """Leave a placeholder alone unless it is the plain number of a group."""
        tags = {"q": TagDef(pattern=r"\[q\](a)\[/q\]", replace="{1} " + placeholder)}
        assert apply_regex_tags("[q]a[/q]", tags) == "a " + placeholder

    def test_multiple_regex_tags_applied_in_sequence(self) -> None:
        """Apply multiple regex tags in insertion order."""
        tags = {
            "size": TagDef(pattern=r"\[size=\d+\](.*?)\[/size\]", replace="{1}"),
            "color": TagDef(pattern=r"\[color=[^\]]+\](.*?)\[/color\]", replace="{1}"),
        }
        text = "[size=14][color=red]hello[/color][/size]"
        result = apply_regex_tags(text, tags)
        assert result == "hello"

    def test_non_regex_tags_skipped(self) -> None:
        """Skip tags without pattern and replace fields."""
        tags = {
            "b": TagDef(template="**{content}**"),
            "size": TagDef(pattern=r"\[size=\d+\](.*?)\[/size\]", replace="{1}"),
        }
        result = apply_regex_tags("[size=14]hello[/size]", tags)
        assert result == "hello"

    def test_star_list_does_not_cross_newline(self) -> None:
        """Ensure [*] items don't absorb content across newline boundaries."""
        tags = {
            "star_list": TagDef(
                pattern=r"\[\*\][ \t]*(.*?)(?=\[\*\]|\[#\]|\n|\Z)",
                replace="- {1}\n",
            ),
        }
        text = "[*] First item.\n[u]Not a list item.[/u]\n[*] Second item."
        result = apply_regex_tags(text, tags)
        # The [u] line must NOT be absorbed into the first list item
        assert "[u]Not a list item.[/u]" in result
        assert result.startswith("- First item.\n")
        assert "- Second item.\n" in result


_MASK_TAGS = {
    "list": TagDef(pattern=r"\[list\](.*?)\[/list\]", replace="{1}"),
    "wiki": TagDef(pattern=r"\[\[([^\]]+)\]\]", replace="{1}"),
    "b": TagDef(template="**{content}**"),
}


class TestRegexOutputSpans:
    """Report where each regex replacement wrote, through later passes."""

    _BOLD = TagDef(pattern=r"\[x\](.*?)\[/x\]", replace="<{1}>")
    _WRAP = TagDef(pattern=r"\{\{(.*?)\}\}", replace="[{1}]")
    _CODE = TagDef(template="`{content}`", raw=True)

    @pytest.mark.parametrize(
        ("text", "tags", "expected"),
        [
            pytest.param(
                "a [x]b[/x] c [x]d[/x]",
                {"x": _BOLD},
                ("a <b> c <d>", [(2, 5), (8, 11)]),
                id="one-pass",
            ),
            pytest.param(
                "{{a [x]b[/x]}} c",
                {"x": _BOLD, "w": _WRAP},
                ("[a <b>] c", [(0, 7)]),
                id="later-pass-takes-in-an-earlier-span",
            ),
            pytest.param(
                "[x][code]q[/code][/x] z",
                {"x": _BOLD, "code": _CODE},
                ("<[code]q[/code]> z", [(0, 16)]),
                id="raw-content-restored-inside",
            ),
            pytest.param("plain", {"x": _BOLD}, ("plain", []), id="no-match"),
        ],
    )
    def test_spans(
        self,
        text: str,
        tags: dict[str, TagDef],
        expected: tuple[str, list[tuple[int, int]]],
    ) -> None:
        """Give the start and end of each replacement's output in the result."""
        written: list[tuple[int, int]] = []
        result = apply_regex_tags(text, tags, written=written)
        assert (result, written) == expected


def _mask(text: str, tags: dict[str, TagDef]) -> tuple[str, list[str]]:
    """Mask the text and return it with the stretches, leaving out the fillers."""
    masked, saved, _ = mask_regex_tags(text, tags, set(), set())
    return masked, saved


class TestMaskRegexTags:
    """Test ``mask_regex_tags`` and ``restore_regex_tags``."""

    def test_masked_text_has_the_length_of_the_source(self) -> None:
        """Keep every position: the masked text is as long as the source."""
        text = "a [list][*]b[/list] c [[Page]] d"
        masked, _ = _mask(text, _MASK_TAGS)
        assert len(masked) == len(text)

    def test_the_text_outside_a_match_is_kept(self) -> None:
        """Leave the characters around a match as they are."""
        text = "a [b]x[/b] [[Page]] [b]y"
        masked, _ = _mask(text, _MASK_TAGS)
        assert masked.startswith("a [b]x[/b] ")
        assert masked.endswith(" [b]y")

    def test_a_match_becomes_a_run_of_one_filler(self) -> None:
        """Replace each match with one run of a filler that the text lacks."""
        masked, saved = _mask("[[Page]] and [list]x[/list]", _MASK_TAGS)
        assert saved == ["[[Page]]", "[list]x[/list]"]
        first, second = masked[: len("[[Page]]")], masked[-len("[list]x[/list]") :]
        assert len(set(first)) == 1
        assert len(set(second)) == 1
        assert first != second

    def test_two_adjacent_matches_are_two_runs(self) -> None:
        """Give touching matches different fillers, so that they stay two runs."""
        masked, saved = _mask("[[A]][[B]]", _MASK_TAGS)
        assert saved == ["[[A]]", "[[B]]"]
        assert masked[0] != masked[-1]

    def test_fillers_are_not_characters_of_the_text(self) -> None:
        """Pick fillers that the source does not hold."""
        text = "\ue000\ue001 [[Page]]"
        masked, _, fillers = mask_regex_tags(text, _MASK_TAGS, set(), set())
        assert not set(fillers) & set(text)
        assert masked.startswith("\ue000\ue001 ")

    def test_a_match_inside_a_raw_tag_is_not_masked(self) -> None:
        """Leave the content of a raw tag to the parser, as the pre-pass does."""
        text = "[code][[Page]][/code] [[Page]]"
        masked, saved, _ = mask_regex_tags(text, _MASK_TAGS, {"code"}, set())
        assert saved == ["[[Page]]"]
        assert masked.startswith("[code][[Page]][/code] ")

    def test_a_stretch_that_one_tag_matched_is_not_matched_again(self) -> None:
        """Mask the stretch once when a later tag also matches inside it."""
        _, saved = _mask("[list][[Page]][/list]", _MASK_TAGS)
        assert saved == ["[list][[Page]][/list]"]

    def test_overlapping_matches_are_one_stretch(self) -> None:
        """Join matches that overlap into one stretch."""
        tags = {
            "a": TagDef(pattern=r"\[a\]", replace="x"),
            "b": TagDef(pattern=r".\[b\]", replace="y"),
        }
        _, saved = _mask("[a][b][c]", tags)
        assert saved == ["[a][b]"]

    def test_a_line_break_in_a_match_still_ends_a_later_match(self) -> None:
        """Keep the line break of a match, where a later pattern may stop."""
        tags = {
            "heading": TagDef(pattern=r"==(.*?)==\n?", replace="{1}"),
            "item": TagDef(pattern=r"\[\*\](.*?)(?=\n|\Z)", replace="{1}"),
        }
        masked, saved = _mask("[*] a ==H==\n[b]x", tags)
        assert saved == ["[*] a ==H==\n"]
        assert masked.endswith("[b]x")

    def test_a_stretch_that_opens_a_raw_tag_open_to_the_end_runs_to_the_end(
        self,
    ) -> None:
        """Hide the rest of the text, which the raw content runs on into."""
        tags = {"star": TagDef(pattern=r"\[\*\]\[code\]", replace="")}
        _, saved, _ = mask_regex_tags("a [*][code]x [b]t", tags, {"code"}, set())
        assert saved == ["[*][code]x [b]t"]

    def test_a_stretch_whose_raw_tag_a_parent_ends_keeps_its_end(self) -> None:
        """Stop at the stretch's end, since the rewrite closes the raw tag there."""
        text = "a [list][*][code]x[/list] tail [b]t"
        _, saved, _ = mask_regex_tags(text, _MASK_TAGS, {"code"}, set())
        assert saved == ["[list][*][code]x[/list]"]

    def test_rewrite_keeps_the_end_of_a_raw_tag_that_its_parent_ends(
        self,
    ) -> None:
        """Write the raw tag's closing tag back where the regex tag's one was."""
        tags = {
            "h": TagDef(pattern=r"\[h\](.*?)\[/h\]", replace="# {1}"),
            "code": TagDef(template="`{content}`", raw=True),
        }
        result = apply_regex_tags(
            "[h][code]a[/h] b [code]c[/code]",
            tags,
            ends=TagEnds(raw_ends_at_parent=True),
        )
        assert result == "# [code]a[/code] b [code]c[/code]"

    def test_rewrite_leaves_a_parent_closing_tag_it_did_not_touch(
        self,
    ) -> None:
        """Write nothing back when the parent's closing tag is still there."""
        tags = {
            "h": TagDef(pattern=r"\[h\](.*?)\[/h\]", replace="# {1}"),
            "code": TagDef(template="`{content}`", raw=True),
        }
        result = apply_regex_tags("[q][code]a[/q] [h]x[/h]", tags)
        assert result == "[q][code]a[/q] # x"

    def test_a_stretch_with_a_closed_raw_tag_ends_where_it_did(self) -> None:
        """Leave the text after a stretch alone when its raw tags are closed."""
        text = "[list][code]x[/code][/list] tail [b]t"
        _, saved, _ = mask_regex_tags(text, _MASK_TAGS, {"code"}, set())
        assert saved == ["[list][code]x[/code][/list]"]

    def test_text_without_regex_tags_is_unchanged(self) -> None:
        """Return the text itself when the profile has no regex tag."""
        text = "[b]x[/b] [[Page]]"
        assert _mask(text, {"b": _MASK_TAGS["b"]}) == (text, [])

    @pytest.mark.parametrize(
        "text",
        [
            "[[A]] x [list]y[/list] [[B]][[C]]",
            "[list][b]x[/list]",
            "no match",
            "",
        ],
    )
    def test_restore_undoes_the_mask(self, text: str) -> None:
        """Give back the source from the masked text."""
        masked, saved, fillers = mask_regex_tags(text, _MASK_TAGS, set(), set())
        assert restore_regex_tags(masked, saved, fillers) == text

    def test_restore_follows_text_that_changed_around_the_runs(self) -> None:
        """Put each stretch back where its run is, as a fix adds closing tags."""
        text = "[b][[A]] [[B]]"
        masked, saved, fillers = mask_regex_tags(text, _MASK_TAGS, set(), set())
        grown = masked + "[/b]"
        assert restore_regex_tags(grown, saved, fillers) == "[b][[A]] [[B]][/b]"


class TestRegexTagSkip:
    """Skip a regex tag only when the text can't hold a match."""

    @pytest.mark.parametrize(
        ("pattern", "expected"),
        [
            pytest.param(r"\[char\]heart\[/char\]", "[char]", id="tag-opener"),
            pytest.param(r"\[list=1\]\s*+(.*?)\[/list\]", "[list=1]", id="attribute"),
            pytest.param(r"\[#\][ \t]*(.*?)", "[#]", id="plain-hash"),
            pytest.param(r"==(?<!===)([^=\n]+)==", "==", id="literal-then-lookbehind"),
            pytest.param(r"(?<!=)==([^=]+)==", "", id="lookbehind-first"),
            pytest.param(r"\[b\]?x", "[b", id="optional-char-dropped"),
            pytest.param(r"ab*c", "a", id="star-char-dropped"),
            pytest.param(r"ab+c", "ab", id="plus-char-kept"),
            pytest.param(r"a{2}b", "", id="counted-char-dropped"),
            pytest.param(r"x\|y", "x|y", id="escaped-bar"),
            pytest.param(r"\[a\]|\[b\]", "", id="top-level-alternative"),
            pytest.param(r"x[|]y", "x", id="bar-in-set"),
            pytest.param(r"x[]|]y", "x", id="bracket-first-in-set"),
            pytest.param(r"x(a|b)", "x", id="bar-in-group"),
            pytest.param(r"(?i)\[b\]", "", id="leading-flags"),
            pytest.param(r"\w+", "", id="class-escape"),
            pytest.param(r"a(?#()|b", "", id="comment"),
            pytest.param("a(?x:#(\n)|b", "", id="verbose-group"),
            pytest.param(r"a(b)?(?(1)c|d)", "", id="conditional"),
        ],
    )
    def test_literal_head(self, pattern: str, expected: str) -> None:
        """Return the literal that every match starts with, up to its first ``]``."""
        assert _literal_head(pattern) == expected

    @pytest.mark.parametrize(
        ("pattern", "source"),
        [
            pytest.param(r"\[x\]", "[X]", id="other-case"),
            pytest.param(r"\[s\]", "[\N{LATIN SMALL LETTER LONG S}]", id="long-s"),
        ],
    )
    def test_head_matches_as_the_pattern_does(self, pattern: str, source: str) -> None:
        """Run a tag whose head the text holds only under case-insensitive matching."""
        tags = {"t": TagDef(pattern=pattern, replace="hit")}
        assert apply_regex_tags(source, tags) == "hit"

    def test_alternative_after_a_comment_runs(self) -> None:
        """Run a tag whose top-level alternative follows a comment with a ``(``."""
        tags = {"t": TagDef(pattern=r"a(?#()|b", replace="hit")}
        assert apply_regex_tags("b", tags) == "hit"

    @pytest.mark.parametrize(
        "tag",
        [
            pytest.param(TagDef(pattern="abc[", replace="x"), id="pattern"),
            pytest.param(
                TagDef(pattern="abc", replace="x", sub_pattern="(", sub_replace="y"),
                id="sub-pattern",
            ),
        ],
    )
    def test_invalid_pattern_raises_without_its_head(self, tag: TagDef) -> None:
        """Raise for an invalid pattern even when the text lacks its head."""
        with pytest.raises(re.error):
            apply_regex_tags("b", {"t": tag})

    def test_head_written_by_an_earlier_tag(self) -> None:
        """Run a tag whose head was absent when first looked for, then written.

        The first tag looks for ``[b]`` before the second one writes it, so
        the third must not reuse that answer.
        """
        tags = {
            "b_first": TagDef(pattern=r"\[b\]x", replace="unused"),
            "a": TagDef(pattern=r"\[a\]", replace="[b]"),
            "b": TagDef(pattern=r"\[b\]", replace="B"),
        }
        assert apply_regex_tags("[a]", tags) == "B"


class TestBuiltinRegexTags:
    """Match the built-in regex tags in linear time, nested or not."""

    def test_media_attribute_pass_is_linear(self, site_profiles: Path) -> None:
        """Run video embed regexes over unterminated attributes in linear time.

        Only the regex pass is timed: the parser has its own cost on this
        input, which these patterns do not affect.
        """
        tags = dict(load_profile(SITE_PROFILE, [site_profiles]).tags)
        assert_scales_linearly(
            lambda n: "[youtube=" * n,
            lambda source: apply_regex_tags(source, tags),
            small=1_250,
            large=10_000,
        )


class TestRegexTagWithRole:
    """Test a regex tag that renders through a role of the preset."""

    @pytest.mark.parametrize(
        ("template", "expected"),
        [
            pytest.param("![{attr.alt}]({text|image})", "![]({1|url})", id="image"),
            pytest.param("[image]({text|url})", "[image]({1|url})", id="url"),
            pytest.param("<{text}>", "<{1}>", id="text"),
        ],
    )
    def test_role_template_becomes_the_replacement(
        self, template: str, expected: str
    ) -> None:
        """Put group 1 where ``{text}`` is, and drop the attributes."""
        assert regex_role_replacement("r", TagDef(template=template)) == expected

    @pytest.mark.parametrize(
        ("role_def", "message"),
        [
            pytest.param(
                TagDef(template="{content}"), r"uses \{content\}", id="content"
            ),
            pytest.param(
                TagDef(template="{text|html}"), r"uses \{text\|html\}", id="html"
            ),
            pytest.param(
                TagDef(template="x", template_inline="y"),
                r"sets \['template_inline'\]",
                id="inline-variant",
            ),
            pytest.param(
                TagDef(self_closing=True), r"sets \['no template'\]", id="no-template"
            ),
        ],
    )
    def test_role_that_a_regex_group_cannot_fill_raises(
        self, role_def: TagDef, message: str
    ) -> None:
        """Reject a role whose template needs more than the text of the match."""
        with pytest.raises(ValueError, match=message):
            regex_role_replacement("r", role_def)

    def test_role_with_a_pattern_and_a_replacement_raises(self) -> None:
        """Keep ``replace`` out of a tag that the role writes."""
        with pytest.raises(ValueError, match="also sets"):
            TagDef(role="image", pattern="(a)", replace="x")


class TestSubPattern:
    """Test ``sub_pattern``/``sub_replace`` secondary regex within matches."""

    def test_unordered_list(self) -> None:
        """Convert [*] items to unordered list markers within [list]."""
        tags = {
            "list_unordered": TagDef(
                pattern=r"\[list\]\s*([\s\S]*?)\[/list\]",
                replace="{1}",
                sub_pattern=r"\[\*\]\s*(.*?)(?=\[\*\]|\s*$)",
                sub_replace="- {1}\n",
            ),
        }
        result = apply_regex_tags("[list][*]a[*]b[/list]", tags)
        assert result == "- a\n- b\n"

    def test_inner_tag_names_ignore_case(self) -> None:
        """Match the tags inside a ``[list]`` whatever their case."""
        tags = {
            "list_unordered": TagDef(
                pattern=r"\[list\]\s*([\s\S]*?)\[/list\]",
                replace="{1}",
                sub_pattern=r"\[li\]\s*(.*?)(?=\[li\]|\s*$)",
                sub_replace="- {1}\n",
            ),
        }
        assert apply_regex_tags("[LIST][LI]a[Li]b[/LIST]", tags) == "- a\n- b\n"

    @pytest.mark.parametrize(
        ("sub_pattern", "sub_replace", "expected"),
        [
            pytest.param("x", "X", "X", id="cannot-match-empty"),
            pytest.param("^(.*)$", "- {1};", "- x;", id="can-match-empty"),
        ],
    )
    def test_unmatched_outer_group_becomes_empty(
        self, sub_pattern: str, sub_replace: str, expected: str
    ) -> None:
        """Substitute an outer group that did not match as empty text."""
        tags = {
            "l": TagDef(
                pattern=r"\[l\](x)(y)?\[/l\]",
                replace="{1}{2}",
                sub_pattern=sub_pattern,
                sub_replace=sub_replace,
            )
        }
        assert apply_regex_tags("[l]x[/l]", tags) == expected

    def test_group_text_that_looks_like_a_placeholder_is_kept(self) -> None:
        """Keep ``{2}`` literal when it comes from the text of an outer group."""
        tags = {
            "l": TagDef(
                pattern=r"\[l\](.*?)\|(.*?)\[/l\]",
                replace="{1}/{2}",
                sub_pattern="x",
                sub_replace="X",
            )
        }
        assert apply_regex_tags("[l]{2}|y[/l]", tags) == "{2}/y"

    def test_ordered_list(self) -> None:
        """Convert [*] items to ordered list markers within [list=1]."""
        tags = {
            "list_ordered": TagDef(
                pattern=r"\[list=1\]\s*([\s\S]*?)\[/list\]",
                replace="{1}",
                sub_pattern=r"\[\*\]\s*(.*?)(?=\[\*\]|\s*$)",
                sub_replace="1. {1}\n",
            ),
        }
        result = apply_regex_tags("[list=1][*]first[*]second[/list]", tags)
        assert result == "1. first\n1. second\n"

    def test_last_item_captured(self) -> None:
        """Capture the last item in a list (no trailing [*] or [/list])."""
        tags = {
            "list_unordered": TagDef(
                pattern=r"\[list\]\s*([\s\S]*?)\[/list\]",
                replace="{1}",
                sub_pattern=r"\[\*\]\s*(.*?)(?=\[\*\]|\s*$)",
                sub_replace="- {1}\n",
            ),
        }
        result = apply_regex_tags("[list][*]a[*]b[*]c[/list]", tags)
        assert result == "- a\n- b\n- c\n"

    def test_sub_pattern_without_sub_replace_ignored(self) -> None:
        """Ignore sub_pattern when sub_replace is not set."""
        tags = {
            "t": TagDef(
                pattern=r"\[t\](.*?)\[/t\]",
                replace="{1}",
                sub_pattern=r"x",
            ),
        }
        result = apply_regex_tags("[t]xhello[/t]", tags)
        assert result == "xhello"

    def test_sub_replace_without_sub_pattern_ignored(self) -> None:
        """Ignore sub_replace when sub_pattern is not set."""
        tags = {
            "t": TagDef(
                pattern=r"\[t\](.*?)\[/t\]",
                replace="{1}",
                sub_replace="replaced",
            ),
        }
        result = apply_regex_tags("[t]hello[/t]", tags)
        assert result == "hello"

    def test_mixed_lists_in_same_document(self) -> None:
        """Handle ordered and unordered lists in the same document."""
        tags = {
            "list_unordered": TagDef(
                pattern=r"\[list\]\s*([\s\S]*?)\[/list\]",
                replace="{1}",
                sub_pattern=r"\[\*\]\s*(.*?)(?=\[\*\]|\s*$)",
                sub_replace="- {1}\n",
            ),
            "list_ordered": TagDef(
                pattern=r"\[list=1\]\s*([\s\S]*?)\[/list\]",
                replace="{1}",
                sub_pattern=r"\[\*\]\s*(.*?)(?=\[\*\]|\s*$)",
                sub_replace="1. {1}\n",
            ),
        }
        text = "[list][*]a[*]b[/list]\n[list=1][*]one[*]two[/list]"
        result = apply_regex_tags(text, tags)
        assert "- a\n" in result
        assert "- b\n" in result
        assert "1. one\n" in result
        assert "1. two\n" in result


class TestUnknownTags:
    """Test unknown tag handling strategies."""

    @pytest.mark.parametrize(
        ("tags", "nodes", "options", "expected"),
        [
            pytest.param(
                {},
                _wrap("foo", "bar"),
                {},
                "[foo]bar[/foo]",
                id="passthrough",
            ),
            pytest.param(
                {},
                _wrap("foo", "bar", "val"),
                {},
                "[foo=val]bar[/foo]",
                id="passthrough-with-attribute",
            ),
            pytest.param(
                {},
                _wrap("foo", "bar"),
                {"unknown_tags": "strip"},
                "bar",
                id="strip",
            ),
            pytest.param(
                {"b": _BOLD},
                (
                    TagNode("b", None, (TextNode("bold", 3),), position=0),
                    TagNode("foo", None, (TextNode("unknown", 18),), position=11),
                ),
                {},
                "**bold**[foo]unknown[/foo]",
                id="known-and-unknown-mixed",
            ),
            pytest.param(
                {},
                (TagNode("foo", None, (), self_closing=True, position=0),),
                {},
                "[foo]",
                id="passthrough-self-closing",
            ),
            pytest.param(
                {},
                (TagNode("img", "photo.png", (), self_closing=True, position=0),),
                {},
                "[img=photo.png]",
                id="passthrough-self-closing-with-attribute",
            ),
            pytest.param(
                {},
                (
                    TagNode(
                        "foo",
                        "k=v",
                        (TextNode("bar", 9),),
                        position=0,
                        spaced=True,
                    ),
                ),
                {},
                "[foo k=v]bar[/foo]",
                id="passthrough-keeps-a-named-attribute",
            ),
        ],
    )
    def test_strategy(
        self,
        tags: dict[str, TagDef],
        nodes: tuple[Node, ...],
        options: dict[str, Any],
        expected: str,
    ) -> None:
        """Render an unknown tag as the strategy says."""
        assert transform(nodes, tags, **options) == expected

    def test_error(self) -> None:
        """Raise ``UnknownTagError`` for unknown tags in error mode."""
        nodes = (TagNode("foo", None, (TextNode("bar", 5),), position=42),)
        with pytest.raises(
            UnknownTagError,
            match=r"Unknown tag: \[foo\] at position 42",
        ):
            transform(nodes, {}, unknown_tags="error")

    def test_error_attributes(self) -> None:
        """Store tag name and position on ``UnknownTagError``."""
        nodes = (TagNode("foo", None, (TextNode("bar", 5),), position=42),)
        with pytest.raises(UnknownTagError) as exc_info:
            transform(nodes, {}, unknown_tags="error")
        assert exc_info.value.tag == "foo"
        assert exc_info.value.position == 42


class TestParseAttrs:
    """Test ``parse_attrs`` parsing logic."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param(
                "http://example.com", {"0": "http://example.com"}, id="bare-url"
            ),
            pytest.param(
                "User post_id=123 time=456",
                {"0": "User", "post_id": "123", "time": "456"},
                id="positional-and-named",
            ),
            pytest.param(
                'width="100" height="50" alt="city gate"',
                {"width": "100", "height": "50", "alt": "city gate"},
                id="quoted-values",
            ),
            pytest.param('"Mr. Writer"', {"0": "Mr. Writer"}, id="quoted-positional"),
            pytest.param(
                '"Mr. Writer" post_id=123',
                {"0": "Mr. Writer", "post_id": "123"},
                id="quoted-positional-and-named",
            ),
            pytest.param(
                'alt="This is one\nof the gates"',
                {"alt": "This is one\nof the gates"},
                id="newline-in-quoted-value",
            ),
            pytest.param(
                'foo 0="bar"', {"0": 'foo 0="bar"'}, id="key-zero-is-positional"
            ),
            pytest.param('"unclosed', {"0": "unclosed"}, id="unterminated-positional"),
            pytest.param('alt="unclosed', {"alt": "unclosed"}, id="unterminated-named"),
            pytest.param("1foo=bar", {"0": "1foo=bar"}, id="digit-leading-key"),
            pytest.param("123=bar", {"0": "123=bar"}, id="digit-only-key"),
            pytest.param("a\tb  c", {"0": "a\tb  c"}, id="spacing-kept"),
            pytest.param("a  b k=v", {"0": "a  b", "k": "v"}, id="spacing-before-pair"),
            pytest.param("x p=1 y", {"0": "x y", "p": "1"}, id="pair-between-values"),
            pytest.param(
                "https://a.com/s?q=foo bar=baz",
                {"0": "https://a.com/s?q=foo", "bar": "baz"},
                id="url-then-pair",
            ),
            pytest.param("'John Doe'", {"0": "John Doe"}, id="single-quoted"),
            pytest.param(
                "'Mr. Writer' post_id=123",
                {"0": "Mr. Writer", "post_id": "123"},
                id="single-quoted-positional-and-named",
            ),
            pytest.param(
                "alt='city gate' width=50",
                {"alt": "city gate", "width": "50"},
                id="single-quoted-named",
            ),
            pytest.param(
                '"it\'s" \'a "b"\'',
                {"0": 'it\'s a "b"'},
                id="the-other-quote-inside",
            ),
            pytest.param(
                "O'Brien's post", {"0": "O'Brien's post"}, id="apostrophe-in-a-word"
            ),
            pytest.param(
                "'unclosed", {"0": "'unclosed"}, id="unterminated-single-quote"
            ),
            pytest.param(
                "rock 'n roll", {"0": "rock 'n roll"}, id="single-quote-that-is-no-pair"
            ),
            pytest.param(
                "'90s style='bold'",
                {"0": "'90s", "style": "bold"},
                id="unclosed-single-quote-before-a-named-pair",
            ),
            pytest.param(
                "'a b' c='d e'",
                {"0": "a b", "c": "d e"},
                id="single-quoted-positional-and-named-pair",
            ),
            pytest.param(
                "'Bob's secret'",
                {"0": "Bob's secret"},
                id="apostrophe-inside-single-quotes",
            ),
        ],
    )
    def test_parse_attrs(self, raw: str, expected: dict[str, str]) -> None:
        """Split the attribute into a positional value and named pairs."""
        assert parse_attrs(raw) == expected

    def test_unclosed_single_quotes_scale_linearly(self) -> None:
        """Read many single quotes that nothing closes in linear time."""
        assert_scales_linearly(
            lambda size: "'x " * size,
            parse_attrs,
            small=2000,
            large=8000,
        )


class TestAttrWithoutValue:
    """Test a tag whose attribute holds no value that its template reads."""

    @pytest.mark.parametrize(
        ("template", "source", "expected"),
        [
            pytest.param("A:{attr.0} C:{content}", "[x k=v]t[/x]", "C:t", id="keyed"),
            pytest.param("A:{attr.0} C:{content}", "[x=]t[/x]", "C:t", id="empty"),
            pytest.param(
                "A:{attr.0} C:{content}", '[x=""]t[/x]', "C:t", id="empty-pair"
            ),
            pytest.param(
                "A:{attr.0} C:{content}", '[x=" "]t[/x]', "C:t", id="blank-pair"
            ),
            pytest.param(
                "A:{attr.0} C:{content}", "[x=v k=w]t[/x]", "A:v C:t", id="first"
            ),
            pytest.param(
                "A:{attr} C:{content}", "[x k=v]t[/x]", "A:k=v C:t", id="whole"
            ),
            pytest.param(
                "A:{attr.k} C:{content}", "[x k=v]t[/x]", "A:v C:t", id="named"
            ),
            pytest.param(
                "A:{attr.0}{attr.k} C:{content}", "[x k=v]t[/x]", "A:v C:t", id="both"
            ),
        ],
    )
    def test_attr_with_no_positional_value(
        self, template: str, source: str, expected: str
    ) -> None:
        """Drop the attribute only when its template reads just ``{attr.0}``."""
        converter = BBCode(
            profile="common",
            extra_tags={"x": TagDef(template=template, template_no_attr="C:{content}")},
        )
        assert converter.convert(source).strip() == expected

    @pytest.mark.parametrize(
        ("template", "block", "source", "expected"),
        [
            pytest.param(
                "A:{attr.0} C:{content}",
                "{attr}|{content}",
                "[x k=v]a\nb[/x]",
                "k=v|a\\\nb",
                id="block-reads-the-whole-attribute",
            ),
            pytest.param(
                "{attr}|{content}",
                "A:{attr.0} C:{content}",
                "[x k=v]a\nb[/x]",
                "A: C:a\\\nb",
                id="block-reads-only-the-first-value",
            ),
            pytest.param(
                "{attr}|{content}",
                "A:{attr.0} C:{content}",
                "t [x k=v]a[/x]",
                "t k=v|a",
                id="inline-content-uses-the-template",
            ),
        ],
    )
    def test_chosen_template_decides(
        self, template: str, block: str, source: str, expected: str
    ) -> None:
        """Test the template that renders, which may be ``template_block``."""
        converter = BBCode(
            profile="common",
            extra_tags={
                "x": TagDef(
                    template=template,
                    template_block=block,
                    template_no_attr="C:{content}",
                )
            },
        )
        assert converter.convert(source).strip() == expected


class TestUnquoteAttr:
    """Test the quotes stripped from a whole attribute value."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param('[x="a b"]t[/x]', "A:a b C:t", id="double"),
            pytest.param("[x='a b']t[/x]", "A:a b C:t", id="single"),
            pytest.param(
                '[x= "a b" ]t[/x]', "A:a b C:t", id="spaces-around-the-quotes"
            ),
            pytest.param("[x=a b]t[/x]", "A:a b C:t", id="unquoted"),
            pytest.param("[x='']t[/x]", "A: C:t", id="empty-pair"),
            pytest.param(
                "[x='Bob's secret']t[/x]", "A:Bob's secret C:t", id="apostrophe"
            ),
            pytest.param('[x="it\'s"]t[/x]', "A:it's C:t", id="other-quote-inside"),
            pytest.param("[x='a' 'b']t[/x]", "A:'a' 'b' C:t", id="two-values"),
            pytest.param("[x=\"a b']t[/x]", "A:\"a b' C:t", id="mismatched"),
            pytest.param('[x=say "hi"]t[/x]', 'A:say "hi" C:t', id="not-at-the-start"),
        ],
    )
    def test_bare_attr_placeholder_is_unquoted(
        self, source: str, expected: str
    ) -> None:
        """Fill ``{attr}`` without the quotes that wrap the whole attribute."""
        converter = BBCode(
            profile="common",
            extra_tags={"x": TagDef(template_with_attr="A:{attr} C:{content}")},
        )
        assert converter.convert(source).strip() == expected

    def test_fix_keeps_the_quotes_as_written(self) -> None:
        """Leave the quotes in the BBCode that ``fix`` writes."""
        source = "[url='https://example.com']x"
        assert BBCode(profile="common").fix(source) == f"{source}[/url]"


class TestLinkDestination:
    """Test how a URL value is trimmed and completed where a template writes it."""

    @pytest.mark.parametrize(
        ("template", "source", "expected"),
        [
            pytest.param(
                "[{content}]({attr|url})",
                "[x=www.a.com]t[/x]",
                "[t](https://www.a.com)",
                id="link",
            ),
            pytest.param(
                "<{attr|url}>",
                "[x=www.a.com]t[/x]",
                "<https://www.a.com>",
                id="autolink",
            ),
            pytest.param(
                "[{content}]({attr|url})",
                "[x= WWW.a.com ]t[/x]",
                "[t](https://WWW.a.com)",
                id="trimmed-and-capitals",
            ),
            pytest.param(
                "mailto:{attr|url}",
                "[x=www.a.com]t[/x]",
                "mailto:www.a.com",
                id="after-other-text",
            ),
            pytest.param(
                "watch?v={attr|url}",
                "[x=www.a.com]t[/x]",
                "watch?v=www.a.com",
                id="in-a-query",
            ),
            pytest.param(
                "[{content}]({attr|url})",
                "[x=wwwa.com]t[/x]",
                "[t](wwwa.com)",
                id="no-dot",
            ),
            pytest.param(
                "[{content}]({attr|url})", "[x=a.com]t[/x]", "[t](a.com)", id="no-www"
            ),
            pytest.param(
                "[{content}]({attr|url}{attr|url})",
                "[x=www.a.com]t[/x]",
                "[t](https://www.a.comwww.a.com)",
                id="a-run-completes-once",
            ),
        ],
    )
    def test_url_value(self, template: str, source: str, expected: str) -> None:
        """Trim any URL, and complete only a ``www.`` host that opens a destination."""
        converter = BBCode(
            profile="common", extra_tags={"x": TagDef(template_with_attr=template)}
        )
        assert converter.convert(source).strip() == expected

    def test_fix_keeps_the_url_as_written(self) -> None:
        """Leave the URL as written in the BBCode that ``fix`` writes."""
        source = "[url= www.example.com ]x"
        assert BBCode(profile="common").fix(source) == f"{source}[/url]"


class TestTemplateSinglePass:
    """Test that template placeholders are never substituted twice."""

    def test_content_that_looks_like_the_attribute_placeholder_is_kept(self) -> None:
        """Keep ``{attr}`` literal when it comes from the tag's content."""
        tags = {"url": TagDef(template_with_attr="[{content}]({attr})")}
        nodes = (TagNode("url", "http://e.com", (TextNode("{attr}", 0),), position=0),)
        assert transform(nodes, tags) == "[{attr}](http://e.com)"

    @pytest.mark.parametrize("placeholder", ["{content}", "{attr}"])
    def test_attribute_that_looks_like_a_placeholder_is_kept(
        self, placeholder: str
    ) -> None:
        """Keep a placeholder literal when it comes from an attribute value."""
        tags = {"t": TagDef(template_with_attr="{attr.k}|{content}")}
        nodes = (TagNode("t", f"k={placeholder}", (TextNode("X", 0),), position=0),)
        assert transform(nodes, tags) == f"{placeholder}|X"


class TestAttrKeySubstitution:
    """Test ``{attr.KEY}`` template substitution."""

    @pytest.mark.parametrize(
        ("template", "attr", "content", "expected"),
        [
            pytest.param(
                "**{attr.0}:**\n{content}",
                "User post_id=123",
                "content",
                "**User:**\ncontent",
                id="positional",
            ),
            pytest.param(
                "![{attr.alt}]({content})",
                'width="100" alt="photo"',
                "img.png",
                "![photo](img.png)",
                id="named-key",
            ),
            pytest.param(
                "![{attr.height}]({content})",
                'width="100"',
                "img.png",
                "![](img.png)",
                id="missing-key-is-empty",
            ),
            pytest.param(
                "{attr.0}",
                'foo 0="bar"',
                "",
                'foo 0="bar"',
                id="key-zero-is-positional",
            ),
        ],
    )
    def test_attr_key(
        self, template: str, attr: str, content: str, expected: str
    ) -> None:
        """Fill ``{attr.KEY}`` from the attribute, or leave it empty if missing."""
        tags = {"t": TagDef(template=template)}
        assert transform(_wrap("t", content, attr), tags) == expected


class TestTemplateInline:
    """Test inline template selection."""

    @pytest.mark.parametrize(
        ("tags", "nodes", "expected"),
        [
            pytest.param(
                _NOTE_TAGS,
                (
                    TextNode("some text ", 0),
                    TagNode("note", None, (TextNode("detail", 20),), position=10),
                ),
                "some text **detail**",
                id="inline-after-text",
            ),
            pytest.param(
                _NOTE_TAGS,
                _wrap("note", "detail"),
                "> **Note:**\n> detail\n\n",
                id="block-at-the-start",
            ),
            pytest.param(
                _NOTE_TAGS,
                (
                    TextNode("line\n", 0),
                    TagNode("note", None, (TextNode("detail", 15),), position=5),
                ),
                "line\n\n> **Note:**\n> detail\n\n",
                id="block-after-a-newline",
            ),
            pytest.param(
                _NOTE_TAGS,
                (
                    TextNode("text ", 0),
                    TagNode("note", None, (TextNode("a\nb", 15),), position=5),
                ),
                "text\n\n> **Note:**\n> a\n> b\n\n",
                id="block-when-content-has-newlines",
            ),
            pytest.param(
                {
                    "s": TagDef(
                        template="<{content}>",
                        template_with_attr="<{attr}: {content}>",
                        template_inline="({content})",
                    )
                },
                (
                    TextNode("text ", 0),
                    TagNode("s", "T", (TextNode("x", 15),), position=5),
                    TagNode("s", None, (TextNode("y", 25),), position=20),
                ),
                "text <T: x>(y)",
                id="attribute-template-skips-the-inline-one",
            ),
            pytest.param(
                {"b": _BOLD},
                (
                    TextNode("text ", 0),
                    TagNode("b", None, (TextNode("bold", 10),), position=5),
                ),
                "text **bold**",
                id="default-without-an-inline-template",
            ),
        ],
    )
    def test_renders(
        self, tags: dict[str, TagDef], nodes: tuple[Node, ...], expected: str
    ) -> None:
        """Pick the inline or the block template by where the tag sits."""
        assert transform(nodes, tags) == expected


class TestSkipBlank:
    """Test ``skip_blank``, which drops the template around blank content."""

    @pytest.mark.parametrize("content", ["", " ", "\n", " \n\t"])
    def test_blank_content_renders_alone(self, content: str) -> None:
        """Render empty or whitespace-only content without the template."""
        tags = {"b": TagDef(template="**{content}**", skip_blank=True)}
        children = (TextNode(content, 3),) if content else ()
        nodes = (TagNode("b", None, children, position=0),)
        assert transform(nodes, tags) == content

    def test_content_with_text_keeps_the_template(self) -> None:
        """Wrap content that is not blank."""
        tags = {"b": TagDef(template="**{content}**", skip_blank=True)}
        nodes = (TagNode("b", None, (TextNode(" x ", 3),), position=0),)
        assert transform(nodes, tags) == "** x **"

    def test_default_keeps_the_template(self) -> None:
        """Wrap blank content when ``skip_blank`` is not set."""
        tags = {"b": TagDef(template="**{content}**")}
        nodes = (TagNode("b", None, (), position=0),)
        assert transform(nodes, tags) == "****"

    def test_blank_tag_adds_nothing_to_the_parent_text(self) -> None:
        """Pass the blank content up as the tag's text."""
        tags = {
            "a": TagDef(template="[{content}]({text})"),
            "b": TagDef(template="**{content}**", skip_blank=True),
        }
        blank = TagNode("b", None, (TextNode(" ", 6),), position=3)
        nodes = (TagNode("a", None, (TextNode("x", 3), blank), position=0),)
        assert transform(nodes, tags) == "[x ](x )"


class TestSingleLine:
    """Join the lines of a ``single_line`` tag's content with spaces."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("a\nb", "[a b](u)", id="line-break"),
            pytest.param("a\n\nb", "[a b](u)", id="blank-line"),
            pytest.param("\na\n  b \n", "[a b](u)", id="edge-and-indent"),
            pytest.param("a b", "[a b](u)", id="one-line"),
        ],
    )
    def test_lines_are_joined(self, text: str, expected: str) -> None:
        """Keep multi-line link text inside one link."""
        tags = {"u": TagDef(template="[{content}](u)", single_line=True)}
        nodes = (TagNode("u", None, (TextNode(text, 3),), position=0),)
        assert transform(nodes, tags) == expected

    def test_nested_markup_is_kept(self) -> None:
        """Keep markup in the content while joining its lines."""
        tags = {
            "u": TagDef(template="[{content}](u)", single_line=True),
            "b": TagDef(template="**{content}**"),
        }
        bold = TagNode("b", None, (TextNode("a", 6),), position=3)
        nodes = (TagNode("u", None, (bold, TextNode("\nb", 10)), position=0),)
        assert transform(nodes, tags) == "[**a** b](u)"

    @pytest.mark.parametrize(
        "text",
        [
            "a\n```\nl1\n    l2\n```\nb",
            "a\n> quoted\nb",
            "a\n- one\n- two\nb",
            "a\n  1. one\nb",
        ],
        ids=["fence", "quote", "bullet-list", "indented-ordered-list"],
    )
    def test_content_with_a_block_keeps_its_lines(self, text: str) -> None:
        """Keep the structure of a code fence, a quote or a list inside the content."""
        tags = {"u": TagDef(template="[{content}](u)", single_line=True)}
        nodes = (TagNode("u", None, (TextNode(text, 3),), position=0),)
        assert transform(nodes, tags) == f"[{text}](u)"

    def test_default_is_off(self) -> None:
        """Leave existing templates as they were: ``single_line`` defaults to off."""
        tags = {"u": TagDef(template="[{content}](u)")}
        nodes = (TagNode("u", None, (TextNode("a\nb", 3),), position=0),)
        assert transform(nodes, tags) == "[a\nb](u)"


class TestDistribute:
    """Test ``distribute`` marker distribution across block boundaries."""

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param(
                "> q\n> r\n\nafter", "> **q**\n> **r**\n\n**after**", id="quote"
            ),
            pytest.param("> > a\n> > b", "> > **a**\n> > **b**", id="nested-quote"),
            pytest.param("> \n> q", "> \n> **q**", id="empty-quote-line"),
            pytest.param(
                "> [!info]- T\n> s", "> [!info]- T\n> **s**", id="callout-header"
            ),
            pytest.param("- a\n- b\n\nc", "- **a**\n- **b**\n\n**c**", id="list"),
            pytest.param("- > a\n  > b", "- > **a**\n  > **b**", id="list-quote"),
            pytest.param(
                "a\n```\nx\n\ny\n```\nb",
                "**a**\n```\nx\n\ny\n```\n**b**",
                id="code",
            ),
            pytest.param(
                "> a\n> ```\n> x\n> ```\n> b",
                "> **a**\n> ```\n> x\n> ```\n> **b**",
                id="code-in-quote",
            ),
            pytest.param(
                "a\n~~~\nx\n~~~\nb", "**a**\n~~~\nx\n~~~\n**b**", id="tilde-fence"
            ),
            pytest.param(">!x!<\n>!y!<", "**>!x!<**\n**>!y!<**", id="spoiler"),
            pytest.param(
                "* a\n+ b\n1) c", "* **a**\n+ **b**\n1) **c**", id="other-markers"
            ),
            pytest.param(
                "```py\nx\n```\n\n- a",
                "```py\nx\n```\n\n- **a**",
                id="code-then-list",
            ),
            pytest.param("a\n```\nx", "**a**\n```\nx", id="unclosed-code"),
            pytest.param(
                "<details><summary>T</summary>\n\ns\n\n</details>",
                "<details><summary>T</summary>\n\n**s**\n\n</details>",
                id="details",
            ),
            pytest.param("a\n***\nb", "**a**\n\n***\n\n**b**", id="star-rule"),
            pytest.param("a\n---\nb", "**a**\n\n---\n\n**b**", id="rule"),
        ],
    )
    def test_blocks_are_not_wrapped(self, content: str, expected: str) -> None:
        """Wrap only the text of a quote, list item or paragraph, not its structure."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        nodes = (TagNode("b", None, (TextNode(content, 3),), position=0),)
        assert transform(nodes, tags) == expected

    @pytest.mark.parametrize(
        ("tag_def", "content", "expected"),
        [
            pytest.param(
                _BOLD_DISTRIBUTED, "para1\n\npara2", "**para1**\n\n**para2**", id="two"
            ),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "one\n\ntwo\n\nthree",
                "**one**\n\n**two**\n\n**three**",
                id="three",
            ),
            pytest.param(_BOLD_DISTRIBUTED, "single", "**single**", id="one"),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "line1\nline2",
                "**line1**\n**line2**",
                id="single-newline-per-line",
            ),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "a\nb\n\nc",
                "**a**\n**b**\n\n**c**",
                id="mixed-newlines",
            ),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "a\n\n\nb",
                "**a**\n\n**b**",
                id="triple-newline-is-one-boundary",
            ),
            pytest.param(
                TagDef(template="**{content}**", distribute=False),
                "a\n\nb",
                "**a\n\nb**",
                id="distribute-false",
            ),
            pytest.param(_BOLD, "a\n\nb", "**a\n\nb**", id="distribute-default"),
            pytest.param(
                TagDef(template="*{content}*", distribute=True),
                "a\n\nb",
                "*a*\n\n*b*",
                id="italic",
            ),
            pytest.param(
                TagDef(template="~~{content}~~", distribute=True),
                "a\n\nb",
                "~~a~~\n\n~~b~~",
                id="strikethrough",
            ),
            pytest.param(
                TagDef(template="<u>{content}</u>", distribute=True),
                "a\n\nb",
                "<u>a</u>\n\n<u>b</u>",
                id="underline",
            ),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "\n\ncontent\n\n",
                "**content**",
                id="empty-segments-filtered",
            ),
            pytest.param(
                TagDef(
                    template="**{content}**",
                    template_block="BLOCK:{content}",
                    distribute=True,
                ),
                "a\n\nb",
                "**a**\n\n**b**",
                id="takes-priority-over-the-block-template",
            ),
            pytest.param(
                TagDef(
                    template_no_attr="NOATTR:{content}",
                    template="DEFAULT:{content}",
                    distribute=True,
                ),
                "a\n\nb",
                "NOATTR:a\n\nNOATTR:b",
                id="uses-the-no-attribute-template",
            ),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "First paragraph\n\n- list item\n\nSecond paragraph",
                "**First paragraph**\n\n- **list item**\n\n**Second paragraph**",
                id="paragraphs-and-list-item",
            ),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "Title\n- item",
                "**Title**\n- **item**",
                id="title-and-list-item",
            ),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "Title\n1. item",
                "**Title**\n1. **item**",
                id="title-and-ordered-item",
            ),
            pytest.param(
                _BOLD_DISTRIBUTED, "- a\n- b", "- **a**\n- **b**", id="list-items"
            ),
            pytest.param(
                _BOLD_DISTRIBUTED,
                "text\n- item\n\npara",
                "**text**\n- **item**\n\n**para**",
                id="text-list-item-and-paragraph",
            ),
        ],
    )
    def test_distributes(self, tag_def: TagDef, content: str, expected: str) -> None:
        """Wrap each paragraph, line or list item the way the template says."""
        assert transform(_wrap("t", content), {"t": tag_def}) == expected

    def test_nested_bold_and_italic(self) -> None:
        """Distribute nested bold and italic across block boundaries."""
        tags = {
            "b": TagDef(template="**{content}**", distribute=True),
            "i": TagDef(template="*{content}*", distribute=True),
        }
        inner = TagNode("i", None, (TextNode("a\n\nb", 6),), position=3)
        outer = TagNode("b", None, (inner,), position=0)
        assert transform((outer,), tags) == "***a***\n\n***b***"

    def test_with_attribute_uses_the_attribute_template(self) -> None:
        """Select ``template_with_attr`` when distributing with an attribute."""
        tags = {
            "color": TagDef(
                template="{content}",
                template_with_attr='<span style="color:{attr}">{content}</span>',
                distribute=True,
            )
        }
        expected = (
            '<span style="color:red">a</span>\n\n<span style="color:red">b</span>'
        )
        assert transform(_wrap("color", "a\n\nb", "red"), tags) == expected


class TestEdgeWhitespace:
    """Keep a distributed tag's edge whitespace outside its markers."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(" x ", "**x** ", id="both-edges"),
            pytest.param(" x", "**x**", id="leading"),
            pytest.param("x ", "**x** ", id="trailing"),
            pytest.param("x", "**x**", id="none"),
            pytest.param("  \t x \t ", "**x** ", id="whitespace-run"),
            pytest.param("\u00a0x\u00a0", "**x** ", id="no-break-space"),
            pytest.param(" a  b ", "**a  b** ", id="inner-whitespace-kept"),
            pytest.param("    x", "**x**", id="four-spaces-are-not-code"),
        ],
    )
    def test_edge_whitespace_moves_outside_the_markers(
        self, text: str, expected: str
    ) -> None:
        """Mark up only the text, with each edge reduced to one space outside."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        nodes = (TagNode("b", None, (TextNode(text, 3),), position=0),)
        assert transform(nodes, tags) == expected

    @pytest.mark.parametrize(
        ("after", "expected"),
        [
            pytest.param(" b", "a **x** b", id="space"),
            pytest.param("\tb", "a **x**\tb", id="tab"),
            pytest.param("b", "a **x** b", id="no-space"),
            pytest.param("  b", "a **x**  b", id="input-spaces-kept"),
        ],
    )
    def test_moved_space_merges_with_the_space_after(
        self, after: str, expected: str
    ) -> None:
        """Drop the space moved out of the tag when the text after starts with one."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        nodes = (
            TextNode("a ", 0),
            TagNode("b", None, (TextNode(" x ", 5),), position=2),
            TextNode(after, 13),
        )
        assert transform(nodes, tags) == expected

    def test_each_line_keeps_its_edge_whitespace_outside(self) -> None:
        """Mark up the text of every line, and leave the blank line between blocks."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        nodes = (TagNode("b", None, (TextNode(" a \n b \n\n c ", 3),), position=0),)
        assert transform(nodes, tags) == "**a**\n**b**\n\n**c** "

    def test_list_marker_stays_first_on_its_line(self) -> None:
        """Move the whitespace after the marker, not before it."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        content = TextNode("- a \n- b ", 3)
        nodes = (TagNode("b", None, (content,), position=0),)
        assert transform(nodes, tags) == "- **a**\n- **b** "

    def test_inline_template_gets_the_content_without_edge_spaces(self) -> None:
        """Apply the inline template to the text and keep the spaces outside it."""
        tags = {
            "b": TagDef(
                template="**{content}**",
                template_inline="__{content}__",
                distribute=True,
            )
        }
        nodes = (
            TextNode("a", 0),
            TagNode("b", None, (TextNode(" x ", 4),), position=1),
        )
        assert transform(nodes, tags) == "a __x__ "

    def test_attribute_in_the_template_stays_inside_the_spaces(self) -> None:
        """Wrap the whole template, attribute included, in the edge spaces."""
        tags = {"s": TagDef(template="{attr}: >!{content}!<", distribute=True)}
        nodes = (TagNode("s", "Ann", (TextNode(" x ", 3),), position=0),)
        assert transform(nodes, tags) == "Ann: >!x!< "

    def test_template_without_distribute_keeps_the_content_as_is(self) -> None:
        """Leave the whitespace inside the template when ``distribute`` is False."""
        tags = {"b": TagDef(template="**{content}**")}
        nodes = (TagNode("b", None, (TextNode(" x ", 3),), position=0),)
        assert transform(nodes, tags) == "** x **"

    def test_raw_content_is_kept_as_written(self) -> None:
        """Keep the whitespace of a raw tag inside its template."""
        tags = {"k": TagDef(template="`{content}`", raw=True, distribute=True)}
        nodes = (TagNode("k", None, (TextNode("  a  ", 3),), position=0),)
        assert transform(nodes, tags) == "`   a   `"

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("   ", "**   **", id="spaces"),
            pytest.param(" \n ", "** **\n** **", id="two-blank-lines"),
            pytest.param("a\n \nb", "**a**\n** **\n**b**", id="blank-line-between"),
            pytest.param("a\n\n  ", "**a**\n\n**  **", id="blank-paragraph-last"),
        ],
    )
    def test_whitespace_only_content_renders_as_before(
        self, text: str, expected: str
    ) -> None:
        """Wrap content that has no text, or a line that has none, unchanged."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        nodes = (TagNode("b", None, (TextNode(text, 3),), position=0),)
        assert transform(nodes, tags) == expected

    def test_whitespace_only_content_keeps_the_attribute(self) -> None:
        """Print an attribute outside the content even when the content is blank."""
        tags = {
            "s": TagDef(template_with_attr="{attr}: >!{content}!<", distribute=True)
        }
        nodes = (TagNode("s", "Ann", (TextNode("   ", 3),), position=0),)
        assert transform(nodes, tags) == "Ann: >!   !<"

    def test_whitespace_only_content_of_an_unknown_tag_still_raises(self) -> None:
        """Raise for a tag without a template, whatever its content."""
        tags = {
            "s": TagDef(template_with_attr="{attr}: >!{content}!<", distribute=True)
        }
        nodes = (TagNode("s", None, (TextNode("   ", 3),), position=0),)
        with pytest.raises(UnknownTagError):
            transform(nodes, tags, unknown_tags="error")


class TestEdgeWhitespaceLimits:
    """Leave edge whitespace alone where moving it would do harm."""

    @pytest.mark.parametrize(
        ("before", "expected"),
        [
            pytest.param("   ", "   **x**", id="indent-of-three"),
            pytest.param("a ", "a **x**", id="after-a-space"),
            pytest.param("a\n", "a\n**x**", id="after-a-line-break"),
            pytest.param("a", "a **x**", id="after-text"),
        ],
    )
    def test_leading_space_is_not_added_to_whitespace_before_the_tag(
        self, before: str, expected: str
    ) -> None:
        """Add no space where the text already ends in whitespace or starts a line."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        nodes = (
            TextNode(before, 0),
            TagNode("b", None, (TextNode(" x", 9),), position=len(before)),
        )
        assert transform(nodes, tags) == expected

    def test_backslash_before_trailing_space_does_not_escape_the_delimiter(
        self,
    ) -> None:
        """Keep the space after a backslash inside the template, as before."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        nodes = (TagNode("b", None, (TextNode("a\\ ", 3),), position=0),)
        assert transform(nodes, tags) == "**a\\ **"

    def test_even_run_of_backslashes_leaves_the_delimiter_free(self) -> None:
        """Move the space as usual when the backslashes escape each other."""
        tags = {"b": TagDef(template="**{content}**", distribute=True)}
        nodes = (TagNode("b", None, (TextNode("a\\\\ ", 3),), position=0),)
        assert transform(nodes, tags) == "**a\\\\** "

    def test_content_prefix_makes_the_output_a_block_without_edge_spaces(self) -> None:
        """Leave the edge spaces inside a block quote's content."""
        tags = {"q": TagDef(template="{content}", content_prefix="> ", distribute=True)}
        nodes = (TagNode("q", None, (TextNode(" x ", 3),), position=0),)
        assert transform(nodes, tags).startswith(">")

    def test_unknown_distributed_tag_keeps_its_spacing(self) -> None:
        """Pass an untemplated tag through with its content as typed."""
        tags = {"s": TagDef(template_with_attr="{attr}: {content}", distribute=True)}
        nodes = (TagNode("s", None, (TextNode(" x ", 3),), position=0),)
        assert transform(nodes, tags) == "[s] x [/s]"

    def test_unknown_distributed_tag_still_raises_with_text(self) -> None:
        """Raise for an untemplated tag whose content has text."""
        tags = {"s": TagDef(template_with_attr="{attr}: {content}", distribute=True)}
        nodes = (TagNode("s", None, (TextNode(" x ", 3),), position=0),)
        with pytest.raises(UnknownTagError):
            transform(nodes, tags, unknown_tags="error")


class TestTagDefRawField:
    """Verify TagDef has a raw field."""

    def test_default_false(self) -> None:
        """Default raw to False."""
        tag = TagDef(template="{content}")
        assert tag.raw is False

    def test_raw_true(self) -> None:
        """Accept raw=True."""
        tag = TagDef(template="`{content}`", raw=True)
        assert tag.raw is True


class TestTagDefRoleField:
    """Test the ``role`` field on ``TagDef``."""

    def test_role_defaults_to_none(self) -> None:
        """Leave ``role`` unset on template-mode definitions."""
        assert TagDef(template="x").role is None

    def test_role_with_parsing_flags_allowed(self) -> None:
        """Allow ``raw`` and ``self_closing`` alongside ``role``."""
        tag_def = TagDef(role="code", raw=True, self_closing=True)
        assert tag_def.role == "code"

    @pytest.mark.parametrize(
        ("make", "field"),
        [
            (lambda: TagDef(role="s", template="~~{content}~~"), "template"),
            (lambda: TagDef(role="s", template_inline="x"), "template_inline"),
            (lambda: TagDef(role="s", content_prefix="> "), "content_prefix"),
            (lambda: TagDef(role="s", distribute=True), "distribute"),
            (lambda: TagDef(role="s", pipe_table="cell"), "pipe_table"),
            (lambda: TagDef(role="s", sub_pattern="x"), "sub_pattern"),
        ],
    )
    def test_role_with_rendering_field_raises(
        self, make: Callable[[], TagDef], field: str
    ) -> None:
        """Reject a rendering field set together with ``role``."""
        with pytest.raises(ValueError, match=rf"remove \['{field}'\] or remove 'role'"):
            make()


class TestTagDefVariantField:
    """Test the ``variant`` field, which picks a variant of a tag's role."""

    def test_variant_with_role_allowed(self) -> None:
        """Keep the variant of a role-mode definition."""
        assert TagDef(role="heading", variant="2").variant == "2"

    def test_variant_without_role_raises(self) -> None:
        """Reject a variant on a template, which has no role to pick it from."""
        with pytest.raises(ValueError, match="sets variant '2' without role"):
            TagDef(template="## {content}", variant="2")

    def test_variant_that_is_not_a_string_raises(self) -> None:
        """Reject a level written as a number."""
        with pytest.raises(TypeError, match="variant must be a string, not int"):
            TagDef(role="heading", variant=cast("Any", 2))


class TestHeadingTemplateIsABlock:
    """Give a template that writes a heading a line of its own."""

    _TAGS = MappingProxyType(
        {
            "h": TagDef(template="## {content}"),
            "level": TagDef(
                template="**{content}**",
                variants={"2": TagDef(template="## {content}")},
            ),
            "b": TagDef(template="**{content}**"),
            "bold": TagDef(template="**{content}**", distribute=True),
            "table": TagDef(template="<table>\n{content}</table>", pipe_table="table"),
            "tr": TagDef(template="<tr>\n{content}</tr>\n", pipe_table="row"),
            "td": TagDef(template="<td>\n\n{content}\n\n</td>", pipe_table="cell"),
        }
    )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[h]T[/h]", "## T", id="alone"),
            pytest.param("a [h]T[/h] b", "a\n\n## T\n\nb", id="between-text"),
            pytest.param("[h]T[/h]b", "## T\n\nb", id="text-after"),
            pytest.param("[b][h]T[/h][/b]", "**## T**", id="inside-bold"),
            pytest.param("[h]#1[/h]", "## #1", id="hash-in-content"),
            pytest.param("#[h]T[/h]", "\\#\n\n## T", id="hash-before"),
            pytest.param("a [level=9]T[/level] b", "a **T** b", id="bold-fallback"),
            pytest.param(
                "[bold]x\n[h]T[/h]\ny[/bold]",
                "**x**\n\n## T\n\n**y**",
                id="line-of-distributed-bold",
            ),
            pytest.param(
                "[bold]x\n[level=2]T[/level]\ny[/bold]",
                "**x**\n\n## T\n\n**y**",
                id="variant-in-distributed-bold",
            ),
        ],
    )
    def test_heading_breaks_out_of_its_line(self, source: str, expected: str) -> None:
        """Start a paragraph for the heading, and another for the text after it."""
        assert BBCode(extra_tags=dict(self._TAGS)).convert(source) == expected

    @pytest.mark.parametrize(
        "cell", ["[h]T[/h]", "[level=2]T[/level]"], ids=["template", "variant"]
    )
    def test_table_that_holds_a_heading_is_html(self, cell: str) -> None:
        """Write HTML, since a pipe table's cell can't hold a heading."""
        result = BBCode(extra_tags=dict(self._TAGS)).convert(
            f"[table][tr][td]{cell}[/td][/tr][/table]"
        )
        assert result == "<table>\n\n<tr>\n\n<td>\n\n## T\n\n</td></tr>\n\n</table>"

    def test_variant_that_is_no_heading_keeps_a_pipe_table(self) -> None:
        """Read the variant that the attribute picks, not the others."""
        result = BBCode(extra_tags=dict(self._TAGS)).convert(
            "[table][tr][td][level=9]T[/level][/td][/tr][/table]"
        )
        assert result == "| **T** |\n| --- |"


class TestTagDefPipeTable:
    """Test the ``pipe_table`` field on ``TagDef``."""

    def test_unknown_part_raises(self) -> None:
        """Reject a part that is not a table, a row or a cell, and name the three."""
        with pytest.raises(
            ValueError,
            match=r"pipe_table 'column' is not one of 'cell', 'row', 'table'",
        ):
            TagDef(template="{content}", pipe_table=cast("Any", "column"))


class TestTagDefItemFields:
    """Check the fields that make a tag an item."""

    def test_item_of_takes_several_tags(self) -> None:
        """Keep a list of tags as a tuple, and give the parser one rule for them."""
        tag_def = TagDef(role="list_item", item_of=cast("Any", ["ul", "OL"]))
        assert tag_def.item_of == ("ul", "OL")
        assert item_rules({"li": tag_def}) == {"li": ItemRule("ul", also=("ol",))}
        assert hash(tag_def) == hash(TagDef(role="list_item", item_of=("ul", "OL")))

    @pytest.mark.parametrize(
        ("item_of", "error", "match"),
        [
            pytest.param((), ValueError, "item_of is empty", id="empty"),
            pytest.param(("ul", 1), TypeError, "must hold strings", id="not-strings"),
        ],
    )
    def test_item_of_rejects_a_bad_tuple(
        self, item_of: tuple[object, ...], error: type[Exception], match: str
    ) -> None:
        """Reject an empty tuple and one with a value that is not a string."""
        with pytest.raises(error, match=match):
            TagDef(template="{content}", item_of=cast("Any", item_of))

    def test_item_fields_allowed_with_role(self) -> None:
        """Allow the item fields, which set how a tag parses, on a role."""
        tag_def = TagDef(role="list_item", item_of="list", line_item=True)
        assert (tag_def.item_of, tag_def.line_item) == ("list", True)

    def test_later_fields_come_after_the_positional_fields(self) -> None:
        """Keep the positional order of the fields that came before ``reopen``."""
        names = [f.name for f in dataclasses.fields(TagDef)]
        assert names[-11:] == [
            "attr_pattern",
            "reopen",
            "variant",
            "attr_as_text",
            "open",
            "close",
            "text_pattern",
            "attr_after_space",
            "name_as_text",
            "line_items",
            "attr_words",
        ]

    def test_reopen_allowed_with_role(self) -> None:
        """Allow ``reopen``, which sets how a tag parses, on a role."""
        assert not TagDef(role="link", reopen=False).reopen

    @pytest.mark.parametrize(
        ("make", "match"),
        [
            pytest.param(
                lambda: TagDef(template="{content}", line_item=True),
                "sets line_item without item_of",
                id="line-item-alone",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", item_of="list", raw=True),
                "sets item_of 'list' with raw",
                id="raw",
            ),
            pytest.param(
                lambda: TagDef(template="x", item_of="list", self_closing=True),
                "sets item_of 'list' with self_closing",
                id="self-closing",
            ),
            pytest.param(
                lambda: TagDef(pattern="x", replace="y", item_of="list"),
                "sets item_of 'list' with pattern",
                id="regex",
            ),
        ],
    )
    def test_contradictions_raise(self, make: Callable[[], TagDef], match: str) -> None:
        """Reject item fields that contradict how the tag parses."""
        with pytest.raises(ValueError, match=match):
            make()

    @pytest.mark.parametrize(
        ("fields", "match"),
        [
            pytest.param({"item_of": 3}, "item_of must be a string, not int"),
            pytest.param(
                {"item_of": "list", "line_item": "no"},
                "line_item must be a bool, not str",
            ),
            pytest.param({"reopen": 0}, "reopen must be a bool, not int"),
        ],
        ids=["item-of", "line-item", "reopen"],
    )
    def test_wrong_types_raise(self, fields: dict[str, Any], match: str) -> None:
        """Reject item fields of the wrong type when the definition is made."""
        with pytest.raises(TypeError, match=match):
            TagDef(template="{content}", **fields)


class TestTagDefModes:
    """Test that a ``TagDef`` is in one mode, template or regex."""

    @pytest.mark.parametrize(
        "make",
        [
            lambda: TagDef(template="T{content}", pattern="x", replace="y"),
            lambda: TagDef(template_inline="T", sub_pattern="x", sub_replace="y"),
            lambda: TagDef(template_block="T", replace="y"),
        ],
        ids=["template", "template_inline", "template_block"],
    )
    def test_template_and_regex_fields_raise(self, make: Callable[[], TagDef]) -> None:
        """Reject a template field set together with a regex field."""
        with pytest.raises(ValueError, match="mixes template and regex fields"):
            make()

    def test_error_names_the_fields(self) -> None:
        """Name the template and the regex fields that clash."""
        with pytest.raises(
            ValueError,
            match=r"fields: 'template' with 'pattern', 'replace'; use one mode",
        ):
            TagDef(template="T", pattern="x", replace="y")

    def test_regex_fields_alone_are_accepted(self) -> None:
        """Accept a regex-mode definition with its parsing flags."""
        assert TagDef(pattern="x", replace="y", self_closing=True).pattern == "x"


class TestAttrPattern:
    """Test ``attr_pattern``, which picks the part of an attribute that renders."""

    _QUOTE = TagDef(role="quote", attr_pattern=r"""["']?([^"'|]++)""")

    @pytest.mark.parametrize(
        ("attr", "expected"),
        [
            pytest.param("bob|123", "bob", id="group-one"),
            pytest.param('"a b|1"', "a b", id="double-quoted"),
            pytest.param("'a b|1'", "a b", id="single-quoted"),
            pytest.param("bob", "bob", id="no-separator"),
            pytest.param("|1", "|1", id="no-match-keeps-the-attribute"),
        ],
    )
    def test_group_one_replaces_the_attribute(self, attr: str, expected: str) -> None:
        """Show group 1 of the pattern where the template writes ``{attr}``."""
        tags = {"q": TagDef(template="<{attr}>", attr_pattern=r"""["']?([^"'|]++)""")}
        nodes = (TagNode("q", attr, (TextNode("x", 0),), position=0),)
        assert transform(nodes, tags, escape=False) == f"<{expected}>"

    @pytest.mark.parametrize(
        "attr",
        [
            pytest.param('"a b|1"', id="double-quoted"),
            pytest.param("'a b|1'", id="single-quoted"),
            pytest.param(' "a b|1" ', id="spaces-around-the-quotes"),
        ],
    )
    def test_the_pattern_is_matched_after_the_quotes_are_stripped(
        self, attr: str
    ) -> None:
        """Match the value inside the quotes that wrap the whole attribute."""
        tags = {"q": TagDef(template="<{attr}>", attr_pattern=r"([^|]+)")}
        nodes = (TagNode("q", attr, (TextNode("x", 0),), position=0),)
        assert transform(nodes, tags, escape=False) == "<a b>"

    @pytest.mark.parametrize(
        ("attr", "expected"),
        [
            pytest.param('"a|b" t=1', "a", id="quoted-value-and-a-named-pair"),
            pytest.param("a|b t=1", "a", id="plain-value-and-a-named-pair"),
            pytest.param("t=1 'a|b'", "a", id="named-pair-first"),
            pytest.param("k=a|b", "k=a", id="only-a-named-pair"),
        ],
    )
    def test_the_pattern_sees_the_first_value(self, attr: str, expected: str) -> None:
        """Match the value that ``{attr.0}`` writes, not its quotes or a pair."""
        tags = {"q": TagDef(template="<{attr}>", attr_pattern=r"([^|]*)")}
        nodes = (TagNode("q", attr, (TextNode("x", 0),), position=0),)
        assert transform(nodes, tags, escape=False) == f"<{expected}>"

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[ol=a|b][li]x[/ol]", "a:\n\n- x", id="container"),
            pytest.param("[box][it=c|d]z[/box]", "[c] z", id="item"),
        ],
    )
    def test_the_pattern_applies_to_containers_and_items(
        self, source: str, expected: str
    ) -> None:
        """Pick the part of the attribute for a tag that holds items, or is one."""
        tags = {
            "ol": TagDef(
                template="{attr}:\n{content}",
                template_item="- {content}",
                attr_pattern=r"([^|]*)",
            ),
            "li": TagDef(template="{content}", item_of="ol"),
            "box": TagDef(template="{content}"),
            "it": TagDef(
                template="[{attr}] {content}",
                item_of="box",
                own_template=True,
                attr_pattern=r"([^|]*)",
            ),
        }
        assert BBCode(extra_tags=tags).convert(source) == expected

    def test_a_quote_does_not_leak_into_a_url(self) -> None:
        """Write ``a.com`` as the link, not ``%22a.com``, with a second attribute."""
        tags = {
            "u": TagDef(
                template_with_attr="[{content}]({attr|url})",
                template="{content}",
                attr_pattern=r"([^|]*)",
            )
        }
        nodes = (
            TagNode("u", '"a.com|label" title=t', (TextNode("x", 0),), position=0),
        )
        assert transform(nodes, tags, escape=False) == "[x](a.com)"

    def test_the_pattern_is_matched_at_the_start(self) -> None:
        """Ignore a match that is not at the start of the attribute."""
        tags = {"q": TagDef(template="<{attr}>", attr_pattern=r"(\d+)")}
        nodes = (TagNode("q", "a1", (TextNode("x", 0),), position=0),)
        assert transform(nodes, tags, escape=False) == "<a1>"

    def test_the_pattern_ignores_case_and_matches_line_breaks(self) -> None:
        """Match as a regex tag's pattern does: any case, and ``.`` takes a newline."""
        tags = {"q": TagDef(template="<{attr}>", attr_pattern=r"(.+?), post: \d+")}
        nodes = (TagNode("q", "A\nB, POST: 12", (TextNode("x", 0),), position=0),)
        assert transform(nodes, tags, escape=False) == "<A B>"

    def test_a_tag_without_an_attribute_is_unchanged(self) -> None:
        """Choose the no-attribute template when there is no attribute."""
        tags = {
            "q": TagDef(
                template_no_attr="none",
                template_with_attr="<{attr}>",
                attr_pattern=r"(.*)",
            )
        }
        nodes = (TagNode("q", None, (TextNode("x", 0),), position=0),)
        assert transform(nodes, tags, escape=False) == "none"

    def test_a_tag_without_a_template_keeps_the_attribute_as_written(self) -> None:
        """Write the whole attribute back when no template renders the tag."""
        bb = BBCode(
            extra_tags={
                "q": TagDef(
                    template_block="<{attr}>\n{content}", attr_pattern=r"([^|]*+)"
                )
            }
        )
        assert bb.convert("a [q=bob|123]hi[/q] b") == r"a \[q=bob|123\]hi\[/q\] b"

    def test_a_role_keeps_the_tags_pattern_when_the_preset_binds_it(self) -> None:
        """Bind a role to a tag that has its own pattern, and use the pattern."""
        bb = BBCode(extra_tags={"quote": self._QUOTE})
        assert bb.convert("[quote=bob|123]hi[/quote]") == "**bob:**\n\n> hi"

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_every_preset_sees_the_picked_part(self, preset: str) -> None:
        """Pass the picked part to the quote role of each built-in preset."""
        bb = BBCode(preset=preset, extra_tags={"quote": self._QUOTE})
        assert bb.convert("[quote=bob|123]hi[/quote]") == "**bob:**\n\n> hi"

    @pytest.mark.parametrize(
        ("make", "error", "message"),
        [
            pytest.param(
                lambda: TagDef(attr_pattern="("),
                ValueError,
                "not a regular expression",
                id="bad",
            ),
            pytest.param(
                lambda: TagDef(attr_pattern=r"\d+"),
                ValueError,
                "has no group",
                id="no-group",
            ),
            pytest.param(
                lambda: TagDef(attr_pattern=cast("Any", 3)),
                TypeError,
                "must be a string, got int",
                id="not-a-string",
            ),
            pytest.param(
                lambda: TagDef(role="bold", template="x", attr_pattern="(a)"),
                ValueError,
                "also sets",
                id="role-and-template",
            ),
            pytest.param(
                lambda: TagDef(pattern="x", replace="y", attr_pattern="(a)"),
                ValueError,
                "does nothing in regex mode",
                id="regex-mode",
            ),
            pytest.param(
                lambda: TagDef(template="**{content}**", attr_pattern="(a)"),
                ValueError,
                "no template uses",
                id="template-without-attr",
            ),
        ],
    )
    def test_invalid_definitions_raise(
        self, make: Callable[[], TagDef], error: type[Exception], message: str
    ) -> None:
        """Reject a pattern that is no regex, has no group, or sits on the wrong tag."""
        with pytest.raises(error, match=message):
            make()

    def test_a_profile_can_set_it_on_a_role_tag(self, tmp_path: Path) -> None:
        """Read ``attr_pattern`` from a profile table that names a role."""
        (tmp_path / "forum.toml").write_text(
            'layers = ["common"]\n[tags.quote]\nrole = "quote"\n'
            "attr_pattern = '([^|]*+)'\n",
            encoding="utf-8",
        )
        bb = BBCode(profile="forum", profile_dirs=[tmp_path])
        assert bb.convert("[quote=bob|1]hi[/quote]") == "**bob:**\n\n> hi"

    @pytest.mark.parametrize(
        ("table", "error", "message"),
        [
            pytest.param(
                'role = "quote"\nattr_pattern = "("',
                ValueError,
                r"^Tag 'quote': TagDef attr_pattern '\(' is not a regular",
                id="role-bad-regex",
            ),
            pytest.param(
                'role = "quote"\nattr_pattern = 3',
                TypeError,
                r"^Tag 'quote': TagDef attr_pattern must be a string, got int",
                id="role-not-a-string",
            ),
            pytest.param(
                'template = "{attr}"\nattr_pattern = 3',
                TypeError,
                r"^Tag 'quote': TagDef attr_pattern must be a string, got int",
                id="template-not-a-string",
            ),
        ],
    )
    def test_a_profile_error_names_the_tag(
        self, tmp_path: Path, table: str, error: type[Exception], message: str
    ) -> None:
        """Name the tag in the error for a bad ``attr_pattern`` in a profile."""
        (tmp_path / "forum.toml").write_text(
            f"[tags.quote]\n{table}\n", encoding="utf-8"
        )
        with pytest.raises(error, match=message):
            BBCode(profile="forum", profile_dirs=[tmp_path])


class TestAttrAsText:
    """Test ``attr_as_text``, which makes a tag whole when its attribute is its text."""

    _USER = TagDef(template="@{content}", attr_as_text=r"\w+")

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[user=bob] hi", "@bob hi", id="attribute-as-text"),
            pytest.param("[user]bob[/user]", "@bob", id="content"),
            pytest.param(
                "[user=b b]x[/user]", "@x", id="attribute-that-does-not-match"
            ),
        ],
    )
    def test_template_tag(self, source: str, expected: str) -> None:
        """Render the attribute as the content when it matches, else the content."""
        assert BBCode(extra_tags={"user": self._USER}).convert(source) == expected

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_role_tag_renders_as_with_content(self, preset: str) -> None:
        """Write what the role writes for the URL as content, under every preset."""
        img = TagDef(role="image", attr_as_text=r"https?://\S+")
        bb = BBCode(preset=preset, extra_tags={"img": img})
        url = "https://e.com/a.png"
        assert bb.convert(f"[img={url}]") == bb.convert(f"[img]{url}[/img]")

    def test_matches_without_regard_to_case(self) -> None:
        """Match the pattern as a regex tag's pattern matches, ignoring case."""
        user = TagDef(template="@{content}", attr_as_text="bob")
        assert BBCode(extra_tags={"user": user}).convert("[user=BOB]") == "@BOB"

    @pytest.mark.parametrize(
        ("make", "error", "message"),
        [
            pytest.param(
                lambda: TagDef(template="{content}", attr_as_text="("),
                ValueError,
                "not a regular expression",
                id="bad",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", attr_as_text=cast("Any", 3)),
                TypeError,
                "must be a string, got int",
                id="not-a-string",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", raw=True, attr_as_text="a"),
                ValueError,
                "with 'raw'",
                id="raw",
            ),
            pytest.param(
                lambda: TagDef(template="x", self_closing=True, attr_as_text="a"),
                ValueError,
                "with 'self_closing'",
                id="self-closing",
            ),
            pytest.param(
                lambda: TagDef(role="list_item", item_of="list", attr_as_text="a"),
                ValueError,
                "with 'item_of'",
                id="item",
            ),
            pytest.param(
                lambda: TagDef(pattern="x", replace="y", attr_as_text="a"),
                ValueError,
                "with 'pattern', 'replace'",
                id="regex-mode",
            ),
        ],
    )
    def test_invalid_definitions_raise(
        self, make: Callable[[], TagDef], error: type[Exception], message: str
    ) -> None:
        """Reject a pattern that is no regex, or a tag that can't be whole."""
        with pytest.raises(error, match=message):
            make()

    def test_a_profile_can_set_it_on_a_role_tag(self, tmp_path: Path) -> None:
        """Read ``attr_as_text`` from a profile table that names a role."""
        (tmp_path / "forum.toml").write_text(
            'layers = ["common"]\n[tags.img]\nrole = "image"\n'
            "attr_as_text = '/\\S+'\n",
            encoding="utf-8",
        )
        bb = BBCode(profile="forum", preset="gfm", profile_dirs=[tmp_path])
        assert bb.convert("[img=/a.png]") == "![](/a.png)"

    def test_a_self_closing_role_raises(self) -> None:
        """Name the tag and the role when the preset's role has no text to show."""
        with pytest.raises(
            ValueError, match=r"Tag 'line' sets attr_as_text, but role 'hr'"
        ):
            BBCode(extra_tags={"line": TagDef(role="hr", attr_as_text="x")})

    def test_quoted_attribute_is_matched_as_written(self) -> None:
        """Match the attribute with its quotes, so a quoted URL opens a tag."""
        img = TagDef(role="image", attr_as_text=r"https?://\S+")
        bb = BBCode(preset="gfm", extra_tags={"img": img})
        assert bb.validate('[img="https://e.com/a.png"]') == [
            ValidationIssue("img", "Unclosed tag", 0)
        ]

    def test_text_with_a_line_break_keeps_a_table_from_being_a_pipe_table(
        self,
    ) -> None:
        """Read a whole tag's text for line breaks, as a pipe table needs one line."""
        user = TagDef(template="@{content}", attr_as_text=".+")
        bb = BBCode(preset="gfm", extra_tags={"user": user})
        source = "[table][tr][td][user=a\nb][/td][/tr][/table]"
        expected = bb.convert("[table][tr][td][user]a\nb[/user][/td][/tr][/table]")
        assert bb.convert(source) == expected
        assert expected.startswith("<table>")

    def test_a_preset_role_may_not_set_it(self) -> None:
        """Reject ``attr_as_text`` in a preset, since it says how a tag parses."""
        with pytest.raises(ValueError, match=r"Role 'image' sets \['attr_as_text'\]"):
            _parse_role_def("image", {"template": "x", "attr_as_text": "a"})


_LINES = {
    "ul": TagDef(role="list", line_items=True),
    "ol": TagDef(role="list_ordered", line_items=True),
}
"""Godot-style lists, whose lines are their items."""


class TestLineItems:
    """Test ``line_items``, which makes each line of a tag's content an item."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[ul]\nA\nB\n[/ul]", "- A\n- B", id="lines"),
            pytest.param("[ol]\nA\nB\n[/ol]", "1. A\n2. B", id="numbered"),
            pytest.param(
                "Steps: [ul]A[/ul] after", "Steps:\n\n- A\n\nafter", id="a-block"
            ),
            pytest.param("[ul]\nA\n[/ul]More", "- A\n\nMore", id="text-after"),
            pytest.param("[ul]\nA\n\n  \nB\n[/ul]", "- A\n- B", id="blank-lines"),
            pytest.param("Title\n[ul][/ul]", "Title", id="empty"),
            pytest.param(
                "[ol]\nOuter\n[ul]\nNested\n[/ul]\nNext\n[/ol]",
                "1. Outer\n   - Nested\n2. Next",
                id="nested-joins-the-item-before",
            ),
            pytest.param(
                "[ul]\n[ul]\nInner\n[/ul]\nA\n[/ul]",
                "- - Inner\n- A",
                id="nested-first",
            ),
            pytest.param(
                "[ul]\n[code]a\nb[/code]\n[/ul]",
                "- ```\n  a\n  b\n  ```",
                id="code-block-in-an-item",
            ),
            pytest.param("[ul]\n[b]x[/b] y\n[/ul]", "- **x** y", id="tags-in-a-line"),
            pytest.param("[ul=1]\nA\nB\n[/ul]", "1. A\n2. B", id="a-variant"),
            pytest.param(
                "[ul]\n[b]A\nB[/b]\nC\n[/ul]",
                "- **A**\n- **B**\n- C",
                id="inline-tag-split-at-lines",
            ),
            pytest.param(
                "[ul]\n[b][i]x\ny[/i] z[/b]\n[/ul]",
                "- ***x***\n- ***y* z**",
                id="nested-inline-tags-split",
            ),
            pytest.param(
                "[ul]A\n[ul]B[/ul] tail\n[/ul]",
                "- A\n- - B\n\n  tail",
                id="nested-list-with-text-is-its-line",
            ),
        ],
    )
    def test_convert(self, source: str, expected: str) -> None:
        """Render each line as an item of the list role, in a block of its own."""
        assert BBCode(preset="gfm", extra_tags=_LINES).convert(source) == expected

    def test_a_template_tag_uses_its_item_template(self) -> None:
        """Render each line as the tag's ``template_item`` renders an item."""
        steps = TagDef(
            template="{content}", template_item="{n}) {content}", line_items=True
        )
        items = TagDef(template="{content}", template_item="{n}) {content}")
        bb = BBCode(
            extra_tags={
                "steps": steps,
                "items": items,
                "*": TagDef(role="list_item", item_of=("items", "list")),
            }
        )
        assert bb.convert("[steps]\nOpen\nPlay\n[/steps]") == bb.convert(
            "[items][*]Open[*]Play[/items]"
        )

    @pytest.mark.parametrize(
        "run",
        [
            pytest.param(lambda bb, s: bb.validate(s) == [], id="validate"),
            pytest.param(lambda bb, s: bb.fix(s) == s, id="fix"),
        ],
    )
    def test_validate_and_fix_read_the_text(
        self, run: Callable[[BBCode, str], bool]
    ) -> None:
        """Leave ``validate`` and ``fix`` as they are, as only the Markdown changes."""
        assert run(BBCode(extra_tags=_LINES), "[ul]\nA\n[ul]\nB\n[/ul]\n[/ul]")

    def test_a_deep_inline_tag_stays_whole(self) -> None:
        """Split at most eight inline tags deep, and keep a deeper one whole."""
        deep = "[u]" * 8 + "[b]A\nB[/b]" + "[/u]" * 8
        result = BBCode(preset="gfm", extra_tags=_LINES).convert(f"[ul]\n{deep}\n[/ul]")
        assert (result.startswith("- "), "\n- " in result) == (True, False)

    def test_a_split_tag_keeps_its_words_after_a_space(self) -> None:
        """Keep a split tag's spaced attribute, so each line ignores its words."""
        tags = {
            **_LINES,
            "w": TagDef(
                template_no_attr="<{content}>",
                template_with_attr="({attr}){content}",
                attr_words=("x",),
            ),
        }
        bb = BBCode(preset="gfm", extra_tags=tags)
        assert bb.convert("[ul]\n[w x]A\nB[/w]\n[/ul]") == "- <A>\n- <B>"

    def test_item_tags_stay_items(self) -> None:
        """Leave a line that starts with an item tag, so ``[*]`` gets one marker."""
        tags = {"list": TagDef(role="list", line_items=True)}
        bb = BBCode(preset="gfm", extra_tags=tags)
        assert bb.convert("[list]\n[*]A\n[*]B\n[/list]") == "- A\n- B"

    def test_a_variant_of_the_role_can_hold_the_item_template(self) -> None:
        """Accept a tag whose fixed variant of its role has the item template."""
        roles = {
            "box": TagDef(
                template="{content}",
                variants={
                    "rows": TagDef(template="{content}", template_item="* {content}")
                },
            )
        }
        bb = BBCode(
            preset=PresetDef(roles=roles, layers=["gfm"]),
            extra_tags={"box": TagDef(role="box", variant="rows", line_items=True)},
        )
        assert bb.convert("[box]\nA\n[/box]") == "* A"

    def test_a_role_without_an_item_template_raises(self) -> None:
        """Name the tag, the role and the preset when the role has no item template."""
        with pytest.raises(
            ValueError,
            match=r"^Tag 'x' sets line_items, but role 'bold' has no template_item ",
        ):
            BBCode(extra_tags={"x": TagDef(role="bold", line_items=True)})

    @pytest.mark.parametrize(
        ("make", "error", "message"),
        [
            pytest.param(
                lambda: TagDef(role="list", line_items=cast("Any", "yes")),
                TypeError,
                r"^TagDef line_items must be a boolean, got str$",
                id="not-a-boolean",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", line_items=True),
                ValueError,
                r"^TagDef sets line_items without template_item; ",
                id="no-item-template",
            ),
            pytest.param(
                lambda: TagDef(role="list", raw=True, line_items=True),
                ValueError,
                "with 'raw'",
                id="raw",
            ),
            pytest.param(
                lambda: TagDef(
                    template="- {content}", distribute=True, line_items=True
                ),
                ValueError,
                "with 'distribute'",
                id="distribute",
            ),
            pytest.param(
                lambda: TagDef(role="list_item", item_of="list", line_items=True),
                ValueError,
                "with 'item_of'",
                id="item",
            ),
        ],
    )
    def test_invalid_definitions_raise(
        self, make: Callable[[], TagDef], error: type[Exception], message: str
    ) -> None:
        """Reject a value that is not a boolean, or a tag that can't hold line items."""
        with pytest.raises(error, match=message):
            make()

    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(lambda n: "[ul]" + "a\n" * n + "[/ul]", id="lines"),
            pytest.param(lambda n: "[ul]a\n" * n, id="nested"),
            pytest.param(
                lambda n: "[ul]\na\n" + "[ul]b[/ul]\n" * n + "[/ul]",
                id="nested-lists-after-one-item",
            ),
            pytest.param(
                lambda n: "[ul]" + "[b]" * 90 + "a\n" * n + "[/ul]",
                id="lines-in-deep-inline-tags",
            ),
        ],
    )
    def test_time_grows_linearly(self, build: Callable[[int], str]) -> None:
        """Group each line once, however many lines and nested lists there are."""
        bb = BBCode(extra_tags=_LINES)
        assert_scales_linearly(build, bb.convert, small=500, large=4_000)


_SKIP_LINT = {
    "code": TagDef(role="code", raw=True, attr_words=("skip-lint",)),
    "codeblock": TagDef(
        template_no_attr="```gdscript\n{content}\n```",
        template_with_attr="```{attr.lang}\n{content}\n```",
        raw=True,
        attr_words=("skip-lint",),
    ),
}
"""Godot's code tags, which read ``skip-lint`` after a space and ignore it."""


class TestAttrWords:
    """Test ``attr_words``, words that a tag reads after a space and ignores."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("a [code skip-lint]x_*[/code] b", "a `x_*` b", id="inline"),
            pytest.param("a [CODE Skip-Lint]x[/code] b", "a `x` b", id="any-case"),
            pytest.param(
                "[codeblock skip-lint]\nvar a = 1\n[/codeblock]",
                "```gdscript\nvar a = 1\n```",
                id="as-with-no-attribute",
            ),
            pytest.param(
                "[codeblock lang=text skip-lint]\nx\n[/codeblock]",
                "```text\nx\n```",
                id="with-a-named-pair",
            ),
            pytest.param(
                "a [code other]x[/code]",
                r"a \[code other\]x\[/code\]",
                id="another-word-is-text",
            ),
            pytest.param(
                "[codeblock=skip-lint]\nx\n[/codeblock]",
                "```\nx\n```",
                id="after-equals-keeps-its-meaning",
            ),
            pytest.param(
                "a [code skip-lint\u00a0skip-lint]x[/code] b",
                "a \\[code skip-lint\u00a0skip-lint\\]x\\[/code\\] b",
                id="split-at-spaces-only",
            ),
        ],
    )
    def test_convert(self, source: str, expected: str) -> None:
        """Render the tag as with no attribute when its attribute is only its words."""
        assert BBCode(preset="gfm", extra_tags=_SKIP_LINT).convert(source) == expected

    @pytest.mark.parametrize(
        "source",
        ["a [code skip-lint]a[b]c[/code] b", "[codeblock skip-lint]\nx\n[/codeblock]"],
    )
    def test_fix_keeps_the_words(self, source: str) -> None:
        """Write the words back as typed, and report nothing."""
        bb = BBCode(extra_tags=_SKIP_LINT)
        assert (bb.fix(source), bb.validate(source)) == (source, [])

    def test_a_profile_file_reads_a_list(self, tmp_path: Path) -> None:
        """Read ``attr_words`` from a TOML array, as a tuple."""
        (tmp_path / "forum.toml").write_text(
            '[tags.code]\nrole = "code"\nraw = true\nattr_words = ["skip-lint"]\n',
            encoding="utf-8",
        )
        tags = load_profile("forum", [tmp_path]).tags
        assert tags["code"].attr_words == ("skip-lint",)

    @pytest.mark.parametrize(
        ("make", "error", "message"),
        [
            pytest.param(
                lambda: TagDef(template="{content}", attr_words=cast("Any", "x")),
                TypeError,
                r"^TagDef attr_words must be a list of strings, not 'x'$",
                id="a-string",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", attr_words=()),
                ValueError,
                r"^TagDef attr_words is empty; ",
                id="empty",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", attr_words=("a b", "c=d", "")),
                ValueError,
                r"^TagDef attr_words 'a b', 'c=d', '' can't stand alone ",
                id="not-a-word",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{content}",
                    attr_as_text="a",
                    attr_after_space=True,
                    attr_words=("b",),
                ),
                ValueError,
                r"^TagDef sets attr_words with attr_after_space; ",
                id="with-attr-after-space",
            ),
            pytest.param(
                lambda: TagDef(pattern="x", replace="y", attr_words=("a",)),
                ValueError,
                r"^TagDef sets attr_words with 'pattern', 'replace'; ",
                id="regex-mode",
            ),
        ],
    )
    def test_invalid_definitions_raise(
        self, make: Callable[[], TagDef], error: type[Exception], message: str
    ) -> None:
        """Reject words of the wrong type, a word that can't be read, or a regex tag."""
        with pytest.raises(error, match=message):
            make()


class TestNameAsText:
    """Test ``name_as_text``, which reads a tag written as its text alone."""

    _CLASS = TagDef(template="`{content}`", name_as_text=r"(?-i:[A-Z]\w*+)")

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("See [Node2D].", "See `Node2D`.", id="class"),
            pytest.param("[B]old [b]x[/b]", "`B`old **x**", id="case"),
            pytest.param("[class]x[/class]", r"\[class\]x\[/class\]", id="own-name"),
            pytest.param("Use [code][Node][/code].", "Use `[Node]`.", id="in-code"),
        ],
    )
    def test_convert(self, source: str, expected: str) -> None:
        """Render the text as the tag's content, and leave other brackets alone."""
        bb = BBCode(extra_tags={"class": self._CLASS})
        assert bb.convert(source) == expected

    @pytest.mark.parametrize(
        ("source", "fixed"),
        [
            pytest.param("[Node2D]", "[Node2D]", id="keeps-its-case"),
            pytest.param("[b][Node] x", "[b][Node] x[/b]", id="inside-b"),
        ],
    )
    def test_fix_writes_it_between_brackets(self, source: str, fixed: str) -> None:
        """Report nothing in the tag, and write it back as it was typed."""
        bb = BBCode(extra_tags={"class": self._CLASS})
        assert (bb.fix(source), bb.validate(fixed)) == (fixed, [])

    def test_a_role_tag_can_set_it(self, tmp_path: Path) -> None:
        """Read ``name_as_text`` from a profile table that names a role."""
        (tmp_path / "forum.toml").write_text(
            "[tags.class]\nrole = \"inline_code\"\nname_as_text = '(?-i:[A-Z]\\w*+)'\n",
            encoding="utf-8",
        )
        bb = BBCode(profile="forum", profile_dirs=[tmp_path])
        assert bb.convert("[Node]") == "`Node`"

    @pytest.mark.parametrize(
        "pattern",
        [
            pytest.param(r"^(?-i:[A-Z]\w*)$", id="anchors"),
            pytest.param(r"(?<![\w\[])(?-i:[A-Z]\w*)", id="lookbehind"),
        ],
    )
    def test_the_pattern_reads_the_name_alone(self, pattern: str) -> None:
        """Match the text between the brackets as a string of its own."""
        cls = TagDef(template="`{content}`", name_as_text=pattern)
        bb = BBCode(extra_tags={"class": cls})
        assert bb.convert("See [Node2D] now") == "See `Node2D` now"

    @pytest.mark.parametrize(
        ("run", "expected"),
        [
            pytest.param(lambda bb: bb.convert("a [] b"), r"a \[\] b", id="convert"),
            pytest.param(lambda bb: bb.validate("a [] b"), [], id="validate"),
            pytest.param(lambda bb: bb.fix("a [] b"), "a [] b", id="fix"),
        ],
    )
    def test_empty_brackets_stay_text(
        self, run: Callable[[BBCode], object], expected: object
    ) -> None:
        """Keep ``[]`` as text, even with a pattern that matches nothing."""
        cls = TagDef(template="`{content}`", name_as_text=r"(?-i:[A-Z]\w*)?")
        assert run(BBCode(extra_tags={"class": cls})) == expected

    def test_a_tag_name_in_capitals_is_a_name(self) -> None:
        """Read ``[B]`` as the name tag, and its closing tag as a tag."""
        bb = BBCode(extra_tags={"class": self._CLASS})
        assert bb.convert("[B]x[/B]") == r"`B`x\[/B\]"

    def test_a_self_closing_role_raises(self) -> None:
        """Name the tag and the role when the preset's role has no text to show."""
        with pytest.raises(
            ValueError, match=r"^Tag 'line' sets name_as_text, but role 'hr'"
        ):
            BBCode(extra_tags={"line": TagDef(role="hr", name_as_text="x")})

    def test_two_tags_raise(self) -> None:
        """Reject a second tag that sets it, since both could match one name."""
        tags = {"a": self._CLASS, "b": self._CLASS}
        with pytest.raises(ValueError, match=r"^Tags 'a', 'b' all set name_as_text"):
            BBCode(extra_tags=tags)

    @pytest.mark.parametrize(
        ("make", "error", "message"),
        [
            pytest.param(
                lambda: TagDef(template="{content}", name_as_text="("),
                ValueError,
                "not a regular expression",
                id="bad",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", name_as_text=cast("Any", 3)),
                TypeError,
                "must be a string, got int",
                id="not-a-string",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", raw=True, name_as_text="A"),
                ValueError,
                "with 'raw'",
                id="raw",
            ),
            pytest.param(
                lambda: TagDef(template="x", self_closing=True, name_as_text="A"),
                ValueError,
                "with 'self_closing'",
                id="self-closing",
            ),
            pytest.param(
                lambda: TagDef(role="list_item", item_of="list", name_as_text="A"),
                ValueError,
                "with 'item_of'",
                id="item",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{content}", attr_as_text="a", name_as_text="A"
                ),
                ValueError,
                "with 'attr_as_text'",
                id="attr-as-text",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{content}", open="%%", close="%%", name_as_text="A"
                ),
                ValueError,
                "with 'open'",
                id="delimited",
            ),
            pytest.param(
                lambda: TagDef(pattern="x", replace="y", name_as_text="A"),
                ValueError,
                "with 'pattern', 'replace'",
                id="regex-mode",
            ),
            pytest.param(
                lambda: TagDef(
                    role="inline_code", attr_pattern="(a)", name_as_text="A"
                ),
                ValueError,
                "with 'attr_pattern'",
                id="attr-pattern",
            ),
            pytest.param(
                lambda: TagDef(template="<{attr}>{content}", name_as_text="A"),
                ValueError,
                r"^TagDef sets name_as_text, but 'template' uses \{attr\}; ",
                id="attr-in-a-template",
            ),
        ],
    )
    def test_invalid_definitions_raise(
        self, make: Callable[[], TagDef], error: type[Exception], message: str
    ) -> None:
        """Reject a pattern that is no regex, or a tag that can't hold the text."""
        with pytest.raises(error, match=message):
            make()


class TestAttrAfterSpace:
    """Test ``attr_after_space``, which reads a tag's text after a space."""

    _METHOD = TagDef(
        template="`{content}()`", attr_as_text=r"[\w@.]++", attr_after_space=True
    )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[method Node3D.hide] x", "`Node3D.hide()` x", id="whole"),
            pytest.param("[method=hide]", "`hide()`", id="after-equals"),
            pytest.param("[method a=b]x[/method]", "`x()`", id="named-pair"),
            pytest.param("[method a b]", r"\[method a b\]", id="does-not-match"),
            pytest.param(
                "[method a [b]x[/b]]", r"\[method a **x**\]", id="bracket-in-value"
            ),
        ],
    )
    def test_convert(self, source: str, expected: str) -> None:
        """Render a whole value as the content, and read any other as before."""
        bb = BBCode(extra_tags={"method": self._METHOD})
        assert bb.convert(source) == expected

    @pytest.mark.parametrize(
        ("source", "fixed"),
        [
            pytest.param("[METHOD a.b]", "[method a.b]", id="whole"),
            pytest.param("[b][method a.b] x", "[b][method a.b] x[/b]", id="inside-b"),
        ],
    )
    def test_fix_writes_the_value_after_a_space(self, source: str, fixed: str) -> None:
        """Write a whole tag back after a space, and close the tags around it."""
        bb = BBCode(extra_tags={"method": self._METHOD})
        assert bb.fix(source) == fixed

    def test_validate_reports_nothing_for_a_whole_tag(self) -> None:
        """Report no unclosed tag for a tag whose value after a space is its text."""
        bb = BBCode(extra_tags={"method": self._METHOD})
        assert bb.validate("[b][method a.b] x[/b]") == []

    @pytest.mark.parametrize(
        "pattern",
        [
            pytest.param(r"^[\w.]+$", id="anchors"),
            pytest.param(r"\A[\w.]+\Z", id="string-anchors"),
            pytest.param(r"(?<![ =])[\w.]+", id="lookbehind"),
        ],
    )
    def test_the_pattern_reads_the_value_as_after_equals(self, pattern: str) -> None:
        """Match the value as a string of its own, as after ``=``."""
        method = TagDef(
            template="`{content}()`", attr_as_text=pattern, attr_after_space=True
        )
        bb = BBCode(extra_tags={"method": method})
        assert bb.convert("[method a.b] [method=a.b]") == "`a.b()` `a.b()`"

    def test_a_named_pair_is_an_attribute_whatever_the_pattern(
        self, tmp_path: Path
    ) -> None:
        """Open the tag with a value that holds a named pair, as without the field."""
        (tmp_path / "forum.toml").write_text(
            "[tags.img]\nrole = \"image\"\nattr_as_text = '\\S+'\n"
            "attr_after_space = true\n",
            encoding="utf-8",
        )
        bb = BBCode(profile="forum", preset="gfm", profile_dirs=[tmp_path])
        source = "[img width=100]http://x/a.png[/img] [img /b.png]"
        assert bb.convert(source) == "![](http://x/a.png) ![](/b.png)"

    def test_a_role_tag_can_set_it(self, tmp_path: Path) -> None:
        """Read ``attr_after_space`` from a profile table that names a role."""
        (tmp_path / "forum.toml").write_text(
            "[tags.img]\nrole = \"image\"\nattr_as_text = '/\\S+'\n"
            "attr_after_space = true\n",
            encoding="utf-8",
        )
        bb = BBCode(profile="forum", preset="gfm", profile_dirs=[tmp_path])
        assert bb.convert("[img /a.png]") == "![](/a.png)"

    @pytest.mark.parametrize(
        ("make", "error", "message"),
        [
            pytest.param(
                lambda: TagDef(template="{content}", attr_after_space=True),
                ValueError,
                r"^TagDef sets attr_after_space without attr_as_text; ",
                id="without-attr-as-text",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{content}",
                    attr_as_text="a",
                    attr_after_space=cast("Any", "yes"),
                ),
                TypeError,
                r"^TagDef attr_after_space must be a boolean, got str$",
                id="not-a-boolean",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{content}",
                    variants={
                        "x": TagDef(
                            template="x", attr_as_text="a", attr_after_space=True
                        )
                    },
                ),
                ValueError,
                r"^TagDef variant 'x' sets 'attr_after_space', 'attr_as_text'; ",
                id="in-a-variant",
            ),
        ],
    )
    def test_invalid_definitions_raise(
        self, make: Callable[[], TagDef], error: type[Exception], message: str
    ) -> None:
        """Reject the field without its pattern, of the wrong type, or on a variant."""
        with pytest.raises(error, match=message):
            make()


class TestDelimiterFields:
    """Test ``open`` and ``close``, which write a tag between two strings."""

    @pytest.mark.parametrize(
        ("make", "error", "message"),
        [
            pytest.param(
                lambda: TagDef(template="{content}", open="=="),
                ValueError,
                "without 'close'",
                id="open-alone",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", open="==", close=cast("Any", 2)),
                TypeError,
                "close must be a string, got int",
                id="not-a-string",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", open="", close="=="),
                ValueError,
                "punctuation only",
                id="empty",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", open="%x", close="%"),
                ValueError,
                "punctuation only",
                id="letter",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", open="[", close="]"),
                ValueError,
                "starts as a \\[name\\] tag does",
                id="bracket",
            ),
            pytest.param(
                lambda: TagDef(template="{content}", open="[*", close="*]"),
                ValueError,
                "starts as a \\[name\\] tag does",
                id="tag-start",
            ),
            pytest.param(
                lambda: TagDef(template="x", self_closing=True, open="%%", close="%%"),
                ValueError,
                "with 'self_closing'",
                id="self-closing",
            ),
            pytest.param(
                lambda: TagDef(pattern="x", replace="y", open="%%", close="%%"),
                ValueError,
                "with 'pattern', 'replace'",
                id="regex-mode",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{text}", attr_as_text=r"\d+", open="~~", close="~~"
                ),
                ValueError,
                "with 'attr_as_text'",
                id="attr-as-text",
            ),
        ],
    )
    def test_invalid_definitions_raise(
        self, make: Callable[[], TagDef], error: type[Exception], message: str
    ) -> None:
        """Reject strings that can't delimit a tag, and tags they don't suit."""
        with pytest.raises(error, match=message):
            make()

    def test_a_self_closing_role_raises(self) -> None:
        """Name the tag and the role when the preset's role holds nothing."""
        with pytest.raises(
            ValueError, match=r"Tag 'line' sets open and close, but role 'hr'"
        ):
            BBCode(extra_tags={"line": TagDef(role="hr", open="%%", close="%%")})

    def test_two_tags_may_not_share_an_opener(self) -> None:
        """Reject two tags that open with the same string."""
        tags = {
            "a": TagDef(template="{content}", open="%%", close="%%"),
            "b": TagDef(template="{content}", open="%%", close="%"),
        }
        with pytest.raises(ValueError, match="Tags 'a' and 'b' both open with '%%'"):
            BBCode(extra_tags=tags)

    def test_a_template_tag_renders_between_its_strings(self) -> None:
        """Render a delimited template tag, with tags in its content."""
        bb = BBCode(
            extra_tags={"note": TagDef(template="({content})", open="%%", close="%%")}
        )
        assert bb.convert("a %%[b]x[/b]%% b") == "a (**x**) b"

    def test_a_profile_can_set_them_on_a_role_tag(self, tmp_path: Path) -> None:
        """Read ``open`` and ``close`` from a profile table that names a role."""
        (tmp_path / "forum.toml").write_text(
            'layers = ["common"]\n[tags.strong]\nrole = "bold"\n'
            'open = "**"\nclose = "**"\n',
            encoding="utf-8",
        )
        bb = BBCode(profile="forum", profile_dirs=[tmp_path])
        assert bb.convert("a **b** c") == "a **b** c"
        assert bb.fix("**[i]b**") == "**[i]b[/i]**"


class TestTextPlaceholder:
    """Test the ``{text}`` placeholder, the children's text without markup."""

    _LINK = TagDef(template="[{content}]({text|url})")

    def test_text_drops_markup_of_known_tags(self) -> None:
        """Render a child tag's Markdown in ``{content}``, not in ``{text}``."""
        tags = {"a": self._LINK, "b": TagDef(template="**{content}**")}
        bold = TagNode("b", None, (TextNode("x.org", 6),), position=3)
        nodes = (TagNode("a", None, (bold,), position=0),)
        assert transform(nodes, tags) == "[**x.org**](x.org)"

    @pytest.mark.parametrize(
        ("unknown_tags", "expected"),
        [
            ("passthrough", "[[u]x[/u]]([u]x[/u])"),
            ("strip", "[x](x)"),
        ],
    )
    def test_text_follows_unknown_tag_strategy(
        self, unknown_tags: UnknownTagStrategy, expected: str
    ) -> None:
        """Keep an unknown child tag in ``{text}`` exactly as in ``{content}``."""
        unknown = TagNode("u", None, (TextNode("x", 6),), position=3)
        nodes = (TagNode("a", None, (unknown,), position=0),)
        assert transform(nodes, {"a": self._LINK}, unknown_tags) == expected

    def test_text_of_nested_tags_is_innermost_text(self) -> None:
        """Give each nested level the same text, so the output grows linearly."""
        inner = TagNode("a", None, (TextNode("x", 6),), position=3)
        nodes = (TagNode("a", None, (inner,), position=0),)
        assert transform(nodes, {"a": self._LINK}) == "[[x](x)](x)"

    def test_text_of_child_that_hides_its_content_is_its_output(self) -> None:
        """Pass up what a child shows when its template drops its content."""
        tags = {"a": self._LINK, "v": TagDef(template_with_attr="v/{attr}")}
        child = TagNode("v", "abc", (TextNode("hidden", 7),), position=3)
        nodes = (TagNode("a", None, (child,), position=0),)
        assert transform(nodes, tags) == "[v/abc](v/abc)"


class TestTagDefPlaceholders:
    """Test the placeholder rules that bound template output."""

    @pytest.mark.parametrize(
        ("make", "field"),
        [
            (lambda: TagDef(template="{content}{content}"), "template"),
            (
                lambda: TagDef(template_no_attr="{content}{content}"),
                "template_no_attr",
            ),
            (
                lambda: TagDef(template_with_attr="{content}{content}"),
                "template_with_attr",
            ),
            (
                lambda: TagDef(template_block="{content}{content}"),
                "template_block",
            ),
            (
                lambda: TagDef(template_inline="{content}{content}"),
                "template_inline",
            ),
        ],
    )
    def test_repeated_content_raises(
        self, make: Callable[[], TagDef], field: str
    ) -> None:
        """Reject a template that uses ``{content}`` twice, in every template field."""
        with pytest.raises(ValueError, match=rf"{field} .* uses \{{content\}} 2 times"):
            make()

    def test_text_with_distribute_raises(self) -> None:
        """Reject ``{text}`` on a ``distribute`` definition."""
        with pytest.raises(ValueError, match=r"uses \{text\} with distribute"):
            TagDef(template="[{content}]({text})", distribute=True)

    def test_text_may_repeat(self) -> None:
        """Render a template that uses ``{text}`` twice beside one ``{content}``."""
        tags = {"a": TagDef(template="{text} {content} {text}")}
        nodes = (TagNode("a", None, (TextNode("x", 3),), position=0),)
        assert transform(nodes, tags) == "x x x"

    def test_text_placeholder_in_input_stays_literal(self) -> None:
        """Keep ``{text}`` literal when it comes from the content or attribute."""
        tags = {"a": TagDef(template="{content}|{text}|{attr}")}
        nodes = (TagNode("a", "{text}", (TextNode("{text}", 0),), position=0),)
        assert transform(nodes, tags) == "{text}|{text}|{text}"

    @pytest.mark.parametrize(
        "make",
        [
            lambda: TagDef(template="**{content}**\n", distribute=True),
            lambda: TagDef(template_with_attr="{attr}\n{content}", distribute=True),
            lambda: TagDef(template_no_attr="\n{content}", distribute=True),
        ],
    )
    def test_line_break_in_distribute_template_raises(
        self, make: Callable[[], TagDef]
    ) -> None:
        """Reject a per-line template that would add lines at every level."""
        with pytest.raises(ValueError, match="contains a line break with distribute"):
            make()

    def test_line_break_in_content_prefix_raises(self) -> None:
        """Reject a prefix that would add lines at every level."""
        with pytest.raises(ValueError, match="a prefix must fit on one line"):
            TagDef(template="{content}", content_prefix="\n> ")

    def test_text_is_flattened_to_one_line(self) -> None:
        """Collapse the line breaks and spaces of ``{text}`` into single spaces."""
        tags = {"a": TagDef(template="[{content}]({text})")}
        nodes = (TagNode("a", None, (TextNode(" x\n\n  y ", 3),), position=0),)
        assert transform(nodes, tags) == "[ x\n\n  y ](x y)"

    def test_distribute_flattens_the_attribute(self) -> None:
        """Keep one output line per input line when the attribute has a line break."""
        tags = {"s": TagDef(template_with_attr="{attr}: {content}", distribute=True)}
        nodes = (TagNode("s", "a\nb", (TextNode("x\ny", 9),), position=0),)
        assert transform(nodes, tags) == "a b: x\na b: y"


class TestOutputBudget:
    """Test the ``max_output`` limit of ``transform``."""

    def test_text_past_limit_raises(self) -> None:
        """Raise when the text alone passes the limit."""
        nodes = (TextNode("abc", 0),)
        with pytest.raises(OutputTooLargeError) as info:
            transform(nodes, {}, max_output=2)
        assert info.value.limit == 2

    def test_unknown_tag_past_limit_raises(self) -> None:
        """Count the tags that ``passthrough`` writes back."""
        nodes = (TagNode("zz", None, (TextNode("x", 4),), position=0),)
        with pytest.raises(OutputTooLargeError):
            transform(nodes, {}, max_output=9)

    def test_limit_is_checked_before_distributing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Raise before a ``distribute`` tag builds any of its lines."""
        monkeypatch.setattr(
            transform_module,
            "_distribute_across_paragraphs",
            lambda *_: pytest.fail("built first"),
        )
        tags = {"s": TagDef(template_with_attr="{attr}{content}", distribute=True)}
        child = TextNode("x\n" * 100, 103)
        nodes = (TagNode("s", "a" * 100, (child,), position=0),)
        with pytest.raises(OutputTooLargeError):
            transform(nodes, tags, max_output=5_000)

    def test_limit_is_checked_before_prefixing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Raise before a ``content_prefix`` tag prefixes its lines."""
        monkeypatch.setattr(
            transform_module, "_apply_prefix", lambda *_: pytest.fail("built first")
        )
        tags = {"q": TagDef(template="{content}", content_prefix="> " * 50)}
        nodes = (TagNode("q", None, (TextNode("\n" * 100, 3),), position=0),)
        with pytest.raises(OutputTooLargeError):
            transform(nodes, tags, max_output=1_000)

    def test_text_at_the_limit_is_counted_once(self) -> None:
        """Accept text whose length equals the limit."""
        assert transform((TextNode("abc", 0),), {}, max_output=3) == "abc"

    def test_output_within_limit_is_unchanged(self) -> None:
        """Render normally when the output fits the limit."""
        tags = {"b": TagDef(template="**{content}**")}
        nodes = (TagNode("b", None, (TextNode("x", 3),), position=0),)
        assert transform(nodes, tags, max_output=100) == "**x**"

    def test_limit_is_checked_before_indenting_a_block(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Raise before a block is indented to match a long line of spaces."""
        monkeypatch.setattr(
            transform_module, "_place_block", lambda *_: pytest.fail("built first")
        )
        tags = {"c": TagDef(template="{content}")}
        block = TagNode("c", None, (TextNode("x\n" * 100, 1_003),), position=1_000)
        nodes = (TextNode(" " * 1_000, 0), block)
        with pytest.raises(OutputTooLargeError):
            transform(nodes, tags, max_output=10_000)


class TestPlaceholderFilters:
    """Test the filters that encode a placeholder value for its place."""

    @pytest.mark.parametrize(
        ("template", "expected"),
        [
            pytest.param("[{content}]({attr|url})", "[t](a%20b%29)", id="url"),
            pytest.param(
                "<summary>{attr|html}</summary>", "<summary>a b)</summary>", id="html"
            ),
            pytest.param("**{attr}**", "**a b)**", id="markdown"),
            pytest.param("{attr|raw}", "a b)", id="raw"),
        ],
    )
    def test_attribute_is_encoded_for_its_place(
        self, template: str, expected: str
    ) -> None:
        """Encode an attribute as its filter says, and Markdown-escape it by default."""
        nodes = (TagNode("a", "a b)", (TextNode("t", 8),), position=0),)
        assert transform(nodes, {"a": TagDef(template=template)}) == expected

    def test_unfiltered_attribute_is_markdown_escaped(self) -> None:
        """Escape Markdown in an attribute that has no filter."""
        nodes = (TagNode("q", "[x](http://evil)", (TextNode("t", 20),), position=0),)
        tags = {"q": TagDef(template="**{attr}:** {content}")}
        assert transform(nodes, tags) == "**\\[x\\](http://evil):** t"

    @pytest.mark.parametrize(
        ("template", "attr", "expected"),
        [
            pytest.param(
                "```{content}```\n{attr}",
                "<img src=x>",
                "```y```\n&lt;img src=x>",
                id="after-a-code-span",
            ),
            pytest.param(
                "```\n{attr}\n```\n{attr}",
                "*x*",
                "```\n*x*\n```\n\\*x\\*",
                id="after-a-closed-fence",
            ),
        ],
    )
    def test_attribute_outside_a_fence_is_escaped(
        self, template: str, attr: str, expected: str
    ) -> None:
        """Escape a value that only looks like it follows a fence opener."""
        nodes = (TagNode("c", attr, (TextNode("y", 6),), position=0),)
        assert transform(nodes, {"c": TagDef(template=template)}) == expected

    def test_fence_is_lengthened_past_raw_text(self) -> None:
        """Keep a fence closed when the raw text inside it holds a fence."""
        tags = {"f": TagDef(template="```\n{text}\n```")}
        nodes = (TagNode("f", None, (TextNode("```", 3),), position=0),)
        assert transform(nodes, tags) == "````\n```\n````"

    def test_attribute_after_other_placeholders_starts_a_line(self) -> None:
        """Escape a block marker in a value that only placeholders precede."""
        nodes = (TagNode("x", "# h", (), position=0),)
        assert transform(nodes, {"x": TagDef(template="{content} {attr}")}) == " \\# h"

    @pytest.mark.parametrize(
        "prefix",
        [
            pytest.param("> ", id="block-quote"),
            pytest.param("- ", id="bullet"),
            pytest.param("1. ", id="ordered"),
            pytest.param("> - ", id="nested"),
        ],
    )
    def test_attribute_after_a_container_marker_starts_a_line(
        self, prefix: str
    ) -> None:
        """Escape a block marker in a value that a quote or list marker precedes."""
        nodes = (TagNode("x", "# h", (), position=0),)
        tags = {"x": TagDef(template=prefix + "{attr}")}
        assert transform(nodes, tags) == prefix + "\\# h"

    def test_attribute_of_spaces_and_stars_is_no_thematic_break(self) -> None:
        """Escape a lone ``*`` so ``**{attr}**`` can't become a horizontal rule."""
        nodes = (TagNode("n", " * ", (), position=0),)
        assert transform(nodes, {"n": TagDef(template="**{attr}**")}) == "** \\* **"

    def test_attribute_in_a_code_block_is_raw(self) -> None:
        """Insert an unfiltered attribute inside a fenced block as written."""
        nodes = (TagNode("c", "*x*", (TextNode("y", 6),), position=0),)
        tags = {"c": TagDef(template="```\n{attr}\n{content}\n```")}
        assert transform(nodes, tags) == "```\n*x*\ny\n```"

    @pytest.mark.parametrize(
        ("make", "message"),
        [
            pytest.param(
                lambda: TagDef(template="[{content}]({attr|link})"),
                r"unknown filter 'link'; valid filters are 'codepoint', 'html', "
                r"'image', 'query', 'raw', 'url'",
                id="unknown-filter",
            ),
            pytest.param(
                lambda: TagDef(template="<td>{content|html}</td>"),
                r"filters \{content\}, which is Markdown",
                id="filtered-content",
            ),
            pytest.param(
                lambda: TagDef(pattern="(a)", replace="{1|html}"),
                r"unknown filter 'html'; valid filters are 'query', 'url'",
                id="group-filter",
            ),
            pytest.param(
                lambda: TagDef(template="x\n```{attr|url}\n{content}\n```"),
                r"filters a placeholder on the fence line '```\{attr\|url\}'",
                id="fence-line-filter",
            ),
        ],
    )
    def test_bad_filter_raises(self, make: Callable[[], TagDef], message: str) -> None:
        """Reject a filter that is unknown, on ``{content}`` or on a fence line."""
        with pytest.raises(ValueError, match=message):
            make()

    def test_group_url_filter_encodes_the_group(self) -> None:
        """Percent-encode a regex group that lands in a link destination."""
        tag = TagDef(pattern=r"\[\[(.+?)\]\]", replace="[{1}](http://w/{1|url})")
        assert apply_regex_tags("[[a b)]]", {"w": tag}) == "[a b)](http://w/a%20b%29)"

    def test_group_query_filter_encodes_one_component(self) -> None:
        """Percent-encode a regex group so that ``&``, ``#`` and ``+`` stay in it."""
        tag = TagDef(pattern=r"\[\[(.+?)\]\]", replace="[{1}](http://w/?n={1|query})")
        assert (
            apply_regex_tags("[[Tom & Jerry#+]]", {"w": tag})
            == "[Tom & Jerry#+](http://w/?n=Tom%20%26%20Jerry%23%2B)"
        )

    def test_group_query_filter_encodes_raw_content_in_the_group(self) -> None:
        """Encode the text of a raw tag inside the group as written."""
        tags = {
            "w": TagDef(pattern=r"\[w=(.+)\]", replace="[x](http://w/?n={1|query})"),
            "r": TagDef(template="{content}", raw=True),
        }
        assert (
            apply_regex_tags("[w=[r]a&b[/r]]", tags)
            == "[x](http://w/?n=%5Br%5Da%26b%5B%2Fr%5D)"
        )

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "[two=java|script:alert(1)]",
                "[go](javascript%3Aalert%281%29)",
                id="split-scheme",
            ),
            pytest.param(
                "[two=&#10|6;avascript:alert(1)]",
                "[go](%26#106;avascript%3Aalert%281%29)",
                id="split-entity",
            ),
            pytest.param("[two=https://a|/b c]", "[go](https://a/b%20c)", id="safe"),
        ],
    )
    def test_adjacent_url_groups_are_one_url(self, text: str, expected: str) -> None:
        """Check the scheme of adjacent ``{N|url}`` groups as one joined URL."""
        tag = TagDef(
            pattern=r"\[two=([^|\]]+)\|([^\]]+)\]", replace="[go]({1|url}{2|url})"
        )
        assert apply_regex_tags(text, {"two": tag}) == expected


class TestUnsafeLinks:
    """Test that a tag with an unsafe link target renders without the link."""

    _LINK = TagDef(template="[{content}]({attr|url})")

    @pytest.mark.parametrize(
        ("tags", "attr", "is_inline", "expected"),
        [
            pytest.param({"a": _LINK}, "javascript:alert(1)", False, "*x*", id="block"),
            pytest.param(
                {"a": TagDef(template="?", template_inline="[{content}]({attr|url})")},
                "javascript:alert(1)",
                True,
                "*x*",
                id="inline",
            ),
            pytest.param(
                {"a": _LINK}, "https://ok", False, "[*x*](https://ok)", id="safe"
            ),
        ],
    )
    def test_unsafe_target_renders_the_content(
        self,
        tags: dict[str, TagDef],
        attr: str,
        *,
        is_inline: bool,
        expected: str,
    ) -> None:
        """Drop the link and keep the content it showed when the target can run code."""
        child = TextNode("*x*", 3)
        node = TagNode("a", attr, (child,), position=0)
        nodes = (TextNode("p ", 0), node) if is_inline else (node,)
        prefix = "p " if is_inline else ""
        assert transform(nodes, tags) == prefix + expected

    def test_unsafe_target_on_a_distributed_tag_renders_the_content(self) -> None:
        """Drop the link of a ``distribute`` tag whose target is unsafe."""
        tags = {"a": TagDef(template="[{content}]({attr|url})", distribute=True)}
        nodes = (TagNode("a", "vbscript:x", (TextNode("x\ny", 3),), position=0),)
        assert transform(nodes, tags) == "x\ny"

    def test_unsafe_target_of_a_template_that_hides_the_children_is_empty(
        self,
    ) -> None:
        """Keep hiding the children when the template shows only an unsafe URL."""
        tags = {"vid": TagDef(template="{attr|url}")}
        nodes = (TagNode("vid", "javascript:x", (TextNode("hidden", 5),), position=0),)
        assert transform(nodes, tags) == ""

    def test_unsafe_image_renders_the_escaped_text(self) -> None:
        """Show a template that holds only the URL as its text, escaped."""
        tags = {"img": TagDef(template="![i]({text|image})")}
        child = TextNode("javascript:*x*", 5)
        nodes = (TagNode("img", None, (child,), position=0),)
        assert transform(nodes, tags) == "javascript:\\*x\\*"

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "data:image/png;base64,A", "![i](data:image/png;base64,A)", id="png"
            ),
            pytest.param("data:image/webp,A", "![i](data:image/webp,A)", id="webp"),
            pytest.param("data:image/svg+xml,A", "data:image/svg+xml,A", id="svg"),
        ],
    )
    def test_only_raster_data_images_are_kept(self, source: str, expected: str) -> None:
        """Keep a raster ``data:image/`` source, and drop an SVG one."""
        tags = {"img": TagDef(template="![i]({text|image})")}
        nodes = (TagNode("img", None, (TextNode(source, 5),), position=0),)
        assert transform(nodes, tags) == expected

    @pytest.mark.parametrize(
        ("template", "attr", "expected"),
        [
            pytest.param(
                "[l](mailto:{attr|url})",
                "javascript:x",
                "[l](mailto:javascript:x)",
                id="fixed-scheme-prefix",
            ),
            pytest.param(
                "[{content}]({attr.a|url}{attr.b|url})",
                "a=java b=script:x",
                "t",
                id="adjacent-placeholders",
            ),
            pytest.param(
                '<a href="{attr|url}">{content}</a>',
                "javascript:alert(1)",
                "t",
                id="quoted-html-attribute",
            ),
            pytest.param(
                "<a href={attr|url}>{content}</a>",
                "javascript:alert(1)",
                "t",
                id="unquoted-html-attribute",
            ),
            pytest.param(
                '<a href="{attr|url}">{content}</a>',
                'x"onclick="alert(1)',
                '<a href="x%22onclick=%22alert%281%29">t</a>',
                id="quote-in-html-attribute",
            ),
        ],
    )
    def test_scheme_is_checked_where_the_url_starts(
        self, template: str, attr: str, expected: str
    ) -> None:
        """Check the URL that the placeholders at a target's start build."""
        tags = {"x": TagDef(template=template)}
        nodes = (TagNode("x", attr, (TextNode("t", 3),), position=0),)
        assert transform(nodes, tags) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("script", "script", id="html-tag"),
            pytest.param("example.com", "example.com", id="no-scheme"),
            pytest.param("www.example.com", "<https://www.example.com>", id="www-host"),
            pytest.param("", "", id="empty"),
            pytest.param("https://ok.example", "<https://ok.example>", id="scheme"),
            pytest.param("a@b.example", "<a@b.example>", id="email"),
        ],
    )
    def test_autolink_needs_a_scheme(self, text: str, expected: str) -> None:
        """Render an autolink value with no scheme as text, not as an HTML tag."""
        tags = {"url": TagDef(template="<{text|url}>")}
        children = (TextNode(text, 5),) if text else ()
        nodes = (TagNode("url", None, children, position=0),)
        assert transform(nodes, tags) == expected

    @pytest.mark.parametrize(
        ("template", "expected"),
        [
            pytest.param("```\n<{text|url}>\n```", "```\n<script>\n```", id="fence"),
            pytest.param("`<{text|url}>`", "`<script>`", id="code-span"),
            pytest.param("\\<{text|url}>", "\\<script>", id="escaped"),
            pytest.param("`a` <{text|url}>", "script", id="after-code-span"),
            pytest.param("`<{text|url}>", "script", id="unclosed-backtick"),
            pytest.param("\\\\<{text|url}>", "script", id="escaped-backslash"),
        ],
    )
    def test_autolink_check_only_where_markdown_reads_one(
        self, template: str, expected: str
    ) -> None:
        """Drop ``<…>`` only where Markdown would read it as an HTML tag."""
        tags = {"url": TagDef(template=template)}
        nodes = (TagNode("url", None, (TextNode("script", 5),), position=0),)
        assert transform(nodes, tags) == expected


class TestTemplateFenceBacktracking:
    """Keep the template's fence check from backtracking on repeated markers."""

    @pytest.mark.parametrize("marker", ["-  ", "> "])
    def test_time_grows_linearly(self, marker: str) -> None:
        """Take about 20/12 times as long at 20 markers as at 12, not 100s more."""
        nodes = (TagNode("t", None, (TextNode("x", 3),), position=0),)

        def run(n: int) -> str:
            template = f"{marker * n}x\n```\n{{content}}\n```"
            return transform(nodes, {"t": TagDef(template=template)})

        assert_scales_linearly(lambda n: n, run, small=12, large=20)


def _escaped(
    nodes: tuple[Node, ...],
    tags: dict[str, TagDef],
    *,
    max_output: int | None = None,
    syntax: frozenset[str] = frozenset(),
) -> str:
    """Transform with escaping on, as ``BBCode.convert`` does."""
    return transform(nodes, tags, max_output=max_output, syntax=syntax, escape=True)


class TestRegexProtection:
    """Test that the regex pre-pass marks the Markdown it writes."""

    def test_template_text_is_protected_and_groups_are_not(self) -> None:
        """Protect a replacement's literal text, and leave a plain group as text."""
        tags = {"h": TagDef(pattern=r"==(.+?)==", replace="## {1}")}
        result = apply_regex_tags("==a==", tags, protect_output=True)
        assert result == f"{PROTECT_OPEN}## {PROTECT_CLOSE}a"

    @pytest.mark.parametrize(
        "replace",
        [
            pytest.param("[x]({1|url})", id="link"),
            pytest.param("![x](https://a.example/{1|url})", id="image"),
            pytest.param("<{1|url}>", id="autolink"),
            pytest.param('<a href="{1|url}">', id="quoted-attribute"),
            pytest.param("<a href=https://a.example/{1|url}>", id="bare-attribute"),
        ],
    )
    def test_url_group_in_a_link_target_is_protected(self, replace: str) -> None:
        """Protect a ``{N|url}`` group that the template writes as a link target."""
        tags = {"w": TagDef(pattern=r"\[\[(.+?)\]\]", replace=replace)}
        result = apply_regex_tags("[[a_b]]", tags, protect_output=True)
        assert f"{PROTECT_OPEN}a_b{PROTECT_CLOSE}" in result

    @pytest.mark.parametrize(
        "replace",
        [
            pytest.param("{1|url}", id="alone"),
            pytest.param("https://a.example/?v={1|url}", id="after-a-query"),
            pytest.param("({1|url})", id="in-parentheses"),
            pytest.param("<b>x</b> v={1|url}", id="after-a-tag"),
        ],
    )
    def test_url_group_as_text_is_escaped(self, replace: str) -> None:
        """Escape a ``{N|url}`` group that the template writes as text."""
        tags = {"w": TagDef(pattern=r"\[\[(.+?)\]\]", replace=replace)}
        text = apply_regex_tags("[[*a*]]", tags, protect_output=True)
        assert "\\*a\\*" in _escaped((TextNode(text, 0),), {})

    def test_bbcode_tag_in_template_text_keeps_it_protected(self) -> None:
        """Keep a regex template's Markdown on both sides of a BBCode tag it writes."""
        tags = {
            "w": TagDef(pattern=r"<(.+?)>", replace="**W** [b]{1}[/b] _end_"),
            "b": TagDef(template="**{content}**"),
        }
        text = apply_regex_tags("<*hi*>", tags, protect_output=True)
        head, rest = text.split("[b]")
        group, tail = rest.split("[/b]")
        nodes = (
            TextNode(head, 0),
            TagNode("b", None, (TextNode(group, 0),), position=0),
            TextNode(tail, 0),
        )
        assert _escaped(nodes, tags) == "**W** **\\*hi\\*** _end_"

    def test_protected_markdown_is_not_escaped(self) -> None:
        """Keep a heading that a regex tag wrote, and escape the group's text."""
        text = f"{PROTECT_OPEN}## {PROTECT_CLOSE}*a*"
        assert _escaped((TextNode(text, 0),), {}) == "## \\*a\\*"


class TestEscapeContexts:
    """Test where text is escaped, by where its tag's template puts it."""

    def test_code_span_outlasts_a_run_split_across_text_nodes(self) -> None:
        """Lengthen a code span past a backtick run that two text nodes write."""
        nodes = (
            TagNode("c", None, (TextNode("a`", 3), TextNode("`b", 5)), position=0),
        )
        assert _escaped(nodes, {"c": TagDef(template="`{content}`")}) == "```a``b```"

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param("x\\ ", "**x\\\\** y", id="marked-backslash"),
            pytest.param("x\\", "**x\\\\**y", id="no-space"),
        ],
    )
    def test_space_after_a_backslash_moves_out(
        self, content: str, expected: str
    ) -> None:
        """Move an edge space out past a marked backslash, which escaping doubles."""
        nodes = (
            TagNode("b", None, (TextNode(content, 3),), position=0),
            TextNode("y", 9),
        )
        assert (
            _escaped(nodes, {"b": TagDef(template="**{content}**", distribute=True)})
            == expected
        )

    @pytest.mark.parametrize(
        ("template", "expected"),
        [
            pytest.param("**{content}**", "**\\*x\\* &lt;y>**", id="markdown"),
            pytest.param("`{content}`", "`*x* <y>`", id="code-span"),
            pytest.param("```\n{content}\n```", "```\n*x* <y>\n```", id="fence"),
            pytest.param(
                "<td>{content}</td>", "<td>*x* &lt;y&gt;</td>", id="html-block"
            ),
            pytest.param(
                "<details>\n\n{content}\n\n</details>",
                "<details>\n\n\\*x\\* &lt;y>\n\n</details>",
                id="after-a-blank-line",
            ),
            pytest.param("<u>{content}</u>", "<u>\\*x\\* &lt;y></u>", id="inline-html"),
        ],
    )
    def test_content_is_escaped_for_where_it_lands(
        self, template: str, expected: str
    ) -> None:
        """Escape text for Markdown, HTML or code, by its place in the template."""
        nodes = (TagNode("t", None, (TextNode("*x* <y>", 3),), position=0),)
        assert _escaped(nodes, {"t": TagDef(template=template)}) == expected

    @pytest.mark.parametrize(
        ("syntax", "expected"),
        [
            pytest.param(frozenset({"math"}), "$$a $ $ < b$$", id="math-flavor"),
            pytest.param(frozenset(), "$$a $$ &lt;b$$", id="no-math"),
        ],
    )
    def test_math_content_stays_in_its_block(
        self, syntax: frozenset[str], expected: str
    ) -> None:
        """Keep TeX inside ``$$`` on a math flavor, and escape it as text elsewhere."""
        nodes = (TagNode("tex", None, (TextNode("a $$ <b", 5),), position=0),)
        tags = {"tex": TagDef(template="$${content}$$", raw=True)}
        assert _escaped(nodes, tags, syntax=syntax) == expected

    def test_passed_through_tag_is_escaped(self) -> None:
        """Escape the brackets of an unknown tag that passes through as text."""
        nodes = (TagNode("x", "y*", (TextNode("z", 5),), position=0),)
        assert _escaped(nodes, {}) == "\\[x=y\\*\\]z\\[/x\\]"

    def test_attribute_loses_regex_markers(self) -> None:
        """Drop the protection markers that a regex tag left in an attribute."""
        attr = f"{PROTECT_CLOSE}http://a{PROTECT_OPEN}"
        nodes = (TagNode("a", attr, (TextNode("t", 5),), position=0),)
        tags = {"a": TagDef(template="[{content}]({attr|url})")}
        assert _escaped(nodes, tags) == "[t](http://a)"

    def test_attribute_is_escaped_for_the_flavor(self) -> None:
        """Escape flavor syntax in an unfiltered attribute value."""
        nodes = (TagNode("q", "~~x~~", (), position=0),)
        tags = {"q": TagDef(template="**{attr}:**")}
        result = _escaped(nodes, tags, syntax=frozenset({"strikethrough"}))
        assert result == "**\\~\\~x\\~\\~:**"

    def test_markers_are_not_counted_against_the_limit(self) -> None:
        """Count only the Markdown that reaches the output, not the text markers."""
        nodes = (TextNode("a\n" * 4, 0),)
        assert _escaped(nodes, {}, max_output=8) == "a\n" * 4

    @pytest.mark.parametrize(
        ("template", "children", "expected"),
        [
            pytest.param(
                "{content}", (TextNode("    x", 3),), "   x", id="block-content-start"
            ),
            pytest.param(
                "<td>\n\n{content}\n\n</td>",
                (
                    TextNode("\n    ", 4),
                    TagNode("b", None, (TextNode("x", 12),), position=9),
                ),
                "<td>\n\n\n   **x**\n\n</td>",
                id="indent-before-a-tag-in-a-cell",
            ),
            pytest.param(
                "```\n{content}\n```",
                (TextNode("    x", 3),),
                "```\n    x\n```",
                id="code",
            ),
        ],
    )
    def test_indent_never_makes_code_from_text(
        self, template: str, children: tuple[Node, ...], expected: str
    ) -> None:
        """Shorten a code-making indent at a line start of text, and keep code's."""
        tags = {"t": TagDef(template=template), "b": TagDef(template="**{content}**")}
        nodes = (TagNode("t", None, children, position=0),)
        assert _escaped(nodes, tags) == expected

    @pytest.mark.parametrize(
        ("nodes", "expected"),
        [
            pytest.param(
                (TagNode("t", None, (TextNode("a\n[x](y)", 3),), position=0),),
                "<td>a\n\\[x\\](y)</td>",
                id="line-break",
            ),
            pytest.param(
                (
                    TextNode("p ", 0),
                    TagNode("t", None, (TextNode("[x](y)", 5),), position=2),
                ),
                "p <td>\\[x\\](y)</td>",
                id="inline",
            ),
        ],
    )
    def test_text_that_leaves_an_html_block_is_escaped_as_markdown(
        self, nodes: tuple[Node, ...], expected: str
    ) -> None:
        """Escape for Markdown where an HTML block can't hold the content."""
        assert _escaped(nodes, {"t": TagDef(template="<td>{content}</td>")}) == expected

    def test_final_escape_past_the_limit_raises(self) -> None:
        """Count the backslash that a line-start marker gains against the limit."""
        with pytest.raises(OutputTooLargeError):
            _escaped((TextNode("- x", 0),), {}, max_output=3)

    def test_final_escape_at_the_limit_fits(self) -> None:
        """Convert text whose escaped output is exactly the limit."""
        assert _escaped((TextNode("- x", 0),), {}, max_output=4) == "\\- x"

    def test_code_text_in_an_html_block_is_escaped(self) -> None:
        """Escape code inside an HTML block for HTML, where backticks make no code."""
        tags = {
            "td": TagDef(template="<td>{content}</td>"),
            "code": TagDef(template="`{content}`", raw=True),
        }
        code = TagNode("code", None, (TextNode("<img onerror=x>", 9),), position=4)
        nodes = (TagNode("td", None, (code,), position=0),)
        assert _escaped(nodes, tags) == "<td>`&lt;img onerror=x&gt;`</td>"

    def test_escaping_a_long_line_is_linear(self) -> None:
        """Escape a delimiter row split into many spans in linear time."""
        tags = {"c": TagDef(template="{content}")}

        def build(size: int) -> tuple[Node, ...]:
            nodes: list[Node] = []
            for index in range(size):
                nodes.append(TextNode("-|", 3 * index))
                nodes.append(TagNode("c", None, (), position=3 * index + 2))
            return (*nodes, TextNode("-", 3 * size))

        assert_scales_linearly(
            build,
            lambda nodes: _escaped(nodes, tags, syntax=frozenset({"tables"})),
            small=2_000,
            large=16_000,
        )

    def test_code_text_in_a_multi_line_html_block_is_escaped_once(self) -> None:
        """Escape code for HTML on an HTML block's first line, as Markdown goes on."""
        tags = {
            "td": TagDef(template="<td>{content}</td>"),
            "tr": TagDef(template="<tr>\n{content}</tr>"),
            "code": TagDef(template="`{content}`", raw=True),
        }
        code = TagNode("code", None, (TextNode("<img onerror=x>", 9),), position=4)
        cell = TagNode("td", None, (code, TextNode("\nmore", 30)), position=0)
        nodes = (TagNode("tr", None, (cell,), position=0),)
        assert (
            _escaped(nodes, tags) == "<tr>\n<td>`&lt;img onerror=x&gt;`\nmore</td></tr>"
        )


_BOUND_SHAPES = {
    "quote-after-text": (
        "phpbb",
        "word " * 600 + "[quote]" + "a quoted line of text\n" * 400 + "[/quote]",
    ),
    "bold-after-text": ("phpbb", "word " * 400 + "[b]" + "bold line\n" * 300 + "[/b]"),
    "sub-lines": ("phpbb", "x" * 1500 + "[sub]x\n" * 1500),
    "attach-lines": ("xenforo", "[/url]" * 748 + "[attach]x\n" * 748),
    "nested-lines": ("phpbb", "[s][b]" * 50 + "x\n" * 600),
    "strike-lines": ("bbcode_org", "[s]x\n" * 100),
    "list-quotes": (
        "common",
        "[list]" + "[*]item [quote]q\nr[/quote] tail\n" * 50 + "[/list]",
    ),
    "nested-quotes": (
        "common",
        "[quote]" * 10 + "a [quote]b\nc[/quote]" + "[/quote]" * 10,
    ),
    "code-after-text": ("common", "text " * 50 + "[code]x\ny[/code]" * 20),
    "code-in-bold": ("common", "[b]a\n[code]x\n\ny[/code]\nb[/b]" * 20),
    "indented-lines": ("common", "    " * 20 + "[quote]q\nr[/quote]\n\t[b]x\ny[/b]"),
}


@pytest.fixture
def checked_bounds(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Check each placed block and distributed line against its bound.

    :param monkeypatch: Swaps in the checking versions of the two functions.
    :returns: The checks made, so a test can tell that some were.
    """
    calls: list[str] = []
    place = cast(
        "Callable[[list[str], str, object], str]", transform_module._place_block
    )
    distribute = cast(
        "Callable[..., tuple[str, str]]", transform_module._render_distributed
    )

    def checked_place(parts: list[str], rendered: str, budget: object) -> str:
        bound = transform_module._placed_size_bound(parts, rendered)
        placed = place(parts, rendered, budget)
        assert len(placed) <= bound
        calls.append("place")
        return placed

    def checked_distribute(
        base: str, content: str, text: str, attr: str | None, budget: object
    ) -> tuple[str, str]:
        bound = transform_module._distributed_size_bound(base, content, attr)
        result = distribute(base, content, text, attr, budget)
        assert len(result[0]) <= bound
        calls.append("distribute")
        return result

    monkeypatch.setattr(transform_module, "_place_block", checked_place)
    monkeypatch.setattr(transform_module, "_render_distributed", checked_distribute)
    return calls


class TestSizeBounds:
    """Check that the bounds that guard the output limit hold, and do not overshoot."""

    @pytest.mark.usefixtures("checked_bounds")
    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize(("profile", "name"), golden_cases())
    def test_bounds_hold_on_every_fixture(
        self, site_profiles: Path, profile: str, name: str, preset: str
    ) -> None:
        """Bound the placed blocks and distributed lines of a fixture."""
        source = read_fixture(profile, name, "bbcode")
        bb = BBCode(profile=profile, preset=preset, profile_dirs=[site_profiles])
        bb.convert(source)

    @pytest.mark.usefixtures("checked_bounds")
    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize("shape", sorted(_BOUND_SHAPES))
    def test_bounds_hold_on_crafted_shapes(self, shape: str, preset: str) -> None:
        """Bound the placed blocks and distributed lines of crafted input."""
        profile, source = _BOUND_SHAPES[shape]
        BBCode(profile=profile, preset=preset).convert(source)

    def test_the_bounds_are_checked(self, checked_bounds: list[str]) -> None:
        """Reach both checks when a quote follows text and lines are distributed."""
        BBCode(profile="phpbb", preset="commonmark").convert(
            "a [quote]q\nr[/quote] [b]x\ny[/b]"
        )
        assert set(checked_bounds) == {"place", "distribute"}

    @pytest.mark.parametrize(
        "shape", ["quote-after-text", "bold-after-text", "sub-lines", "attach-lines"]
    )
    def test_output_that_fits_is_not_refused(self, shape: str) -> None:
        """Convert input whose output is about as long as the input."""
        profile, source = _BOUND_SHAPES[shape]
        out = BBCode(profile=profile, preset="commonmark").convert(source)
        assert len(out) < 2 * len(source)

    def test_nested_formatting_over_many_lines_is_not_refused(self) -> None:
        """Convert nested formatting whose output is long but under the floor."""
        profile, source = _BOUND_SHAPES["nested-lines"]
        out = BBCode(profile=profile, preset="gfm").convert(source)
        assert len(out) <= 1_000_000

    def test_tilde_strikethrough_fits_a_small_limit(self) -> None:
        """Charge no delimiter growth to a template with tildes and no fence."""
        tags = {"s": TagDef(template="~~{content}~~", distribute=True)}
        content = "a" * 40 + "\n" + "b" * 40
        nodes = (TagNode("s", None, (TextNode(content, 3),), position=0),)
        assert len(transform(nodes, tags, max_output=120)) == 89

    def test_distributed_code_spans_stay_within_the_bound(
        self, checked_bounds: list[str]
    ) -> None:
        """Bound the growth of a code span that is longer than any backtick run."""
        tags = {"c": TagDef(template="`{content}`", distribute=True)}
        content = ("`" * 30 + "x\n") * 20
        nodes = (TagNode("c", None, (TextNode(content, 3),), position=0),)
        transform(nodes, tags)
        assert "distribute" in checked_bounds


class TestLineHugger:
    """Check that applying a template with the text found once gives the same lines."""

    _TEMPLATES = (
        ("**{content}**", None),
        ("*{content}*", None),
        ("<u>{content}</u>", None),
        ("~~{content}~~", None),
        (">!{content}!<", None),
        ("{attr}: >!{content}!<", "T"),
        ("[{content}]({attr|url})", "http://x.y/a b"),
        ("`{content}`", None),
        ("{content}", None),
        ("a {attr|html} {content}", "<&>"),
    )
    _LINES = (
        "",
        "x",
        "  ",
        " x ",
        "\u00a0x\u00a0",
        "a\\",
        "a\\ ",
        "`a`",
        "``` b",
        "**b**",
        "{content}",
        "\x00content\x00",
        "tab\t",
        f"{TEXT_OPEN}    y{TEXT_CLOSE}",
        f"{TEXT_OPEN}x{TEXT_CLOSE}",
    )

    @pytest.mark.parametrize(("template", "attr"), _TEMPLATES)
    def test_same_lines_as_applying_the_template_to_each(
        self, template: str, attr: str | None
    ) -> None:
        """Give each line what splitting it, lengthening and substituting give."""
        syntax: frozenset[str] = frozenset()
        hug, _ = transform_module._line_hugger(template, attr, syntax)

        def reference(line: str) -> str:
            blank = transform_module._BLANK_OR_MARK
            text = transform_module._split_edges(line)[1] if line.strip(blank) else line
            lengthened = transform_module._lengthen_delimiters(template, text, attr)
            return str(transform_module._substitute(lengthened, text, "", attr, syntax))

        assert [hug(line) for line in self._LINES] == [
            reference(line) for line in self._LINES
        ]

    @pytest.mark.parametrize("template", ["---", "***", "___"])
    def test_a_template_that_is_a_rule_keeps_its_paragraphs(
        self, template: str
    ) -> None:
        """Keep a blank line between rules, as each rule is a block of its own."""
        tags = {"r": TagDef(template=template, distribute=True)}
        nodes = (TagNode("r", None, (TextNode("x\ny", 3),), position=0),)
        assert transform(nodes, tags) == f"{template}\n\n{template}"

    @pytest.mark.parametrize(
        ("template", "attr", "affixes"),
        [
            pytest.param("**{content}**", None, ("**", "**"), id="bold"),
            pytest.param("{attr}: >!{content}!<", "T", ("T: >!", "!<"), id="attribute"),
            pytest.param("`{content}`", None, None, id="code-span"),
            pytest.param("{text}", None, None, id="no-content"),
        ],
    )
    def test_what_goes_before_and_after_a_line(
        self, template: str, attr: str | None, affixes: tuple[str, str] | None
    ) -> None:
        """Find the text a template puts around a line, or none when it varies."""
        found = transform_module._line_affixes(template, attr, frozenset())
        assert found == affixes


_BLOCK_TAGS = {
    "hr": TagDef(template="---", self_closing=True),
    "code": TagDef(template="`{content}`", template_block="```\n{content}\n```"),
    "table": TagDef(template="<table>\n{content}</table>"),
}


class TestBlockTemplates:
    """Test a template that starts with a rule, a code fence or a table."""

    @pytest.mark.parametrize(
        ("before", "after", "expected"),
        [
            pytest.param("a ", " b", "a\n\n---\n\nb", id="between-text"),
            pytest.param("", "text", "---\n\ntext", id="before-text"),
            pytest.param("text", "", "text\n\n---", id="after-text"),
            pytest.param("a\n", "\nb", "a\n\n---\nb", id="on-its-own-lines"),
        ],
    )
    def test_rule(self, before: str, after: str, expected: str) -> None:
        """Keep a rule on its own paragraph, whatever text touches it."""
        nodes = tuple(
            node
            for node in (
                TextNode(before, 0) if before else None,
                TagNode("hr", None, (), position=1, self_closing=True),
                TextNode(after, 9) if after else None,
            )
            if node is not None
        )
        assert transform(nodes, _BLOCK_TAGS) == expected

    def test_code_block_after_and_before_text(self) -> None:
        """Close the fence on its own line, so text after it is not its info."""
        nodes = (
            TextNode("a ", 0),
            TagNode("code", None, (TextNode("x\ny", 9),), position=2),
            TextNode("tail", 20),
        )
        assert transform(nodes, _BLOCK_TAGS) == "a\n\n```\nx\ny\n```\n\ntail"

    def test_inline_form_stays_in_the_line(self) -> None:
        """Leave a one-line code span, which has no fence, where it is."""
        nodes = (
            TextNode("a ", 0),
            TagNode("code", None, (TextNode("x", 9),), position=2),
            TextNode(" b", 20),
        )
        assert transform(nodes, _BLOCK_TAGS) == "a `x` b"

    def test_table_after_text(self) -> None:
        """Start a table on its own paragraph."""
        nodes = (
            TextNode("a ", 0),
            TagNode("table", None, (TextNode("r\n", 9),), position=2),
            TextNode(" b", 20),
        )
        assert transform(nodes, _BLOCK_TAGS) == "a\n\n<table>\nr\n</table>\n\nb"

    def test_block_in_a_list_item_keeps_the_item_indent(self) -> None:
        """Indent a fence, and the text after it, to the list item."""
        nodes = (
            TextNode("- item ", 0),
            TagNode("code", None, (TextNode("x\ny", 9),), position=7),
            TextNode(" tail", 20),
        )
        assert (
            transform(nodes, _BLOCK_TAGS)
            == "- item\n\n  ```\n  x\n  y\n  ```\n\n  tail"
        )

    def test_block_inside_bold_is_not_broken_out(self) -> None:
        """Leave a rule in the line when a tag around it renders inline markup."""
        tags = {**_BLOCK_TAGS, "b": TagDef(template="**{content}**")}
        inner = TagNode("hr", None, (), position=4, self_closing=True)
        nodes = (
            TagNode(
                "b", None, (TextNode("a ", 3), inner, TextNode(" b", 9)), position=0
            ),
        )
        assert transform(nodes, tags) == "**a --- b**"

    @pytest.mark.parametrize(
        ("indent", "added"),
        [pytest.param("", 2, id="no-indent"), pytest.param("   ", 5, id="indented")],
    )
    def test_the_break_after_a_block_is_reported_to_the_budget(
        self, indent: str, added: int
    ) -> None:
        """Report the blank line and indent that start the part after a block."""
        frame = transform_module._Frame(iter(()), [], [], None)
        frame.after_block[:] = [transform_module._BREAK_NEXT]
        frame.block_indent[:] = [indent]
        assert frame.add(" tail", "tail") == added
        assert frame.parts == [f"\n\n{indent}tail"]
        assert frame.block_indent == []


class TestPlainRuns:
    """Check the shortcut for lines that start no marker, rule or block tag."""

    @pytest.mark.parametrize(
        ("run", "plain"),
        [
            pytest.param("x", True, id="text"),
            pytest.param("**x**\n__y__\n_z_", True, id="emphasis"),
            pytest.param("****x****", True, id="nested-bold"),
            pytest.param("-x\n+y\n*z", True, id="sign-without-space"),
            pytest.param("<u>x</u>", True, id="inline-html"),
            pytest.param("a - b\nc > d\ne 1. f", True, id="marker-inside-a-line"),
            pytest.param("> q", False, id="quote"),
            pytest.param("x\n  > q", False, id="indented-quote"),
            pytest.param("- a", False, id="dash"),
            pytest.param("x\n* a", False, id="star"),
            pytest.param("+ a", False, id="plus"),
            pytest.param("1. a", False, id="ordered"),
            pytest.param("1) a", False, id="ordered-paren"),
            pytest.param("---", False, id="rule"),
            pytest.param("x\n***", False, id="star-rule"),
            pytest.param("**", False, id="two-stars"),
            pytest.param("_", False, id="underscore"),
            pytest.param("<details>", False, id="details"),
            pytest.param("</td>", False, id="cell"),
            pytest.param("[!note]", False, id="callout"),
            pytest.param("x\n-", False, id="bare-dash"),
            pytest.param("__ \nx", False, id="rule-with-a-space"),
            pytest.param("__\u00a0\nx", False, id="rule-with-a-non-breaking-space"),
            pytest.param("x\n\u00a0-\u00a0", False, id="dash-between-spaces"),
        ],
    )
    def test_which_runs_are_plain(self, run: str, *, plain: bool) -> None:
        """Take the shortcut only when no line can start a marker, a rule or a tag."""
        assert transform_module._plain(run) is plain

    @pytest.mark.parametrize(
        "run",
        [
            "x",
            "x\ny\n\nz",
            "**x**\n__y__",
            "****x****\n****y****",
            "-x\n+y\n*z",
            "a - b\nc > d",
            "  x  \n y",
            "<u>x</u>\n<s>y</s>",
        ],
    )
    @pytest.mark.parametrize("template", ["**{content}**", "<u>{content}</u>"])
    def test_plain_runs_give_what_the_full_path_gives(
        self, run: str, template: str
    ) -> None:
        """Wrap each line of a plain run as the marker and rule checks would."""
        assert transform_module._plain(run)
        hug, _ = transform_module._line_hugger(template, None, frozenset())
        blocks = run.split("\n\n")
        assert [transform_module._hug_plain_paragraph(hug, b) for b in blocks] == [
            transform_module._hug_paragraph(hug, b) for b in blocks
        ]

    @pytest.mark.parametrize("template", ["**{content}**", "~~{content}~~"])
    def test_every_short_run_takes_the_same_path_as_the_full_one(
        self, template: str
    ) -> None:
        """Wrap the lines of every short plain run as the full path wraps them."""
        hug, _ = transform_module._line_hugger(template, None, frozenset())
        alphabet = [" ", "\u00a0", "\t", "-", "*", "_", "a", "\n"]
        runs = [
            "".join(chars)
            for size in range(1, 6)
            for chars in itertools.product(alphabet, repeat=size)
        ]
        plain = [run for run in runs if transform_module._plain(run)]
        assert plain
        assert [transform_module._hug_plain_paragraph(hug, r) for r in plain] == [
            transform_module._hug_paragraph(hug, r) for r in plain
        ]


class TestTemplateCache:
    """Keep the template cache to the templates that tag definitions hold."""

    def test_lengthened_templates_are_not_cached(self) -> None:
        """Leave the cache as it was after converting inputs with distinct long runs."""
        bb = BBCode(
            extra_tags={
                "f": TagDef(template="```\n{content}\n```"),
                "s": TagDef(template="`{content}`"),
            }
        )
        bb.convert("[f]x[/f] [s]x[/s]")
        size = _parse_template.cache_info().currsize
        for run in range(4, 60):
            bb.convert(f"[f]{'`' * run}[/f]\n\n[s]{'`' * run}[/s]")
        assert _parse_template.cache_info().currsize == size


_ITEM = TagDef(template="* {content}", item_of="ol")
_LIST = TagDef(
    template="{content}",
    template_item="- {content}",
    variants={
        "1": TagDef(template="{content}", template_item="{n}. {content}"),
        "x": TagDef(
            template="<ol>\n\n{content}\n\n</ol>", template_item="<li>{content}</li>"
        ),
    },
)
_LIST_TAGS = {"ol": _LIST, "li": _ITEM, "b": TagDef(template="**{content}**")}


def _render_list(source: str) -> str:
    """Parse ``source`` with ``[li]`` items of ``[ol]``, and render it."""
    nodes = parse(source, items={"li": ItemRule("ol")})
    return transform(nodes, _LIST_TAGS)


class TestItemTemplates:
    """Render the items of a container with its ``template_item``."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[ol][li]a[li]b[/ol]", "- a\n- b", id="bullets"),
            pytest.param("[ol=1][li]a[li]b[/ol]", "1. a\n2. b", id="numbers"),
            pytest.param(
                "[ol=x][li]a[/ol]", "<ol>\n\n<li>a</li>\n\n</ol>", id="variant"
            ),
            pytest.param("[ol=y][li]a[/ol]", "- a", id="unknown-attribute"),
            pytest.param("[ol= 1 ][li]a[/ol]", "1. a", id="attribute-edges"),
            pytest.param(
                "[ol]\n  [li] a \n\n[li]b\n[/ol]", "- a\n- b", id="blank-text-dropped"
            ),
            pytest.param("[ol=1][li][li]a[/ol]", "1. a", id="empty-item-unnumbered"),
            pytest.param(
                "[ol][li]a\nb\n\nc[/ol]", "- a\n  b\n\n  c", id="lines-indented"
            ),
            pytest.param(
                "[ol][li]a[ol=1][li]b[li]c[/ol]d[/ol]",
                "- a\n  1. b\n  2. c\n\n  d",
                id="nested",
            ),
            pytest.param("x [ol][li]a[/ol] y", "x \n- a\n\ny", id="block-after-text"),
            pytest.param("[b][ol][li]a[/ol][/b]", "**- a**", id="inside-inline"),
            pytest.param(
                "[li]a\nb", "* a\nb", id="own-template-outside-ends-at-line-break"
            ),
            pytest.param("[ol]intro[li]a[/ol]", "intro\n- a", id="text-before-items"),
        ],
    )
    def test_render(self, source: str, expected: str) -> None:
        """Mark each item, number it, and indent its later lines to its text."""
        assert _render_list(source) == expected

    @pytest.mark.parametrize(
        ("tags", "source", "expected"),
        [
            pytest.param(
                {"ol": TagDef(template="{content}", template_item="{attr}: {content}")},
                "[ol][li=q]a[/ol]",
                "q: a",
                id="container-template",
            ),
            pytest.param(
                {"li": TagDef(template="- {attr} {content}", item_of="ol")},
                "[li=z]a",
                "- z a",
                id="own-template",
            ),
            pytest.param(
                {"ol": TagDef(template="{content}", template_item="`{content}`")},
                "[ol][li]a`b[/ol]",
                "``a`b``",
                id="code-span-lengthened",
            ),
        ],
    )
    def test_item_template_fills_every_placeholder(
        self, tags: dict[str, TagDef], source: str, expected: str
    ) -> None:
        """Fill an item's template as any other, with ``{attr}`` the item's own."""
        nodes = parse(source, items={"li": ItemRule("ol")})
        assert transform(nodes, {**_LIST_TAGS, **tags}) == expected

    def test_own_template_is_kept_inside_the_container(self) -> None:
        """Render an item that sets ``own_template`` with its template in a list."""
        tags = {
            **_LIST_TAGS,
            "li": TagDef(template="+ {content}", item_of="ol", own_template=True),
        }
        nodes = parse("[ol][li]a[li]b[/ol]", items={"li": ItemRule("ol")})
        assert transform(nodes, tags) == "+ a\n+ b"

    def test_html_list_keeps_its_lines_in_a_single_line_tag(self) -> None:
        """Keep an HTML list's lines in a link, as a Markdown list keeps them."""
        result = BBCode().convert("[url=http://x][list=a][*]x[/list][/url]")
        assert result.startswith('[<ol type="a">\n')

    def test_wide_numbers_indent_further(self) -> None:
        """Indent an item numbered 10 by four columns, the width of ``10. ``."""
        source = "[ol=1]" + "[li]x" * 9 + "[li]a\nb[/ol]"
        assert _render_list(source).endswith("10. a\n    b")


class TestVariantKey:
    """Pick a variant by the attribute's first value, as ``{attr.0}`` reads it."""

    _BOX = TagDef(
        template="{content}",
        variants={
            "wide": TagDef(template="wide {content}"),
            "a": TagDef(template="lower {content}"),
            "A": TagDef(template="upper {content}"),
            "": TagDef(template="empty {content}"),
            "type=round": TagDef(template="round {content}"),
            "Tall": TagDef(template="Tall {content}"),
            "TALL": TagDef(template="TALL {content}"),
            "straße": TagDef(template="sharp {content}"),
        },
    )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[box=wide]x[/box]", "wide x", id="as-written"),
            pytest.param('[box="wide"]x[/box]', "wide x", id="double-quotes"),
            pytest.param("[box='wide']x[/box]", "wide x", id="single-quotes"),
            pytest.param('[box=" wide "]x[/box]', "wide x", id="spaces-in-quotes"),
            pytest.param(
                '[box="wide" title=t]x[/box]', "wide x", id="named-pair-after"
            ),
            pytest.param("[box=WIDE]x[/box]", "wide x", id="other-case"),
            pytest.param("[box=a]x[/box]", "lower x", id="exact-lower"),
            pytest.param("[box=A]x[/box]", "upper x", id="exact-upper"),
            pytest.param("[box=narrow]x[/box]", "x", id="no-such-variant"),
            pytest.param('[box=""]x[/box]', "empty x", id="empty-quotes"),
            pytest.param("[box='']x[/box]", "empty x", id="empty-single-quotes"),
            pytest.param("[box=type=round]x[/box]", "round x", id="named-pair"),
            pytest.param(
                '[box="type=round"]x[/box]', "round x", id="quoted-named-pair"
            ),
            pytest.param("[box=tall]x[/box]", "x", id="two-keys-differ-in-case"),
            pytest.param("[box=TALL]x[/box]", "TALL x", id="exact-of-two"),
            pytest.param("[box=STRASSE]x[/box]", "x", id="lower-not-casefold"),
        ],
    )
    def test_picks_the_variant(self, source: str, expected: str) -> None:
        """Match without quotes, then without case, and an exact key first."""
        assert transform(parse(source), {"box": self._BOX}) == expected

    def test_role_variant_field_matches_the_same_way(self) -> None:
        """Pick the role's variant that a tag's ``variant`` names, in any case."""
        roles = {
            "box": TagDef(
                template="{content}",
                variants={"wide": TagDef(template="wide {content}")},
            )
        }
        bb = BBCode(
            preset=PresetDef(roles=roles, layers=["gfm"]),
            extra_tags={"x": TagDef(role="box", variant="WIDE")},
        )
        assert bb.convert("[x]y[/x]") == "wide y"

    @pytest.mark.parametrize("profile", COMMON_PROFILES)
    def test_quoted_list_attribute_numbers_the_list(self, profile: str) -> None:
        """Number a ``[list="1"]``, as the built-in ``list`` role does ``[list=1]``."""
        bb = BBCode(profile=profile)
        assert bb.convert('[list="1"][*]a[*]b[/list]') == "1. a\n2. b"


_EMBED = TagDef(
    template="{content}",
    variants={
        "yt": (
            TagDef(
                text_pattern=r"(\w++):(\d++)",
                template="<https://y.example/{text.1|url}?t={text.2|url}>",
            ),
            TagDef(text_pattern=r"(\w++)", template="<https://y.example/{text.1|url}>"),
        ),
        "one": TagDef(text_pattern=r"(\d++)", template="<https://o.example/{text.1}>"),
    },
)
_TEXT_TAGS = {
    "e": _EMBED,
    "b": _BOLD,
    "at": TagDef(template="@{text.1}", text_pattern="@?+(.*+)"),
    "req": TagDef(template="@{text.1}", text_pattern="@(.++)"),
    "alt": TagDef(template="[{text.1}|{text.2}]", text_pattern="(a)|(b)"),
    "go": TagDef(template="<https://x.example/{text.1|url}>", text_pattern=r"go (.++)"),
    "lk": TagDef(template="<{text.1|url}>", text_pattern=r"go (.++)"),
}


class TestTextPattern:
    """Read the text of a tag with ``text_pattern``, and pick a variant by it."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[e=yt]abc:12[/e]", "<https://y.example/abc?t=12>", id="first"
            ),
            pytest.param("[e=yt]abc[/e]", "<https://y.example/abc>", id="second"),
            pytest.param("[e=yt]a b[/e]", "a b", id="none-matches"),
            pytest.param("[e=one]12[/e]", "<https://o.example/12>", id="one-variant"),
            pytest.param("[e=one]x[/e]", "x", id="one-variant-no-match"),
            pytest.param("[e=YT]abc[/e]", "<https://y.example/abc>", id="key-case"),
            pytest.param(
                "[e=yt][b]ab[/b]c[/e]", "<https://y.example/abc>", id="nested-tags"
            ),
            pytest.param("[e=yt]abc", "<https://y.example/abc>", id="unclosed"),
        ],
    )
    def test_picks_the_first_variant_whose_pattern_matches(
        self, source: str, expected: str
    ) -> None:
        """Try a list of variants in order, then the tag's own definition."""
        assert transform(parse(source), _TEXT_TAGS) == expected

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[at]@bob[/at]", "@bob", id="group"),
            pytest.param("[at]bob[/at]", "@bob", id="optional-part"),
            pytest.param("[at]@[/at]", "@", id="empty-group"),
            pytest.param("[req]bob[/req]", "@bob", id="no-match-whole-text"),
            pytest.param("[alt]b[/alt]", "[|b]", id="unmatched-group-empty"),
            pytest.param("[go]go a b[/go]", "<https://x.example/a%20b>", id="filter"),
            pytest.param(
                "[lk]go javascript:x[/lk]", "go javascript:x", id="unsafe-url"
            ),
        ],
    )
    def test_text_groups_fill_the_template(self, source: str, expected: str) -> None:
        """Write a group with ``{text.N}``, or the whole text when nothing matches."""
        assert transform(parse(source), _TEXT_TAGS) == expected

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[url][at]bob[/at][/url]", "@bob", id="link-around"),
            pytest.param("[url][at]*b*[/at][/url]", r"@\*b\*", id="escaped-once"),
            pytest.param(
                "[url][e=yt]abc[/e][/url]", "<https://y.example/abc>", id="url-around"
            ),
            pytest.param("[url][b]abc[/b][/url]", "abc", id="other-markup"),
        ],
    )
    def test_groups_pass_up_the_value_they_write(
        self, source: str, expected: str
    ) -> None:
        """Give the tags around a group-only template the value it writes, unescaped."""
        tags = {**_TEXT_TAGS, "url": TagDef(template_no_attr="<{text|url}>")}
        assert transform(parse(source), tags) == expected

    @pytest.mark.parametrize(
        "template", ["{text.1x}", "{text.1", "{text.}"], ids=["suffix", "open", "dot"]
    )
    def test_text_that_is_no_placeholder_needs_no_pattern(self, template: str) -> None:
        """Keep literal text that only starts as ``{text.N}`` does, as before."""
        tags = {"t": TagDef(template=template)}
        assert transform(parse("[t]x[/t]"), tags) == template

    def test_a_list_of_variants_is_stored_as_a_tuple(self) -> None:
        """Store a list of variants as a tuple, which can't change in place."""
        entry = TagDef(template="y", text_pattern="y")
        tag_def = TagDef(template="x", variants={"a": cast("Any", [entry])})
        assert tag_def.variants == {"a": (entry,)}

    @pytest.mark.parametrize(
        ("make", "error", "match"),
        [
            pytest.param(
                lambda: TagDef(template="{text.1}"),
                ValueError,
                r"uses \{text.1\} without text_pattern",
                id="no-pattern",
            ),
            pytest.param(
                lambda: TagDef(template="{text.2}", text_pattern="(a)"),
                ValueError,
                r"uses \{text.2\}, but text_pattern '\(a\)' has 1 group$",
                id="past-the-groups",
            ),
            pytest.param(
                lambda: TagDef(template="x", text_pattern="("),
                ValueError,
                "is not a regular expression",
                id="bad-pattern",
            ),
            pytest.param(
                lambda: TagDef(template="x", text_pattern=cast("Any", 1)),
                TypeError,
                "text_pattern must be a string, got int",
                id="not-a-string",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{content}", template_item="- {content}", text_pattern="a"
                ),
                ValueError,
                "sets text_pattern with 'template_item'",
                id="item-template",
            ),
            pytest.param(
                lambda: TagDef(pattern="a", replace="b", text_pattern="a"),
                ValueError,
                "sets text_pattern with 'pattern'",
                id="regex-tag",
            ),
            pytest.param(
                lambda: TagDef(template="x", variants={"a": ()}),
                ValueError,
                "variant 'a' is a list, so each of its definitions must set",
                id="empty-list",
            ),
            pytest.param(
                lambda: TagDef(
                    template="x",
                    variants={
                        "a": (
                            TagDef(template="y", text_pattern="y"),
                            TagDef(template="z"),
                        )
                    },
                ),
                ValueError,
                "variant 'a' is a list, so each of its definitions must set",
                id="entry-without-pattern",
            ),
            pytest.param(
                lambda: TagDef(
                    template="x",
                    variants={"a": (TagDef(template="y", text_pattern="y", raw=True),)},
                ),
                ValueError,
                "variant 'a' sets 'raw'",
                id="entry-parse-field",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{content}",
                    template_item="- {content}",
                    variants={"a": (TagDef(text_pattern="a", template="{content}"),)},
                ),
                ValueError,
                "the tag is an item or holds items",
                id="holds-items",
            ),
            pytest.param(
                lambda: TagDef(
                    template="> {content}",
                    content_prefix="> ",
                    variants={"a": TagDef(text_pattern="a", template="`{content}`")},
                ),
                ValueError,
                "make both render as a block, or neither",
                id="inline-variant-of-a-quote",
            ),
            pytest.param(
                lambda: TagDef(
                    template="{content}",
                    variants={"a": TagDef(text_pattern="a", template="## {content}")},
                ),
                ValueError,
                "make both render as a block, or neither",
                id="heading-variant-of-inline-tag",
            ),
        ],
    )
    def test_bad_definitions_raise(
        self, make: Callable[[], TagDef], error: type[Exception], match: str
    ) -> None:
        """Reject a pattern that can't fill its placeholders or doesn't apply."""
        with pytest.raises(error, match=match):
            make()


class TestItemDefinitionFields:
    """Check ``template_item`` and ``variants`` on a definition."""

    def test_definition_with_variants_hashes(self) -> None:
        """Hash a definition that has variants, as every ``TagDef`` hashes."""
        assert hash(_LIST) == hash(dataclasses.replace(_LIST, variants=None))

    def test_variants_are_read_only(self) -> None:
        """Store a definition's variants in a mapping that can't change in place."""
        assert isinstance(_LIST.variants, MappingProxyType)

    @pytest.mark.parametrize(
        ("make", "match"),
        [
            pytest.param(
                lambda: TagDef(template="{content}", template_item="- "),
                "has no {content}",
                id="item-template-without-content",
            ),
            pytest.param(
                lambda: TagDef(template="x", variants={"a": TagDef(role="bold")}),
                r"variant 'a' sets 'role'",
                id="variant-with-role",
            ),
            pytest.param(
                lambda: TagDef(
                    template="x", variants={"a": TagDef(template="y", raw=True)}
                ),
                r"variant 'a' sets 'raw'",
                id="variant-with-parse-field",
            ),
            pytest.param(
                lambda: TagDef(template="x", variants={"a": TagDef(skip_blank=True)}),
                "variant 'a' has no template fields",
                id="variant-without-template",
            ),
            pytest.param(
                lambda: TagDef(template_item="* {content}"),
                "sets template_item without a template for the tag itself",
                id="item-template-without-template",
            ),
        ],
    )
    def test_rejected(self, make: Callable[[], TagDef], match: str) -> None:
        """Raise ``ValueError`` that names the field or the variant."""
        with pytest.raises(ValueError, match=match):
            make()
