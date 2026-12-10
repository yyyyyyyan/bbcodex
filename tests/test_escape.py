"""Test the escaping of plain text and the encoders for placeholder values."""

from __future__ import annotations

import functools
import hashlib
import re
import string
from typing import TYPE_CHECKING
from urllib.parse import unquote

import pytest
from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.gfm import gfm_plugin

from bbcodex import BBCode
from bbcodex.escape import (
    decode_html_entities,
    decode_url_entities,
    encode,
    encode_code_point,
    encode_query,
    encode_regex_url,
    encode_url,
    encoded_length,
    escape_entity_ampersands,
    escape_markdown,
    escape_marked_html,
    escape_marked_line,
    escape_math,
    guard_raw_content,
    html_length_bound,
    is_blank_line,
    is_unsafe_url,
    mark_text,
    math_length_bound,
    needs_escape,
    opens_html_block,
    PLACEHOLDER_FILTERS,
    protect,
    PROTECT_CLOSE,
    PROTECT_OPEN,
    protected_after,
    TEXT_CLOSE,
    TEXT_OPEN,
    VERBATIM_CLOSE,
    VERBATIM_OPEN,
)
from bbcodex.profiles import resolve_preset
from tests.conftest import ALL_PRESETS, assert_scales_linearly

if TYPE_CHECKING:
    from collections.abc import Callable

    from markdown_it.token import Token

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


class TestDecodeHtmlEntities:
    """Decode the HTML entities that a Gazelle site shows as characters."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("It&#39;s &quot;q&quot;", 'It\'s "q"', id="named-and-decimal"),
            pytest.param("&amp; &lt;x&gt;", "& <x>", id="markup-characters"),
            pytest.param("&hellip; &eacute;", "\u2026 \u00e9", id="longer-names"),
            pytest.param("&#91;b&#93;", "[b]", id="brackets"),
            pytest.param("&#x41;", "&#x41;", id="hex-kept"),
            pytest.param("&copy2024", "&copy2024", id="no-semicolon-kept"),
            pytest.param("a & b", "a & b", id="bare-ampersand-kept"),
            pytest.param(
                "&#9; &#123456;", "&#9; &#123456;", id="decimal-out-of-range-kept"
            ),
            pytest.param("&notanentity;", "&notanentity;", id="long-name-kept"),
            pytest.param("&zzzz;", "&zzzz;", id="unknown-name-kept"),
            pytest.param("&#64976;x", "x", id="noncharacter-dropped"),
            pytest.param("plain", "plain", id="no-ampersand"),
            pytest.param("a&#13;b&#10;c", "a b c", id="line-break-is-a-space"),
            pytest.param("a&#8232;b", "a b", id="line-separator-is-a-space"),
            pytest.param(
                f"{protect('&amp;')}&amp;",
                f"{protect('&amp;')}&",
                id="protected-text-kept",
            ),
        ],
    )
    def test_decodes(self, text: str, expected: str) -> None:
        """Decode only short named entities and decimal ones, with a semicolon."""
        assert decode_html_entities(text) == expected

    def test_text_that_starts_protected_is_kept(self) -> None:
        """Decode only after the protected span that the text starts in ends."""
        text = f"&lt;a&gt;{PROTECT_CLOSE}&lt;b&gt;"
        assert decode_html_entities(text, protected=True) == (
            f"&lt;a&gt;{PROTECT_CLOSE}<b>"
        )

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("a&#91;b&#93;", "a%5Bb%5D", id="brackets"),
            pytest.param("&#57344;&#63743;", "%EE%80%80%EF%A3%BF", id="private-use"),
            pytest.param("[::1]&amp;x", "[::1]&x", id="written-brackets-kept"),
            pytest.param("plain", "plain", id="no-entity"),
        ],
    )
    def test_decode_url_entities(self, text: str, expected: str) -> None:
        """Percent-encode a decoded character that bbcodex reads as syntax."""
        assert decode_url_entities(text) == expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            pytest.param("?a=1&amp;b=2", "?a=1&amp;amp;b=2", id="named"),
            pytest.param("&#38;&#x26;", "&amp;#38;&amp;#x26;", id="numeric"),
            pytest.param("?a=1&b=2", "?a=1&b=2", id="no-entity"),
        ],
    )
    def test_escape_entity_ampersands(self, value: str, expected: str) -> None:
        """Escape the ``&`` of each entity reference, and only those."""
        assert escape_entity_ampersands(value) == expected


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


class TestEncodeQuery:
    """Test the encoding of one component of a query string."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            pytest.param("Tom & Jerry", "Tom%20%26%20Jerry", id="ampersand"),
            pytest.param("a+b#c=d/e?f", "a%2Bb%23c%3Dd%2Fe%3Ff", id="separators"),
            pytest.param("\u00e9 \u00fc", "%C3%A9%20%C3%BC", id="non-ascii"),
            pytest.param("a-b._c~D9", "a-b._c~D9", id="unreserved"),
            pytest.param("100%", "100%25", id="percent"),
            pytest.param("%41 %", "%2541%20%25", id="percent-then-escapes"),
            pytest.param("[a]\x00\x7f", "%5Ba%5D%00%7F", id="controls"),
            pytest.param("\ud800", "%3F", id="lone-surrogate"),
            pytest.param("", "", id="empty"),
        ],
    )
    def test_encodes_all_but_unreserved_characters(
        self, value: str, expected: str
    ) -> None:
        """Encode a character that could end the component or start another."""
        assert encode_query(value) == expected

    def test_encoded_length_bounds_non_ascii_text(self) -> None:
        """Bound the length of a value whose characters grow to four bytes."""
        for value in ("a\u00e9\u20ac\U0001f600", "[[[]]]", "a-b_c"):
            assert encoded_length(value, "query") >= len(
                encode(value, "query", line_start=False)
            )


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


def _raw(text: str) -> str:
    """Mark text as raw content, as a code tag's lines are."""
    return f"{VERBATIM_OPEN}{text}{VERBATIM_CLOSE}"


def _text(text: str) -> str:
    """Mark text as the input's text, which is escaped."""
    return f"{TEXT_OPEN}{text}{TEXT_CLOSE}"


class TestGuardRawContent:
    """Keep raw content as written only where a code block or a code span holds it."""

    @pytest.mark.parametrize(
        "lines",
        [
            pytest.param(["```", _raw("<b>"), "```"], id="fence"),
            pytest.param(
                ["   ```html", _raw("<b>"), "   ```"], id="fence-three-spaces"
            ),
            pytest.param(["> ```", f"> {_raw('<b>')}", "> ```"], id="fence-in-a-quote"),
            pytest.param(
                ["- a", "", "  ```", f"  {_raw('<b>')}", "  ```"], id="fence-in-an-item"
            ),
            pytest.param(
                ["- ```", f"  {_raw('<b>')}", "  ```"], id="fence-opens-an-item"
            ),
            pytest.param(
                ["1. a", "2. ```", f"   {_raw('<b>')}", "   ```"],
                id="fence-opens-a-later-item",
            ),
            pytest.param(
                ["- 1. a", "  2. ```", f"     {_raw('<b>')}", "     ```"],
                id="fence-opens-a-later-item-in-an-item",
            ),
            pytest.param(
                ["- > ```", f"  > {_raw('<b>')}", "  > ```"],
                id="fence-in-a-quote-in-an-item",
            ),
            pytest.param(
                ["> - ```", f">   {_raw('<b>')}", ">   ```"],
                id="fence-in-an-item-in-a-quote",
            ),
            pytest.param(
                ["    1. a", "2. ```", f"   {_raw('<b>')}", "   ```"],
                id="fence-opens-an-item-after-indented-code",
            ),
            pytest.param(
                ["<div>", "", "```", _raw("<b>"), "```"],
                id="fence-after-an-html-block",
            ),
            pytest.param([f"a `{_raw('<b>')}` b"], id="code-span"),
            pytest.param([f"``{_raw('a`b')}``"], id="code-span-around-a-backtick"),
        ],
    )
    def test_keeps_protected_raw_content(self, lines: list[str]) -> None:
        """Leave raw content that a real code block or code span holds as it is."""
        assert guard_raw_content(lines) == lines

    @pytest.mark.parametrize(
        "lines",
        [
            pytest.param(["\t```", _raw("<b>"), "```"], id="tab"),
            pytest.param(["\u00a0```", _raw("<b>"), "```"], id="no-break-space"),
            pytest.param(["    ```", _raw("<b>"), "    ```"], id="four-spaces"),
            pytest.param(["## ```", _raw("<b>"), "```"], id="heading"),
            pytest.param(["| ```", _raw("<b>"), "```"], id="table-cell"),
            pytest.param([f"{_text('a')}```", _raw("<b>"), "```"], id="after-text"),
            pytest.param(["@```", _raw("<b>"), "```"], id="after-template-text"),
            pytest.param(["```a`b", _raw("<b>"), "```"], id="backtick-in-info"),
            pytest.param(
                ["- - -", "    ```", f"    {_raw('<b>')}", "    ```"],
                id="four-spaces-after-a-thematic-break",
            ),
            pytest.param(
                ["-     ```", f"      {_raw('<b>')}", "      ```"],
                id="five-spaces-after-a-list-marker",
            ),
            pytest.param(
                ["<!--", "", "```", _raw("<b>"), "```"], id="in-an-html-comment"
            ),
            pytest.param(
                ["<pre>", "", "```", _raw("<b>"), "```"], id="in-an-html-pre-block"
            ),
        ],
    )
    def test_degrades_a_fence_that_opens_nothing(self, lines: list[str]) -> None:
        """Mark the raw content of a broken fence as text, and its fences too."""
        guarded = guard_raw_content(lines)
        unmarked = [
            re.sub(f"{TEXT_OPEN}[^{TEXT_CLOSE}]*{TEXT_CLOSE}", "", x) for x in guarded
        ]
        assert VERBATIM_OPEN not in "".join(guarded)
        assert not any("```" in line for line in unmarked)

    @pytest.mark.parametrize(
        ("lines", "expected"),
        [
            pytest.param(
                ["> ```", f"> {_raw('a')}", _raw("<b>")],
                ["> ```", f"> {_raw('a')}", _text("<b>")],
                id="quote-ends-before-the-line",
            ),
            pytest.param(
                ["- ```", f"  {_raw('a')}", _raw("<b>")],
                ["- ```", f"  {_raw('a')}", _text("<b>")],
                id="item-ends-before-the-line",
            ),
            pytest.param([_raw("<b>")], [_text("<b>")], id="no-code-span"),
            pytest.param(
                [f"`{_raw('<b>')}``"], [f"`{_text('<b>')}``"], id="unclosed-code-span"
            ),
            pytest.param(
                [f"`{_raw('a`<b>')}`"],
                [f"`{_text('a`<b>')}`"],
                id="raw-backtick-closes-the-span-early",
            ),
            pytest.param(
                ["a", "2. ```", _raw("<b>"), "```"],
                ["a", f"2. {_text('```')}", _text("<b>"), _text("```")],
                id="ordered-two-after-a-paragraph-line",
            ),
            pytest.param(
                ["<div>", "```", _raw("<b>"), "```"],
                ["<div>", "", "```", _raw("<b>"), "```"],
                id="blank-line-ends-an-html-block-before-a-fence",
            ),
            pytest.param(
                ["<div>", ">", "```", _raw("<b>"), "```"],
                ["<div>", "", ">", "```", _raw("<b>"), "```"],
                id="blank-line-ends-an-html-block-before-a-quote",
            ),
            pytest.param(
                ["> <div>", "> ```", f"> {_raw('<b>')}", "> ```"],
                ["> <div>", ">", "> ```", f"> {_raw('<b>')}", "> ```"],
                id="blank-line-ends-an-html-block-in-a-quote",
            ),
            pytest.param(
                ["<b>a</b>", "2. ```", f"   {_raw('<b>')}", "   ```"],
                ["<b>a</b>", "", "2. ```", f"   {_raw('<b>')}", "   ```"],
                id="blank-line-ends-an-html-block-before-an-item",
            ),
            pytest.param(
                ["<div>", "a", ""], ["<div>", "a", ""], id="text-stays-in-an-html-block"
            ),
            pytest.param(
                [f"{_text('  ')}```", _raw("<b>"), "```"],
                ["  ```", _raw("<b>"), "```"],
                id="input-spaces-before-a-fence-kept",
            ),
            pytest.param(
                [f"{_text('      ')}```", f"      {_raw('<b>')}", "```"],
                ["   ```", f"      {_raw('<b>')}", "```"],
                id="input-spaces-before-a-fence-cut-to-three",
            ),
            pytest.param(
                [f"{_text('      ')}```", f"  {_raw('<b>')}", "```"],
                ["  ```", f"  {_raw('<b>')}", "```"],
                id="input-spaces-before-a-fence-cut-to-the-next-line",
            ),
            pytest.param(
                ["- a", f"  {_text('    ')}```", f"     {_raw('<b>')}", "  ```"],
                ["- a", "     ```", f"     {_raw('<b>')}", "  ```"],
                id="input-spaces-before-a-fence-in-an-item-cut-to-three",
            ),
        ],
    )
    def test_guards_raw_content(self, lines: list[str], expected: list[str]) -> None:
        """Mark raw content as text where its block or span ended or never began."""
        assert guard_raw_content(lines) == expected


class TestHtmlBlockLines:
    """Find the lines that open a CommonMark HTML block, and the blank ones."""

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            pytest.param("<div>", True, id="block-tag"),
            pytest.param("> <table>", True, id="block-tag-in-a-quote"),
            pytest.param("<sub>  ", True, id="lone-tag"),
            pytest.param('<a href="x">', True, id="lone-tag-with-attribute"),
            pytest.param("</sub>", True, id="lone-closing-tag"),
            pytest.param("<sub>text", False, id="tag-with-text"),
            pytest.param("text", False, id="text"),
        ],
    )
    def test_opens_html_block(self, line: str, *, expected: bool) -> None:
        """Count a block tag, or a lone tag wherever it is, as opening a block."""
        assert opens_html_block(line) is expected

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            ("", True),
            ("  ", True),
            ("> ", True),
            (">", True),
            ("> x", False),
            ("- ", False),
        ],
    )
    def test_is_blank_line(self, line: str, *, expected: bool) -> None:
        """Count a line with only quote markers as blank."""
        assert is_blank_line(line) is expected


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
            ("Wow!", "Wow\\!"),
            ("a!b ! c", "a!b ! c"),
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
            ("query", "%3Cb%3E%20%22x%22%20%5By%5D"),
            ("codepoint", '&lt;b> "x" \\[y\\]'),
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


class TestEncodeCodePoint:
    """Test the ``codepoint`` filter, which writes the character of a hex code point."""

    @pytest.mark.parametrize(
        ("value", "expected", "shown"),
        [
            pytest.param("2665", "&#x2665;", "\u2665", id="heart"),
            pytest.param("02665", "&#x2665;", "\u2665", id="leading-zero"),
            pytest.param("1f600", "&#x1F600;", "\U0001f600", id="astral"),
            pytest.param("200D", "&#x200D;", "\u200d", id="joiner-kept"),
            pytest.param("202E", "", "", id="override-dropped"),
            pytest.param("200e", "", "", id="mark-dropped"),
            pytest.param("2066", "", "", id="isolate-dropped"),
            pytest.param("zz", "zz", "zz", id="not-hex"),
            pytest.param("0", "0", "0", id="null"),
            pytest.param("D800", "D800", "D800", id="surrogate"),
            pytest.param("110000", "110000", "110000", id="past-the-last"),
            pytest.param("0002665", "0002665", "0002665", id="seven-digits"),
            pytest.param("41;<b>", "41;&lt;b>", "41;<b>", id="markup"),
        ],
    )
    def test_value(self, value: str, expected: str, shown: str) -> None:
        """Write a reference, nothing for a direction control, or the value as text."""
        encoded = encode_code_point(value, line_start=False)
        assert (encoded, _shown_author(f"a{encoded}b")) == (expected, f"a{shown}b")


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
        """Link every corpus value to itself, trimmed, with no text leaking out."""
        bb = BBCode(preset=preset)
        read = {
            value: _link_and_text(bb.convert(f"[url={value}]t[/url]"))
            for value in _corpus(_URL_ALPHABET, _SEED + 1)
        }
        assert {v: r for v, r in read.items() if r != ([v.strip()], ["t"])} == {}


def _marked(text: str) -> str:
    """Wrap one span of plain text in text markers, as ``mark_text`` does."""
    return f"{TEXT_OPEN}{text}{TEXT_CLOSE}"


class TestMarkText:
    """Test how a text node's plain text is marked for escaping."""

    def test_text_can_start_protected(self) -> None:
        """Keep text up to the closing mark as written, when it starts protected."""
        text = f"_a_{PROTECT_CLOSE}b"
        assert mark_text(text, protected=True) == f"_a_{_marked('b')}"

    @pytest.mark.parametrize(
        ("text", "protected", "expected"),
        [
            pytest.param("a", True, True, id="no-mark-inside"),
            pytest.param("a", False, False, id="no-mark-outside"),
            pytest.param(f"{PROTECT_OPEN}a", False, True, id="opens"),
            pytest.param(f"a{PROTECT_CLOSE}b", True, False, id="closes"),
            pytest.param(f"{PROTECT_OPEN}a{PROTECT_CLOSE}", False, False, id="both"),
        ],
    )
    def test_protection_carries_past_the_text(
        self, text: str, *, protected: bool, expected: bool
    ) -> None:
        """Report whether a protected span is still open after the text."""
        assert protected_after(text, protected=protected) is expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("a b", _marked("a b"), id="one-line"),
            pytest.param("  a\u00a0 ", _marked("  a\u00a0 "), id="edges-inside"),
            pytest.param(
                "a\n    b", f"{_marked('a')}\n{_marked('    b')}", id="each-line"
            ),
            pytest.param(" \n\n", f"{_marked(' ')}\n\n", id="whitespace"),
            pytest.param(
                f"{PROTECT_OPEN}## {PROTECT_CLOSE}a",
                f"## {_marked('a')}",
                id="protected",
            ),
        ],
    )
    def test_marks_each_line_of_plain_text(self, text: str, expected: str) -> None:
        """Mark every line of plain text, and copy protected text as written."""
        assert mark_text(text) == expected


class TestEscapeMarkdownMixedCharacters:
    """Test the characters escaped anywhere, mixed with those that need neighbours."""

    @pytest.mark.parametrize(
        ("value", "line_start", "syntax", "expected"),
        [
            pytest.param(
                "a*b`c[d]e_f_g\\h<i&amp;",
                False,
                frozenset(),
                "a\\*b\\`c\\[d\\]e_f_g\\h&lt;i&amp;amp;",
                id="every-kind",
            ),
            pytest.param(
                "[x]*_[y]_*[z]",
                False,
                frozenset(),
                "\\[x\\]\\*\\_\\[y\\]\\_\\*\\[z\\]",
                id="always-between-underscores",
            ),
            pytest.param(
                "[[[]]]**``",
                False,
                frozenset(),
                "\\[\\[\\[\\]\\]\\]\\*\\*\\`\\`",
                id="runs",
            ),
            pytest.param(
                "* [a] *b*",
                True,
                frozenset(),
                "\\* \\[a\\] \\*b\\*",
                id="marker-is-always-escaped",
            ),
            pytest.param(
                "- `x` [y]",
                True,
                frozenset(),
                "\\- \\`x\\` \\[y\\]",
                id="marker-is-not",
            ),
            pytest.param(
                "1. [a] *b",
                True,
                frozenset(),
                "1\\. \\[a\\] \\*b",
                id="ordered-marker",
            ),
            pytest.param(
                "~~a~~ [b] ==c== `d`",
                False,
                frozenset({"strikethrough", "highlight"}),
                "\\~\\~a\\~\\~ \\[b\\] \\==c\\== \\`d\\`",
                id="flavor-syntax",
            ),
            pytest.param(
                "[a]\\[b\\]",
                False,
                frozenset(),
                "\\[a\\]\\\\\\[b\\\\\\]",
                id="backslash-before-a-bracket",
            ),
            pytest.param(
                "_" * 5, False, frozenset(), "\\_" * 5, id="adjacent-underscores"
            ),
            pytest.param("", False, frozenset(), "", id="empty"),
        ],
    )
    def test_escapes(
        self, value: str, *, line_start: bool, syntax: frozenset[str], expected: str
    ) -> None:
        """Escape each character as its own rule says, whichever others are near."""
        assert escape_markdown(value, line_start=line_start, syntax=syntax) == expected

    @pytest.mark.parametrize("value", ["_", "_*", "<", "&a", "a_b*c_d"])
    def test_many_neighbour_characters_take_linear_time(self, value: str) -> None:
        """Take about four times as long on four times the text.

        Each character that depends on its neighbours cuts the text, so a
        cost for every cut that doesn't shrink with the text would show here.
        """
        assert_scales_linearly(
            lambda n: value * n,
            lambda text: escape_markdown(text, line_start=False),
            small=10_000,
            large=40_000,
        )


class TestEscapeMarked:
    """Test the escaping of marked text with the rendered line around it."""

    @pytest.mark.parametrize(
        ("markdown", "expected"),
        [
            pytest.param(
                "**" + _marked("x\\") + "**", "**x\\\\**", id="backslash-before-bold"
            ),
            pytest.param(
                "**" + _marked("x\\") + "** ", "**x\\\\** ", id="before-bold-space"
            ),
            pytest.param(f"> {_marked('# x')}", "> \\# x", id="after-quote-marker"),
            pytest.param(f"- {_marked('1. x')}", "- 1\\. x", id="after-list-marker"),
            pytest.param(f"**{_marked('# x')}**", "**# x**", id="mid-line"),
            pytest.param(_marked("    code"), "   code", id="indent"),
            pytest.param(_marked("\tcode"), "   code", id="tab"),
            pytest.param(
                f"{_marked('    ')}**x**", "   **x**", id="indent-before-a-tag"
            ),
            pytest.param(f"> {_marked('    x')}", ">    x", id="indent-in-a-quote"),
            pytest.param(f"x{_marked('_y')}", "x_y", id="intraword-with-template"),
            pytest.param(_marked("a <b"), "a &lt;b", id="html"),
            pytest.param("*generated* [x](y)", "*generated* [x](y)", id="unmarked"),
        ],
    )
    def test_escapes_with_the_line_in_view(self, markdown: str, expected: str) -> None:
        """Escape a marked span by its real neighbours and its real line start."""
        assert escape_marked_line(markdown, frozenset()) == expected

    @pytest.mark.parametrize(
        ("syntax", "text", "expected"),
        [
            ("strikethrough", "~~a~~ b ~ c", "\\~\\~a\\~\\~ b ~ c"),
            ("tables", "--- | ---", "--- \\| ---"),
            ("math", "$5", "\\$5"),
            ("superscript", "x^2", "x\\^2"),
            ("reddit_spoiler", "a >!b!< c", "a \\>!b!< c"),
            ("highlight", "==a==", "\\==a\\=="),
            ("obsidian_comments", "%%a%%", "\\%%a\\%%"),
            ("obsidian_tags", "a #tag #1", "a \\#tag #1"),
            ("obsidian_tags", "#1984y #über", "\\#1984y \\#über"),
            ("obsidian_block_ids", "^id", "\\^id"),
            ("obsidian_block_ids", "a ^id", "a \\^id"),
        ],
    )
    def test_flavor_syntax_is_escaped_only_where_named(
        self, syntax: str, text: str, expected: str
    ) -> None:
        """Escape a flavor extension's syntax when the preset names it, else not."""
        marked = _marked(text)
        assert (
            escape_marked_line(marked, frozenset({syntax})),
            escape_marked_line(marked, frozenset()),
        ) == (expected, text)

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            pytest.param(_marked("a line"), False, id="plain-text"),
            pytest.param(f"**{_marked('a line')}**", False, id="template-markup"),
            pytest.param(f"- {_marked('item')}", False, id="list-item"),
            pytest.param("``` code", False, id="no-text"),
            pytest.param(_marked("a *b*"), True, id="special-in-text"),
            pytest.param(_marked("a | b"), True, id="pipe-in-text"),
            pytest.param(f"- {_marked('1. x')}", True, id="marker-after-prefix"),
            pytest.param(_marked("- x"), True, id="marker-at-start"),
            pytest.param(_marked("    x"), True, id="code-indent"),
            pytest.param(f"<td>{VERBATIM_OPEN}x{VERBATIM_CLOSE}", True, id="verbatim"),
        ],
    )
    def test_needs_escape_finds_every_line_with_an_escape(
        self, line: str, *, expected: bool
    ) -> None:
        """Send a line to the escaper only when its text may need an escape."""
        assert needs_escape(line) is expected

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            pytest.param(
                f"<td>{_marked('*a* <b>')}", "<td>*a* &lt;b&gt;", id="opening-tag"
            ),
            pytest.param(
                f"</details> {_marked('*y*')}", "</details> *y*", id="closing-tag"
            ),
            pytest.param(f"> <div>{_marked('*a*')}", "> <div>*a*", id="in-a-quote"),
            pytest.param(
                f"<div>{VERBATIM_OPEN}<b>{VERBATIM_CLOSE}",
                "<div>&lt;b&gt;",
                id="verbatim",
            ),
            pytest.param(f"<u>{_marked('*a*')}</u>", "<u>\\*a\\*</u>", id="inline-tag"),
            pytest.param(_marked("<div>*a*"), "&lt;div>\\*a\\*", id="text-tag"),
        ],
    )
    def test_html_block_line_is_escaped_for_html(
        self, line: str, expected: str
    ) -> None:
        """Escape the text on a line that opens an HTML block for HTML, not Markdown."""
        assert escape_marked_line(line, frozenset()) == expected

    def test_html_escapes_only_the_marked_text(self) -> None:
        """Escape plain text in an HTML block for HTML, and leave the tags."""
        html = escape_marked_html(f"<td>{_marked('a & <b>')}</td>")
        assert html == "<td>a &amp; &lt;b&gt;</td>"

    @pytest.mark.parametrize(
        ("tex", "expected"),
        [
            pytest.param("a $$ b", "a $ $ b", id="dollar-run"),
            pytest.param("a<b", "a< b", id="html"),
            pytest.param("[x](y)", "[x] (y)", id="link"),
            pytest.param("a\n\nb", "a b", id="line-breaks"),
            pytest.param("$x$", " $x$ ", id="edges"),
            pytest.param("x\\", "x\\ ", id="trailing-backslash"),
        ],
    )
    def test_math_stays_inside_its_block(self, tex: str, expected: str) -> None:
        """Break what would end a ``$$`` block, with spaces that TeX ignores."""
        assert escape_math(_marked(tex)) == expected

    @pytest.mark.parametrize(
        ("bound", "escape"),
        [
            pytest.param(html_length_bound, escape_marked_html, id="html"),
            pytest.param(math_length_bound, escape_math, id="math"),
        ],
    )
    def test_bound_holds_over_the_corpus(
        self, bound: Callable[[str], int], escape: Callable[[str], str]
    ) -> None:
        """Bound the escaped length of every marked corpus value from above."""
        corpus = [_marked(v) for v in _corpus(string.printable.strip() + " ", _SEED)]
        assert [v for v in corpus if bound(v) < len(escape(v))] == []


_READERS: dict[str, Callable[[], MarkdownIt]] = {
    "commonmark": lambda: MarkdownIt("commonmark"),
    "gfm": lambda: MarkdownIt("commonmark").use(gfm_plugin),
    "github": lambda: MarkdownIt("commonmark").use(gfm_plugin, dollarmath=True),
    "reddit": lambda: MarkdownIt("commonmark").enable(["table", "strikethrough"]),
    "obsidian": lambda: (
        MarkdownIt("commonmark", {"tasklists": True})
        .enable(["table", "strikethrough"])
        .use(dollarmath_plugin, allow_blank_lines=False)
        .use(footnote_plugin)
    ),
}
"""A reader for each preset's flavor, from markdown-it-py and its plugins.

``gfm_plugin`` reads tables, single and double tilde strikethrough, task
lists, alerts, extended autolinks and footnotes, and ``github`` adds dollar
math. ``obsidian`` reads tables, strikethrough, task lists, dollar math and
footnotes, and ``reddit`` tables and strikethrough.
"""
_PARSED_SYNTAX = {
    "tables": ("| a | b |\n| --- | --- |", "table_open"),
    "strikethrough": ("~~a~~", "s_open"),
    "math": ("$a$", "math_inline"),
    "autolinks": ("see www.example.com", "link_open"),
}
"""Each flavor extension that the readers parse, with a source and its token."""
_READER_FEATURES: dict[str, tuple[str, Callable[[Token], bool]]] = {
    "task lists": ("- [ ] task", lambda t: t.attrs.get("class") == "task-list-item"),
    "alerts": ("> [!NOTE]\n> text", lambda t: t.type == "alert_open"),
    "footnotes": ("a[^1]\n\n[^1]: note", lambda t: t.type == "footnote_ref"),
}
"""Flavor features that no ``syntax`` name covers, each with a source and its token."""
_PRESET_FEATURES = {
    "gfm": ("task lists", "alerts", "footnotes"),
    "github": ("task lists", "alerts", "footnotes"),
    "obsidian": ("task lists", "footnotes"),
}
"""The features of ``_READER_FEATURES`` that each preset's reader parses."""


class TestHeadingClosingSequence:
    """Keep a ``#`` that ends a heading's text, which Markdown would drop."""

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            pytest.param(f"# {_marked('Title #')}", "# Title \\#", id="space"),
            pytest.param(f"## {_marked('a\t##')}", "## a\t\\##", id="tab-and-run"),
            pytest.param(f"# {_marked('#')}", "# \\#", id="only-a-hash"),
            pytest.param(f"> ### {_marked('q #')}", "> ### q \\#", id="in-a-quote"),
            pytest.param(
                f"# {_marked('a #\u00a0')}", "# a \\#\u00a0", id="no-break-space-after"
            ),
            pytest.param(
                f"    # {_marked('in indented code #')}",
                "    # in indented code #",
                id="indented-code",
            ),
            pytest.param(f"- ## {_marked('item #')}", "- ## item \\#", id="in-an-item"),
            pytest.param(f"# {_marked('C#')}", "# C#", id="no-space-before"),
            pytest.param(f"# {_marked('a # b')}", "# a # b", id="not-at-the-end"),
            pytest.param(_marked("# a #"), "\\# a #", id="marker-in-the-text"),
            pytest.param(f"{_marked('a')} #", "a #", id="hash-from-the-template"),
        ],
    )
    def test_closing_run_in_the_text_is_escaped(self, line: str, expected: str) -> None:
        """Escape the run's first ``#`` only on a heading that a template opened."""
        assert escape_marked_line(line, frozenset()) == expected


@functools.cache
def _reader(preset: str) -> MarkdownIt:
    """Build the reader for the Markdown flavor that a preset writes."""
    return _READERS[preset]()


_TEXT_ALPHABETS = {
    "no-close-bracket": "".join(
        sorted(set(string.punctuation) - set("]") | set("aZ09 "))
    ),
    "no-open-bracket": "".join(
        sorted(set(string.punctuation) - set("[") | set("aZ09 "))
    ),
}
"""Punctuation-heavy text that lacks one bracket, so no corpus string is a tag.

The second alphabet keeps ``](``, which closes a link.
"""
_TEXT_TOKENS = frozenset(
    {"paragraph_open", "paragraph_close", "inline", "text", "hardbreak"}
)
"""What a paragraph of text reads as, with its line breaks as hard breaks."""
_QUOTE_TOKENS = _TEXT_TOKENS | {"blockquote_open", "blockquote_close", "softbreak"}
_BOLD_TOKENS = _TEXT_TOKENS | {"strong_open", "strong_close"}
_BREAKS = frozenset({"softbreak", "hardbreak"})


def _read_back(markdown: str, preset: str) -> tuple[frozenset[str], list[str]]:
    """Return the token types the preset's reader finds, and the text lines it shows."""
    tokens = _reader(preset).parse(markdown)
    types = {token.type for token in tokens}
    shown: list[str] = []
    for token in tokens:
        children = token.children or []
        types.update(child.type for child in children)
        shown.append(
            "".join(
                "\n" if child.type in _BREAKS else child.content
                for child in children
                if child.type in {"text", *_BREAKS}
            )
        )
    lines = "\n".join(shown).split("\n")
    return frozenset(types), [line.strip() for line in lines if line.strip()]


def _text_sources(alphabet: str) -> list[str]:
    """Join the text corpus three strings to a source, so line starts are tested."""
    corpus = _corpus(alphabet, _SEED + 2)
    return ["\n".join(corpus[i : i + 3]) for i in range(0, len(corpus) - 2, 3)]


def _indents(lines: list[str]) -> list[int]:
    """Measure the leading spaces of each non-blank line, capped at three."""
    return [min(len(line) - len(line.lstrip(" ")), 3) for line in lines if line.strip()]


def _lines(source: str) -> list[str]:
    """Return the non-blank lines of a source, as a reader shows them."""
    return [line.strip() for line in source.split("\n") if line.strip()]


def _shows(
    read: tuple[frozenset[str], list[str]], allowed: frozenset[str], source: str
) -> bool:
    """Tell whether a reader found only ``allowed`` tokens and the source's lines."""
    types, lines = read
    return types <= allowed and lines == _lines(source)


_FLAVOR_SOURCES = (
    "- [ ] task",
    "1. [ ] task",
    "a[^1] b\n[^1]: note",
    "> [!NOTE]\n> text",
    "[!NOTE] text",
    "$x$ and $$y$$",
    "~x~ and ~~y~~",
    "| a | b |\n| --- | --- |",
    "==hi== a ==b==",
    "%%c%%",
    "#tag a #b/c #1",
    "a ^block-id",
    "x^2 ^(up)",
    "a >!b!< c",
)
"""Text that would form a flavor's syntax if it were not escaped.

Each holds both brackets, which no corpus string does, so the readers also
see task lists, footnotes and alerts.
"""
_UNPARSED_STARTS = {
    "highlight": re.compile(r"(?P<open>=)(?==)"),
    "obsidian_comments": re.compile(r"(?P<open>%)(?=%)"),
    "obsidian_tags": re.compile(
        r"(?:^|(?<=\s))(?P<open>#)(?=[\w/-]*(?:[^\W\d]|[/-]))", re.MULTILINE
    ),
    "obsidian_block_ids": re.compile(
        r"(?:^|(?<=[ \t]))(?P<open>\^)[A-Za-z0-9-]+[ \t]*$", re.MULTILINE
    ),
    "superscript": re.compile(r"(?P<open>\^)"),
    "reddit_spoiler": re.compile(r"(?P<open>>)(?=!)"),
    "wikilinks": re.compile(r"(?P<open>\[)(?=\[)"),
    "callouts": re.compile(r"^(?:[ \t]*>[ \t]?)+(?P<open>\[)!", re.MULTILINE),
}
"""Where each syntax that no reader parses opens, at the group ``open``.

Wikilinks and Obsidian callouts are checked under every preset, the rest
under the presets that name them in ``syntax``.
"""
_EVERY_PRESET = frozenset({"wikilinks", "callouts"})
_QUOTED_CALLOUTS = {
    "[quote][!NOTE]\ntext[/quote]": ["[!NOTE]", "text"],
    "[quote][!WARNING] title\ntext[/quote]": ["[!WARNING] title", "text"],
    "[quote][!note]- folded\ntext[/quote]": ["[!note]- folded", "text"],
    "[quote][quote][!TIP]\nx[/quote][/quote]": ["[!TIP]", "x"],
}
"""A callout marker as the first line of a quote, with the lines a reader shows.

The quote prefix comes from the template, so only escaping the marker
keeps a GitHub alert or an Obsidian callout from forming.
"""
_UNPARSED_EXAMPLES = {
    "highlight": "==hi==",
    "obsidian_comments": "%%c%%",
    "obsidian_tags": "a #tag",
    "obsidian_block_ids": "a ^block-id",
    "superscript": "x^2",
    "reddit_spoiler": ">!b!<",
    "wikilinks": "[[wiki]]",
    "callouts": "> [!note]\n> text",
}
"""Text that opens each unparsed syntax when it is copied as written."""


def _unparsed_checks(preset: str) -> list[str]:
    """Name the unparsed syntax to check under a preset."""
    named = resolve_preset(preset).syntax & _UNPARSED_STARTS.keys()
    return sorted(named | _EVERY_PRESET)


def _unescaped_starts(markdown: str, pattern: re.Pattern[str]) -> list[int]:
    """List where ``pattern`` opens its syntax with a character no backslash escapes."""
    starts: list[int] = []
    for m in pattern.finditer(markdown):
        index = m.start("open")
        before = markdown[:index]
        if (len(before) - len(before.rstrip("\\"))) % 2 == 0:
            starts.append(index)
    return starts


_LINKED_SOURCES = {
    "see https://e.com[x] now": ["https://e.com"],
    "see https://e.com/~user/ now": ["https://e.com/~user/"],
    "see https://e.com/_a and https://e.com/a_": [
        "https://e.com/_a",
        "https://e.com/a",
    ],
    "see https://e.com*": ["https://e.com"],
    "see https://e.com\\": ["https://e.com"],
    "see www.e.com[/url]": ["http://www.e.com"],
    "see <https://e.com>": ["https://e.com"],
    "https://e.com[https://f.com]": ["https://e.com", "https://f.com"],
    "(https://e.com/a_(b))*": ["https://e.com/a_(b)"],
    "see https://e.com/a_b. done": ["https://e.com/a_b"],
    "see https://e.com/?a&amp;b done": ["https://e.com/?a"],
    "see www.e.com(_x": ["http://www.e.com(_x"],
}
"""Text with bare URLs, and the links that GFM should make of them."""
_URL_ATOMS = (
    "https://e.com",
    "www.x.org",
    "/p",
    "_",
    "*",
    "~",
    "[",
    "]",
    "\\",
    "`",
    "(",
    ")",
    "<",
    ">",
    "&amp;",
    " ",
    ".",
    ",",
    "|",
    "x",
    "[b]",
    "[/b]",
    "[url]",
    "[/url]",
    "[plain]",
    "[/plain]",
)
"""Pieces of BBCode around bare URLs, for random sources."""


def _url_sources() -> list[str]:
    """Build a fixed corpus of BBCode with bare URLs from a hash, the same every run."""
    sources: list[str] = []
    for index in range(_CASES * 3):
        digest = hashlib.sha256(f"{_SEED}:url:{index}".encode()).digest()
        length = 2 + digest[0] % 10
        sources.append(
            "".join(_URL_ATOMS[b % len(_URL_ATOMS)] for b in digest[1 : 1 + length])
        )
    return sources


def _broken_links(bb: BBCode, preset: str) -> dict[str, list[str]]:
    """Map each random source to the links whose target took an escape.

    Such a link shows a backslash that the Markdown writes as it is, and
    its target holds the backslash percent-encoded. A ``[url]`` whose URL
    holds a backslash writes it percent-encoded, and is the author's own.
    """
    broken: dict[str, list[str]] = {}
    for source in _url_sources():
        markdown = bb.convert(source)
        tokens = _reader(preset).parse(markdown)
        bad: list[str] = []
        href: str | None = None
        for child in (child for t in tokens for child in t.children or ()):
            if child.type == "link_open":
                href = str(child.attrs["href"])
            elif child.type == "link_close":
                href = None
            elif (
                href is not None
                and "%5C" in href.upper()
                and "\\" in child.content
                and child.content in markdown
            ):
                bad.append(href)
        if bad:
            broken[source] = bad
    return broken


class TestBareUrls:
    """Keep escapes out of the bare URLs that GFM links where the source writes them."""

    @pytest.mark.parametrize("preset", ["gfm", "github"])
    def test_links_read_back(self, preset: str) -> None:
        """Link each URL as written, and show the text of the source."""
        bb = BBCode(preset=preset)
        read: dict[str, tuple[bool, list[str]]] = {}
        for source in _LINKED_SOURCES:
            markdown = bb.convert(source)
            tokens = _reader(preset).parse(markdown)
            children = [child for t in tokens for child in t.children or ()]
            hrefs = [str(t.attrs["href"]) for t in children if t.type == "link_open"]
            shown = _shows(
                _read_back(markdown, preset),
                _TEXT_TOKENS | {"link_open", "link_close"},
                source,
            )
            read[source] = (shown, [unquote(href) for href in hrefs])
        assert read == {
            source: (True, urls) for source, urls in _LINKED_SOURCES.items()
        }

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "https://example.[color=red]com/path*[/color]",
                "<https://example.com/path>\\*",
                id="url-across-a-tag",
            ),
            pytest.param(
                "a\\[color=red][/color]https://e.com[",
                "a\\\\<https://e.com>\\[",
                id="backslash-before-a-tag",
            ),
            pytest.param(
                "[url]x https://e.com*",
                "x <https://e.com>\\*",
                id="text-of-an-unclosed-link",
            ),
        ],
    )
    def test_reads_the_whole_line(self, source: str, expected: str) -> None:
        """Read a URL across tags and text that reaches the line by any path."""
        assert BBCode("gazelle").convert(source) == expected

    @pytest.mark.parametrize("preset", ["gfm", "github"])
    def test_no_link_takes_an_escape(self, preset: str) -> None:
        """Link no random source to a target that holds a backslash it did not write."""
        assert _broken_links(BBCode("gazelle", preset=preset), "gfm") == {}

    def test_check_finds_links_that_take_an_escape(self) -> None:
        """Find such links in Markdown with no guard, so the check is not vacuous."""
        assert _broken_links(BBCode("gazelle", preset="commonmark"), "gfm") != {}


class TestTextRoundTrip:
    """Render punctuation-heavy text through each preset and read it back."""

    @pytest.mark.parametrize(
        ("preset", "syntax"),
        [
            (preset, name)
            for preset in ALL_PRESETS
            for name in sorted(resolve_preset(preset).syntax & _PARSED_SYNTAX.keys())
        ],
    )
    def test_reader_parses_the_named_syntax(self, preset: str, syntax: str) -> None:
        """Parse each flavor extension that the preset names, as its renderer does."""
        source, token = _PARSED_SYNTAX[syntax]
        tokens = _reader(preset).parse(source)
        found = {t.type for t in tokens} | {
            child.type for t in tokens for child in t.children or ()
        }
        assert token in found

    @pytest.mark.parametrize(
        ("preset", "feature"),
        [
            (preset, feature)
            for preset, features in _PRESET_FEATURES.items()
            for feature in features
        ],
    )
    def test_reader_parses_the_flavor_feature(self, preset: str, feature: str) -> None:
        """Parse each flavor feature that the reader is said to read."""
        source, is_feature = _READER_FEATURES[feature]
        tokens = _reader(preset).parse(source)
        children = [child for t in tokens for child in t.children or ()]
        assert any(is_feature(t) for t in [*tokens, *children])

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_every_named_extension_is_read_or_checked(self, preset: str) -> None:
        """Leave no flavor extension of the preset both unparsed and unchecked."""
        syntax = resolve_preset(preset).syntax
        assert syntax - _PARSED_SYNTAX.keys() - _UNPARSED_STARTS.keys() == set()

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_flavor_text_reads_back_as_written(self, preset: str) -> None:
        """Show text that would form a flavor's syntax as its literal lines."""
        bb = BBCode(preset=preset)
        read = {
            source: _read_back(bb.convert(source), preset) for source in _FLAVOR_SOURCES
        }
        wrong = {s: r for s, r in read.items() if not _shows(r, _QUOTE_TOKENS, s)}
        assert wrong == {}

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_quoted_callout_reads_back_as_written(self, preset: str) -> None:
        """Keep a callout marker that a quote starts with as text in the quote."""
        bb = BBCode(preset=preset)
        read = {
            source: _read_back(bb.convert(source), preset)
            for source in _QUOTED_CALLOUTS
        }
        wrong = {
            source: r
            for source, r in read.items()
            if not (r[0] <= _QUOTE_TOKENS and r[1] == _QUOTED_CALLOUTS[source])
        }
        assert wrong == {}

    @pytest.mark.parametrize(
        ("preset", "syntax"),
        [(preset, name) for preset in ALL_PRESETS for name in _unparsed_checks(preset)],
    )
    def test_text_opens_no_unparsed_syntax(self, preset: str, syntax: str) -> None:
        """Escape the character that would open syntax that no reader parses."""
        bb = BBCode(preset=preset)
        pattern = _UNPARSED_STARTS[syntax]
        sources = [
            *_FLAVOR_SOURCES,
            "[[wiki]]",
            "[quote=Ann][!NOTE]\ntext[/quote]",
            *_QUOTED_CALLOUTS,
            *(
                s
                for alphabet in _TEXT_ALPHABETS.values()
                for s in _text_sources(alphabet)
            ),
        ]
        opened = {
            source: markdown
            for source in sources
            if _unescaped_starts(markdown := bb.convert(source), pattern)
        }
        assert opened == {}

    @pytest.mark.parametrize("syntax", sorted(_UNPARSED_STARTS))
    def test_check_finds_unescaped_syntax(self, syntax: str) -> None:
        """Find the syntax in text that is copied as written, so no check is vacuous."""
        markdown = BBCode(escape=False).convert(_UNPARSED_EXAMPLES[syntax])
        assert _unescaped_starts(markdown, _UNPARSED_STARTS[syntax]) != []

    @pytest.mark.parametrize("alphabet", _TEXT_ALPHABETS.values(), ids=_TEXT_ALPHABETS)
    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_plain_text_reads_back_as_written(self, preset: str, alphabet: str) -> None:
        """Show every line of every source as a paragraph of its literal text."""
        bb = BBCode(preset=preset)
        read = {
            source: _read_back(bb.convert(source), preset)
            for source in _text_sources(alphabet)
        }
        wrong = {s: r for s, r in read.items() if not _shows(r, _TEXT_TOKENS, s)}
        assert wrong == {}

    @pytest.mark.parametrize("alphabet", _TEXT_ALPHABETS.values(), ids=_TEXT_ALPHABETS)
    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_quoted_text_reads_back_as_written(
        self, preset: str, alphabet: str
    ) -> None:
        """Keep every source inside its quote, as its literal lines."""
        bb = BBCode(preset=preset)
        read = {
            source: _read_back(bb.convert(f"[quote]{source}[/quote]"), preset)
            for source in _text_sources(alphabet)
        }
        wrong = {s: r for s, r in read.items() if not _shows(r, _QUOTE_TOKENS, s)}
        assert wrong == {}

    @pytest.mark.parametrize("alphabet", _TEXT_ALPHABETS.values(), ids=_TEXT_ALPHABETS)
    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_bold_text_reads_back_as_written(self, preset: str, alphabet: str) -> None:
        """Make every corpus line bold, with its literal text inside."""
        bb = BBCode(preset=preset)
        lines = [line for source in _text_sources(alphabet) for line in _lines(source)]
        read = {
            line: _read_back(bb.convert(f"[b]{line}[/b]"), preset) for line in lines
        }
        wrong = {s: r for s, r in read.items() if not _shows(r, _BOLD_TOKENS, s)}
        assert wrong == {}

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_indent_is_kept_up_to_three_spaces(self, preset: str) -> None:
        """Keep each line's leading spaces, shortening only a run that makes code."""
        bb = BBCode(preset=preset)
        sources = [
            f"{' ' * (index % 6)}{line}"
            for index, line in enumerate(_corpus("aZ09 ", _SEED + 3))
            if line.strip()
        ]
        source = "\n".join(sources)
        assert _indents(bb.convert(source).split("\n")) == _indents(sources)

    def test_without_escaping_text_stays_markdown(self) -> None:
        """Copy plain text unchanged when escaping is off."""
        assert BBCode(escape=False).convert("*x* `y` <b>") == "*x* `y` <b>"
