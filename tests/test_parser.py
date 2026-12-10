"""Test BBCode tokenizer and parser."""

import re
from collections.abc import Callable
from typing import Any

import pytest

import bbcodex.parser
from bbcodex.ast import Node, TagNode, TextNode
from bbcodex.parser import (
    _split_trailing_whitespace,
    _tokenize,
    Delimiters,
    ItemRule,
    MAX_NESTING_DEPTH,
    parse,
    raw_content_spans,
    raw_contents,
    RawContent,
    RecoveryInfo,
    Repair,
    TagEnds,
    Token,
    TokenKind,
)
from tests.conftest import assert_cost_independent_of_depth, assert_scales_linearly


class TestTokenizer:
    """Tokenize BBCode into text, opening and closing tags."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("", [], id="empty"),
            pytest.param(
                "hello world",
                [Token(TokenKind.TEXT, "hello world", None, 0)],
                id="plain-text",
            ),
            pytest.param("[b]", [Token(TokenKind.OPEN, "b", None, 0)], id="open"),
            pytest.param(
                "[url=https://example.com]",
                [Token(TokenKind.OPEN, "url", "https://example.com", 0)],
                id="open-with-attribute",
            ),
            pytest.param("[*]", [Token(TokenKind.OPEN, "*", None, 0)], id="star"),
            pytest.param("[#]", [Token(TokenKind.OPEN, "#", None, 0)], id="hash"),
            pytest.param(
                "[B]", [Token(TokenKind.OPEN, "b", None, 0)], id="name-lowercased"
            ),
            pytest.param(
                '[img width="100"]',
                [Token(TokenKind.OPEN, "img", 'width="100"', 0, spaced=True)],
                id="space-attribute",
            ),
            pytest.param(
                '[img width="100" height="50"]',
                [
                    Token(
                        TokenKind.OPEN, "img", 'width="100" height="50"', 0, spaced=True
                    )
                ],
                id="space-attributes-stay-one-string",
            ),
            pytest.param(
                '[ATTACH type="full" alt="desc"]',
                [
                    Token(
                        TokenKind.OPEN,
                        "attach",
                        'type="full" alt="desc"',
                        0,
                        spaced=True,
                    )
                ],
                id="xenforo-attach",
            ),
            pytest.param(
                '[IMG size="192x192"]',
                [Token(TokenKind.OPEN, "img", 'size="192x192"', 0, spaced=True)],
                id="xenforo-image-size",
            ),
            pytest.param(
                '[img alt="line1\nline2"]',
                [Token(TokenKind.OPEN, "img", 'alt="line1\nline2"', 0, spaced=True)],
                id="newline-in-quoted-value",
            ),
            pytest.param(
                '[style size="10px"]',
                [Token(TokenKind.OPEN, "style", 'size="10px"', 0, spaced=True)],
                id="bbcode-org-style",
            ),
            pytest.param(
                '[img width="100"]https://example.com/img.jpg[/img]',
                [
                    Token(TokenKind.OPEN, "img", 'width="100"', 0, spaced=True),
                    Token(TokenKind.TEXT, "https://example.com/img.jpg", None, 17),
                    Token(TokenKind.CLOSE, "img", None, 44),
                ],
                id="space-attribute-with-content-and-close",
            ),
            pytest.param("[/b]", [Token(TokenKind.CLOSE, "b", None, 0)], id="close"),
            pytest.param(
                "[/b=foo]",
                [Token(TokenKind.LITERAL, "[/b=foo]", None, 0)],
                id="close-with-attribute-is-text",
            ),
            pytest.param(
                "[/tag extra]",
                [Token(TokenKind.TEXT, "[/tag extra]", None, 0)],
                id="close-with-space-attribute-is-text",
            ),
            pytest.param(
                "[/tag a=b]",
                [Token(TokenKind.LITERAL, "[/tag a=b]", None, 0)],
                id="close-with-named-pair-is-text",
            ),
            pytest.param(
                "[font_size=24]x[/FONT_SIZE]",
                [
                    Token(TokenKind.OPEN, "font_size", "24", 0),
                    Token(TokenKind.TEXT, "x", None, 14),
                    Token(TokenKind.CLOSE, "font_size", None, 15),
                ],
                id="underscore-in-name",
            ),
            pytest.param(
                "[theme_item_ a=b]",
                [Token(TokenKind.OPEN, "theme_item_", "a=b", 0, spaced=True)],
                id="underscore-at-the-end-of-a-name",
            ),
            pytest.param(
                "[_x] [__]",
                [Token(TokenKind.TEXT, "[_x] [__]", None, 0)],
                id="underscore-first-is-text",
            ),
            pytest.param(
                "[MP3 / 320]",
                [Token(TokenKind.TEXT, "[MP3 / 320]", None, 0)],
                id="space-without-named-pair-is-text",
            ),
            pytest.param(
                "[FLAC / Lossless / Log (100%)] x",
                [Token(TokenKind.TEXT, "[FLAC / Lossless / Log (100%)] x", None, 0)],
                id="release-label-is-text",
            ),
            pytest.param(
                "[url https://e.com/?a=b]",
                [Token(TokenKind.TEXT, "[url https://e.com/?a=b]", None, 0)],
                id="equals-not-after-a-space-is-not-a-pair",
            ),
            pytest.param(
                "[img x alt=y]",
                [Token(TokenKind.OPEN, "img", "x alt=y", 0, spaced=True)],
                id="positional-value-with-a-named-pair",
            ),
            pytest.param(
                '[MP3 "x y=z"] after',
                [Token(TokenKind.TEXT, '[MP3 "x y=z"] after', None, 0)],
                id="pair-inside-double-quotes-is-not-a-pair",
            ),
            pytest.param(
                "[MP3 'x y=z'] after",
                [Token(TokenKind.TEXT, "[MP3 'x y=z'] after", None, 0)],
                id="pair-inside-single-quotes-is-not-a-pair",
            ),
            pytest.param(
                '[img "a b" alt=y]',
                [Token(TokenKind.OPEN, "img", '"a b" alt=y', 0, spaced=True)],
                id="quoted-positional-value-with-a-named-pair",
            ),
            pytest.param(
                '[x "a [b c=d] e"]',
                [
                    Token(TokenKind.TEXT, '[x "a ', None, 0),
                    Token(TokenKind.OPEN, "b", "c=d", 6, spaced=True),
                    Token(TokenKind.TEXT, ' e"]', None, 13),
                ],
                id="tag-inside-a-rejected-quoted-value",
            ),
            pytest.param(
                "hello [b]world[/b]!",
                [
                    Token(TokenKind.TEXT, "hello ", None, 0),
                    Token(TokenKind.OPEN, "b", None, 6),
                    Token(TokenKind.TEXT, "world", None, 9),
                    Token(TokenKind.CLOSE, "b", None, 14),
                    Token(TokenKind.TEXT, "!", None, 18),
                ],
                id="text-and-tags",
            ),
            pytest.param(
                "hello[",
                [Token(TokenKind.TEXT, "hello[", None, 0)],
                id="bare-bracket-at-end",
            ),
            pytest.param(
                "[ b]",
                [Token(TokenKind.TEXT, "[ b]", None, 0)],
                id="space-in-name",
            ),
            pytest.param(
                "[]", [Token(TokenKind.TEXT, "[]", None, 0)], id="empty-brackets"
            ),
            pytest.param(
                "[=value]",
                [Token(TokenKind.TEXT, "[=value]", None, 0)],
                id="equals-without-name",
            ),
            pytest.param(
                "[/]",
                [Token(TokenKind.TEXT, "[/]", None, 0)],
                id="close-without-name",
            ),
            pytest.param(
                "[b=[x]y]",
                [Token(TokenKind.OPEN, "b", "[x]y", 0)],
                id="bracket-pair-in-attribute",
            ),
            pytest.param(
                "[b=[x] [y]z]",
                [Token(TokenKind.OPEN, "b", "[x] [y]z", 0)],
                id="several-pairs-in-attribute",
            ),
            pytest.param(
                "[url=https://example.com/path?a[0]=1]link[/url]",
                [
                    Token(TokenKind.OPEN, "url", "https://example.com/path?a[0]=1", 0),
                    Token(TokenKind.TEXT, "link", None, 37),
                    Token(TokenKind.CLOSE, "url", None, 41),
                ],
                id="index-in-url-attribute",
            ),
            pytest.param(
                "[hide=release[]]content[/hide]",
                [
                    Token(TokenKind.OPEN, "hide", "release[]", 0),
                    Token(TokenKind.TEXT, "content", None, 16),
                    Token(TokenKind.CLOSE, "hide", None, 23),
                ],
                id="empty-pair-in-attribute",
            ),
            pytest.param(
                "[b=[x",
                [Token(TokenKind.TEXT, "[b=[x", None, 0)],
                id="attribute-without-closing-bracket-is-text",
            ),
            pytest.param(
                "[b=a[x]",
                [
                    Token(TokenKind.TEXT, "[b=a", None, 0),
                    Token(TokenKind.OPEN, "x", None, 4),
                ],
                id="tag-inside-unclosed-attribute-is-found",
            ),
            pytest.param(
                "[b=[b=]",
                [
                    Token(TokenKind.TEXT, "[b=", None, 0),
                    Token(TokenKind.OPEN, "b", "", 3),
                ],
                id="second-opening-tag-finds-its-own-end",
            ),
        ],
    )
    def test_tokens(self, source: str, expected: list[Token]) -> None:
        """Split the source into exactly these tokens, with their positions."""
        assert _tokenize(source) == expected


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


def _nested_space_heads(n: int) -> str:
    """Build ``n`` pairs of nested tags after a space, all closed at the end."""
    return "[a [b " * n + "]" * n


def _space_heads_then_bracket(n: int) -> str:
    """Build ``n`` tags after a space with a value, and one ``]`` at the end."""
    return "[a x " * n + "]"


def _space_heads_with_values(n: int) -> str:
    """Build ``n`` quote tags after a space with three values, and one ``]``."""
    return "[quote x y z " * n + "]"


def _quoted_space_heads(n: int) -> str:
    """Build ``n`` tags after a space inside quoted values, all closed at the end."""
    return "[a " + '"[h x" ' * n + "]" * (n + 1)


def _space_heads_in_quotes(n: int) -> str:
    """Build ``n`` tags after a space, each opening a quote, all closed at the end."""
    return '[a "x ' * n + "]" * n


def _release_labels(n: int) -> str:
    """Build ``n`` bracketed labels such as ``[MP3 / 320]``."""
    return "[MP3 / 320] " * n


def _unclosed_openers_then_long_text(n: int) -> str:
    """Build ``n`` opening tags that never close, then ``100 * n`` characters."""
    return "[b=[" * n + "a" * (100 * n)


class TestTokenEnds:
    """Give each token the offset where it ends in the source text."""

    @pytest.mark.parametrize(
        ("source", "kwargs"),
        [
            pytest.param("a [b]x[/b] [/c=1] [url=u y]", {}, id="text-and-tags"),
            pytest.param('[img alt="a b"]', {}, id="spaced-attribute"),
            pytest.param("[q][code]x[/code]", {"raw_tags": {"code"}}, id="raw-closed"),
            pytest.param("[code]x", {"raw_tags": {"code"}}, id="raw-unclosed"),
            pytest.param("[x]y[/x]", {"known_tags": set()}, id="unknown-tags"),
        ],
    )
    def test_each_token_spans_its_source(
        self, source: str, kwargs: dict[str, Any]
    ) -> None:
        """Cover the source with the tokens' spans, one after another."""
        tokens = _tokenize(source, **kwargs)
        assert [t.position for t in tokens[1:]] == [t.end for t in tokens[:-1]]
        assert (tokens[0].position, tokens[-1].end) == (0, len(source))

    def test_end_token_takes_no_text(self) -> None:
        """End a raw tag that an unknown closing tag cuts off at no width."""
        source = "[u][code]x[/u]"
        tokens = _tokenize(source, raw_tags={"code"}, known_tags={"code"})
        ends = [t for t in tokens if t.kind is TokenKind.END]
        assert [(t.position, t.end) for t in ends] == [(10, 10)]

    @pytest.mark.parametrize(
        ("source", "kwargs"),
        [
            pytest.param("a [b]x [/c=1]", {}, id="text-and-tags"),
            pytest.param("[q][code]x[/code]", {"raw_tags": {"code"}}, id="raw"),
            pytest.param("[x]y[/x]", {"known_tags": set()}, id="unknown-tags"),
        ],
    )
    def test_text_token_is_its_source(
        self, source: str, kwargs: dict[str, Any]
    ) -> None:
        """Give a text or literal token the source that its end delimits."""
        tokens = _tokenize(source, **kwargs)
        texts = [t for t in tokens if t.kind in (TokenKind.TEXT, TokenKind.LITERAL)]
        assert [t.source(source) for t in texts] == [t.name for t in texts]

    def test_trailing_whitespace_cut_moves_the_end(self) -> None:
        """End the text token where the whitespace that ``parse`` cuts off starts."""
        source = "[b]x  \n"
        tokens = _tokenize(source)
        assert _split_trailing_whitespace(tokens, None, set()) == "  \n"
        assert (tokens[-1].name, tokens[-1].source(source)) == ("x", "x")

    def test_token_without_an_end_has_no_source(self) -> None:
        """Raise for a token built without its end, instead of returning nothing."""
        with pytest.raises(ValueError, match="has no end"):
            Token(TokenKind.CLOSE, "b", None, 3).source("[b][/b]")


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
            pytest.param(_nested_space_heads, 4_000, 32_000, id="nested-space-heads"),
            pytest.param(
                _space_heads_then_bracket, 4_000, 32_000, id="space-heads-one-bracket"
            ),
            pytest.param(
                _space_heads_with_values, 4_000, 32_000, id="space-heads-with-values"
            ),
            pytest.param(_quoted_space_heads, 4_000, 32_000, id="quoted-space-heads"),
            pytest.param(
                _space_heads_in_quotes, 4_000, 32_000, id="space-heads-in-quotes"
            ),
            pytest.param(_release_labels, 4_000, 32_000, id="release-labels"),
            pytest.param(
                lambda n: "[a" + "_" * n, 25_000, 200_000, id="long-underscore-name"
            ),
            pytest.param(lambda n: "[a_b " * n, 4_000, 32_000, id="underscore-heads"),
            pytest.param(
                lambda n: "[/a_" * n, 25_000, 200_000, id="underscore-closers"
            ),
            pytest.param(
                lambda n: "[a_b=x[" * n, 4_000, 32_000, id="underscore-heads-in-values"
            ),
        ],
    )
    def test_time_grows_linearly(
        self, build: Callable[[int], str], small: int, large: int
    ) -> None:
        """Take about as many times as long as the input is longer, not its square."""
        assert_scales_linearly(build, _tokenize, small=small, large=large)

    @pytest.mark.parametrize(
        "unit",
        [
            pytest.param("[quote][code]x[/b][/quote]", id="ended-by-parent"),
            pytest.param("[quote][code]x[/b]", id="never-ended"),
        ],
    )
    def test_raw_ends_at_parent_grows_linearly(self, unit: str) -> None:
        """Scan the text past each raw tag once when a parent can end it."""

        def tokenize(text: str) -> list[Token]:
            return _tokenize(
                text, raw_tags={"code"}, ends=TagEnds(raw_ends_at_parent=True)
            )

        assert_scales_linearly(lambda n: unit * n, tokenize, small=10_000, large=80_000)


class TestParseTags:
    """Parse tags, their attributes and their content into nodes."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[b]hello[/b]",
                (TagNode("b", None, (TextNode("hello", 3),), position=0),),
                id="bold",
            ),
            pytest.param("hello world", (TextNode("hello world", 0),), id="plain-text"),
            pytest.param("", (), id="empty"),
            pytest.param(
                "[b][/b]", (TagNode("b", None, (), position=0),), id="empty-tag"
            ),
            pytest.param(
                "[url=https://example.com]link[/url]",
                (
                    TagNode(
                        "url",
                        "https://example.com",
                        (TextNode("link", 25),),
                        position=0,
                    ),
                ),
                id="url-attribute",
            ),
            pytest.param(
                "[color=red]text[/color]",
                (TagNode("color", "red", (TextNode("text", 11),), position=0),),
                id="color-attribute",
            ),
            pytest.param(
                "[size=3]text[/size]",
                (TagNode("size", "3", (TextNode("text", 8),), position=0),),
                id="numeric-attribute-stays-a-string",
            ),
            pytest.param(
                "[tag=value with spaces]text[/tag]",
                (
                    TagNode(
                        "tag", "value with spaces", (TextNode("text", 23),), position=0
                    ),
                ),
                id="spaces-in-attribute",
            ),
            pytest.param(
                "[url=https://example.com/path?a=1]link[/url]",
                (
                    TagNode(
                        "url",
                        "https://example.com/path?a=1",
                        (TextNode("link", 34),),
                        position=0,
                    ),
                ),
                id="attribute-up-to-the-bracket",
            ),
            pytest.param(
                '[img width="100"]https://example.com[/img]',
                (
                    TagNode(
                        "img",
                        'width="100"',
                        (TextNode("https://example.com", 17),),
                        position=0,
                        spaced=True,
                    ),
                ),
                id="space-attribute",
            ),
            pytest.param(
                '[img width="100" height="50"]url[/img]',
                (
                    TagNode(
                        "img",
                        'width="100" height="50"',
                        (TextNode("url", 29),),
                        position=0,
                        spaced=True,
                    ),
                ),
                id="space-attributes-stay-one-string",
            ),
            pytest.param(
                '[img width="100" height="50" alt="Lubeck city gate"]'
                "https://www.bbcode.org/images/lubeck_small.jpg[/img]",
                (
                    TagNode(
                        "img",
                        'width="100" height="50" alt="Lubeck city gate"',
                        (
                            TextNode(
                                "https://www.bbcode.org/images/lubeck_small.jpg", 52
                            ),
                        ),
                        position=0,
                        spaced=True,
                    ),
                ),
                id="bbcode-org-image",
            ),
            pytest.param(
                '[img alt="line1\nline2"]url[/img]',
                (
                    TagNode(
                        "img",
                        'alt="line1\nline2"',
                        (TextNode("url", 23),),
                        position=0,
                        spaced=True,
                    ),
                ),
                id="newline-in-quoted-attribute",
            ),
            pytest.param(
                '[ATTACH type="full"]123[/ATTACH]',
                (
                    TagNode(
                        "attach",
                        'type="full"',
                        (TextNode("123", 20),),
                        position=0,
                        spaced=True,
                    ),
                ),
                id="space-attribute-name-in-any-case",
            ),
            pytest.param(
                "[B]hello[/b]",
                (TagNode("b", None, (TextNode("hello", 3),), position=0),),
                id="upper-open-lower-close",
            ),
            pytest.param(
                "[B]hello[/B]",
                (TagNode("b", None, (TextNode("hello", 3),), position=0),),
                id="both-upper",
            ),
            pytest.param(
                "[URL=http://x.com]text[/url]",
                (TagNode("url", "http://x.com", (TextNode("text", 18),), position=0),),
                id="upper-with-attribute",
            ),
            pytest.param(
                "[quote]line1\nline2[/quote]",
                (TagNode("quote", None, (TextNode("line1\nline2", 7),), position=0),),
                id="newline-in-content",
            ),
        ],
    )
    def test_parse(self, source: str, expected: tuple[Node, ...]) -> None:
        """Build exactly this tree, with the lowercased names and the positions."""
        assert parse(source) == expected


class TestAttrTexts:
    """Parse a tag whose attribute is its text as whole at its opening tag."""

    _ENDS = TagEnds(attr_texts={"img": re.compile(r"/[^\s\[\]]+")})

    def test_tokenizer_marks_the_tag_whole(self) -> None:
        """Mark the opening tag whole when its attribute matches the pattern."""
        tokens = _tokenize("[img=/a.png]", ends=self._ENDS)
        assert tokens == [Token(TokenKind.OPEN, "img", "/a.png", 0, whole=True)]

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[img=/a.png] x",
                (
                    TagNode("img", "/a.png", (), self_closing=True, position=0),
                    TextNode(" x", 12),
                ),
                id="whole",
            ),
            pytest.param(
                "[img=500]/a.png[/img]",
                (TagNode("img", "500", (TextNode("/a.png", 9),), position=0),),
                id="attribute-that-does-not-match",
            ),
            pytest.param(
                "[img=/a b]x[/img]",
                (TagNode("img", "/a b", (TextNode("x", 10),), position=0),),
                id="attribute-that-matches-only-in-part",
            ),
            pytest.param(
                "[img]/a.png[/img]",
                (TagNode("img", None, (TextNode("/a.png", 5),), position=0),),
                id="no-attribute",
            ),
        ],
    )
    def test_parse(self, source: str, expected: tuple[Node, ...]) -> None:
        """Make a self-closing node only when the whole attribute matches."""
        assert parse(source, ends=self._ENDS) == expected

    def test_whole_tag_is_not_open_around_a_raw_tag(self) -> None:
        """Keep ``[/img]`` in an unclosed raw tag after a whole ``[img=...]``."""
        source = "[img=/a.png][code]x[/img]"
        assert raw_contents(source, {"code"}, ends=self._ENDS) == [
            RawContent(18, len(source), "code", "text")
        ]


_METHOD_ENDS = TagEnds(
    attr_texts={"method": re.compile(r"[\w@.]++(?: [^\]]++)?+", re.IGNORECASE)},
    after_space=frozenset({"method"}),
)
"""A Godot-style tag whose text follows a space, as in ``[method Node.hide]``."""


_WORDS_ENDS = TagEnds(attr_words={"code": frozenset({"skip-lint"})})
"""Godot's ``[code skip-lint]``: a word that the tag reads and ignores."""


class TestAttrWords:
    """Read a tag whose value after a space is words alone that it knows."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[code skip-lint]",
                [Token(TokenKind.OPEN, "code", "skip-lint", 0, spaced=True, end=16)],
                id="word",
            ),
            pytest.param(
                "[code SKIP-LINT skip-lint]",
                [
                    Token(
                        TokenKind.OPEN,
                        "code",
                        "SKIP-LINT skip-lint",
                        0,
                        spaced=True,
                        end=26,
                    )
                ],
                id="words-in-any-case",
            ),
            pytest.param(
                "[code other]",
                [Token(TokenKind.TEXT, "[code other]", None, 0, end=12)],
                id="another-word",
            ),
            pytest.param(
                "[code skip-lint\n]",
                [Token(TokenKind.TEXT, "[code skip-lint\n]", None, 0, end=17)],
                id="line-break",
            ),
            pytest.param(
                "[b skip-lint]",
                [Token(TokenKind.TEXT, "[b skip-lint]", None, 0, end=13)],
                id="another-tag",
            ),
        ],
    )
    def test_tokenize(self, source: str, expected: list[Token]) -> None:
        """Read the value only when every word is one the tag knows."""
        assert _tokenize(source, ends=_WORDS_ENDS) == expected

    def test_raw_contents_read_the_tag(self) -> None:
        """Find the content of a raw tag that holds its words, as the tokenizer does."""
        source = "[code skip-lint]a[b]c[/code]"
        assert raw_contents(source, {"code"}, ends=_WORDS_ENDS) == [
            RawContent(16, 21, "code", "own")
        ]

    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(lambda n: "[code skip-lint" * n, id="unclosed"),
            pytest.param(lambda n: "[code " * n + "skip-lint" + "]" * n, id="nested"),
            pytest.param(lambda n: "[code skip-lint]x[/code]" * n, id="closed"),
            pytest.param(
                lambda n: "[code " + "skip-lint " * n + "]x[/code]", id="many-words"
            ),
        ],
    )
    def test_time_grows_linearly(self, build: Callable[[int], str]) -> None:
        """Read each stretch of the text once, however the words run on."""

        def tokenize(text: str) -> list[Token]:
            return _tokenize(text, raw_tags={"code"}, ends=_WORDS_ENDS)

        assert_scales_linearly(build, tokenize, small=4_000, large=32_000)


_CLASS_ENDS = TagEnds(
    name_text=("class", re.compile(r"(?-i:@?[A-Z][A-Za-z0-9_]*+)", re.IGNORECASE))
)
"""A Godot-style class name alone in brackets, as in ``[Sprite2D]``."""


class TestNameAsText:
    """Read a tag written as its text alone in brackets, as Godot's ``[Sprite2D]``."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "a [Node2D] b",
                [
                    Token(TokenKind.TEXT, "a ", None, 0, end=2),
                    Token(TokenKind.OPEN, "class", None, 2, end=3),
                    Token(TokenKind.TEXT, "Node2D", None, 3, end=9),
                    Token(TokenKind.CLOSE, "class", None, 9, end=10),
                    Token(TokenKind.TEXT, " b", None, 10, end=12),
                ],
                id="class",
            ),
            pytest.param(
                "[b]",
                [Token(TokenKind.OPEN, "b", None, 0, end=3)],
                id="lowercase-is-a-tag",
            ),
            pytest.param(
                "[Node=x]",
                [Token(TokenKind.OPEN, "node", "x", 0, end=8)],
                id="attribute-is-a-tag",
            ),
            pytest.param(
                "[class]",
                [Token(TokenKind.LITERAL, "[class]", None, 0, end=7)],
                id="own-name-is-text",
            ),
            pytest.param(
                "[Node\n]",
                [Token(TokenKind.TEXT, "[Node\n]", None, 0, end=7)],
                id="line-break",
            ),
            pytest.param(
                "[]",
                [Token(TokenKind.TEXT, "[]", None, 0, end=2)],
                id="empty",
            ),
        ],
    )
    def test_tokenize(self, source: str, expected: list[Token]) -> None:
        """Read the tag only when the whole text between the brackets matches."""
        assert _tokenize(source, ends=_CLASS_ENDS) == expected

    def test_parse_makes_a_tag_around_the_text(self) -> None:
        """Build the tag with the text, as written, as its one child."""
        assert parse("[Node]", ends=_CLASS_ENDS) == (
            TagNode("class", None, (TextNode("Node", 1),), position=0),
        )

    def test_a_raw_tag_keeps_it_as_text(self) -> None:
        """Keep a class name inside a raw tag, and read ``[Code]`` as a class."""
        source = "[code][Node][/code] [Code] [code]x[/code]"
        assert raw_contents(source, {"code"}, ends=_CLASS_ENDS) == [
            RawContent(6, 12, "code", "own"),
            RawContent(33, 34, "code", "own"),
        ]

    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(lambda n: "[A" * n, id="unclosed"),
            pytest.param(lambda n: "[A]" * n, id="whole"),
            pytest.param(lambda n: "[" * n + "A" + "]" * n, id="nested"),
            pytest.param(lambda n: "[A\n" * n, id="line-breaks"),
            pytest.param(lambda n: "[A b" * n + "]", id="one-bracket"),
        ],
    )
    def test_time_grows_linearly(self, build: Callable[[int], str]) -> None:
        """Read each stretch of the text once from each ``[``."""

        def tokenize(text: str) -> list[Token]:
            return _tokenize(text, ends=_CLASS_ENDS)

        assert_scales_linearly(build, tokenize, small=4_000, large=32_000)


class TestAttrAfterSpace:
    """Read a tag's text from a value after a space, as Godot's class reference does."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[method Node3D.hide] x",
                [
                    Token(
                        TokenKind.OPEN,
                        "method",
                        "Node3D.hide",
                        0,
                        spaced=True,
                        whole=True,
                        end=20,
                    ),
                    Token(TokenKind.TEXT, " x", None, 20, end=22),
                ],
                id="whole",
            ),
            pytest.param(
                "[METHOD operator *]",
                [
                    Token(
                        TokenKind.OPEN,
                        "method",
                        "operator *",
                        0,
                        spaced=True,
                        whole=True,
                        end=19,
                    )
                ],
                id="value-with-a-space",
            ),
            pytest.param(
                "[method a=b]x",
                [
                    Token(TokenKind.OPEN, "method", "a=b", 0, spaced=True, end=12),
                    Token(TokenKind.TEXT, "x", None, 12, end=13),
                ],
                id="named-pair-that-does-not-match",
            ),
            pytest.param(
                "[method a [b]]",
                [
                    Token(TokenKind.TEXT, "[method a ", None, 0, end=10),
                    Token(TokenKind.OPEN, "b", None, 10, end=13),
                    Token(TokenKind.TEXT, "]", None, 13, end=14),
                ],
                id="bracket-in-the-value",
            ),
            pytest.param(
                "[method a\nb]",
                [Token(TokenKind.TEXT, "[method a\nb]", None, 0, end=12)],
                id="line-break-in-the-value",
            ),
            pytest.param(
                "[method -x]",
                [Token(TokenKind.TEXT, "[method -x]", None, 0, end=11)],
                id="value-that-does-not-match",
            ),
            pytest.param(
                "[/method x]",
                [Token(TokenKind.TEXT, "[/method x]", None, 0, end=11)],
                id="closing-tag",
            ),
            pytest.param(
                "[member x]",
                [Token(TokenKind.TEXT, "[member x]", None, 0, end=10)],
                id="tag-without-it",
            ),
        ],
    )
    def test_tokenize(self, source: str, expected: list[Token]) -> None:
        """Read the value as the tag's text only when it is whole and matches."""
        assert _tokenize(source, ends=_METHOD_ENDS) == expected

    def test_parse_makes_the_node_of_a_whole_attribute(self) -> None:
        """Build the node that ``[method=x]`` builds, with ``spaced`` set."""
        assert parse("[method a.b]", ends=_METHOD_ENDS) == (
            TagNode("method", "a.b", (), self_closing=True, position=0, spaced=True),
        )

    def test_without_attr_texts_the_value_is_text(self) -> None:
        """Ignore ``after_space`` for a tag that has no ``attr_as_text`` pattern."""
        ends = TagEnds(after_space=frozenset({"method"}))
        assert _tokenize("[method a]", ends=ends) == [
            Token(TokenKind.TEXT, "[method a]", None, 0, end=10)
        ]

    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(lambda n: "[method a" * n, id="unclosed"),
            pytest.param(lambda n: "[method " * n + "a" + "]" * n, id="nested"),
            pytest.param(lambda n: "[method a]" * n, id="whole"),
            pytest.param(lambda n: "[method a\n" * n, id="line-breaks"),
            pytest.param(lambda n: "[method a b" * n + "]", id="one-bracket"),
            pytest.param(lambda n: "[method a " + "[b " * n + "]" * n, id="pairs"),
        ],
    )
    def test_time_grows_linearly(self, build: Callable[[int], str]) -> None:
        """Read each stretch of the text once, however the values nest or run on."""

        def tokenize(text: str) -> list[Token]:
            return _tokenize(text, ends=_METHOD_ENDS)

        assert_scales_linearly(build, tokenize, small=4_000, large=32_000)


class TestDelimitedTags:
    """Read a tag written between two strings, such as ``==x==`` or ``[[x]]``."""

    _ENDS = TagEnds(
        delimited={
            "h2": Delimiters("==", "=="),
            "h3": Delimiters("===", "==="),
            "wiki": Delimiters("[[", "]]"),
        }
    )

    def test_tokens(self) -> None:
        """Open at the first string and close at the second, each with its end."""
        tokens = _tokenize("==a==", ends=self._ENDS)
        assert [(t.kind, t.name, t.position, t.end) for t in tokens] == [
            (TokenKind.OPEN, "h2", 0, 2),
            (TokenKind.TEXT, "a", 2, 3),
            (TokenKind.CLOSE, "h2", 3, 5),
        ]

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "x ==a== y",
                (
                    TextNode("x ", 0),
                    TagNode("h2", None, (TextNode("a", 4),), position=2),
                    TextNode(" y", 7),
                ),
                id="heading",
            ),
            pytest.param(
                "===a===",
                (TagNode("h3", None, (TextNode("a", 3),), position=0),),
                id="longer-run",
            ),
            pytest.param(
                "==[b]a[/b]==",
                (
                    TagNode(
                        "h2",
                        None,
                        (TagNode("b", None, (TextNode("a", 5),), position=2),),
                        position=0,
                    ),
                ),
                id="tag-inside",
            ),
            pytest.param(
                "[[a]]",
                (TagNode("wiki", None, (TextNode("a", 2),), position=0),),
                id="brackets",
            ),
            pytest.param(
                "[[[a]]]",
                (
                    TextNode("[", 0),
                    TagNode("wiki", None, (TextNode("a", 3),), position=1),
                    TextNode("]", 6),
                ),
                id="brackets-in-brackets",
            ),
            pytest.param(
                "[[a [[b]]",
                (
                    TextNode("[[a ", 0),
                    TagNode("wiki", None, (TextNode("b", 6),), position=4),
                ),
                id="innermost-brackets",
            ),
        ],
    )
    def test_parse(self, source: str, expected: tuple[Node, ...]) -> None:
        """Make a node named for the tag, with what is between the strings."""
        assert parse(source, ends=self._ENDS) == expected

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("==a===", id="closing-run-too-long"),
            pytest.param("=====a=====", id="run-with-no-tag"),
            pytest.param("==a", id="no-closing-string"),
            pytest.param("====", id="no-content"),
            pytest.param("==a\nb==", id="line-break"),
            pytest.param("==[url=u]a[/url]==", id="delimiter-character-inside"),
            pytest.param("[[a]b]]", id="bracket-inside"),
            pytest.param("a ==b", id="opener-at-the-end"),
        ],
    )
    def test_text_that_is_no_tag(self, source: str) -> None:
        """Keep the strings as text when the rules leave no tag between them."""
        nodes = parse(source, ends=self._ENDS)
        assert all(
            node.name not in self._ENDS.delimited
            for node in nodes
            if isinstance(node, TagNode)
        )

    def test_bracket_form_is_text(self) -> None:
        """Keep ``[h2]x[/h2]`` as text: a delimited tag has no bracket form."""
        assert parse("[h2]x[/h2]", ends=self._ENDS) == (
            TextNode("[h2]", 0),
            TextNode("x", 4),
            TextNode("[/h2]", 5),
        )

    def test_raw_tag_inside_is_skipped(self) -> None:
        """Read past a raw tag that closes on the line, ``==`` in its content too."""
        nodes = parse("==[code]a==b[/code]==", raw_tags={"code"}, ends=self._ENDS)
        assert [node.name for node in nodes if isinstance(node, TagNode)] == ["h2"]

    def test_raw_tag_left_open_ends_at_the_closing_string(self) -> None:
        """End a raw tag's content at ``==``, past a closing tag that ends nothing.

        With ``raw_ends_at_parent``, the closing tag lets the heading close,
        and the text after the heading is read once.
        """
        ends = TagEnds(delimited=self._ENDS.delimited, raw_ends_at_parent=True)
        nodes = parse("==[code][/b]==Q", raw_tags={"code"}, ends=ends)
        assert nodes == (
            TagNode(
                "h2",
                None,
                (TagNode("code", None, (TextNode("[/b]", 8),), position=2),),
                position=0,
            ),
            TextNode("Q", 14),
        )

    def test_unclosed_raw_tag_makes_no_tag(self) -> None:
        """Make no heading from a ``==`` whose line holds a raw tag left open."""
        nodes = parse("a == b [code]x == y", raw_tags={"code"}, ends=self._ENDS)
        assert [node.name for node in nodes if isinstance(node, TagNode)] == ["code"]

    def test_closer_ends_a_tag_left_open(self) -> None:
        """End a tag left open in the content at the closing string, and say so."""
        issues: list[RecoveryInfo] = []
        nodes = parse("==[b]a==", on_recovery=issues.append, ends=self._ENDS)
        assert nodes == (
            TagNode(
                "h2",
                None,
                (TagNode("b", None, (TextNode("a", 5),), position=2),),
                position=0,
            ),
        )
        assert issues == [RecoveryInfo("b", "Misnested tag: closed by ==", 2)]

    def test_misnested_tag_is_not_opened_again(self) -> None:
        """End a delimited tag at a closing tag around it, and drop its closer."""
        nodes = parse("[b]==a[/b]== c", repair=Repair.REOPEN, ends=self._ENDS)
        assert nodes == (
            TagNode(
                "b",
                None,
                (TagNode("h2", None, (TextNode("a", 5),), position=3),),
                position=0,
            ),
            TextNode(" c", 12),
        )


class TestParseOptions:
    """Parse with a set of self-closing, raw or known tags."""

    @pytest.mark.parametrize(
        ("source", "options", "expected"),
        [
            pytest.param(
                "[hr]",
                {"self_closing_tags": {"hr"}},
                (TagNode("hr", None, (), self_closing=True, position=0),),
                id="self-closing",
            ),
            pytest.param(
                "[*]item",
                {"self_closing_tags": {"*"}},
                (
                    TagNode("*", None, (), self_closing=True, position=0),
                    TextNode("item", 3),
                ),
                id="self-closing-star-before-text",
            ),
            pytest.param(
                "[hr]",
                {},
                (TagNode("hr", None, (), position=0),),
                id="not-in-the-self-closing-set",
            ),
            pytest.param(
                "[hr]",
                {"self_closing_tags": {"HR"}},
                (TagNode("hr", None, (), self_closing=True, position=0),),
                id="self-closing-names-lowercased",
            ),
            pytest.param(
                "[code][b]x[/b][/code]",
                {"raw_tags": {"code"}},
                (TagNode("code", None, (TextNode("[b]x[/b]", 6),), position=0),),
                id="raw-content-is-one-text-child",
            ),
            pytest.param(
                "[php][MP3 / 320][/php]",
                {"raw_tags": {"php"}},
                (TagNode("php", None, (TextNode("[MP3 / 320]", 5),), position=0),),
                id="raw-content-keeps-brackets",
            ),
            pytest.param(
                "[b]x[/b]",
                {"known_tags": {"B"}},
                (TagNode("b", None, (TextNode("x", 3),), position=0),),
                id="known-names-in-any-case",
            ),
            pytest.param(
                "[Foo=1]x[/FOO] [b]y[/b]",
                {"known_tags": {"b"}},
                (
                    TextNode("[Foo=1]", 0),
                    TextNode("x", 7),
                    TextNode("[/FOO]", 8),
                    TextNode(" ", 14),
                    TagNode("b", None, (TextNode("y", 18),), position=15),
                ),
                id="unknown-tags-are-text",
            ),
            pytest.param(
                "[foo]x[/foo]",
                {},
                (TagNode("foo", None, (TextNode("x", 5),)),),
                id="every-tag-is-known-by-default",
            ),
            pytest.param(
                "[b]x \n",
                {},
                (TagNode("b", None, (TextNode("x", 3),)), TextNode(" \n", 4)),
                id="trailing-whitespace-follows-the-closed-tags",
            ),
            pytest.param(" \n", {}, (TextNode(" \n", 0),), id="whitespace-only-text"),
        ],
    )
    def test_parse(
        self, source: str, options: dict[str, Any], expected: tuple[Node, ...]
    ) -> None:
        """Build exactly this tree for the given sets of tags."""
        assert parse(source, **options) == expected

    def test_unknown_tags_are_not_reported(self) -> None:
        """Report no recovery for an unknown tag that is never closed."""
        issues: list[RecoveryInfo] = []
        parse("[foo]x", on_recovery=issues.append, known_tags={"b"})
        assert issues == []


class TestParseNesting:
    """Parse tags that sit inside or beside each other."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[b][i]hello[/i][/b]",
                (
                    TagNode(
                        "b",
                        None,
                        (TagNode("i", None, (TextNode("hello", 6),), position=3),),
                        position=0,
                    ),
                ),
                id="two-levels",
            ),
            pytest.param(
                "[b]before[i]hello[/i]after[/b]",
                (
                    TagNode(
                        "b",
                        None,
                        (
                            TextNode("before", 3),
                            TagNode("i", None, (TextNode("hello", 12),), position=9),
                            TextNode("after", 21),
                        ),
                        position=0,
                    ),
                ),
                id="text-around-a-nested-tag",
            ),
            pytest.param(
                "[b][i][u]text[/u][/i][/b]",
                (
                    TagNode(
                        "b",
                        None,
                        (
                            TagNode(
                                "i",
                                None,
                                (
                                    TagNode(
                                        "u", None, (TextNode("text", 9),), position=6
                                    ),
                                ),
                                position=3,
                            ),
                        ),
                        position=0,
                    ),
                ),
                id="three-levels",
            ),
            pytest.param(
                "[b]a[/b] text [i]b[/i]",
                (
                    TagNode("b", None, (TextNode("a", 3),), position=0),
                    TextNode(" text ", 8),
                    TagNode("i", None, (TextNode("b", 17),), position=14),
                ),
                id="top-level-elements",
            ),
            pytest.param(
                "[b]a[/b][i]b[/i]",
                (
                    TagNode("b", None, (TextNode("a", 3),), position=0),
                    TagNode("i", None, (TextNode("b", 11),), position=8),
                ),
                id="adjacent-tags",
            ),
            pytest.param(
                "[[b]]",
                (
                    TextNode("[", 0),
                    TagNode("b", None, (TextNode("]", 4),), position=1),
                ),
                id="double-opening-bracket",
            ),
        ],
    )
    def test_parse(self, source: str, expected: tuple[Node, ...]) -> None:
        """Build exactly this tree, with the positions of every node."""
        assert parse(source) == expected


class TestParseRecovery:
    """Recover from unclosed, misnested, orphan and malformed tags."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[b]text",
                (TagNode("b", None, (TextNode("text", 3),), position=0),),
                id="unclosed-at-eof",
            ),
            pytest.param(
                "[b][i]text",
                (
                    TagNode(
                        "b",
                        None,
                        (TagNode("i", None, (TextNode("text", 6),), position=3),),
                        position=0,
                    ),
                ),
                id="two-unclosed",
            ),
            pytest.param(
                "[b]text[i]more",
                (
                    TagNode(
                        "b",
                        None,
                        (
                            TextNode("text", 3),
                            TagNode("i", None, (TextNode("more", 10),), position=7),
                        ),
                        position=0,
                    ),
                ),
                id="unclosed-with-text-before",
            ),
            pytest.param(
                "[b][i]text[/b][/i]",
                (
                    TagNode(
                        "b",
                        None,
                        (TagNode("i", None, (TextNode("text", 6),), position=3),),
                        position=0,
                    ),
                    TextNode("[/i]", 14),
                ),
                id="misnested-close-leaves-an-orphan",
            ),
            pytest.param(
                "[b][i][u]text[/b]",
                (
                    TagNode(
                        "b",
                        None,
                        (
                            TagNode(
                                "i",
                                None,
                                (
                                    TagNode(
                                        "u", None, (TextNode("text", 9),), position=6
                                    ),
                                ),
                                position=3,
                            ),
                        ),
                        position=0,
                    ),
                ),
                id="deep-misnested",
            ),
            pytest.param(
                "[/b]text",
                (TextNode("[/b]", 0), TextNode("text", 4)),
                id="orphan-at-start",
            ),
            pytest.param(
                "text[/b]",
                (TextNode("text", 0), TextNode("[/b]", 4)),
                id="orphan-at-end",
            ),
            pytest.param(
                "[/B]text",
                (TextNode("[/B]", 0), TextNode("text", 4)),
                id="orphan-keeps-its-case",
            ),
            pytest.param(
                "[b]x[/b][/b]",
                (
                    TagNode("b", None, (TextNode("x", 3),), position=0),
                    TextNode("[/b]", 8),
                ),
                id="close-after-the-tag-closed",
            ),
            pytest.param(
                "[i]x[/b]y[/i]",
                (
                    TagNode(
                        "i",
                        None,
                        (TextNode("x", 3), TextNode("[/b]", 4), TextNode("y", 8)),
                        position=0,
                    ),
                ),
                id="close-of-a-tag-that-is-not-open",
            ),
            pytest.param("[", (TextNode("[", 0),), id="bare-bracket"),
            pytest.param("[ b]", (TextNode("[ b]", 0),), id="space-in-name"),
            pytest.param("[]", (TextNode("[]", 0),), id="empty-brackets"),
            pytest.param("[=value]", (TextNode("[=value]", 0),), id="no-name"),
            pytest.param("[/]", (TextNode("[/]", 0),), id="close-without-name"),
        ],
    )
    def test_parse(self, source: str, expected: tuple[Node, ...]) -> None:
        """Build exactly this tree, keeping what it cannot match as text."""
        assert parse(source) == expected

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
        assert [issue.message for issue in issues] == ["Misnested tag: closed by [/b]"]


_URL_IN_B = TagNode(
    "b",
    None,
    (TagNode("url", "u", (TextNode("x", 10),), position=3),),
    position=0,
)
"""``[b][url=u]x[/b]`` as the parser builds it."""


class TestNoReopen:
    """Keep ``TagEnds.no_reopen`` tags closed after a misnest; drop their closer."""

    def test_tag_is_not_opened_again(self) -> None:
        """End a link at the misnest and drop its late closing tag."""
        result = parse(
            "[b][url=u]x[/b]y[/url]",
            ends=TagEnds(no_reopen=frozenset({"url"})),
            repair=Repair.REOPEN,
        )
        assert result == (_URL_IN_B, TextNode("y", 15))

    def test_names_ignore_case(self) -> None:
        """Match ``TagEnds.no_reopen`` names without regard to case, as tags are."""
        result = parse(
            "[b][url=u]x[/b]y[/url]",
            ends=TagEnds(no_reopen=frozenset({"URL"})),
            repair=Repair.REOPEN,
        )
        assert result == (_URL_IN_B, TextNode("y", 15))

    def test_tag_inside_it_is_still_opened_again(self) -> None:
        """Reopen a tag that the kept-closed one held, outside it."""
        result = parse(
            "[quote][url=u][b]x[/quote]y[/b][/url]",
            ends=TagEnds(no_reopen=frozenset({"url"})),
            repair=Repair.REOPEN,
        )
        assert result[1:] == (TagNode("b", None, (TextNode("y", 26),), position=18),)

    def test_dropped_closing_tag_is_not_reported(self) -> None:
        """Report the misnest only, not the late closing tag that is dropped."""
        issues: list[RecoveryInfo] = []
        parse(
            "[b][url=u]x[/b]y[/url]",
            on_recovery=issues.append,
            ends=TagEnds(no_reopen=frozenset({"url"})),
            repair=Repair.REOPEN,
        )
        assert [(i.tag, i.message) for i in issues] == [
            ("url", "Misnested tag: closed by [/b]")
        ]

    def test_one_closing_tag_is_dropped_per_tag(self) -> None:
        """Keep a second late closing tag as an orphan."""
        issues: list[RecoveryInfo] = []
        parse(
            "[b][url=u]x[/b]y[/url]z[/url]",
            on_recovery=issues.append,
            ends=TagEnds(no_reopen=frozenset({"url"})),
            repair=Repair.REOPEN,
        )
        assert [(i.message, i.position) for i in issues][1:] == [
            ("Orphan closing tag", 23)
        ]

    def test_closing_tag_after_an_open_bracket_stays_text(self) -> None:
        """Keep the late closing tag as text where dropping it would make ``[i]``."""
        issues: list[RecoveryInfo] = []
        result = parse(
            "[b][url=u]x[/b][i[/url]]y",
            on_recovery=issues.append,
            ends=TagEnds(no_reopen=frozenset({"url"})),
            repair=Repair.REOPEN,
        )
        assert result[1:] == (
            TextNode("[i", 15),
            TextNode("[/url]", 17),
            TextNode("]y", 23),
        )
        assert [(i.message, i.position) for i in issues][1:] == [
            ("Orphan closing tag", 17)
        ]

    def test_tag_opened_later_takes_its_own_closing_tag(self) -> None:
        """Close a link opened after the misnest before dropping the ended one's."""
        result = parse(
            "[b][url=u]x[/b][url=v]y[/url]z[/url]",
            ends=TagEnds(no_reopen=frozenset({"url"})),
            repair=Repair.REOPEN,
        )
        assert result[1:] == (
            TagNode("url", "v", (TextNode("y", 22),), position=15),
            TextNode("z", 29),
        )

    def test_late_closing_tag_stays_text_without_reopen(self) -> None:
        """Keep the late closing tag as text when the parser reopens nothing."""
        result = parse(
            "[b][url=u]x[/b]y[/url]", ends=TagEnds(no_reopen=frozenset({"url"}))
        )
        assert result[1:] == (TextNode("y", 15), TextNode("[/url]", 16))

    def test_late_closing_tag_does_not_end_raw_content(self) -> None:
        """Run an unclosed raw tag past the closing tag of a tag kept closed."""
        result = parse(
            "[b][url=u]x[/b][code]y[/url]z",
            raw_tags={"code"},
            ends=TagEnds(no_reopen=frozenset({"url"})),
            repair=Repair.REOPEN,
        )
        code = TagNode("code", None, (TextNode("y[/url]z", 21),), position=15)
        assert result == (_URL_IN_B, code)


class TestTokenizerRawTags:
    """Tokenize raw tags without parsing inner content."""

    @pytest.mark.parametrize(
        ("source", "options", "expected"),
        [
            pytest.param(
                "[code][b]text[/b][/code]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "code", None, 0),
                    Token(TokenKind.LITERAL, "[b]text[/b]", None, 6),
                    Token(TokenKind.CLOSE, "code", None, 17),
                ],
                id="content-is-one-text-token",
            ),
            pytest.param(
                "[code][/code]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "code", None, 0),
                    Token(TokenKind.CLOSE, "code", None, 6),
                ],
                id="empty-content",
            ),
            pytest.param(
                "[code=python]x = 1[/code]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "code", "python", 0),
                    Token(TokenKind.LITERAL, "x = 1", None, 13),
                    Token(TokenKind.CLOSE, "code", None, 18),
                ],
                id="attribute-kept",
            ),
            pytest.param(
                "[code]text[/CODE]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "code", None, 0),
                    Token(TokenKind.LITERAL, "text", None, 6),
                    Token(TokenKind.CLOSE, "code", None, 10),
                ],
                id="close-in-any-case",
            ),
            pytest.param(
                "[code][b]x[i]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "code", None, 0),
                    Token(TokenKind.LITERAL, "[b]x[i]", None, 6),
                ],
                id="no-close-runs-to-the-end",
            ),
            pytest.param(
                "[code]",
                {"raw_tags": {"code"}},
                [Token(TokenKind.OPEN, "code", None, 0)],
                id="no-close-without-content",
            ),
            pytest.param(
                "[code]a[b]c[/b]d[/i]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "code", None, 0),
                    Token(TokenKind.LITERAL, "a[b]c[/b]d[/i]", None, 6),
                ],
                id="no-close-hides-later-tags",
            ),
            pytest.param(
                "[quote][code]x[b][/quote]y",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "quote", None, 0),
                    Token(TokenKind.OPEN, "code", None, 7),
                    Token(TokenKind.LITERAL, "x[b]", None, 13),
                    Token(TokenKind.CLOSE, "quote", None, 17),
                    Token(TokenKind.TEXT, "y", None, 25),
                ],
                id="no-close-ends-at-an-enclosing-close",
            ),
            pytest.param(
                "[quote][code]a[b [/quote] x] after",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "quote", None, 0),
                    Token(TokenKind.OPEN, "code", None, 7),
                    Token(TokenKind.LITERAL, "a[b ", None, 13),
                    Token(TokenKind.CLOSE, "quote", None, 17),
                    Token(TokenKind.TEXT, " x] after", None, 25),
                ],
                id="enclosing-close-behind-a-tag-shaped-match",
            ),
            pytest.param(
                "[b][i]a[/b][code]x[/i]y",
                {"raw_tags": {"code"}, "reopen_budget": 100},
                [
                    Token(TokenKind.OPEN, "b", None, 0),
                    Token(TokenKind.OPEN, "i", None, 3),
                    Token(TokenKind.TEXT, "a", None, 6),
                    Token(TokenKind.CLOSE, "b", None, 7),
                    Token(TokenKind.OPEN, "code", None, 11),
                    Token(TokenKind.LITERAL, "x", None, 17),
                    Token(TokenKind.CLOSE, "i", None, 18),
                    Token(TokenKind.TEXT, "y", None, 22),
                ],
                id="no-close-ends-at-the-close-of-a-reopened-tag",
            ),
            pytest.param(
                "[b][i]a[/b][code]x[/i]y",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "b", None, 0),
                    Token(TokenKind.OPEN, "i", None, 3),
                    Token(TokenKind.TEXT, "a", None, 6),
                    Token(TokenKind.CLOSE, "b", None, 7),
                    Token(TokenKind.OPEN, "code", None, 11),
                    Token(TokenKind.LITERAL, "x[/i]y", None, 17),
                ],
                id="no-close-ignores-a-tag-that-is-not-reopened",
            ),
            pytest.param(
                "[b][i]a[/b][code]x[/i]y",
                {"raw_tags": {"code"}, "reopen_budget": 1},
                [
                    Token(TokenKind.OPEN, "b", None, 0),
                    Token(TokenKind.OPEN, "i", None, 3),
                    Token(TokenKind.TEXT, "a", None, 6),
                    Token(TokenKind.CLOSE, "b", None, 7),
                    Token(TokenKind.OPEN, "code", None, 11),
                    Token(TokenKind.LITERAL, "x[/i]y", None, 17),
                ],
                id="no-close-ignores-a-tag-the-budget-cannot-reopen",
            ),
            pytest.param(
                "[b]a[/b][code][/b]x",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "b", None, 0),
                    Token(TokenKind.TEXT, "a", None, 3),
                    Token(TokenKind.CLOSE, "b", None, 4),
                    Token(TokenKind.OPEN, "code", None, 8),
                    Token(TokenKind.LITERAL, "[/b]x", None, 14),
                ],
                id="no-close-ignores-the-close-of-a-shut-tag",
            ),
            pytest.param(
                "[br]a[b]",
                {"raw_tags": {"br"}, "self_closing_tags": {"br"}},
                [
                    Token(TokenKind.OPEN, "br", None, 0),
                    Token(TokenKind.TEXT, "a", None, 4),
                    Token(TokenKind.OPEN, "b", None, 5),
                ],
                id="self-closing-raw-tag-has-no-raw-content",
            ),
            pytest.param(
                "[php][MP3 / 320][/php]",
                {"raw_tags": {"php"}},
                [
                    Token(TokenKind.OPEN, "php", None, 0),
                    Token(TokenKind.LITERAL, "[MP3 / 320]", None, 5),
                    Token(TokenKind.CLOSE, "php", None, 16),
                ],
                id="brackets-kept",
            ),
            pytest.param(
                "[code][code]inner[/code]outer[/code]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "code", None, 0),
                    Token(TokenKind.LITERAL, "[code]inner", None, 6),
                    Token(TokenKind.CLOSE, "code", None, 17),
                    Token(TokenKind.TEXT, "outer", None, 24),
                    Token(TokenKind.CLOSE, "code", None, 29),
                ],
                id="does-not-nest",
            ),
            pytest.param(
                "before[code]x[/code]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.TEXT, "before", None, 0),
                    Token(TokenKind.OPEN, "code", None, 6),
                    Token(TokenKind.LITERAL, "x", None, 12),
                    Token(TokenKind.CLOSE, "code", None, 13),
                ],
                id="text-before",
            ),
            pytest.param(
                "[code]x[/code]after",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "code", None, 0),
                    Token(TokenKind.LITERAL, "x", None, 6),
                    Token(TokenKind.CLOSE, "code", None, 7),
                    Token(TokenKind.TEXT, "after", None, 14),
                ],
                id="text-after",
            ),
            pytest.param(
                "[quote][code]x[/quote]y[/code]",
                {"raw_tags": {"code"}},
                [
                    Token(TokenKind.OPEN, "quote", None, 0),
                    Token(TokenKind.OPEN, "code", None, 7),
                    Token(TokenKind.LITERAL, "x[/quote]y", None, 13),
                    Token(TokenKind.CLOSE, "code", None, 23),
                ],
                id="own-closing-tag-past-the-parents",
            ),
            pytest.param(
                "[quote][code]x[/quote]y[/code]",
                {"raw_tags": {"code"}, "ends": TagEnds(raw_ends_at_parent=True)},
                [
                    Token(TokenKind.OPEN, "quote", None, 0),
                    Token(TokenKind.OPEN, "code", None, 7),
                    Token(TokenKind.LITERAL, "x", None, 13),
                    Token(TokenKind.CLOSE, "quote", None, 14),
                    Token(TokenKind.TEXT, "y", None, 22),
                    Token(TokenKind.CLOSE, "code", None, 23),
                ],
                id="ends-at-parent",
            ),
            pytest.param(
                "[code]x[/quote]y[/code]",
                {"raw_tags": {"code"}, "ends": TagEnds(raw_ends_at_parent=True)},
                [
                    Token(TokenKind.OPEN, "code", None, 0),
                    Token(TokenKind.LITERAL, "x[/quote]y", None, 6),
                    Token(TokenKind.CLOSE, "code", None, 16),
                ],
                id="ends-at-parent-not-at-a-tag-that-is-not-open",
            ),
            pytest.param(
                "[quote][code]x[/CODE][/quote]",
                {"raw_tags": {"code"}, "ends": TagEnds(raw_ends_at_parent=True)},
                [
                    Token(TokenKind.OPEN, "quote", None, 0),
                    Token(TokenKind.OPEN, "code", None, 7),
                    Token(TokenKind.LITERAL, "x", None, 13),
                    Token(TokenKind.CLOSE, "code", None, 14),
                    Token(TokenKind.CLOSE, "quote", None, 21),
                ],
                id="ends-at-parent-own-closing-tag-first",
            ),
        ],
    )
    def test_tokens(
        self, source: str, options: dict[str, Any], expected: list[Token]
    ) -> None:
        """Keep the content of a raw tag as one text token, and say where it ends."""
        assert _tokenize(source, **options) == expected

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

    def test_none_raw_tags_default(self) -> None:
        """Behave normally when raw_tags is None."""
        tokens_default = _tokenize("[code][b]x[/b][/code]")
        tokens_none = _tokenize("[code][b]x[/b][/code]", raw_tags=None)
        assert tokens_default == tokens_none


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

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[code]x[/code]", [RawContent(6, 7, "code", "own")], id="own"),
            pytest.param(
                "[quote][code]x[/quote]",
                [RawContent(13, 14, "code", "parent")],
                id="parent",
            ),
            pytest.param(
                "[quote][code][/quote]",
                [RawContent(13, 13, "code", "parent")],
                id="parent-empty",
            ),
            pytest.param("[code]x", [RawContent(6, 7, "code", "text")], id="text"),
            pytest.param("[code][/code]", [], id="own-empty"),
        ],
    )
    def test_raw_contents_say_what_ends_them(
        self, source: str, expected: list[RawContent]
    ) -> None:
        """Report each raw content with its tag and what ends it."""
        assert raw_contents(source, {"code"}) == expected

    def test_a_reopened_tag_is_open_around_a_raw_tag(self) -> None:
        """End the content at the closing tag of a tag the parser opens again."""
        assert raw_content_spans("[b][i]x[/b][code]y[/i]z", {"code"}) == [(17, 18)]

    @pytest.mark.parametrize(
        ("raw_ends_at_parent", "expected"),
        [
            pytest.param(False, [(21, 27)], id="taken-by-the-kept-closed-tag"),
            pytest.param(True, [(21, 22)], id="ends-at-the-open-tag"),
        ],
    )
    def test_a_kept_closed_tag_and_an_open_tag_of_one_name(
        self, *, raw_ends_at_parent: bool, expected: list[tuple[int, int]]
    ) -> None:
        """Let ``raw_ends_at_parent`` end the content at the open tag's name."""
        ends = TagEnds(
            no_reopen=frozenset({"u", "b"}), raw_ends_at_parent=raw_ends_at_parent
        )
        source = "[u][b][u]x[/b][plain]a[/u]b[/plain][/u]"
        assert raw_content_spans(source, {"plain"}, ends=ends) == expected

    def test_raw_tag_ends_before_a_closing_tag_a_kept_closed_tag_takes(
        self,
    ) -> None:
        """End the raw tag with an END token, since its parent stays open."""
        tokens = _tokenize(
            "[u][b][u]x[/b][plain]a[/u]b",
            raw_tags={"plain"},
            reopen_budget=100,
            no_reopen=frozenset({"u", "b"}),
            ends=TagEnds(raw_ends_at_parent=True),
        )
        assert tokens[-3:] == [
            Token(TokenKind.END, "plain", None, 22),
            Token(TokenKind.CLOSE, "u", None, 22),
            Token(TokenKind.TEXT, "b", None, 26),
        ]

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[quote][code]x[/quote]y[/code]", [(13, 14)], id="parent"),
            pytest.param("[code]x[/quote]y[/code]", [(6, 16)], id="no-parent"),
            pytest.param("[quote][code]x[/code]y", [(13, 14)], id="own"),
        ],
    )
    def test_raw_content_ends_at_parent(
        self, source: str, expected: list[tuple[int, int]]
    ) -> None:
        """End the content at the closing tag of a tag around it, as tokens do."""
        spans = raw_content_spans(
            source, {"code"}, ends=TagEnds(raw_ends_at_parent=True)
        )
        assert spans == expected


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


class TestParagraphTags:
    """End an unclosed tag that cannot span paragraphs at its first blank line."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "[url=x]a\n\nb",
                (
                    TagNode("url", "x", (TextNode("a", 7),), position=0),
                    TextNode("\n\n", 8),
                    TextNode("b", 10),
                ),
                id="unclosed",
            ),
            pytest.param(
                "[url=x]a\n \nb",
                (
                    TagNode("url", "x", (TextNode("a", 7),), position=0),
                    TextNode("\n \n", 8),
                    TextNode("b", 11),
                ),
                id="blank-line-with-a-space",
            ),
            pytest.param(
                "[url=x]a\r\n\r\nb",
                (
                    TagNode("url", "x", (TextNode("a", 7),), position=0),
                    TextNode("\r\n\r\n", 8),
                    TextNode("b", 12),
                ),
                id="crlf-blank-line",
            ),
            pytest.param(
                "[url=x]a\r\rb",
                (
                    TagNode("url", "x", (TextNode("a", 7),), position=0),
                    TextNode("\r\r", 8),
                    TextNode("b", 10),
                ),
                id="cr-blank-line",
            ),
            pytest.param(
                "[url=x]a\r\nb",
                (TagNode("url", "x", (TextNode("a\r\nb", 7),), position=0),),
                id="one-crlf-is-not-a-blank-line",
            ),
            pytest.param(
                "[url=x]a\n\nb[/url]",
                (TagNode("url", "x", (TextNode("a\n\nb", 7),), position=0),),
                id="closed-spans-paragraphs",
            ),
            pytest.param(
                "[url=x]a\nb",
                (TagNode("url", "x", (TextNode("a\nb", 7),), position=0),),
                id="no-blank-line",
            ),
            pytest.param(
                "[url=x]a [b]b\n\nc",
                (
                    TagNode(
                        "url",
                        "x",
                        (
                            TextNode("a ", 7),
                            TagNode("b", None, (TextNode("b", 12),), position=9),
                        ),
                        position=0,
                    ),
                    TextNode("\n\n", 13),
                    TextNode("c", 15),
                ),
                id="unclosed-tag-inside-ends-at-the-blank-line",
            ),
            pytest.param(
                "[url=x]a [b]b\n\nc[/b] d",
                (
                    TagNode(
                        "url",
                        "x",
                        (
                            TextNode("a ", 7),
                            TagNode("b", None, (TextNode("b\n\nc", 12),), position=9),
                            TextNode(" d", 20),
                        ),
                        position=0,
                    ),
                ),
                id="blank-line-in-a-closed-tag-inside",
            ),
            pytest.param(
                "[url=x][code]a\n\nb[/code]",
                (
                    TagNode(
                        "url",
                        "x",
                        (TagNode("code", None, (TextNode("a\n\nb", 13),), position=7),),
                        position=0,
                    ),
                ),
                id="blank-line-in-a-raw-tag",
            ),
            pytest.param(
                "[x=y]a\n\n[b]b[/b]",
                (TagNode("x", "y", (TextNode("a\n\n[b]b[/b]", 5),), position=0),),
                id="raw-paragraph-tag-is-not-cut",
            ),
            pytest.param(
                "[email=e]m\n\n[url=x]u\n\nrest",
                (
                    TagNode("email", "e", (TextNode("m", 9),), position=0),
                    TextNode("\n\n", 10),
                    TagNode("url", "x", (TextNode("u", 19),), position=12),
                    TextNode("\n\n", 20),
                    TextNode("rest", 22),
                ),
                id="each-unclosed-tag-at-its-own-blank-line",
            ),
        ],
    )
    def test_unclosed_tag_ends_at_blank_line(
        self, text: str, expected: tuple[Node, ...]
    ) -> None:
        """Move what follows the first blank line out of the unclosed tag."""
        nodes = parse(
            text,
            raw_tags={"code", "x"},
            ends=TagEnds(frozenset({"url", "email", "x"})),
        )
        assert nodes == expected

    def test_blank_line_inside_a_tag_kept_as_text_is_not_a_paragraph_end(
        self,
    ) -> None:
        """Keep an unknown tag that holds a blank line whole, inside the link."""
        nodes = parse(
            "[url=x]a [foo=p\n\nq] z",
            known_tags={"url"},
            ends=TagEnds(frozenset({"url"})),
        )
        assert nodes == (
            TagNode(
                "url",
                "x",
                (TextNode("a ", 7), TextNode("[foo=p\n\nq]", 9), TextNode(" z", 19)),
                position=0,
            ),
        )

    def test_tag_names_are_read_in_any_case(self) -> None:
        """Cut a link named in upper case, as tag names are lowercase."""
        nodes = parse("[url=x]a\n\nb", ends=TagEnds(frozenset({"URL"})))
        assert nodes == (
            TagNode("url", "x", (TextNode("a", 7),), position=0),
            TextNode("\n\n", 8),
            TextNode("b", 10),
        )

    def test_reopened_link_ends_at_its_blank_line(self) -> None:
        """End a link opened again after a misnested closing tag at a blank line."""
        nodes = parse(
            "[b][url=x]a[/b] r\n\nz",
            repair=Repair.REOPEN,
            ends=TagEnds(frozenset({"url"})),
        )
        assert nodes == (
            TagNode(
                "b",
                None,
                (TagNode("url", "x", (TextNode("a", 10),), position=3),),
                position=0,
            ),
            TagNode("url", "x", (TextNode(" r", 15),), position=11),
            TextNode("\n\n", 17),
            TextNode("z", 19),
        )

    def test_other_tags_still_run_to_the_end(self) -> None:
        """Leave an unclosed tag that may span paragraphs open to the end."""
        assert parse("[b]a\n\nb", ends=TagEnds(frozenset({"url"}))) == (
            TagNode("b", None, (TextNode("a\n\nb", 3),), position=0),
        )

    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(
                lambda depth: "[url=x]" * depth + "[b]x[/b] " * 20_000 + "\n\nz",
                id="nested-then-tags-then-blank-line",
            ),
            pytest.param(
                lambda depth: "[url=x]a\n\n" * depth + "[b]x[/b] " * 20_000,
                id="nested-each-a-paragraph",
            ),
        ],
    )
    def test_cost_does_not_grow_with_the_unclosed_depth(
        self, build: Callable[[int], str]
    ) -> None:
        """Cut unclosed links nested 99 deep in about the time of one.

        The blank line after many tags is found once while parsing, so the
        tags are not scanned again for each unclosed link.
        """
        assert_cost_independent_of_depth(
            build,
            lambda text: parse(text, ends=TagEnds(frozenset({"url"}))),
            shallow=1,
            deep=99,
        )

    def test_time_is_linear_in_the_text_after_the_cut(self) -> None:
        """Take time linear in the text that moves out of 99 unclosed links."""
        assert_scales_linearly(
            lambda n: "[url=x]" * 99 + "a\n\n" + "[b]x[/b] " * n,
            lambda text: parse(text, ends=TagEnds(frozenset({"url"}))),
            small=5_000,
            large=20_000,
        )


_ITEMS = {
    "*": ItemRule("list"),
    "#": ItemRule("list", line=True),
    "li": ItemRule("ul"),
}


def _item(position: int, *children: Node, name: str = "*") -> TagNode:
    """Build an item node, as the parser builds one."""
    return TagNode(name, None, children, position=position)


_BOTH_LISTS = {"li": ItemRule("ul", also=("ol",))}


class TestItemInSeveralContainers:
    """End an item that belongs to more than one container, as ``li`` does."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[ol][li]a[li]b[/ol]",
                (
                    TagNode(
                        "ol",
                        None,
                        (
                            _item(4, TextNode("a", 8), name="li"),
                            _item(9, TextNode("b", 13), name="li"),
                        ),
                        position=0,
                    ),
                ),
                id="siblings-in-the-second-container",
            ),
            pytest.param(
                "[ul][li]a[ol][li]b[/ol][li]c[/ul]",
                (
                    TagNode(
                        "ul",
                        None,
                        (
                            _item(
                                4,
                                TextNode("a", 8),
                                TagNode(
                                    "ol",
                                    None,
                                    (_item(13, TextNode("b", 17), name="li"),),
                                    position=9,
                                ),
                                name="li",
                            ),
                            _item(23, TextNode("c", 27), name="li"),
                        ),
                        position=0,
                    ),
                ),
                id="a-nested-container-of-the-other-kind-scopes-the-item",
            ),
        ],
    )
    def test_parse(self, source: str, expected: tuple[Node, ...]) -> None:
        """Let a container of either name end the item at the next item."""
        assert parse(source, items=_BOTH_LISTS) == expected

    def test_a_container_that_is_also_an_item_does_not_stop_a_sibling(self) -> None:
        """End a row at the next row, though ``row`` holds cells, as a container."""
        items = {"row": ItemRule("table"), "cell": ItemRule("row")}
        assert parse("[table][row]a[row]b[/table]", items=items) == (
            TagNode(
                "table",
                None,
                (
                    TagNode("row", None, (TextNode("a", 12),), position=7),
                    TagNode("row", None, (TextNode("b", 18),), position=13),
                ),
                position=0,
            ),
        )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[ol][li]a[/ol]", [], id="in-the-second-container"),
            pytest.param(
                "[li]a",
                [("li", "Item outside [ul] or [ol]", 0)],
                id="outside-both-names-them",
            ),
        ],
    )
    def test_reports(self, source: str, expected: list[tuple[str, str, int]]) -> None:
        """Report an item outside every container, and name them all."""
        events: list[RecoveryInfo] = []
        parse(source, on_recovery=events.append, items=_BOTH_LISTS)
        assert [(e.tag, e.message, e.position) for e in events] == expected


_GAZELLE_ITEMS = {
    "*": ItemRule("list", line=True),
    "#": ItemRule("olist", line=True, also=("list",)),
}


def _shape(nodes: tuple[Node, ...]) -> tuple[object, ...]:
    """Reduce nodes to nested ``(name, children)`` pairs and text."""
    return tuple(
        (n.name, _shape(n.children)) if isinstance(n, TagNode) else n.text
        for n in nodes
    )


class TestItemKindsSharingAContainer:
    """Keep each kind of item in its own scope, bounded by the shared container."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[list][#]a[list][#]b[/list][#]c[/list]",
                (
                    (
                        "list",
                        (
                            ("#", ("a", ("list", (("#", ("b",)),)))),
                            ("#", ("c",)),
                        ),
                    ),
                ),
                id="a-nested-list-bounds-the-numbered-items",
            ),
            pytest.param(
                "[list][*]a[list][#]b[/list][*]c[/list]",
                (
                    (
                        "list",
                        (
                            ("*", ("a", ("list", (("#", ("b",)),)))),
                            ("*", ("c",)),
                        ),
                    ),
                ),
                id="a-numbered-list-in-a-bullet-item",
            ),
            pytest.param(
                "[list][#]a[list][*]b[*]c[/list][#]d[/list]",
                (
                    (
                        "list",
                        (
                            (
                                "#",
                                ("a", ("list", (("*", ("b",)), ("*", ("c",))))),
                            ),
                            ("#", ("d",)),
                        ),
                    ),
                ),
                id="a-bullet-list-in-a-numbered-item",
            ),
            pytest.param(
                "[list][#]a[#]b[/list]",
                (("list", (("#", ("a",)), ("#", ("b",)))),),
                id="numbered-siblings",
            ),
            pytest.param(
                "[*]a [#]b",
                (("*", ("a ", ("#", ("b",)))),),
                id="inline-numbered-item-nests-in-a-bullet",
            ),
            pytest.param(
                "[list][*]a [#]b[*]c[/list]",
                (("list", (("*", ("a ", ("#", ("b",)))), ("*", ("c",)))),),
                id="inline-numbered-item-nests-in-a-list-item",
            ),
        ],
    )
    def test_parse(self, source: str, expected: tuple[object, ...]) -> None:
        """Nest an inline item, but never let a nested ``[list]`` merge siblings."""
        assert _shape(parse(source, items=_GAZELLE_ITEMS)) == expected


class TestItems:
    """End items, which have no closing tag, where their rule says."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[list][*]a[*]b[/list]",
                (
                    TagNode(
                        "list",
                        None,
                        (_item(6, TextNode("a", 9)), _item(10, TextNode("b", 13))),
                        position=0,
                    ),
                ),
                id="sibling-and-container-close",
            ),
            pytest.param(
                "[list][*]a[list][*]b[/list][*]c[/list]",
                (
                    TagNode(
                        "list",
                        None,
                        (
                            _item(
                                6,
                                TextNode("a", 9),
                                TagNode(
                                    "list",
                                    None,
                                    (_item(16, TextNode("b", 19)),),
                                    position=10,
                                ),
                            ),
                            _item(27, TextNode("c", 30)),
                        ),
                        position=0,
                    ),
                ),
                id="nested-container-keeps-outer-item-open",
            ),
            pytest.param(
                "[b][*]x[/b]y",
                (TagNode("b", None, (_item(3, TextNode("x", 6)),)), TextNode("y", 11)),
                id="enclosing-close",
            ),
            pytest.param(
                "[*]a[/*] b",
                (_item(0, TextNode("a", 3)), TextNode(" b", 8)),
                id="own-closing-tag",
            ),
            pytest.param(
                "[list][*]a\nb",
                (TagNode("list", None, (_item(6, TextNode("a\nb", 9)),)),),
                id="end-of-text",
            ),
            pytest.param(
                "[*]a\nb",
                (_item(0, TextNode("a", 3)), TextNode("\nb", 4)),
                id="line-break-outside-the-container",
            ),
            pytest.param(
                "[#]a\nb",
                (_item(0, TextNode("a", 3), name="#"), TextNode("\nb", 4)),
                id="line-break",
            ),
            pytest.param(
                "[list][#]a\nb[/list]",
                (TagNode("list", None, (_item(6, TextNode("a\nb", 9), name="#"),)),),
                id="line-item-in-its-container-spans-lines",
            ),
            pytest.param(
                "[#][b]a\nb[/b]\nc",
                (
                    _item(
                        0,
                        TagNode("b", None, (TextNode("a\nb", 6),), position=3),
                        name="#",
                    ),
                    TextNode("\nc", 13),
                ),
                id="line-break-in-a-child-tag",
            ),
            pytest.param(
                "[*]a[#]b",
                (_item(0, TextNode("a", 3)), _item(4, TextNode("b", 7), name="#")),
                id="other-item-of-the-same-container",
            ),
            pytest.param(
                "[list][*]a[li]b[*]c[/list]",
                (
                    TagNode(
                        "list",
                        None,
                        (
                            _item(
                                6,
                                TextNode("a", 9),
                                _item(10, TextNode("b", 14), name="li"),
                            ),
                            _item(15, TextNode("c", 18)),
                        ),
                    ),
                ),
                id="item-of-another-container-does-not-scope",
            ),
            pytest.param(
                "[list][*]a[ul][li]b[*]c[/list]",
                (
                    TagNode(
                        "list",
                        None,
                        (
                            _item(
                                6,
                                TextNode("a", 9),
                                TagNode(
                                    "ul",
                                    None,
                                    (_item(14, TextNode("b", 18), name="li"),),
                                    position=10,
                                ),
                            ),
                            _item(19, TextNode("c", 22)),
                        ),
                    ),
                ),
                id="container-of-another-kind-does-not-scope",
            ),
            pytest.param(
                "[#]a[li]b\nc",
                (
                    _item(
                        0,
                        TextNode("a", 3),
                        _item(4, TextNode("b", 8), name="li"),
                        name="#",
                    ),
                    TextNode("\nc", 9),
                ),
                id="line-break-ends-every-line-ending-item",
            ),
        ],
    )
    def test_parse(self, source: str, expected: tuple[Node, ...]) -> None:
        """Build each item as a tag that holds what comes before its end."""
        assert parse(source, items=_ITEMS, repair=Repair.REOPEN) == expected

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[list][*]a[*]b[/list]", [], id="well-formed"),
            pytest.param("[list][*]a", [("list", "Unclosed tag", 0)], id="unclosed"),
            pytest.param(
                "[list][*]a[*][/list]", [("*", "Empty item", 10)], id="empty-item"
            ),
            pytest.param(
                "[list][*] \n[*]b[/list]", [("*", "Empty item", 6)], id="blank-item"
            ),
            pytest.param(
                "[list]\n[*]a[/list]", [], id="line-break-before-the-first-item"
            ),
            pytest.param(
                "[list]intro[*]a[/list]",
                [("list", "Content outside an item", 6)],
                id="text-before-the-first-item",
            ),
            pytest.param(
                "[list]x [b]y[/b][*]a[/*]z[/list]",
                [
                    ("list", "Content outside an item", 6),
                    ("list", "Content outside an item", 24),
                ],
                id="each-run-outside-items",
            ),
            pytest.param(
                "[*]a", [("*", "Item outside [list]", 0)], id="outside-container"
            ),
            pytest.param("[#]a", [], id="line-item-outside-container"),
            pytest.param(
                "[/list]", [("list", "Orphan closing tag", 0)], id="orphan-close"
            ),
            pytest.param(
                "[list][*][b]a[*]b[/list]",
                [("b", "Unclosed tag", 9)],
                id="tag-left-open-in-an-item",
            ),
            pytest.param(
                "[list][*]a[ul][li]b[*]c[/list]",
                [("ul", "Unclosed tag", 10)],
                id="container-left-open-in-an-item",
            ),
        ],
    )
    def test_reports(self, source: str, expected: list[tuple[str, str, int]]) -> None:
        """Report the mistakes around items, and not the ends of items."""
        events: list[RecoveryInfo] = []
        parse(source, on_recovery=events.append, items=_ITEMS, repair=Repair.REOPEN)
        assert [(e.tag, e.message, e.position) for e in events] == expected

    def test_tag_left_open_is_not_opened_again_in_the_next_item(self) -> None:
        """Keep a later closing tag of a tag that an item ended as text."""
        nodes = parse("[*][b]a[*]b[/b]", items=_ITEMS, repair=Repair.REOPEN)
        assert nodes[1] == _item(7, TextNode("b", 10), TextNode("[/b]", 11))

    def test_line_break_in_a_reopened_tag_does_not_end_the_item(self) -> None:
        """Keep a line item open past a line break in a tag opened again inside it."""
        nodes = parse("[#][b]a[i]b[/b]c\nd", items=_ITEMS, repair=Repair.REOPEN)
        assert [node.name for node in nodes if isinstance(node, TagNode)] == ["#"]
        assert len(nodes) == 1

    def test_container_is_not_opened_again_after_a_closing_tag(self) -> None:
        """End a list at the misnest, with no empty list after it."""
        nodes = parse(
            "[quote][list][*]a[/quote]b[/list]", items=_ITEMS, repair=Repair.REOPEN
        )
        assert nodes[1:] == (TextNode("b", 25),)

    def test_ended_inner_container_takes_the_next_closing_tag(self) -> None:
        """Give the first ``[/list]`` to the inner list, so the outer one goes on."""
        nodes = parse(
            "[list][*]a[quote][list][*]b[/quote][/list][*]c[/list]",
            items=_ITEMS,
            repair=Repair.REOPEN,
        )
        assert len(nodes) == 1
        outer = nodes[0]
        assert isinstance(outer, TagNode)
        assert [child.position for child in outer.children] == [6, 42]

    def test_closing_tag_an_ended_container_takes_does_not_end_raw_content(
        self,
    ) -> None:
        """Run an unclosed raw tag past a ``[/list]`` that the parser drops."""
        nodes = parse(
            "[list][*]a[quote][list][*]b[/quote][code]x[/list]y",
            raw_tags={"code"},
            items=_ITEMS,
            repair=Repair.REOPEN,
        )
        outer = nodes[0]
        assert isinstance(outer, TagNode)
        item = outer.children[0]
        assert isinstance(item, TagNode)
        assert item.children[-1] == TagNode(
            "code", None, (TextNode("x[/list]y", 41),), position=35
        )

    def test_item_is_not_opened_again_after_a_closing_tag(self) -> None:
        """Leave an item ended by its container's closing tag ended."""
        nodes = parse("[list][*]a[/list]b", items=_ITEMS, repair=Repair.REOPEN)
        assert nodes[1] == TextNode("b", 17)

    def test_unclosed_raw_tag_in_an_item_ends_at_the_container(self) -> None:
        """End raw content at the closing tag of the item's container."""
        nodes = parse(
            "[list][*][code]x[*]y[/list]z",
            raw_tags={"code"},
            items=_ITEMS,
            repair=Repair.REOPEN,
        )
        code = TagNode("code", None, (TextNode("x[*]y", 15),), position=9)
        assert nodes == (
            TagNode("list", None, (_item(6, code),), position=0),
            TextNode("z", 27),
        )

    def test_closing_tag_of_an_ended_item_does_not_end_raw_content(self) -> None:
        """Keep raw content past ``[/*]`` once the item it would close has ended."""
        tokens = _tokenize(
            "[list][*]a[/list][code]x[/*]y",
            raw_tags={"code"},
            reopen_budget=1_000,
            items=_ITEMS,
        )
        assert tokens[-1] == Token(TokenKind.LITERAL, "x[/*]y", None, 23)

    def test_item_past_the_cap_gets_no_closing_tag(self) -> None:
        """Add no text closing tag for an item that is text past the cap."""
        source = "[b]" * MAX_NESTING_DEPTH + "[*]x"
        node = parse(source, items=_ITEMS, repair=Repair.CLOSE_TEXT)[0]
        while isinstance(node, TagNode) and isinstance(node.children[0], TagNode):
            node = node.children[0]
        assert isinstance(node, TagNode)
        assert node.children == (TextNode("[*]", 300), TextNode("x", 303))

    def test_item_cut_at_a_blank_line_in_an_unclosed_link(self) -> None:
        """End an item in an unclosed link at its blank line, and report it if empty."""
        events: list[RecoveryInfo] = []
        nodes = parse(
            "[url=x][list][*]\n\nb",
            on_recovery=events.append,
            items=_ITEMS,
            repair=Repair.REOPEN,
            ends=TagEnds(frozenset({"url"})),
        )
        link = TagNode(
            "url", "x", (TagNode("list", None, (_item(13),), position=7),), position=0
        )
        assert nodes == (link, TextNode("\n\n", 16), TextNode("b", 18))
        assert [(e.tag, e.message, e.position) for e in events] == [
            ("*", "Empty item", 13),
            ("list", "Unclosed tag", 7),
            ("url", "Unclosed tag", 0),
        ]

    def test_line_break_in_a_tag_kept_as_text_does_not_end_an_item(self) -> None:
        """End a line item at a line break in its text, not in a tag kept as text."""
        nodes = parse("[#]a[x=1\n2]b\nc", known_tags={"#"}, items=_ITEMS)
        item = _item(
            0, TextNode("a", 3), TextNode("[x=1\n2]", 4), TextNode("b", 11), name="#"
        )
        assert nodes == (item, TextNode("\nc", 12))


def _many_items(n: int) -> str:
    """Build One list of ``n`` items."""
    return "[list]" + "[*]x" * n + "[/list]"


def _nested_lists(n: int) -> str:
    """Build ``n`` lists, each in the one item of the one around it."""
    return "[list][*]x" * n + "[/list]" * n


def _unclosed_lists(n: int) -> str:
    """Build ``n`` nested lists that are never closed."""
    return "[list][*]x" * n


def _items_in_deep_tags(n: int) -> str:
    """Build ``n`` closed items under tags just short of the nesting cap."""
    return "[list]" + "[b]" * (MAX_NESTING_DEPTH - 2) + "[*]x[/*]" * n


class TestItemsStayLinear:
    """Parse items in time that grows linearly with the input."""

    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(_many_items, id="many-items"),
            pytest.param(_nested_lists, id="nested-lists"),
            pytest.param(_unclosed_lists, id="unclosed-lists"),
            pytest.param(_items_in_deep_tags, id="items-under-deep-tags"),
        ],
    )
    def test_time_grows_linearly(self, build: Callable[[int], str]) -> None:
        """Take about as many times as long as the input is longer, not its square."""

        def run(source: str) -> object:
            return parse(source, items=_ITEMS, repair=Repair.REOPEN)

        assert_scales_linearly(build, run, small=2_000, large=16_000)

    def test_cost_does_not_grow_with_depth(self) -> None:
        """Take about as long on items 100 levels deep as on items 10 levels deep."""
        tags = 400

        def build(depth: int) -> str:
            return "[list][*]x" * (depth // 2) + "[*]x" * (tags - depth)

        def run(source: str) -> object:
            return parse(source, items=_ITEMS, repair=Repair.REOPEN)

        assert_cost_independent_of_depth(build, run, shallow=10, deep=MAX_NESTING_DEPTH)
