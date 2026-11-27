"""Test the encoders for URL, HTML and Markdown placeholder values."""

from __future__ import annotations

import hashlib
import string
from urllib.parse import unquote

import pytest
from markdown_it import MarkdownIt

from bbcodex import BBCode
from bbcodex.escape import (
    encode,
    encode_regex_url,
    encode_url,
    encoded_length,
    escape_markdown,
    is_unsafe_url,
    PLACEHOLDER_FILTERS,
)
from tests.conftest import ALL_PRESETS

_SEED = 20261127
_CASES = 200
_ATTR_ALPHABET = "".join(sorted(set(string.punctuation) - set('[]"=') | set("aZ09")))
_URL_ALPHABET = "".join(sorted(set(_ATTR_ALPHABET) - set("&%") | set(" ")))


def _corpus(alphabet: str, seed: int) -> list[str]:
    """Build a fixed corpus of short strings from a hash, so every run is the same."""
    corpus: list[str] = []
    for index in range(_CASES):
        digest = hashlib.sha256(f"{seed}:{index}".encode()).digest()
        length = 1 + digest[0] % 12
        corpus.append(
            "".join(alphabet[b % len(alphabet)] for b in digest[1 : 1 + length])
        )
    return corpus


class TestEncodeUrl:
    """Test percent-encoding of URL values."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("http://a/b c", "http://a/b%20c"),
            ("http://a) [e](http://evil", "http://a%29%20[e]%28http://evil"),
            ("<x>", "%3Cx%3E"),
            ("a\\b", "a%5Cb"),
            ("a\tb\x7f", "a%09b%7F"),
            ("http://a/?q=1&r=%20#top", "http://a/?q=1&r=%20#top"),
        ],
    )
    def test_encodes_characters_that_end_a_destination(
        self, value: str, expected: str
    ) -> None:
        """Encode spaces, controls, angle brackets, parentheses and backslashes."""
        assert encode_url(value) == expected


class TestIsUnsafeUrl:
    """Test the scheme check for link targets and image sources."""

    @pytest.mark.parametrize(
        "value",
        [
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            "  javascript:alert(1)",
            "java\tscript:alert(1)",
            "java\nscript:alert(1)",
            "javascript&#58;alert(1)",
            "&#106;avascript:alert(1)",
            "vbscript:msgbox(1)",
            "data:text/html,<script>alert(1)</script>",
            "DATA:image/svg+xml,x",
        ],
    )
    def test_unsafe_scheme_is_found(self, value: str) -> None:
        """Find an unsafe scheme however a renderer or browser would read it."""
        assert is_unsafe_url(value, image=False)

    @pytest.mark.parametrize(
        "value",
        [
            "https://example.com/",
            "mailto:a@example.com",
            "/relative/javascript:x",
            "javascript-guide.html",
            "data-sheet.pdf",
            "",
        ],
    )
    def test_safe_url_is_kept(self, value: str) -> None:
        """Keep a URL whose scheme can't run code."""
        assert not is_unsafe_url(value, image=False)

    @pytest.mark.parametrize(
        "char",
        [
            pytest.param(" ", id="space"),
            pytest.param("\t", id="tab"),
            pytest.param("\n", id="line-feed"),
            pytest.param("\x00", id="nul"),
            pytest.param("\x1f", id="c0-control"),
            pytest.param("\x7f", id="delete"),
            pytest.param("\x85", id="c1-next-line"),
            pytest.param("\xa0", id="no-break-space"),
            pytest.param("\u1680", id="ogham-space"),
            pytest.param("\u2000", id="en-quad"),
            pytest.param("\u200a", id="hair-space"),
            pytest.param("\u2028", id="line-separator"),
            pytest.param("\u2029", id="paragraph-separator"),
            pytest.param("\u202f", id="narrow-no-break-space"),
            pytest.param("\u3000", id="ideographic-space"),
            pytest.param("\u200b", id="zero-width-space"),
            pytest.param("\ufeff", id="byte-order-mark"),
            pytest.param("\xad", id="soft-hyphen"),
        ],
    )
    @pytest.mark.parametrize("where", ["before", "inside"])
    def test_invisible_character_hides_no_scheme(self, char: str, where: str) -> None:
        """Find ``javascript:`` behind any whitespace, control or format character."""
        url = f"{char}javascript:x" if where == "before" else f"java{char}script:x"
        assert is_unsafe_url(url, image=False)

    @pytest.mark.parametrize(
        ("url", "image", "unsafe"),
        [
            pytest.param("data:image/png;base64,AA", True, False, id="png-in-image"),
            pytest.param("data:image/jpeg,AA", True, False, id="jpeg-in-image"),
            pytest.param("data:image/gif,AA", True, False, id="gif-in-image"),
            pytest.param("data:image/webp,AA", True, False, id="webp-in-image"),
            pytest.param("data:image/png;base64,AA", False, True, id="png-in-link"),
            pytest.param("data:image/svg+xml,AA", True, True, id="svg-in-image"),
            pytest.param("data:image/pngx,AA", True, True, id="unknown-type"),
        ],
    )
    def test_only_raster_data_images_are_safe(
        self, url: str, *, image: bool, unsafe: bool
    ) -> None:
        """Allow a PNG, JPEG, GIF or WebP ``data:`` URL in an image, nothing else."""
        assert is_unsafe_url(url, image=image) is unsafe


class TestEncodeRegexUrl:
    """Test the URL encoding of regex groups."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("https://ok/a b", "https://ok/a%20b"),
            ("javascript:alert(1)", "javascript%3Aalert%281%29"),
            ("javascript&colon;x", "javascript%26colon;x"),
            ("\xa0javascript:x", "\xa0javascript%3Ax"),
        ],
    )
    def test_unsafe_group_becomes_a_relative_path(
        self, value: str, expected: str
    ) -> None:
        """Encode a group, and encode an unsafe one's ``:`` and ``&`` as well."""
        assert encode_regex_url(value) == expected


class TestEscapeMarkdown:
    """Test Markdown escaping of one-line values."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("[x](http://evil)", "\\[x\\](http://evil)"),
            ("a <img src=x> b", "a &lt;img src=x> b"),
            ("a < b", "a < b"),
            ("<1@evil.example>", "&lt;1@evil.example>"),
            ("&copy; & co", "&amp;copy; & co"),
            ("`code`", "\\`code\\`"),
            ("*em* 2 * 3", "\\*em\\* 2 \\* 3"),
            ("snake_case _em_ _ ", "snake_case \\_em\\_ \\_ "),
            ("C:\\path", "C:\\path"),
            ("a\\*b", "a\\\\\\*b"),
            ("ends\\", "ends\\\\"),
            ("ends<", "ends&lt;"),
            ("# not a heading", "# not a heading"),
        ],
    )
    def test_inline_rules(self, value: str, expected: str) -> None:
        """Escape what CommonMark reads as inline syntax, and nothing else."""
        assert escape_markdown(value, line_start=False) == expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("# heading", "\\# heading"),
            ("> quote", "\\> quote"),
            ("- item", "\\- item"),
            ("1. item", "1\\. item"),
            ("2) item", "2\\) item"),
            ("---", "\\---"),
            ("~~~", "\\~~~"),
            ("     code", "code"),
            ("-5 degrees", "-5 degrees"),
            ("#hashtag", "#hashtag"),
        ],
    )
    def test_line_start_rules(self, value: str, expected: str) -> None:
        """Escape the character that would open a block at the start of a line."""
        assert escape_markdown(value, line_start=True) == expected


class TestEncode:
    """Test the dispatch from a filter to its encoding."""

    @pytest.mark.parametrize(
        ("how", "expected"),
        [
            ("raw", '<b> "x" [y]'),
            ("html", "&lt;b&gt; &quot;x&quot; [y]"),
            ("url", "%3Cb%3E%20%22x%22%20[y]"),
            ("image", "%3Cb%3E%20%22x%22%20[y]"),
            (None, '&lt;b> "x" \\[y\\]'),
        ],
    )
    def test_filter_selects_the_encoding(self, how: str | None, expected: str) -> None:
        """Encode one value the way each filter names."""
        assert encode('<b> "x" [y]', how, line_start=False) == expected

    @pytest.mark.parametrize("how", [None, *sorted(PLACEHOLDER_FILTERS)])
    @pytest.mark.parametrize("line_start", [False, True])
    def test_encoded_length_bounds_the_encoding(
        self, how: str | None, *, line_start: bool
    ) -> None:
        """Bound every encoded value of a punctuation-heavy corpus from above."""
        corpus = _corpus(string.printable.strip() + " ", _SEED)
        short = [
            value
            for value in corpus
            if encoded_length(value, how)
            < len(encode(value, how, line_start=line_start))
        ]
        assert short == []


_MD = MarkdownIt("commonmark")


def _shown_author(markdown: str) -> str:
    """Return the text of the first paragraph, as a CommonMark reader shows it."""
    inline = next(token for token in _MD.parse(markdown) if token.type == "inline")
    return "".join(
        child.content for child in inline.children or () if child.type == "text"
    )


def _link_and_text(markdown: str) -> tuple[list[str], list[str]]:
    """Return the decoded link targets and the plain text of one line."""
    children = _MD.parseInline(markdown)[0].children or []
    hrefs = [
        unquote(str(child.attrs.get("href")))
        for child in children
        if child.type == "link_open"
    ]
    return hrefs, [child.content for child in children if child.type == "text"]


class TestRoundTrip:
    """Render attribute values through each preset and read them back."""

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_quote_author_reads_back_as_written(self, preset: str) -> None:
        """Show every corpus value as the quote author's literal text."""
        bb = BBCode(preset=preset)
        shown = {
            value: _shown_author(bb.convert(f"[quote={value}]x[/quote]"))
            for value in _corpus(_ATTR_ALPHABET, _SEED)
        }
        assert {value: s for value, s in shown.items() if s != f"{value}:"} == {}

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_link_target_reads_back_as_written(self, preset: str) -> None:
        """Link every corpus value to itself, with no text leaking out of the link."""
        bb = BBCode(preset=preset)
        read = {
            value: _link_and_text(bb.convert(f"[url={value}]t[/url]"))
            for value in _corpus(_URL_ALPHABET, _SEED + 1)
        }
        assert {v: r for v, r in read.items() if r != ([v], ["t"])} == {}
