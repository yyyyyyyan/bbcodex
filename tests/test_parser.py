"""Test BBCode tokenizer and parser."""

from collections.abc import Callable

import pytest

import bbcodex.parser
from bbcodex.ast import Node, TagNode, TextNode
from bbcodex.parser import (
    _tokenize,
    MAX_NESTING_DEPTH,
    parse,
    raw_content_spans,
    RecoveryInfo,
    Repair,
    Token,
    TokenKind,
)
from tests.conftest import assert_scales_linearly


class TestTokenizerPlainText:
    """Tokenize plain text without tags."""

    def test_plain_text(self) -> None:
        """Produce a single TEXT token from plain text."""
        tokens = _tokenize("hello world")
        assert tokens == [Token(TokenKind.TEXT, "hello world", None, 0)]

    def test_empty_string(self) -> None:
        """Produce no tokens from empty string."""
        assert _tokenize("") == []


class TestTokenizerOpenTags:
    """Tokenize open tags."""

    def test_simple_open_tag(self) -> None:
        """Parse ``[b]`` into an OPEN token with name ``b``."""
        tokens = _tokenize("[b]")
        assert tokens == [Token(TokenKind.OPEN, "b", None, 0)]

    def test_open_tag_with_attribute(self) -> None:
        """Capture attribute from ``[url=https://example.com]``."""
        tokens = _tokenize("[url=https://example.com]")
        assert tokens == [Token(TokenKind.OPEN, "url", "https://example.com", 0)]

    def test_star_tag(self) -> None:
        """Accept ``[*]`` as a valid open tag."""
        tokens = _tokenize("[*]")
        assert tokens == [Token(TokenKind.OPEN, "*", None, 0)]

    def test_hash_tag(self) -> None:
        """Accept ``[#]`` as a valid open tag."""
        tokens = _tokenize("[#]")
        assert tokens == [Token(TokenKind.OPEN, "#", None, 0)]

    def test_case_lowered(self) -> None:
        """Lowercase ``[B]`` to ``b``."""
        tokens = _tokenize("[B]")
        assert tokens == [Token(TokenKind.OPEN, "b", None, 0)]


class TestTokenizerSpaceSeparatedAttrs:
    """Tokenize tags with space-separated key=value attributes."""

    def test_single_space_attr(self) -> None:
        """Parse ``[img width="100"]`` into OPEN token with raw attr string."""
        tokens = _tokenize('[img width="100"]')
        assert tokens == [Token(TokenKind.OPEN, "img", 'width="100"', 0)]

    def test_multiple_space_attrs(self) -> None:
        """Capture all space-separated attrs as one raw string."""
        tokens = _tokenize('[img width="100" height="50"]')
        assert tokens == [Token(TokenKind.OPEN, "img", 'width="100" height="50"', 0)]

    def test_xenforo_attach(self) -> None:
        """Parse XenForo ``[ATTACH type="full" alt="desc"]``."""
        tokens = _tokenize('[ATTACH type="full" alt="desc"]')
        assert tokens == [Token(TokenKind.OPEN, "attach", 'type="full" alt="desc"', 0)]

    def test_xenforo_img_size(self) -> None:
        """Parse XenForo ``[IMG size="192x192"]``."""
        tokens = _tokenize('[IMG size="192x192"]')
        assert tokens == [Token(TokenKind.OPEN, "img", 'size="192x192"', 0)]

    def test_newlines_in_quoted_attr_value(self) -> None:
        """Preserve newlines inside quoted attribute values."""
        tokens = _tokenize('[img alt="line1\nline2"]')
        assert tokens == [Token(TokenKind.OPEN, "img", 'alt="line1\nline2"', 0)]

    def test_space_attr_with_content_and_close(self) -> None:
        """Parse full tag with space attrs, content, and close tag."""
        tokens = _tokenize('[img width="100"]https://example.com/img.jpg[/img]')
        assert tokens == [
            Token(TokenKind.OPEN, "img", 'width="100"', 0),
            Token(TokenKind.TEXT, "https://example.com/img.jpg", None, 17),
            Token(TokenKind.CLOSE, "img", None, 44),
        ]

    def test_bbcode_org_style_tag(self) -> None:
        """Parse bbcode.org ``[style size="10px"]``."""
        tokens = _tokenize('[style size="10px"]')
        assert tokens == [Token(TokenKind.OPEN, "style", 'size="10px"', 0)]


class TestTokenizerCloseTags:
    """Tokenize close tags."""

    def test_simple_close_tag(self) -> None:
        """Parse ``[/b]`` into a CLOSE token."""
        tokens = _tokenize("[/b]")
        assert tokens == [Token(TokenKind.CLOSE, "b", None, 0)]

    def test_close_tag_with_attr_becomes_text(self) -> None:
        """Treat ``[/b=foo]`` as TEXT since close tags cannot have attributes."""
        tokens = _tokenize("[/b=foo]")
        assert tokens == [Token(TokenKind.TEXT, "[/b=foo]", None, 0)]

    def test_close_tag_with_space_attr_becomes_text(self) -> None:
        """Treat ``[/tag extra]`` as TEXT since close tags cannot have attributes."""
        tokens = _tokenize("[/tag extra]")
        assert tokens == [Token(TokenKind.TEXT, "[/tag extra]", None, 0)]


class TestTokenizerMixed:
    """Tokenize mixed text and tags."""

    def test_text_and_tags(self) -> None:
        """Produce correct token sequence from mixed text and tags."""
        tokens = _tokenize("hello [b]world[/b]!")
        assert tokens == [
            Token(TokenKind.TEXT, "hello ", None, 0),
            Token(TokenKind.OPEN, "b", None, 6),
            Token(TokenKind.TEXT, "world", None, 9),
            Token(TokenKind.CLOSE, "b", None, 14),
            Token(TokenKind.TEXT, "!", None, 18),
        ]

    def test_positions_are_correct(self) -> None:
        """Assign correct character offsets to tokens."""
        tokens = _tokenize("ab[b]cd[/b]ef")
        expected_positions = (0, 2, 5, 7, 11)
        actual_positions = tuple(t.position for t in tokens)
        assert actual_positions == expected_positions


class TestTokenizerMalformed:
    """Tokenize malformed input."""

    def test_bare_bracket_at_end(self) -> None:
        """Treat bare ``[`` at end of input as TEXT."""
        tokens = _tokenize("hello[")
        assert tokens == [Token(TokenKind.TEXT, "hello[", None, 0)]

    def test_space_in_tag_name(self) -> None:
        """Treat ``[ b]`` (space in name) as plain text."""
        tokens = _tokenize("[ b]")
        assert tokens == [Token(TokenKind.TEXT, "[ b]", None, 0)]

    def test_empty_brackets(self) -> None:
        """Treat ``[]`` as plain text."""
        tokens = _tokenize("[]")
        assert tokens == [Token(TokenKind.TEXT, "[]", None, 0)]

    def test_equals_no_name(self) -> None:
        """Treat ``[=value]`` (no tag name) as plain text."""
        tokens = _tokenize("[=value]")
        assert tokens == [Token(TokenKind.TEXT, "[=value]", None, 0)]

    def test_close_no_name(self) -> None:
        """Treat ``[/]`` (close with no name) as plain text."""
        tokens = _tokenize("[/]")
        assert tokens == [Token(TokenKind.TEXT, "[/]", None, 0)]


class TestTokenizerBracketsInAttribute:
    """Tokenize attributes that hold square brackets."""

    def test_bracket_pair_stays_in_attribute(self) -> None:
        """Keep a ``[...]`` pair inside the attribute."""
        assert _tokenize("[b=[x]y]") == [Token(TokenKind.OPEN, "b", "[x]y", 0)]

    def test_several_pairs_stay_in_attribute(self) -> None:
        """Keep several pairs, and the text between them, in the attribute."""
        assert _tokenize("[b=[x] [y]z]") == [Token(TokenKind.OPEN, "b", "[x] [y]z", 0)]

    def test_attribute_without_closing_bracket_is_text(self) -> None:
        """Treat an attribute that never closes as text."""
        assert _tokenize("[b=[x") == [Token(TokenKind.TEXT, "[b=[x", None, 0)]

    def test_tag_inside_unclosed_attribute_is_found(self) -> None:
        """Find the tag after an opening tag whose attribute never closes."""
        assert _tokenize("[b=a[x]") == [
            Token(TokenKind.TEXT, "[b=a", None, 0),
            Token(TokenKind.OPEN, "x", None, 4),
        ]

    def test_second_opening_tag_finds_its_own_end(self) -> None:
        """Let a tag inside an unclosed attribute close at the first ``]``."""
        assert _tokenize("[b=[b=]") == [
            Token(TokenKind.TEXT, "[b=", None, 0),
            Token(TokenKind.OPEN, "b", "", 3),
        ]


def _unterminated_attribute(n: int) -> str:
    """Build an opening tag whose attribute never ends."""
    return "[b=" + "a" * n


def _unclosed_openers(n: int) -> str:
    """Build ``n`` opening tags that never close."""
    return "[b=" * n


def _unclosed_openers_then_bracket(n: int) -> str:
    """Build ``n`` opening tags, then a single ``]``."""
    return "[b=" * n + "]"


def _unclosed_openers_with_brackets(n: int) -> str:
    """Build ``n`` opening tags that each hold an open ``[``."""
    return "[b=[" * n


def _unclosed_openers_with_pairs(n: int) -> str:
    """Build ``n`` opening tags that each hold a ``[]`` pair."""
    return "[b=[]" * n


def _unclosed_openers_then_long_text(n: int) -> str:
    """Build ``n`` opening tags that never close, then ``100 * n`` characters."""
    return "[b=[" * n + "a" * (100 * n)


class TestTokenizerStaysLinear:
    """Keep the time to tokenize crafted input in line with its length."""

    @pytest.mark.parametrize(
        ("build", "small", "large"),
        [
            pytest.param(_unterminated_attribute, 16, 24, id="exponential"),
            pytest.param(_unclosed_openers, 25_000, 200_000, id="unclosed-openers"),
            pytest.param(
                _unclosed_openers_then_bracket,
                25_000,
                200_000,
                id="one-closing-bracket",
            ),
            pytest.param(
                _unclosed_openers_with_brackets, 25_000, 200_000, id="open-brackets"
            ),
            pytest.param(
                _unclosed_openers_with_pairs, 25_000, 200_000, id="bracket-pairs"
            ),
            pytest.param(
                _unclosed_openers_then_long_text,
                1_000,
                8_000,
                id="openers-and-long-text",
            ),
        ],
    )
    def test_time_grows_linearly(
        self, build: Callable[[int], str], small: int, large: int
    ) -> None:
        """Take about as many times as long as the input is longer, not its square."""
        assert_scales_linearly(build, _tokenize, small=small, large=large)


class TestParseSimple:
    """Parse simple cases."""

    def test_bold_text(self) -> None:
        """Parse ``[b]hello[/b]`` into a TagNode wrapping a TextNode."""
        result = parse("[b]hello[/b]")
        assert result == (TagNode("b", None, (TextNode("hello", 3),), position=0),)

    def test_plain_text_no_tags(self) -> None:
        """Produce a single TextNode from plain text with no tags."""
        result = parse("hello world")
        assert result == (TextNode("hello world", 0),)

    def test_empty_string(self) -> None:
        """Return empty tuple from empty string."""
        assert parse("") == ()

    def test_empty_tag(self) -> None:
        """Parse ``[b][/b]`` into TagNode with empty children."""
        result = parse("[b][/b]")
        assert result == (TagNode("b", None, (), position=0),)


class TestParseAttributes:
    """Parse tags with attributes."""

    def test_url_attribute(self) -> None:
        """Capture URL attribute correctly."""
        result = parse("[url=https://example.com]link[/url]")
        assert result == (
            TagNode(
                "url",
                "https://example.com",
                (TextNode("link", 25),),
                position=0,
            ),
        )

    def test_color_attribute(self) -> None:
        """Capture color attribute."""
        result = parse("[color=red]text[/color]")
        assert result == (TagNode("color", "red", (TextNode("text", 11),), position=0),)

    def test_size_attribute(self) -> None:
        """Capture numeric attribute as string."""
        result = parse("[size=3]text[/size]")
        assert result == (TagNode("size", "3", (TextNode("text", 8),), position=0),)

    def test_attribute_with_spaces(self) -> None:
        """Preserve spaces in attribute value."""
        result = parse("[tag=value with spaces]text[/tag]")
        assert result == (
            TagNode(
                "tag",
                "value with spaces",
                (TextNode("text", 23),),
                position=0,
            ),
        )


class TestParseSpaceSeparatedAttrs:
    """Parse tags with space-separated key=value attributes."""

    def test_img_with_space_attrs(self) -> None:
        """Parse ``[img width="100"]url[/img]`` into TagNode with raw attr."""
        result = parse('[img width="100"]https://example.com[/img]')
        assert result == (
            TagNode(
                "img",
                'width="100"',
                (TextNode("https://example.com", 17),),
                position=0,
            ),
        )

    def test_multiple_space_attrs(self) -> None:
        """Capture all space-separated attrs as single raw attr string."""
        result = parse('[img width="100" height="50"]url[/img]')
        assert result == (
            TagNode(
                "img",
                'width="100" height="50"',
                (TextNode("url", 29),),
                position=0,
            ),
        )

    def test_bbcode_org_full_img(self) -> None:
        """Parse the bbcode.org complex img example."""
        bbcode = (
            '[img width="100" height="50" alt="Lubeck city gate"]'
            "https://www.bbcode.org/images/lubeck_small.jpg[/img]"
        )
        result = parse(bbcode)
        assert result == (
            TagNode(
                "img",
                'width="100" height="50" alt="Lubeck city gate"',
                (TextNode("https://www.bbcode.org/images/lubeck_small.jpg", 52),),
                position=0,
            ),
        )

    def test_newlines_in_quoted_attr(self) -> None:
        """Preserve newlines inside quoted attribute values."""
        bbcode = '[img alt="line1\nline2"]url[/img]'
        result = parse(bbcode)
        assert result == (
            TagNode(
                "img",
                'alt="line1\nline2"',
                (TextNode("url", 23),),
                position=0,
            ),
        )

    def test_space_attrs_case_insensitive(self) -> None:
        """Match uppercase tag with space attrs case-insensitively."""
        result = parse('[ATTACH type="full"]123[/ATTACH]')
        assert result == (
            TagNode(
                "attach",
                'type="full"',
                (TextNode("123", 20),),
                position=0,
            ),
        )


class TestParseSelfClosing:
    """Parse self-closing tags."""

    def test_hr_self_closing(self) -> None:
        """Produce self-closing TagNode from ``[hr]`` with self_closing_tags."""
        result = parse("[hr]", self_closing_tags={"hr"})
        assert result == (TagNode("hr", None, (), self_closing=True, position=0),)

    def test_star_self_closing(self) -> None:
        """Produce self-closing node and text from ``[*]item``."""
        result = parse("[*]item", self_closing_tags={"*"})
        assert result == (
            TagNode("*", None, (), self_closing=True, position=0),
            TextNode("item", 3),
        )

    def test_not_in_self_closing_set(self) -> None:
        """Treat ``[hr]`` without self_closing_tags as normal open tag."""
        result = parse("[hr]")
        # Auto-closed at EOF
        assert result == (TagNode("hr", None, (), position=0),)

    def test_self_closing_tags_normalized_to_lowercase(self) -> None:
        """Accept uppercase names in ``self_closing_tags`` set."""
        result = parse("[hr]", self_closing_tags={"HR"})
        assert result == (TagNode("hr", None, (), self_closing=True, position=0),)


class TestParseNesting:
    """Parse nested tags."""

    def test_simple_nesting(self) -> None:
        """Parse ``[b][i]hello[/i][/b]`` into nested TagNodes."""
        result = parse("[b][i]hello[/i][/b]")
        inner = TagNode("i", None, (TextNode("hello", 6),), position=3)
        outer = TagNode("b", None, (inner,), position=0)
        assert result == (outer,)

    def test_mixed_text_and_nested(self) -> None:
        """Parse nested tag with surrounding text."""
        result = parse("[b]before[i]hello[/i]after[/b]")
        inner = TagNode("i", None, (TextNode("hello", 12),), position=9)
        outer = TagNode(
            "b",
            None,
            (TextNode("before", 3), inner, TextNode("after", 21)),
            position=0,
        )
        assert result == (outer,)

    def test_three_levels_deep(self) -> None:
        """Parse three levels of nesting."""
        result = parse("[b][i][u]text[/u][/i][/b]")
        u_node = TagNode("u", None, (TextNode("text", 9),), position=6)
        i_node = TagNode("i", None, (u_node,), position=3)
        b_node = TagNode("b", None, (i_node,), position=0)
        assert result == (b_node,)


class TestRecoveryUnclosed:
    """Recover from unclosed tags."""

    def test_unclosed_at_eof(self) -> None:
        """Auto-close unclosed tag at EOF."""
        result = parse("[b]text")
        assert result == (TagNode("b", None, (TextNode("text", 3),), position=0),)

    def test_two_unclosed(self) -> None:
        """Nest two unclosed tags with inner inside outer."""
        result = parse("[b][i]text")
        inner = TagNode("i", None, (TextNode("text", 6),), position=3)
        outer = TagNode("b", None, (inner,), position=0)
        assert result == (outer,)

    def test_unclosed_with_text_before(self) -> None:
        """Recover from unclosed tag with text and another unclosed tag."""
        result = parse("[b]text[i]more")
        inner = TagNode("i", None, (TextNode("more", 10),), position=7)
        outer = TagNode("b", None, (TextNode("text", 3), inner), position=0)
        assert result == (outer,)


class TestRecoveryMismatched:
    """Recover from mismatched nesting."""

    def test_misnested_close(self) -> None:
        """Auto-close ``[i]`` and orphan ``[/i]`` in ``[b][i]text[/b][/i]``."""
        result = parse("[b][i]text[/b][/i]")
        # [i] is auto-closed when [/b] is encountered
        inner = TagNode("i", None, (TextNode("text", 6),), position=3)
        outer = TagNode("b", None, (inner,), position=0)
        # [/i] is orphaned → plain text
        assert result == (outer, TextNode("[/i]", 14))

    def test_misnested_close_reopens_the_inner_tag_on_request(self) -> None:
        """Open ``[i]`` again after ``[/b]``, so the late ``[/i]`` is not an orphan."""
        result = parse("[b][i]one[/b]two[/i]", repair=Repair.REOPEN)
        first = TagNode(
            "b",
            None,
            (TagNode("i", None, (TextNode("one", 6),), position=3),),
            position=0,
        )
        second = TagNode("i", None, (TextNode("two", 13),), position=9)
        assert result == (first, second)

    def test_reopened_empty_tag_is_not_reported_as_unclosed(self) -> None:
        """Report no unclosed tag for a reopened tag that is dropped as empty."""
        issues: list[RecoveryInfo] = []
        parse("[b][i]x[/b]", on_recovery=issues.append, repair=Repair.REOPEN)
        assert [issue.message for issue in issues] == [
            "Auto-closed due to nesting mismatch"
        ]

    def test_deep_misnested(self) -> None:
        """Auto-close ``[u]`` and ``[i]`` in ``[b][i][u]text[/b]``."""
        result = parse("[b][i][u]text[/b]")
        u_node = TagNode("u", None, (TextNode("text", 9),), position=6)
        i_node = TagNode("i", None, (u_node,), position=3)
        b_node = TagNode("b", None, (i_node,), position=0)
        assert result == (b_node,)


class TestRecoveryOrphanClose:
    """Recover from orphan close tags."""

    def test_orphan_close_at_start(self) -> None:
        """Treat orphan ``[/b]`` at start as plain text."""
        result = parse("[/b]text")
        assert result == (TextNode("[/b]", 0), TextNode("text", 4))

    def test_orphan_close_at_end(self) -> None:
        """Treat orphan ``[/b]`` at end as plain text."""
        result = parse("text[/b]")
        assert result == (TextNode("text", 0), TextNode("[/b]", 4))

    def test_orphan_close_preserves_case(self) -> None:
        """Preserve original casing in orphan close tag text."""
        result = parse("[/B]text")
        assert result == (TextNode("[/B]", 0), TextNode("text", 4))

    def test_close_after_the_tag_closed_is_text(self) -> None:
        """Treat a second ``[/b]`` as plain text once ``[b]`` has closed."""
        result = parse("[b]x[/b][/b]")
        assert result == (
            TagNode("b", None, (TextNode("x", 3),), position=0),
            TextNode("[/b]", 8),
        )

    def test_close_of_a_tag_that_is_not_open_is_text(self) -> None:
        """Treat ``[/b]`` as plain text inside ``[i]``, where no ``[b]`` is open."""
        result = parse("[i]x[/b]y[/i]")
        assert result == (
            TagNode(
                "i",
                None,
                (TextNode("x", 3), TextNode("[/b]", 4), TextNode("y", 8)),
                position=0,
            ),
        )


class TestRecoveryMalformed:
    """Recover from malformed input."""

    def test_bare_bracket_at_end(self) -> None:
        """Treat bare ``[`` at end of input as plain text."""
        result = parse("[")
        assert result == (TextNode("[", 0),)

    def test_space_in_tag_name(self) -> None:
        """Treat ``[ b]`` as plain text."""
        result = parse("[ b]")
        assert result == (TextNode("[ b]", 0),)

    def test_empty_brackets(self) -> None:
        """Treat ``[]`` as plain text."""
        result = parse("[]")
        assert result == (TextNode("[]", 0),)

    def test_equals_no_name(self) -> None:
        """Treat ``[=value]`` as plain text."""
        result = parse("[=value]")
        assert result == (TextNode("[=value]", 0),)

    def test_close_no_name(self) -> None:
        """Treat ``[/]`` as plain text."""
        result = parse("[/]")
        assert result == (TextNode("[/]", 0),)


class TestCaseInsensitivity:
    """Match tags case-insensitively."""

    def test_upper_open_lower_close(self) -> None:
        """Match ``[B]hello[/b]`` and store name as lowercase."""
        result = parse("[B]hello[/b]")
        assert result == (TagNode("b", None, (TextNode("hello", 3),), position=0),)

    def test_upper_with_attribute(self) -> None:
        """Match ``[URL=...]text[/url]`` case-insensitively."""
        result = parse("[URL=http://x.com]text[/url]")
        assert result == (
            TagNode(
                "url",
                "http://x.com",
                (TextNode("text", 18),),
                position=0,
            ),
        )

    def test_both_upper(self) -> None:
        """Match ``[B]hello[/B]`` with both tags uppercase."""
        result = parse("[B]hello[/B]")
        assert result == (TagNode("b", None, (TextNode("hello", 3),), position=0),)


class TestEdgeCases:
    """Handle edge cases and tricky inputs."""

    def test_double_opening_bracket(self) -> None:
        """Treat leading ``[`` as text and ``]`` as child of auto-closed ``[b]``."""
        result = parse("[[b]]")
        # [b] is unclosed, so ']' becomes its child before auto-close at EOF
        assert result == (
            TextNode("[", 0),
            TagNode("b", None, (TextNode("]", 4),), position=1),
        )

    def test_brackets_in_attribute_balanced(self) -> None:
        """Capture balanced brackets in attribute value."""
        tokens = _tokenize("[url=https://example.com/path?a[0]=1]link[/url]")
        assert tokens[0] == Token(
            TokenKind.OPEN, "url", "https://example.com/path?a[0]=1", 0
        )

    def test_brackets_in_hide_attribute(self) -> None:
        """Capture balanced brackets in hide tag attribute."""
        tokens = _tokenize("[hide=release[]]content[/hide]")
        assert tokens[0] == Token(TokenKind.OPEN, "hide", "release[]", 0)

    def test_attribute_with_brackets(self) -> None:
        """Capture attribute value up to ``]``."""
        result = parse("[url=https://example.com/path?a=1]link[/url]")
        assert result == (
            TagNode(
                "url",
                "https://example.com/path?a=1",
                (TextNode("link", 34),),
                position=0,
            ),
        )

    def test_multiple_top_level_elements(self) -> None:
        """Parse multiple top-level elements."""
        result = parse("[b]a[/b] text [i]b[/i]")
        assert result == (
            TagNode("b", None, (TextNode("a", 3),), position=0),
            TextNode(" text ", 8),
            TagNode("i", None, (TextNode("b", 17),), position=14),
        )

    def test_adjacent_tags(self) -> None:
        """Parse adjacent tags with no space between them."""
        result = parse("[b]a[/b][i]b[/i]")
        assert result == (
            TagNode("b", None, (TextNode("a", 3),), position=0),
            TagNode("i", None, (TextNode("b", 11),), position=8),
        )

    def test_newlines_in_content(self) -> None:
        """Preserve newlines in tag content."""
        result = parse("[quote]line1\nline2[/quote]")
        assert result == (
            TagNode(
                "quote",
                None,
                (TextNode("line1\nline2", 7),),
                position=0,
            ),
        )


class TestTokenizerRawTags:
    """Tokenize raw tags without parsing inner content."""

    def test_raw_tag_content_as_text(self) -> None:
        """Treat content inside raw tag as single TEXT token."""
        tokens = _tokenize("[code][b]text[/b][/code]", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "code", None, 0),
            Token(TokenKind.TEXT, "[b]text[/b]", None, 6),
            Token(TokenKind.CLOSE, "code", None, 17),
        ]

    def test_raw_tag_empty_content(self) -> None:
        """Handle empty raw tag content."""
        tokens = _tokenize("[code][/code]", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "code", None, 0),
            Token(TokenKind.CLOSE, "code", None, 6),
        ]

    def test_raw_tag_with_attr(self) -> None:
        """Preserve attribute on raw open tag."""
        tokens = _tokenize("[code=python]x = 1[/code]", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "code", "python", 0),
            Token(TokenKind.TEXT, "x = 1", None, 13),
            Token(TokenKind.CLOSE, "code", None, 18),
        ]

    def test_raw_tag_case_insensitive_close(self) -> None:
        """Find close tag case-insensitively."""
        tokens = _tokenize("[code]text[/CODE]", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "code", None, 0),
            Token(TokenKind.TEXT, "text", None, 6),
            Token(TokenKind.CLOSE, "code", None, 10),
        ]

    def test_raw_tag_no_close_runs_to_the_end(self) -> None:
        """Keep the rest of the text raw when no close tag is found."""
        tokens = _tokenize("[code][b]x[i]", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "code", None, 0),
            Token(TokenKind.TEXT, "[b]x[i]", None, 6),
        ]

    def test_raw_tag_no_close_without_content(self) -> None:
        """Emit only the opening tag when nothing follows it."""
        assert _tokenize("[code]", raw_tags={"code"}) == [
            Token(TokenKind.OPEN, "code", None, 0)
        ]

    def test_raw_tag_no_close_hides_later_tags(self) -> None:
        """Leave a later tag, even a closing one, inside the unclosed raw tag."""
        tokens = _tokenize("[code]a[b]c[/b]d[/i]", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "code", None, 0),
            Token(TokenKind.TEXT, "a[b]c[/b]d[/i]", None, 6),
        ]

    def test_raw_tag_no_close_ends_at_an_enclosing_close(self) -> None:
        """End unclosed raw content at the closing tag of a tag open around it."""
        tokens = _tokenize("[quote][code]x[b][/quote]y", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "quote", None, 0),
            Token(TokenKind.OPEN, "code", None, 7),
            Token(TokenKind.TEXT, "x[b]", None, 13),
            Token(TokenKind.CLOSE, "quote", None, 17),
            Token(TokenKind.TEXT, "y", None, 25),
        ]

    def test_enclosing_close_is_found_behind_a_tag_shaped_match(self) -> None:
        """Tokenize the enclosing close that a bracketed attribute runs across."""
        tokens = _tokenize("[quote][code]a[b [/quote] x] after", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "quote", None, 0),
            Token(TokenKind.OPEN, "code", None, 7),
            Token(TokenKind.TEXT, "a[b ", None, 13),
            Token(TokenKind.CLOSE, "quote", None, 17),
            Token(TokenKind.TEXT, " x] after", None, 25),
        ]

    def test_raw_tag_no_close_ends_at_the_close_of_a_reopened_tag(self) -> None:
        """Count a tag the parser opens again as open, within the reopening budget."""
        source = "[b][i]a[/b][code]x[/i]y"
        reopened = _tokenize(source, raw_tags={"code"}, reopen_budget=100)
        assert reopened[-3:] == [
            Token(TokenKind.TEXT, "x", None, 17),
            Token(TokenKind.CLOSE, "i", None, 18),
            Token(TokenKind.TEXT, "y", None, 22),
        ]
        shut = _tokenize(source, raw_tags={"code"})
        assert shut[-1] == Token(TokenKind.TEXT, "x[/i]y", None, 17)

    def test_raw_tag_no_close_ignores_a_tag_the_budget_cannot_reopen(self) -> None:
        """Treat a tag as shut when the budget is too small to open it again."""
        tokens = _tokenize(
            "[b][i]a[/b][code]x[/i]y", raw_tags={"code"}, reopen_budget=1
        )
        assert tokens[-1] == Token(TokenKind.TEXT, "x[/i]y", None, 17)

    def test_raw_tag_no_close_ignores_the_close_of_a_shut_tag(self) -> None:
        """Keep a closing tag raw when its tag was already closed."""
        tokens = _tokenize("[b]a[/b][code][/b]x", raw_tags={"code"})
        assert tokens[-2:] == [
            Token(TokenKind.OPEN, "code", None, 8),
            Token(TokenKind.TEXT, "[/b]x", None, 14),
        ]

    def test_closing_tag_is_searched_for_once_per_missing_tag(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Search the text for a missing closing tag once, however many raw tags."""
        searches: list[int] = []
        search = bbcodex.parser._find_raw_close

        def counting(text: str, name: str, start: int) -> int:
            searches.append(start)
            return search(text, name, start)

        monkeypatch.setattr(bbcodex.parser, "_find_raw_close", counting)
        tokens = _tokenize("[quote][code]x[/quote]" * 50, raw_tags={"code"})
        assert len(searches) == 1
        assert sum(token.kind is TokenKind.OPEN for token in tokens) == 100

    def test_self_closing_raw_tag_has_no_raw_content(self) -> None:
        """Skip raw scanning for a tag that is also self-closing."""
        tokens = _tokenize("[br]a[b]", raw_tags={"br"}, self_closing_tags={"br"})
        assert tokens == [
            Token(TokenKind.OPEN, "br", None, 0),
            Token(TokenKind.TEXT, "a", None, 4),
            Token(TokenKind.OPEN, "b", None, 5),
        ]

    def test_raw_tag_preserves_brackets(self) -> None:
        """Preserve bracket-containing text like [MP3 / 320]."""
        tokens = _tokenize("[php][MP3 / 320][/php]", raw_tags={"php"})
        assert tokens == [
            Token(TokenKind.OPEN, "php", None, 0),
            Token(TokenKind.TEXT, "[MP3 / 320]", None, 5),
            Token(TokenKind.CLOSE, "php", None, 16),
        ]

    def test_raw_tag_does_not_nest(self) -> None:
        """First close tag ends raw block (no nesting)."""
        tokens = _tokenize("[code][code]inner[/code]outer[/code]", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "code", None, 0),
            Token(TokenKind.TEXT, "[code]inner", None, 6),
            Token(TokenKind.CLOSE, "code", None, 17),
            Token(TokenKind.TEXT, "outer", None, 24),
            Token(TokenKind.CLOSE, "code", None, 29),
        ]

    def test_text_before_raw_tag(self) -> None:
        """Preserve text before raw tag."""
        tokens = _tokenize("before[code]x[/code]", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.TEXT, "before", None, 0),
            Token(TokenKind.OPEN, "code", None, 6),
            Token(TokenKind.TEXT, "x", None, 12),
            Token(TokenKind.CLOSE, "code", None, 13),
        ]

    def test_text_after_raw_tag(self) -> None:
        """Preserve text after raw tag."""
        tokens = _tokenize("[code]x[/code]after", raw_tags={"code"})
        assert tokens == [
            Token(TokenKind.OPEN, "code", None, 0),
            Token(TokenKind.TEXT, "x", None, 6),
            Token(TokenKind.CLOSE, "code", None, 7),
            Token(TokenKind.TEXT, "after", None, 14),
        ]

    def test_none_raw_tags_default(self) -> None:
        """Behave normally when raw_tags is None."""
        tokens_default = _tokenize("[code][b]x[/b][/code]")
        tokens_none = _tokenize("[code][b]x[/b][/code]", raw_tags=None)
        assert tokens_default == tokens_none


class TestParseRawTags:
    """Parse raw tags into TagNode with literal TextNode children."""

    def test_raw_tag_single_text_child(self) -> None:
        """Parse [code][b]x[/b][/code] with raw code into TagNode with text child."""
        result = parse("[code][b]x[/b][/code]", raw_tags={"code"})
        assert result == (
            TagNode("code", None, (TextNode("[b]x[/b]", 6),), position=0),
        )

    def test_raw_tag_brackets_preserved(self) -> None:
        """Preserve [MP3 / 320] inside raw [php] tag."""
        result = parse("[php][MP3 / 320][/php]", raw_tags={"php"})
        assert result == (
            TagNode("php", None, (TextNode("[MP3 / 320]", 5),), position=0),
        )


def _depth(nodes: tuple[Node, ...]) -> int:
    """Return how many tag levels deep the first branch of ``nodes`` goes.

    :param nodes: Parsed nodes.
    :returns: The number of nested tag levels along the first tag child.
    """
    depth = 0
    current = nodes
    while True:
        tags = [node for node in current if isinstance(node, TagNode)]
        if not tags:
            return depth
        depth += 1
        current = tags[0].children


class TestRawContentSpans:
    """Find the raw content that ``parse`` keeps literal, as source offsets."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("a[code]x[/code]b", [(7, 8)], id="closed"),
            pytest.param("[CODE=py]x[/Code]", [(9, 10)], id="case-and-attribute"),
            pytest.param("[code][/code]", [], id="empty"),
            pytest.param("[code][code]x[/code][/code]", [(6, 13)], id="opener-inside"),
            pytest.param("[code]x[/code][pre]y[/pre]", [(6, 7), (19, 20)], id="two"),
            pytest.param("[code]x", [(6, 7)], id="unclosed"),
            pytest.param("[quote][code]x[/quote]y", [(13, 14)], id="enclosing-close"),
            pytest.param("[url=[code]]x[/code]", [], id="opener-in-attribute"),
            pytest.param("[code=a [b]]x[/code]", [(12, 13)], id="bracket-in-attribute"),
            pytest.param("[code=x", [], id="attribute-never-ends"),
            pytest.param("[b]x[/b]", [], id="no-raw-tag"),
        ],
    )
    def test_spans(self, source: str, expected: list[tuple[int, int]]) -> None:
        """Return the spans that the tokenizer emits as raw content.

        The unclosed and bracketed cases take the path that tokenizes the
        whole text; the others search for the raw tags alone.
        """
        assert raw_content_spans(source, {"code", "pre"}) == expected

    def test_self_closing_tag_is_not_open_around_raw_tag(self) -> None:
        """Run an unclosed raw tag past the closing tag of a self-closing tag."""
        assert raw_content_spans("[hr][code][/hr]x", {"code"}, {"hr"}) == [(10, 16)]


class TestNestingCap:
    """Keep opening tags past ``MAX_NESTING_DEPTH`` as text."""

    def test_at_cap_builds_every_level(self) -> None:
        """Build tags for every level up to the cap."""
        n = MAX_NESTING_DEPTH
        assert _depth(parse("[b]" * n + "x" + "[/b]" * n)) == n

    def test_past_cap_keeps_source_text(self) -> None:
        """Keep the excess opening and closing tags as their source text."""
        n = MAX_NESTING_DEPTH
        nodes = parse("[b]" * n + "[B=Big]x[/B]" + "[/b]" * n)
        assert _depth(nodes) == n
        innermost = nodes[0]
        for _ in range(n - 1):
            assert isinstance(innermost, TagNode)
            innermost = innermost.children[0]
        assert isinstance(innermost, TagNode)
        texts = [
            child.text for child in innermost.children if isinstance(child, TextNode)
        ]
        assert texts == ["[B=Big]", "x", "[/B]"]

    def test_recovery_reported_once_per_crossing(self) -> None:
        """Report the cap once each time nesting crosses it."""
        n = MAX_NESTING_DEPTH
        events: list[RecoveryInfo] = []
        deep = "[b]" * (n + 2) + "x" + "[/b]" * (n + 2)
        parse(deep + deep, on_recovery=events.append)
        assert [event.position for event in events] == [n * 3, len(deep) + n * 3]

    def test_recovery_not_repeated_for_siblings(self) -> None:
        """Report the cap once while the nesting stays at the cap."""
        n = MAX_NESTING_DEPTH
        events: list[RecoveryInfo] = []
        parse("[b]" * n + "[i][/i]" * 50 + "[/b]" * n, on_recovery=events.append)
        assert len(events) == 1

    def test_close_text_tags_closes_unclosed_overflow(self) -> None:
        """Add text closing tags for unclosed tags past the cap."""
        n = MAX_NESTING_DEPTH
        source = "[b]" * n + "[i][u]x"
        nodes = parse(source, repair=Repair.CLOSE_TEXT)
        innermost = nodes[0]
        for _ in range(n - 1):
            assert isinstance(innermost, TagNode)
            innermost = innermost.children[0]
        assert isinstance(innermost, TagNode)
        texts = [
            child.text for child in innermost.children if isinstance(child, TextNode)
        ]
        assert texts == ["[i]", "[u]", "x", "[/u]", "[/i]"]

    def test_overflow_close_after_stack_empties(self) -> None:
        """Treat a closing tag as an orphan once its text opening tag is closed over."""
        n = MAX_NESTING_DEPTH
        events: list[RecoveryInfo] = []
        source = "[b]" * n + "[i]" + "[/b]" * n + "[/i]"
        nodes = parse(source, on_recovery=events.append)
        assert nodes[-1] == TextNode("[/i]", len(source) - len("[/i]"))
        assert [event.message for event in events][-1] == "Orphan closing tag"

    def test_close_drops_text_tags_opened_inside(self) -> None:
        """Drop text tags opened inside a text tag when it closes."""
        n = MAX_NESTING_DEPTH
        source = "[b]" * n + "[i][u]x[/i][/u]" + "[/b]" * n
        events: list[RecoveryInfo] = []
        nodes = parse(source, on_recovery=events.append)
        assert _depth(nodes) == n
        assert [event.message for event in events][-1] == "Orphan closing tag"


class TestKnownTags:
    """Keep every tag that is not a known tag as text, exactly as written."""

    def test_known_tag_names_match_in_any_case(self) -> None:
        """Compare known names in lowercase, as the tokenizer lowercases tags."""
        nodes = parse("[b]x[/b]", known_tags={"B"})
        assert nodes == (TagNode("b", None, (TextNode("x", 3),), position=0),)

    def test_unknown_tags_are_text(self) -> None:
        """Leave an unknown opening and closing tag out of the tree."""
        nodes = parse("[Foo=1]x[/FOO] [b]y[/b]", known_tags={"b"})
        assert nodes == (
            TextNode("[Foo=1]", 0),
            TextNode("x", 7),
            TextNode("[/FOO]", 8),
            TextNode(" ", 14),
            TagNode("b", None, (TextNode("y", 18),), position=15),
        )

    def test_unknown_tags_are_not_reported(self) -> None:
        """Report no recovery for an unknown tag that is never closed."""
        issues: list[RecoveryInfo] = []
        parse("[foo]x", on_recovery=issues.append, known_tags={"b"})
        assert issues == []

    def test_every_tag_is_known_by_default(self) -> None:
        """Parse any tag when no set of known tags is given."""
        assert parse("[foo]x[/foo]") == (TagNode("foo", None, (TextNode("x", 5),)),)


class TestTrailingWhitespace:
    """Keep the whitespace that ends the text out of the open tags."""

    def test_trailing_whitespace_follows_the_closed_tags(self) -> None:
        """Close the open tags before the whitespace, which stays at the root."""
        nodes = parse("[b]x \n")
        assert nodes == (
            TagNode("b", None, (TextNode("x", 3),)),
            TextNode(" \n", 4),
        )

    def test_whitespace_only_text(self) -> None:
        """Parse text made of whitespace as one text node."""
        assert parse(" \n") == (TextNode(" \n", 0),)
