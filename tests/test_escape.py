"""Test the escaping of plain text and the encoders for placeholder values."""

from __future__ import annotations

import functools
import hashlib
import string
from typing import TYPE_CHECKING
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
    escape_marked_html,
    escape_marked_line,
    escape_math,
    html_length_bound,
    is_unsafe_url,
    mark_text,
    math_length_bound,
    needs_escape,
    PLACEHOLDER_FILTERS,
    PROTECT_CLOSE,
    PROTECT_OPEN,
    protected_after,
    TEXT_CLOSE,
    TEXT_OPEN,
    VERBATIM_CLOSE,
    VERBATIM_OPEN,
)
from bbcodex.profiles import resolve_preset
from tests.conftest import ALL_PRESETS

if TYPE_CHECKING:
    from collections.abc import Callable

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


_READER_RULES = {"tables": "table", "strikethrough": "strikethrough"}
"""The markdown-it rule that reads each flavor extension the tests check."""


@functools.cache
def _reader(preset: str) -> MarkdownIt:
    """Build a CommonMark reader with the tables and strikethrough the preset names."""
    syntax = resolve_preset(preset).syntax
    rules = [rule for name, rule in _READER_RULES.items() if name in syntax]
    return MarkdownIt("commonmark").enable(rules)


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
_TEXT_TOKENS = frozenset({"paragraph_open", "paragraph_close", "inline", "text"})
_QUOTE_TOKENS = _TEXT_TOKENS | {"blockquote_open", "blockquote_close", "softbreak"}
_BOLD_TOKENS = _TEXT_TOKENS | {"strong_open", "strong_close"}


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
                "\n" if child.type == "softbreak" else child.content
                for child in children
                if child.type in ("text", "softbreak")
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


class TestTextRoundTrip:
    """Render punctuation-heavy text through each preset and read it back."""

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
