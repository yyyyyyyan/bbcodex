"""Test the BBCode public API class."""

from __future__ import annotations

import inspect
import itertools
import math
import re
import sys
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, TYPE_CHECKING

import pytest
from markdown_it import MarkdownIt

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from bbcodex.transform import UnknownTagStrategy

import bbcodex
from bbcodex import (
    BBCode,
    BBCodexError,
    CircularLayerError,
    DEFAULT_MAX_OUTPUT_RATIO,
    InvalidNameError,
    MIN_OUTPUT_LIMIT,
    OutputTooLargeError,
    PresetNotFoundError,
    ProfileNotFoundError,
    TagDef,
    UnknownTagError,
    ValidationIssue,
)
from bbcodex.parser import MAX_NESTING_DEPTH
from bbcodex.profiles import load_profile, resolve_preset
from tests.conftest import (
    ALL_PRESETS,
    ALL_PROFILES,
    assert_cost_independent_of_depth,
    assert_scales_linearly,
    REGEX_HEADINGS,
    SITE_PROFILE,
)

_DEPTH_TAGS = 10_000
_UL_TAGS = {
    "ul": TagDef(template="{content}"),
    "li": TagDef(template="- {content}\n", item_of="ul"),
}

_PUBLIC_NAMES = [
    "BBCode",
    "BBCodexError",
    "CircularLayerError",
    "InvalidNameError",
    "OutputTooLargeError",
    "Preset",
    "PresetDef",
    "PresetNotFoundError",
    "Profile",
    "ProfileDef",
    "ProfileNotFoundError",
    "TagDef",
    "UnknownTagError",
    "ValidationIssue",
]


class TestPublicExports:
    """Test the names that ``bbcodex`` exports as its public API."""

    def test_all_lists_exactly_the_public_names(self) -> None:
        """List every public name once and nothing else in ``__all__``."""
        assert sorted(bbcodex.__all__) == _PUBLIC_NAMES

    def test_api_reference_documents_every_public_name(self) -> None:
        """List exactly the names in ``__all__`` as members of ``docs/api.md``."""
        api = Path(__file__).resolve().parent.parent / "docs" / "api.md"
        documented = re.findall(
            r"^\s+- (\w+)$", api.read_text(encoding="utf-8"), re.MULTILINE
        )
        assert sorted(documented) == sorted(bbcodex.__all__)

    @pytest.mark.parametrize(
        ("raises", "error"),
        [
            (lambda: BBCode(profile="no_such_profile"), ProfileNotFoundError),
            (lambda: BBCode(preset="no_such_preset"), PresetNotFoundError),
            (lambda: BBCode(profile="../common"), InvalidNameError),
            (
                lambda: BBCode(unknown_tags="error").convert("[zz]x[/zz]"),
                UnknownTagError,
            ),
        ],
        ids=["profile", "preset", "name", "unknown-tag"],
    )
    def test_errors_are_caught_through_the_base_exception(
        self, raises: Callable[[], object], error: type[BBCodexError]
    ) -> None:
        """Catch each error that bbcodex raises as ``BBCodexError``."""
        with pytest.raises(BBCodexError) as caught:
            raises()
        assert type(caught.value) is error

    def test_circular_layers_are_caught_through_the_base_exception(
        self, tmp_path: Path
    ) -> None:
        """Catch a layer cycle as ``BBCodexError``."""
        (tmp_path / "a.toml").write_text('layers = ["b"]\n', encoding="utf-8")
        (tmp_path / "b.toml").write_text('layers = ["a"]\n', encoding="utf-8")
        with pytest.raises(BBCodexError) as caught:
            BBCode(profile="a", profile_dirs=[tmp_path])
        assert type(caught.value) is CircularLayerError


class TestBasicConversion:
    """Test basic BBCode-to-Markdown conversion."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[b]hello[/b]", "**hello**", id="bold"),
            pytest.param("[i]hello[/i]", "*hello*", id="italic"),
            pytest.param(
                "[url=https://x.com]link[/url]", "[link](https://x.com)", id="url"
            ),
            pytest.param("[url]https://x.com[/url]", "<https://x.com>", id="autolink"),
            pytest.param("plain text", "plain text", id="plain-text"),
            pytest.param("[b][i]bold italic[/i][/b]", "***bold italic***", id="nested"),
            pytest.param(
                "[img]https://example.com/pic.png[/img]",
                "![](https://example.com/pic.png)",
                id="image",
            ),
            pytest.param(
                '[img alt="A cat"]https://example.com/pic.png[/img]',
                "![A cat](https://example.com/pic.png)",
                id="image-alt",
            ),
            pytest.param(
                "[img=100x80]https://example.com/pic.png[/img]",
                "![](https://example.com/pic.png)",
                id="image-size-without-alt",
            ),
        ],
    )
    def test_converts(self, source: str, expected: str) -> None:
        """Render a basic tag as its Markdown counterpart."""
        assert BBCode().convert(source) == expected


class TestXenforoQuoteAndMention:
    """Test XenForo's quote attribution and its mention tag."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                '[QUOTE="John, post: 123, member: 45"]hi[/QUOTE]',
                "**John:**\n\n> hi",
                id="post-and-member",
            ),
            pytest.param(
                '[QUOTE="John, post: 123"]hi[/QUOTE]', "**John:**\n\n> hi", id="post"
            ),
            pytest.param(
                '[QUOTE="Smith, John, post: 123, member: 45"]hi[/QUOTE]',
                "**Smith, John:**\n\n> hi",
                id="comma-in-name",
            ),
            pytest.param('[QUOTE="John"]hi[/QUOTE]', "**John:**\n\n> hi", id="name"),
            pytest.param(
                "[QUOTE='John, post: 1, member: 2']hi[/QUOTE]",
                "**John:**\n\n> hi",
                id="single-quoted",
            ),
            pytest.param(
                '[QUOTE="O\'Brien, post: 1, member: 2"]hi[/QUOTE]',
                "**O'Brien:**\n\n> hi",
                id="apostrophe",
            ),
            pytest.param("[QUOTE]hi[/QUOTE]", "> hi", id="no-attribute"),
            pytest.param('[QUOTE=""]hi[/QUOTE]', "> hi", id="empty-double-quoted"),
            pytest.param("[QUOTE='']hi[/QUOTE]", "> hi", id="empty-single-quoted"),
            pytest.param("[QUOTE= ]hi[/QUOTE]", "> hi", id="blank"),
            pytest.param("[USER=12]@bob[/USER]", "@bob", id="mention"),
        ],
    )
    def test_converts(self, source: str, expected: str) -> None:
        """Show the author's name alone, and the mention with a single ``@``."""
        assert BBCode(profile="xenforo").convert(source) == expected


class TestCodeAndLists:
    """Test code blocks and lists."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[code=python]\nx = 1\n[/code]",
                "```python\nx = 1\n```",
                id="code-block-with-language",
            ),
            pytest.param("[code]\nx = 1\n[/code]", "```\nx = 1\n```", id="code-block"),
            pytest.param(
                "[code]x = 1[/code]", "```\nx = 1\n```", id="one-line-code-alone"
            ),
            pytest.param(
                "a\n[code=php]x[/code]\nb",
                "a\n\n```php\nx\n```\n\nb",
                id="one-line-code-on-its-own-line",
            ),
            pytest.param(
                "a [code=php]x[/code] b",
                "a\n\n```php\nx\n```\n\nb",
                id="code-with-language-in-a-line",
            ),
            pytest.param("a [code]x[/code] b", "a `x` b", id="inline-code"),
            pytest.param("[code]x[/code] b", "`x` b", id="code-before-text"),
            pytest.param(
                "[code]x[/code] [b]y[/b]", "`x` **y**", id="code-before-space-and-a-tag"
            ),
            pytest.param(
                '[code=""]x[/code] y', "`x` y", id="empty-quoted-language-in-a-line"
            ),
            pytest.param(
                "a [code=' ']x[/code] b", "a `x` b", id="blank-quoted-language-mid-line"
            ),
            pytest.param("[code=]x[/code] y", "`x` y", id="empty-language-in-a-line"),
            pytest.param("[code]x[/code][b]y[/b]", "`x`**y**", id="code-before-a-tag"),
            pytest.param("[b][code]x[/code][/b]", "**`x`**", id="code-in-bold"),
            pytest.param(
                "[list][*][code]x[/code]  \n[/list]",
                "- ```\n  x\n  ```",
                id="code-alone-in-an-item",
            ),
            pytest.param(
                "[list=1][*]first[*]second[*]third[/list]",
                "1. first\n2. second\n3. third",
                id="ordered-list",
            ),
            pytest.param("[list][*]a[*]b[/list]", "- a\n- b", id="unordered-list"),
            pytest.param(
                "[list][*]bullet[/list]\n[list=1][*]numbered[/list]",
                "- bullet\n\n1. numbered",
                id="mixed-lists",
            ),
        ],
    )
    def test_converts(self, source: str, expected: str) -> None:
        """Render code as a span or a fence, and lists with their markers."""
        assert BBCode().convert(source) == expected

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[icode]x[/icode]", "`x`", id="alone"),
            pytest.param("[icode=php]x[/icode]", "`x`", id="with-attribute"),
            pytest.param("[icode]a\nb[/icode]", "`a b`", id="lines-joined"),
        ],
    )
    def test_xenforo_icode_stays_a_span(self, source: str, expected: str) -> None:
        """Render XenForo's ``[ICODE]`` as a code span wherever it stands."""
        assert BBCode(profile="xenforo").convert(source) == expected

    @pytest.mark.parametrize(
        ("template", "expected"),
        [
            pytest.param("```{content}```", "x ```a``` y", id="span"),
            pytest.param("```{content}()```", "x ```a()``` y", id="span-with-text"),
            pytest.param("```\n{content}\n```", "x\n\n```\na\n```\n\ny", id="fence"),
            pytest.param("~~~{content}~~~", "x\n\n~~~a~~~\n\ny", id="tilde"),
        ],
    )
    def test_template_with_three_backticks(self, template: str, expected: str) -> None:
        """Keep a template that opens and closes backticks on one line in its line."""
        bb = BBCode(extra_tags={"t": TagDef(template=template)})
        assert bb.convert("x [t]a[/t] y") == expected

    def test_three_backtick_span_stays_in_a_heading(self) -> None:
        """Join the lines of a heading that starts with a three-backtick span."""
        tags = {
            "t": TagDef(template="```{content}```"),
            "h": TagDef(template="# {content}", single_line=True),
        }
        assert BBCode(extra_tags=tags).convert("[h][t]a[/t]\nx[/h]") == "# ```a``` x"


class TestDefaults:
    """Test default profile and preset configuration."""

    def test_default_profile_is_common(self) -> None:
        """Define the same tags as the ``common`` profile."""
        assert BBCode().tags == BBCode(profile="common").tags

    def test_default_preset_is_gfm(self) -> None:
        """Verify default instance uses GFM preset for strikethrough."""
        bb = BBCode()
        assert bb.convert("[s]struck[/s]") == "~~struck~~"


class TestConstructor:
    """Test how ``BBCode`` takes its parameters."""

    def test_profile_and_preset_are_positional(self) -> None:
        """Accept the profile and the preset as the first two arguments."""
        assert (
            BBCode("phpbb", "reddit").tags
            == BBCode(profile="phpbb", preset="reddit").tags
        )

    def test_options_after_preset_are_keyword_only(self) -> None:
        """Take every parameter after the preset by keyword only."""
        kinds = {
            name: param.kind
            for name, param in inspect.signature(BBCode).parameters.items()
        }
        assert kinds == {
            "profile": inspect.Parameter.POSITIONAL_OR_KEYWORD,
            "preset": inspect.Parameter.POSITIONAL_OR_KEYWORD,
            "profile_dirs": inspect.Parameter.KEYWORD_ONLY,
            "unknown_tags": inspect.Parameter.KEYWORD_ONLY,
            "extra_tags": inspect.Parameter.KEYWORD_ONLY,
            "max_output_ratio": inspect.Parameter.KEYWORD_ONLY,
            "escape": inspect.Parameter.KEYWORD_ONLY,
            "html_entities": inspect.Parameter.KEYWORD_ONLY,
            "stored": inspect.Parameter.KEYWORD_ONLY,
        }


_STORED_POST = "[quote=&quot;a&quot;:1abcd2ef]x<br />[b:1abcd2ef]y[/b:1abcd2ef]"
_TYPED_POST = '[quote="a"]x\n[b]y[/b]'


class TestStored:
    """Read text in the form in which the profile's platform stores it."""

    def test_convert_decodes_first(self) -> None:
        """Convert the text as typed."""
        bb = BBCode(profile="phpbb", stored=True)
        assert bb.convert(_STORED_POST) == BBCode(profile="phpbb").convert(_TYPED_POST)

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [
            pytest.param(True, _TYPED_POST, id="on"),
            pytest.param(False, _STORED_POST, id="off"),
        ],
    )
    def test_decode_stored(self, *, stored: bool, expected: str) -> None:
        """Return the text as typed, or unchanged when ``stored`` is off."""
        bb = BBCode(profile="phpbb", stored=stored)
        assert bb.decode_stored(_STORED_POST) == expected

    def test_validate_positions_are_in_the_decoded_text(self) -> None:
        """Give each position as an offset into what ``decode_stored`` returns."""
        bb = BBCode(profile="phpbb", stored=True)
        stored = "x<br />[b:1abcd2ef]y[/b:1abcd2ef][quote:1abcd2ef]z"
        assert bb.validate(stored) == [
            ValidationIssue("quote", "Unclosed tag", len("x\n[b]y[/b]"))
        ]

    def test_fix_returns_typed_bbcode(self) -> None:
        """Return the fixed BBCode as typed, not in the stored form."""
        bb = BBCode(profile="phpbb", stored=True)
        assert bb.fix(_STORED_POST) == f"{_TYPED_POST}[/quote]"

    def test_stored_form_comes_from_a_layer(self, tmp_path: Path) -> None:
        """Decode with the ``stored_form`` of the profile's layer."""
        (tmp_path / "site.toml").write_text('layers = ["phpbb"]\n', encoding="utf-8")
        bb = BBCode(profile="site", profile_dirs=[tmp_path], stored=True)
        assert bb.decode_stored(_STORED_POST) == _TYPED_POST

    @pytest.mark.parametrize(
        ("kwargs", "match"),
        [
            pytest.param(
                {}, "^Profile 'common' has no stored_form to decode$", id="no-form"
            ),
            pytest.param(
                {"profile": "phpbb", "html_entities": True},
                "^Stored form 'phpbb' decodes HTML entities; turn html_entities off$",
                id="html-entities",
            ),
        ],
    )
    def test_rejected(self, kwargs: dict[str, Any], match: str) -> None:
        """Refuse a profile with no decoder, and a second decode of the entities."""
        with pytest.raises(ValueError, match=match):
            BBCode(stored=True, **kwargs)


class TestHtmlEntities:
    """Decode HTML entities when the profile or the caller says the text holds them."""

    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
            pytest.param({}, "It&amp;#39;s", id="common-keeps-them"),
            pytest.param({"html_entities": True}, "It's", id="common-told-to-decode"),
            pytest.param({"profile": "gazelle"}, "It's", id="gazelle-decodes"),
            pytest.param(
                {"profile": "gazelle", "html_entities": False},
                "It&amp;#39;s",
                id="gazelle-told-not-to",
            ),
        ],
    )
    def test_override(self, kwargs: dict[str, Any], expected: str) -> None:
        """Take ``html_entities`` from the caller, else from the profile."""
        assert BBCode(**kwargs).convert("It&#39;s") == expected

    def test_decoded_bracket_never_opens_a_tag(self) -> None:
        """Decode after parsing, so ``&#91;b&#93;`` is the text ``[b]``."""
        bb = BBCode(html_entities=True)
        assert bb.convert("&#91;b&#93;x&#91;/b&#93;") == "\\[b\\]x\\[/b\\]"

    @pytest.mark.parametrize("escape", [True, False], ids=["escape", "no-escape"])
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "[go]javascript&#58;alert(1)[/go]",
                "[link](javascript%3Aalert%281%29)",
                id="decoded-scheme-is-checked",
            ),
            pytest.param(
                "[go]https://e.com/a&#41;b[/go]",
                "[link](https://e.com/a%29b)",
                id="decoded-parenthesis-is-encoded",
            ),
            pytest.param(
                "[go]https://e.com/?a=1&amp;amp;b=2[/go]",
                "[link](https://e.com/?a=1&amp;amp;b=2)",
                id="decoded-once",
            ),
        ],
    )
    def test_regex_link_target_is_decoded_before_it_is_checked(
        self, text: str, expected: str, *, escape: bool
    ) -> None:
        """Decode a regex tag's link target once, before the unsafe-URL check."""
        go = TagDef(pattern=r"\[go\](.*?)\[/go\]", replace="[link]({1|url})")
        bb = BBCode(html_entities=True, escape=escape, extra_tags={"go": go})
        assert bb.convert(text) == expected

    @pytest.mark.parametrize(
        ("bb", "text", "url"),
        [
            pytest.param(
                BBCode(
                    html_entities=True,
                    extra_tags={
                        "go": TagDef(
                            pattern=r"\[go\](.*?)\[/go\]", replace="[link]({1|url})"
                        )
                    },
                ),
                "[go]https://e.com/?a=1&amp;amp;b=2[/go]",
                "https://e.com/?a=1&amp;b=2",
                id="regex-tag",
            ),
            pytest.param(
                BBCode(profile="gazelle"),
                "[url=https://e.com/?a=1&amp;amp;b=2]x[/url]",
                "https://e.com/?a=1&amp;b=2",
                id="url-tag-decoded",
            ),
            pytest.param(
                BBCode(),
                "[url=https://e.com/?a=1&amp;b=2]x[/url]",
                "https://e.com/?a=1&amp;b=2",
                id="url-tag-as-written",
            ),
            pytest.param(
                BBCode(preset="commonmark"),
                "[url]https://e.com/?a=1&amp;b=2[/url]",
                "https://e.com/?a=1&amp;b=2",
                id="autolink-as-written",
            ),
        ],
    )
    def test_link_destination_keeps_its_ampersands(
        self, bb: BBCode, text: str, url: str
    ) -> None:
        """Link to the URL as written, which Markdown would otherwise decode again."""
        tokens = MarkdownIt("commonmark").parseInline(bb.convert(text))[0].children
        assert tokens is not None
        hrefs = [t.attrGet("href") for t in tokens if t.type == "link_open"]
        assert hrefs == [url]

    def test_entity_in_a_regex_template_stays_one(self) -> None:
        """Leave an entity that a regex tag's template writes, as Markdown it is."""
        lit = TagDef(pattern=r"\[lit\](.*?)\[/lit\]", replace="[b]&lt;x&gt;[/b]{1}")
        bb = BBCode(html_entities=True, extra_tags={"lit": lit})
        assert bb.convert("[lit]&lt;y&gt;[/lit]") == "**&lt;x&gt;**&lt;y>"

    def test_decoded_quote_is_part_of_an_attribute_value(self) -> None:
        """Decode a value after the attribute is split, so a decoded quote is text."""
        bb = BBCode(profile="gazelle")
        text = "[quote=Alice&quot;Ace&quot;|123]x[/quote]"
        assert bb.convert(text) == '**Alice"Ace":**\n\n> x'

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "[[&#91;b&#93;page]] tail",
                "[\\[b\\]page](https://example.org/wiki.php?action=article"
                "&name=%5Bb%5Dpage) tail",
                id="decoded-brackets-open-no-tag",
            ),
            pytest.param(
                "[[&#57344;999&#57344;]] [code]x[/code]",
                "[\ue000999\ue000](https://example.org/wiki.php?action=article"
                "&name=%EE%80%80999%EE%80%80) `x`",
                id="decoded-private-use-is-no-placeholder",
            ),
        ],
    )
    def test_decoded_wiki_link_target_is_text(
        self, site_profiles: Path, text: str, expected: str
    ) -> None:
        """Percent-encode a decoded character that bbcodex reads as syntax."""
        bb = BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles])
        assert bb.convert(text) == expected

    def test_bare_regex_url_is_decoded_before_it_is_encoded(
        self, site_profiles: Path
    ) -> None:
        """Encode a URL that a regex tag writes as text after decoding it, once."""
        bb = BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles])
        assert bb.convert("[vimeo=1&#32;2]") == "https://vimeo.com/1%202"

    def test_line_break_entity_adds_no_line(self) -> None:
        """Show an entity for a line break as a space, as a browser does."""
        bb = BBCode(html_entities=True)
        assert bb.convert("a&#13;# not a heading") == "a # not a heading"

    def test_validate_and_fix_keep_the_entities(self) -> None:
        """Work on the BBCode as written, so ``fix`` returns the entities."""
        bb = BBCode(profile="gazelle")
        text = "&#91;b&#93; It&#39;s [b]x"
        assert (bb.validate(text), bb.fix(text)) == (
            [ValidationIssue("b", "Unclosed tag", 21)],
            "&#91;b&#93; It&#39;s [b]x[/b]",
        )


_SCRIPT = "x<script>alert(1)</script>"
_LIVE_HTML_RE = re.compile(
    r"<script\b|<svg\b|<iframe\b|<img\b[^>]*\sonerror=", re.IGNORECASE
)
_PAYLOADS = (
    "<script>alert(1)</script>",
    "<img src=x onerror=alert(1)>",
    "<svg onload=alert(1)>",
    "<iframe src=javascript:alert(1)>",
)
_OPENERS = (
    "[b]",
    "[i]",
    "[u]",
    "[s]",
    "[sub]",
    "[sup]",
    "[url=https://e.com]",
    "[url]",
    "[email]",
    "[img]",
    "[user]",
    "[artist]",
    "[quote]",
    "[quote=bob]",
    "[spoiler]",
    "[spoiler=t]",
    "[hide]",
    "[size=3]",
    "[color=red]",
    "[center]",
    "[list]",
    "[*]",
    "[#]",
    "[table]",
    "[tr]",
    "[td]",
    "[h1]",
    "[headline=1]",
    "[icode]",
    "[mention]",
    "[youtube]",
    "[[",
    "==",
    "[align=center]",
    "[important]",
    "[note]",
    "x ",
    " ",
    "  ",
    "    ",
    "\t",
    " \t",
    "\u00a0\u00a0",
    "[h2]",
    "[heading=2]",
    "[indent]",
    "[INDENT=2]",
)
_RAW_FORMS = (
    "[code]{p}[/code]",
    "[code=python]{p}[/code]",
    "[code]{p}\n{p}[/code]",
    "[pre]{p}[/pre]",
    "[plain]{p}[/plain]",
    "[php]{p}[/php]",
    "[noparse]{p}[/noparse]",
    "[icode]{p}[/icode]",
    "[tex]{p}[/tex]",
    "{p}",
    "[html]{p}[/html]",
)
_CLOSERS = (
    "[/b]",
    "[/i]",
    "[/url]",
    "[/quote]",
    "[/spoiler]",
    "[/list]",
    "[/table]",
    "[/td]",
    "[/user]",
    "]]",
    "==",
    "\n",
    " ",
    "x",
)
_NESTING_STRIDE = 53
"""Every how many nestings of two openers, a raw form and a closer to convert."""
_CONTAINERS = (
    ("[list][*]", "[/list]"),
    ("[list=1][*]", "[/list]"),
    ("[list=1][*]a[*]", "[/list]"),
    ("[quote]", "[/quote]"),
    ("[indent]", "[/indent]"),
)
_CODE_BLOCKS = (
    "[code]a[/code]",
    "[code]a\nb[/code]",
    "[pre]a[/pre]",
    "[pre]a\nb[/pre]",
)


def _raw_blocks(profile: str) -> str:
    """Write each raw tag of a profile as a block, holding a script, in three forms."""
    tags = load_profile(profile, []).tags
    return "".join(
        f"[{n}]{_SCRIPT}[/{n}][{n}=python]{_SCRIPT}[/{n}][{n}]{_SCRIPT}\ny[/{n}]"
        for n, tag in tags.items()
        if tag.raw and not tag.self_closing and tag.pattern is None
    )


class TestRawContentStaysCode:
    """Keep a code tag's raw content in code, wherever the tag sits."""

    @pytest.mark.parametrize(
        ("profile", "text", "expected"),
        [
            pytest.param(
                "gazelle",
                f"[user][pre]{_SCRIPT}[/pre]",
                f"@`{_SCRIPT}`",
                id="after-template-text",
            ),
            pytest.param(
                "common",
                f"[url=https://e.com][code]{_SCRIPT}\ny[/code][/url]",
                f"[`{_SCRIPT} y`](https://e.com)",
                id="in-link-text",
            ),
            pytest.param(
                "common",
                f"[sub][code=python]{_SCRIPT}[/code][/sub]",
                f"<sub>`{_SCRIPT}`</sub>",
                id="in-inline-html",
            ),
            pytest.param(
                "common",
                "[url=https://e.com][code]a`b\nc[/code][/url]",
                "[``a`b c``](https://e.com)",
                id="span-longer-than-a-backtick-run",
            ),
            pytest.param(
                "gazelle",
                "[b][pre]a[/pre][pre]b[/pre]d[/b]",
                "```\na\n```\n\n```\nb\n```\n\n**d**",
                id="text-after-a-closing-fence",
            ),
            pytest.param(
                "xenforo",
                "[headline=1][s][*][code]a\nb[/code]",
                "\\[headline=1\\]\n\n- ```\n  a\n  b\n  ```",
                id="list-item-after-text",
            ),
            pytest.param(
                "gazelle",
                f"[user][youtube][quote][code]{_SCRIPT}[/code][/quote][/user]",
                f"@\\[youtube\\]> `{_SCRIPT}`",
                id="quote-after-template-text",
            ),
            pytest.param(
                "xenforo",
                f"[indent][indent][pre]{_SCRIPT}[/pre][/indent][/indent]",
                f"    `{_SCRIPT}`",
                id="fence-indented-four-spaces",
            ),
            pytest.param(
                "xenforo",
                f"[indent][*][code=html]{_SCRIPT}[/code]",
                f"  - `{_SCRIPT}`",
                id="list-item-fence-under-an-indent",
            ),
            pytest.param(
                "xenforo",
                f"  [INDENT=2][pre]{_SCRIPT}[/pre]",
                f"  ```\n  {_SCRIPT}\n  ```",
                id="input-spaces-and-an-indent-before-a-fence",
            ),
            pytest.param(
                "common",
                f"[url=https://e.com] \t[pre]{_SCRIPT}[/pre][/url]",
                "[ \t\\`\\`\\`\\\n   x&lt;script>alert(1)&lt;/script>\\\n   ](https://e.com)",
                id="fence-after-a-tab-in-link-text",
            ),
            pytest.param(
                "gazelle",
                f"[s] [pre]{_SCRIPT}[/pre]",
                f"```\n {_SCRIPT}\n ```",
                id="block-after-a-space",
            ),
            pytest.param(
                "xenforo",
                f"[code]{_SCRIPT}[/code][icode][/icode]",
                f"`{_SCRIPT}` ``",
                id="code-spans-apart",
            ),
            pytest.param(
                "xenforo",
                f"[icode][code]a\nb[/code][plain]{_SCRIPT}[/plain][/icode]",
                f"`` `a b` {_SCRIPT} ``",
                id="code-span-on-one-line",
            ),
        ],
    )
    def test_block_inside_text(self, profile: str, text: str, expected: str) -> None:
        """Write a block that can't start a line as a code span, never as text."""
        assert BBCode(profile, "commonmark").convert(text) == expected

    def test_code_inside_an_html_block_is_escaped(self) -> None:
        """Escape raw content for HTML on a line that an HTML block holds."""
        out = BBCode("gazelle", "obsidian").convert("[sub]\n[code]<iframe>[/code]")
        assert out == "<sub>  \n`&lt;iframe&gt;`</sub>"

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_no_script_survives(self, profile: str, preset: str) -> None:
        """Render no raw script from a code tag, inside any tag of any profile."""
        bb = BBCode(profile, preset)
        blocks = _raw_blocks(profile)
        renderer = MarkdownIt("commonmark")
        wrappers = [
            name
            for name, tag in load_profile(profile, []).tags.items()
            if not tag.self_closing and tag.pattern is None
        ]
        texts = [
            text
            for name in wrappers
            for text in (
                f"[{name}]{blocks}[/{name}]",
                f"[{name}=a]{blocks}",
                f"a [{name}]{blocks}",
            )
        ]
        live = [t[:40] for t in texts if "<script" in renderer.render(bb.convert(t))]
        assert live == []

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_no_live_html_under_indents(self, preset: str) -> None:
        """Render no live HTML when spaces and indent tags push a block right.

        Every mix of the input's own leading spaces, an indent tag (one or two
        levels) and an opener, around each raw form, under ``xenforo``, which
        has the indent tags.
        """
        bb = BBCode("xenforo", preset)
        renderer = MarkdownIt("commonmark")
        texts = [
            f"{lead}{indent}{opener}{raw.format(p=_PAYLOADS[0])}"
            for lead in ("", "  ", "\t", " \t", "\u00a0\u00a0")
            for indent in ("[indent]", "[INDENT=2]", "[indent][indent]")
            for opener in _OPENERS
            for raw in _RAW_FORMS
        ]
        live = [
            t for t in texts if _LIVE_HTML_RE.search(renderer.render(bb.convert(t)))
        ]
        assert live == []

    def test_no_live_html_in_any_nesting(self) -> None:
        """Render no live HTML from raw content or text, however tags nest.

        Every ``_NESTING_STRIDE``-th nesting of two openers, a raw form and a
        closer is converted, through each profile and preset in turn, and
        every third one in reverse order, as text that closes before it opens.
        """
        renderer = MarkdownIt("commonmark")
        converters = itertools.cycle(
            [BBCode(f, p) for f in ALL_PROFILES for p in ALL_PRESETS]
        )
        nestings = itertools.islice(
            itertools.product(_OPENERS, _OPENERS, _RAW_FORMS, _CLOSERS, _PAYLOADS),
            0,
            None,
            _NESTING_STRIDE,
        )
        live = []
        for index, (first, second, raw, closer, payload) in enumerate(nestings):
            parts = [first, second, raw.format(p=payload), closer]
            text = "".join(reversed(parts) if index % 3 == 2 else parts)
            if _LIVE_HTML_RE.search(renderer.render(next(converters).convert(text))):
                live.append(text)
        assert live == []

    @pytest.mark.parametrize("preset", ["commonmark", "gfm"])
    def test_well_nested_code_stays_a_block(self, preset: str) -> None:
        """Render a code block as one, however well-nested containers hold it.

        Every nesting of one to three containers (a bulleted list, a numbered
        list at its first item or a later one, a quote and an indent) around
        a code block of one or two lines, under ``xenforo``, which has the
        indent tag. The indent tag writes its spaces as inline text, so a
        block it holds is a code span instead.
        """
        bb = BBCode("xenforo", preset)
        renderer = MarkdownIt("commonmark")
        lost = []
        for depth in range(1, 4):
            for nesting in itertools.product(_CONTAINERS, repeat=depth):
                for code in _CODE_BLOCKS:
                    text = code
                    for opener, closer in reversed(nesting):
                        text = f"{opener}{text}{closer}"
                    html = renderer.render(bb.convert(text))
                    shape = "<code>" if "[indent]" in text else "<pre>"
                    if shape not in html:
                        lost.append(text)
        assert lost == []


class TestSubclass:
    """Test a plain subclass of ``BBCode``."""

    def test_subclass_constructs_and_converts(self) -> None:
        """A subclass that extends ``__init__`` keeps its attribute and converts."""

        class Forum(BBCode):
            def __init__(self, name: str) -> None:
                super().__init__(profile="phpbb")
                self.name = name

        forum = Forum("board")
        assert (forum.name, forum.convert("[b]x[/b]")) == ("board", "**x**")


class TestProfileLoading:
    """Test loading different profiles."""

    @pytest.mark.parametrize(
        ("profile", "tags"),
        [("gazelle", {"hide", "artist"}), ("phpbb", {"email", "sub", "sup"})],
    )
    def test_profile_defines_its_tags(self, profile: str, tags: set[str]) -> None:
        """Define the tags specific to the profile."""
        assert tags <= BBCode(profile=profile).tags.keys()


class TestVbulletinSyntax:
    """Test the tags that vBulletin's editor writes."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[QUOTE=John;123]hi[/QUOTE]", "**John:**\n\n> hi", id="post"),
            pytest.param("[QUOTE=John]hi[/QUOTE]", "**John:**\n\n> hi", id="name"),
            pytest.param(
                "[QUOTE=O'Brien;5]hi[/QUOTE]", "**O'Brien:**\n\n> hi", id="apostrophe"
            ),
            pytest.param(
                "[QUOTE=John Smith;n123]hi[/QUOTE]",
                "**John Smith:**\n\n> hi",
                id="spaces",
            ),
            pytest.param("[NOPARSE][b]x[/b][/NOPARSE]", r"\[b\]x\[/b\]", id="noparse"),
            pytest.param(
                "[VIDEO=youtube;abc]https://www.youtube.com/watch?v=abc[/VIDEO]",
                "<https://www.youtube.com/watch?v=abc>",
                id="video",
            ),
            pytest.param("[MENTION=12]bob[/MENTION]", "@bob", id="mention"),
            pytest.param("[MENTION=12]@bob[/MENTION]", "@bob", id="mention-with-at"),
            pytest.param(
                "[mention=12]Bob Smith[/mention] hi", "@Bob Smith hi", id="mention-case"
            ),
            pytest.param(
                "[MENTION=1]*b*[/MENTION]", r"@\*b\*", id="mention-is-escaped"
            ),
            pytest.param(
                "[MENTION=12]@[/MENTION]",
                "@",
                id="mention-of-nobody",
            ),
            pytest.param(
                "[mention=12][b]bob[/b][/mention]", "@bob", id="mention-holds-a-tag"
            ),
            pytest.param("[mention]bob[/mention]", "@bob", id="mention-no-attribute"),
            pytest.param("[mention=12]bob", "@bob", id="mention-unclosed"),
            pytest.param(
                "[b][mention=12]bob[/b][/mention]", "**@bob**", id="mention-misnested"
            ),
            pytest.param(
                "[ATTACH=CONFIG]123[/ATTACH]", "[Attachment: 123]", id="attach-config"
            ),
            pytest.param("[ATTACH]123[/ATTACH]", "[Attachment: 123]", id="attach"),
            pytest.param(
                '[ATTACH=JSON]{"data-attachmentid":123}[/ATTACH]',
                '[Attachment: {"data-attachmentid":123}]',
                id="attach-json",
            ),
        ],
    )
    def test_converts(self, source: str, expected: str) -> None:
        """Render each tag as the Markdown a reader of the post would expect."""
        assert BBCode(profile="vbulletin").convert(source) == expected


class TestPresetOverride:
    """Test preset parameter overrides."""

    def test_gfm_spoiler(self) -> None:
        """Render a spoiler as a ``<details>`` element with the gfm preset."""
        result = BBCode(preset="gfm").convert("[spoiler]text[/spoiler]")
        assert result == "<details><summary>Spoiler</summary>\n\ntext\n\n</details>"


class TestLineBreaks:
    """Write a line break between two lines of text as the preset's hard break."""

    @pytest.mark.parametrize(
        ("preset", "expected"),
        [
            ("gfm", "one\\\ntwo\n\nthree"),
            ("commonmark", "one\\\ntwo\n\nthree"),
            ("reddit", "one  \ntwo\n\nthree"),
            ("obsidian", "one  \ntwo\n\nthree"),
        ],
    )
    def test_each_preset_has_its_break(self, preset: str, expected: str) -> None:
        """Join the lines of a paragraph and keep a blank line as a paragraph break."""
        assert BBCode(preset=preset).convert("one\ntwo\n\nthree") == expected

    def test_url_before_a_break_without_escaping(self) -> None:
        """Keep the break's backslash out of a bare URL when escaping is off."""
        result = BBCode(preset="gfm", escape=False).convert("see https://e.com\nnext")
        assert result == "see <https://e.com>\\\nnext"

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "text\n[quote=Bob]q[/quote]",
                "text\n\n**Bob:**\n\n> q",
                id="quote-label",
            ),
            pytest.param(
                "[list][*]text\n[quote=Bob]q[/quote][/list]",
                "- text\n\n  **Bob:**\n\n  > q",
                id="quote-label-in-an-item",
            ),
        ],
    )
    def test_a_block_after_a_line_starts_a_paragraph(
        self, source: str, expected: str
    ) -> None:
        """Keep a block's first line, such as a quote's label, off the text above."""
        assert BBCode().convert(source) == expected


class TestRedditPreset:
    """Test reddit preset converts unsupported features gracefully."""

    @pytest.fixture
    def bb(self) -> BBCode:
        """Build a BBCode with the default profile and the reddit preset."""
        return BBCode(preset="reddit")

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[img]data:image/svg+xml,x[/img]",
                "data:image/svg+xml,x",
                id="data-url-image-is-not-linked",
            ),
            pytest.param("[u]text[/u]", "text", id="underline-stripped"),
            pytest.param(
                "[img]https://example.com/pic.jpg[/img]",
                "[image](https://example.com/pic.jpg)",
                id="image-to-link",
            ),
            pytest.param("[spoiler]text[/spoiler]", ">!text!<", id="spoiler"),
            pytest.param("[sub]text[/sub]", "text", id="subscript-stripped"),
            pytest.param(
                "[email=foo@example.com]Email[/email]", "Email", id="email-with-attr"
            ),
            pytest.param(
                "[email]foo@example.com[/email]",
                "foo@example.com",
                id="email-without-attr",
            ),
            pytest.param(
                "[table][tr][td]cell[/td][/tr][/table]",
                "| cell |\n| --- |",
                id="pipe-table",
            ),
            pytest.param("[th]Header[/th]", "**Header**", id="th-bold"),
            pytest.param("[s]text[/s]", "~~text~~", id="strikethrough"),
            pytest.param("[sup]text[/sup]", "^(text)", id="superscript"),
            pytest.param(
                "[spoiler=Plot]twist[/spoiler]", "Plot: >!twist!<", id="titled-spoiler"
            ),
            pytest.param("[b]one\ntwo[/b]", "**one**  \n**two**", id="multiline-bold"),
        ],
    )
    def test_converts(self, bb: BBCode, source: str, expected: str) -> None:
        """Render each tag in the reddit flavor, or as plain text."""
        assert bb.convert(source) == expected

    @pytest.mark.parametrize("separator", ["\n", "\n\n"])
    def test_multiline_spoiler_wraps_each_paragraph(
        self, bb: BBCode, separator: str
    ) -> None:
        """Wrap every output paragraph in its own spoiler markers."""
        result = bb.convert(f"[spoiler]one{separator}two[/spoiler]")
        assert result == ">!one!<\n\n>!two!<"


class TestCustomProfileDirs:
    """Test loading profiles from custom directories."""

    def test_custom_profile_from_tmp(self, tmp_path: Path) -> None:
        """Load a custom profile from a temporary directory."""
        profile_file = tmp_path / "custom.toml"
        profile_file.write_text(
            '[tags.mytag]\ntemplate = "<<{content}>>"\n',
            encoding="utf-8",
        )

        bb = BBCode(profile="custom", profile_dirs=[tmp_path])
        result = bb.convert("[mytag]hello[/mytag]")
        assert result == "<<hello>>"

    def test_string_profile_dirs(self, tmp_path: Path) -> None:
        """Accept string paths in profile_dirs."""
        profile_file = tmp_path / "strdir.toml"
        profile_file.write_text(
            '[tags.strtag]\ntemplate = "({content})"\n',
            encoding="utf-8",
        )

        bb = BBCode(profile="strdir", profile_dirs=[str(tmp_path)])
        assert bb.convert("[strtag]x[/strtag]") == "(x)"


class TestExtraTags:
    """Test extra_tags parameter on the constructor."""

    def test_add_custom_tag(self) -> None:
        """Add a custom tag via extra_tags."""
        bb = BBCode(extra_tags={"custom": TagDef(template="[{content}]")})
        assert bb.convert("[custom]x[/custom]") == "[x]"

    def test_override_existing_tag(self) -> None:
        """Override an existing tag via extra_tags."""
        bb = BBCode(extra_tags={"b": TagDef(template="__{content}__")})
        assert bb.convert("[b]x[/b]") == "__x__"

    def test_self_closing_extra_tag(self) -> None:
        """Add a self-closing tag via ``extra_tags``."""
        bb = BBCode(extra_tags={"br": TagDef(template="<br>", self_closing=True)})
        assert bb.convert("[br]") == "<br>"

    def test_regex_extra_tag(self) -> None:
        """Add a regex tag via ``extra_tags``."""
        bb = BBCode(
            extra_tags={
                "size": TagDef(
                    pattern=r"\[size=\d+\](.*?)\[/size\]",
                    replace="{1}",
                )
            },
        )
        assert bb.convert("[size=3]hello[/size]") == "hello"

    def test_mixed_mode_extra_tag_raises(self) -> None:
        """Reject an ``extra_tags`` definition that mixes template and regex."""
        with pytest.raises(ValueError, match="mixes template and regex fields"):
            BBCode(
                extra_tags={
                    "zz": TagDef(template="T{content}", pattern="x", replace="y")
                },
            )


_TAG_ROUTES: dict[str, Callable[[dict[str, Any]], BBCode]] = {
    "extra-tags": lambda tags: BBCode(extra_tags=tags),
    "with-tags-mapping": lambda tags: BBCode().with_tags(tags),
    "with-tags-keywords": lambda tags: BBCode().with_tags(**tags),
}
"""Each route that takes tag definitions from the caller, by test id."""
_NOT_A_STRING: Any = 1
"""A ``role`` of the wrong type, typed ``Any`` to reach the runtime check."""
_NOT_A_MAPPING: Any = [("z", TagDef(template="x"))]
"""``extra_tags`` of the wrong type, typed ``Any`` to reach the runtime check."""
_INT_KEYED: Any = {1: TagDef(template="x")}
"""``extra_tags`` with a tag name that is not a string."""


class TestTagDefsAreChecked:
    """Test that the caller's tag definitions pass the checks of a profile file."""

    @pytest.mark.parametrize("route", _TAG_ROUTES.values(), ids=_TAG_ROUTES.keys())
    @pytest.mark.parametrize(
        ("tag_def", "error", "match"),
        [
            pytest.param(
                TagDef(),
                ValueError,
                r"^Tag 'z' has no template or regex fields$",
                id="empty",
            ),
            pytest.param(
                TagDef(distribute=True),
                ValueError,
                r"^Tag 'z' has no template or regex fields$",
                id="no-template",
            ),
            pytest.param(
                TagDef(pattern="a"),
                ValueError,
                r"^Tag 'z' has regex mode but is missing 'replace'$",
                id="regex-half",
            ),
            pytest.param(
                TagDef(role=_NOT_A_STRING),
                TypeError,
                r"^Tag 'z': 'role' must be a string, got int$",
                id="role-not-a-string",
            ),
        ],
    )
    def test_rejected(
        self,
        route: Callable[[dict[str, Any]], BBCode],
        tag_def: object,
        error: type[Exception],
        match: str,
    ) -> None:
        """Raise for a definition that a profile file rejects, with its message."""
        with pytest.raises(error, match=match):
            route({"z": tag_def})

    @pytest.mark.parametrize("route", _TAG_ROUTES.values(), ids=_TAG_ROUTES.keys())
    @pytest.mark.parametrize(
        ("tag_def", "expected"),
        [
            pytest.param(
                TagDef(self_closing=True), r"\[z\]a\[/z\]", id="self-closing-only"
            ),
            pytest.param(TagDef(role="bold"), "**a**", id="role"),
            pytest.param(TagDef(pattern="a", replace="b"), r"\[z\]b\[/z\]", id="regex"),
        ],
    )
    def test_accepted(
        self,
        route: Callable[[dict[str, Any]], BBCode],
        tag_def: TagDef,
        expected: str,
    ) -> None:
        """Accept each definition that a profile file accepts."""
        assert route({"z": tag_def}).convert("[z]a[/z]") == expected

    @pytest.mark.parametrize(
        ("route", "field"),
        [
            pytest.param(_TAG_ROUTES["extra-tags"], "extra_tags", id="extra-tags"),
            pytest.param(
                _TAG_ROUTES["with-tags-mapping"], "with_tags", id="with-tags-mapping"
            ),
            pytest.param(
                _TAG_ROUTES["with-tags-keywords"],
                "with_tags",
                id="with-tags-keywords",
            ),
        ],
    )
    def test_value_not_a_tagdef_names_the_route(
        self, route: Callable[[dict[str, Any]], BBCode], field: str
    ) -> None:
        """Name the route and the tag when a value is not a ``TagDef``."""
        with pytest.raises(
            TypeError,
            match=rf"^{field}\['z'\] must be a TagDef, "
            r"got dict: \{'template': 'x'\}$",
        ):
            route({"z": {"template": "x"}})

    @pytest.mark.parametrize("route", _TAG_ROUTES.values(), ids=_TAG_ROUTES.keys())
    @pytest.mark.parametrize(
        "name", ["font-size", "_x", "ä", "x y", "", "B", "Font_Size"]
    )
    def test_name_the_parser_cant_read_is_rejected(
        self, route: Callable[[dict[str, Any]], BBCode], name: str
    ) -> None:
        """Reject a tag in brackets whose name the parser never reads as a tag."""
        message = (
            f"Tag {name!r} can't be written as [{name}]: a tag name holds only "
            "lowercase ASCII letters, digits, '_', '*' and '#', and doesn't "
            "start with '_'. The parser lowercases each name that it reads, "
            "so [B] and [b] are the same tag"
        )
        with pytest.raises(ValueError, match=rf"\A{re.escape(message)}\Z"):
            route({name: TagDef(template="<{content}>")})

    @pytest.mark.parametrize(
        ("tag_def", "source", "expected"),
        [
            pytest.param(TagDef(pattern="zz", replace="y"), "zz", "y", id="regex"),
            pytest.param(
                TagDef(template="<{content}>", open="%%", close="%%"),
                "%%a%%",
                "<a>",
                id="between-two-strings",
            ),
        ],
    )
    def test_name_of_a_tag_not_in_brackets_is_free(
        self, tag_def: TagDef, source: str, expected: str
    ) -> None:
        """Accept any name for a tag that is never written as ``[name]``."""
        assert BBCode(extra_tags={"my-tag": tag_def}).convert(source) == expected

    def test_key_not_a_string_is_named(self) -> None:
        """Name a tag name that is not a string, apart from its definition."""
        with pytest.raises(
            TypeError, match=r"^extra_tags key 1 must be a string, got int$"
        ):
            BBCode(extra_tags=_INT_KEYED)

    def test_with_tags_checks_only_the_winning_definition(self) -> None:
        """Accept a definition in ``tags`` that a keyword argument replaces."""
        bb = BBCode().with_tags({"z": TagDef()}, z=TagDef(template="Z{content}"))
        assert bb.convert("[z]a[/z]") == "Za"

    def test_with_tags_tags_must_be_a_mapping(self) -> None:
        """Reject ``tags`` that is not a mapping, naming the argument."""
        with pytest.raises(
            TypeError, match=r"^with_tags tags must map tag names to TagDef"
        ):
            BBCode().with_tags(_NOT_A_MAPPING)

    def test_extra_tags_must_be_a_mapping(self) -> None:
        """Reject ``extra_tags`` that is not a mapping, naming it."""
        with pytest.raises(
            TypeError, match=r"^extra_tags must map tag names to TagDef"
        ):
            BBCode(extra_tags=_NOT_A_MAPPING)


class TestWithTags:
    """Test the with_tags() derivation method."""

    def test_add_new_tag(self) -> None:
        """Add a new tag via with_tags()."""
        base = BBCode()
        custom = base.with_tags(x=TagDef(template="[{content}]"))
        assert custom.convert("[x]hello[/x]") == "[hello]"

    def test_override_existing_tag(self) -> None:
        """Override an existing tag via with_tags()."""
        custom = BBCode().with_tags(b=TagDef(template="__{content}__"))
        assert custom.convert("[b]x[/b]") == "__x__"

    def test_original_unchanged(self) -> None:
        """Verify the original instance is not mutated."""
        base = BBCode()
        original_tags = dict(base.tags)
        base.with_tags(x=TagDef(template="[{content}]"))
        assert dict(base.tags) == original_tags

    def test_preserves_unknown_tags_strategy(self) -> None:
        """Verify with_tags() preserves unknown_tags setting."""
        base = BBCode(unknown_tags="error")
        custom = base.with_tags(x=TagDef(template="[{content}]"))
        with pytest.raises(UnknownTagError):
            custom.convert("[foo]bar[/foo]")

    def test_dict_with_non_identifier_tag_name(self) -> None:
        """Accept non-identifier tag names via the dict parameter."""
        custom = BBCode().with_tags({"*": TagDef(template="- {content}")})
        assert custom.convert("[*]item[/*]") == "- item"

    def test_dict_and_kwargs_merged(self) -> None:
        """Merge dict and kwargs, with kwargs winning on overlap."""
        custom = BBCode().with_tags(
            {"x": TagDef(template="DICT"), "y": TagDef(template="DICT")},
            x=TagDef(template="KWARG"),
        )
        assert custom.convert("[x]a[/x]") == "KWARG"
        assert custom.convert("[y]a[/y]") == "DICT"

    def test_dict_none_default(self) -> None:
        """Pass tags=None explicitly (same as omitting it)."""
        custom = BBCode().with_tags(None, x=TagDef(template="[{content}]"))
        assert custom.convert("[x]a[/x]") == "[a]"

    def test_dict_only(self) -> None:
        """Pass only the dict parameter with no kwargs."""
        custom = BBCode().with_tags({"z": TagDef(template="Z:{content}")})
        assert custom.convert("[z]hi[/z]") == "Z:hi"


class TestValidate:
    """Test the validate() method."""

    def test_valid_bbcode(self) -> None:
        """Return empty list for valid BBCode."""
        assert BBCode().validate("[b]hello[/b]") == []

    def test_unclosed_tag(self) -> None:
        """Report an unclosed tag at its opening tag."""
        assert BBCode().validate("[b]unclosed") == [
            ValidationIssue("b", "Unclosed tag", 0)
        ]

    def test_unknown_tag_error_mode(self) -> None:
        """Report an unknown tag in error mode."""
        assert BBCode(unknown_tags="error").validate("[foo]x[/foo]") == [
            ValidationIssue("foo", "Unknown tag", 0)
        ]

    @pytest.mark.parametrize("strategy", ["passthrough", "strip"])
    def test_unknown_tag_is_not_reported(
        self, strategy: Literal["passthrough", "strip"]
    ) -> None:
        """Report nothing for an unknown tag when it is kept or stripped."""
        assert BBCode(unknown_tags=strategy).validate("[foo]x[/foo]") == []

    def test_no_false_positives_for_regex_markers(self) -> None:
        """Return no issues for regex-handled list markers."""
        bb = BBCode(profile="common", unknown_tags="error")
        issues = bb.validate("[list][*]item one[*]item two[/list]")
        assert issues == []

    def test_no_false_positives_for_gazelle_markers(self) -> None:
        """Return no issues for gazelle star/hash list markers."""
        bb = BBCode(profile="gazelle", unknown_tags="error")
        issues = bb.validate("[*]item one\n[*]item two")
        assert issues == []


class TestFix:
    """Test the fix() method."""

    def test_unclosed_tag(self) -> None:
        """Fix unclosed tag by closing it."""
        assert BBCode().fix("[b]unclosed") == "[b]unclosed[/b]"

    def test_misnested_tags(self) -> None:
        """Fix misnested tags by reordering, so ``validate`` finds nothing."""
        bb = BBCode()
        result = bb.fix("[b][i]text[/b][/i]")
        assert result == "[b][i]text[/i][/b]"
        assert bb.validate(result) == []

    def test_already_valid(self) -> None:
        """Return valid BBCode unchanged."""
        assert BBCode().fix("[b]text[/b]") == "[b]text[/b]"

    @pytest.mark.parametrize(
        ("profile", "source"),
        [
            ("common", "[list][*]a[*]b[/list]"),
            ("unit3d", "[list][*]a[*]b[/list]"),
            ("gazelle", "==Head=="),
            ("gazelle", "[*] one\n[*] two"),
            ("gazelle", "[#] one\n[#] two"),
            ("steam", "[previewyoutube=abc][/previewyoutube]"),
            (SITE_PROFILE, "[char]heart[/char]"),
        ],
        ids=[
            "common-list",
            "unit3d-list",
            "gazelle-heading",
            "gazelle-star-list",
            "gazelle-hash-list",
            "steam-previewyoutube",
            "site-char",
        ],
    )
    def test_regex_mode_markup_is_left_as_bbcode(
        self, site_profiles: Path, profile: str, source: str
    ) -> None:
        """Return well-formed BBCode unchanged, not rewritten into Markdown."""
        bb = BBCode(profile=profile, profile_dirs=[site_profiles])
        assert bb.fix(source) == source


class TestTagsProperty:
    """Test the tags property."""

    def test_returns_mapping_proxy(self) -> None:
        """Verify tags returns a MappingProxyType."""
        assert isinstance(BBCode().tags, MappingProxyType)

    def test_read_only(self) -> None:
        """Verify tags mapping is read-only."""
        bb = BBCode()
        with pytest.raises(TypeError):
            bb.tags["x"] = TagDef(template="nope")  # ty: ignore[invalid-assignment]

    def test_reflects_extra_tags(self) -> None:
        """Add ``extra_tags`` to the profile's tags, removing none."""
        bb = BBCode(extra_tags={"custom": TagDef(template="[{content}]")})
        assert bb.tags.keys() == BBCode().tags.keys() | {"custom"}

    def test_reflects_with_tags(self) -> None:
        """Add the tags from ``with_tags()`` to the instance's tags, removing none."""
        bb = BBCode().with_tags(x=TagDef(template="[{content}]"))
        assert bb.tags.keys() == BBCode().tags.keys() | {"x"}

    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_leaves_out_regex_passes(self, profile: str) -> None:
        """List no regex-mode definition, such as ``list_unordered``."""
        tags = BBCode(profile=profile).tags
        assert [name for name, tag in tags.items() if tag.pattern is not None] == []

    def test_regex_extra_tag_converts_but_is_not_listed(self) -> None:
        """Apply a regex-mode extra tag while keeping its name out of ``tags``."""
        bb = BBCode(extra_tags={"shout": TagDef(pattern=r"!!(\w+)!!", replace="{1}")})
        assert ("shout" in bb.tags, bb.convert("a !!b!! c")) == (False, "a b c")


class TestImmutability:
    """Test that BBCode instances are immutable after construction."""

    def test_multiple_converts_same_result(self) -> None:
        """Verify same instance produces same results across calls."""
        bb = BBCode()
        result1 = bb.convert("[b]hello[/b]")
        result2 = bb.convert("[b]hello[/b]")
        assert result1 == result2 == "**hello**"


class TestUnknownTags:
    """Test unknown_tags parameter behavior."""

    def test_strip(self) -> None:
        """Strip unknown tags, keeping content."""
        result = BBCode(unknown_tags="strip").convert("[foo]bar[/foo]")
        assert result == "bar"

    def test_error(self) -> None:
        """Raise UnknownTagError for unknown tags."""
        with pytest.raises(UnknownTagError):
            BBCode(unknown_tags="error").convert("[foo]bar[/foo]")

    def test_passthrough(self) -> None:
        """Pass through unknown tags as text, their brackets escaped."""
        result = BBCode(unknown_tags="passthrough").convert("[foo]bar[/foo]")
        assert result == r"\[foo\]bar\[/foo\]"

    def test_default_is_passthrough(self) -> None:
        """Verify default unknown_tags is passthrough (from common profile)."""
        result = BBCode().convert("[foo]bar[/foo]")
        assert result == r"\[foo\]bar\[/foo\]"

    @pytest.mark.parametrize(
        ("strategy", "expected"),
        [
            pytest.param("passthrough", r"\[foo_bar\]x\[/foo_bar\] \[a_b=1\]y"),
            pytest.param("strip", "x y"),
        ],
    )
    def test_name_with_an_underscore_is_a_tag(
        self, strategy: Literal["passthrough", "strip"], expected: str
    ) -> None:
        """Read an unknown name with ``_`` as a tag, as any other name."""
        bb = BBCode(unknown_tags=strategy)
        assert bb.convert("[foo_bar]x[/foo_bar] [a_b=1]y") == expected

    @pytest.mark.parametrize("unknown_tags", ["passthrough", "strip", "error"])
    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("[hr_pair]x[/hr_pair]", id="underscore"),
            pytest.param("[previewyoutube]x[/previewyoutube]", id="letters"),
        ],
    )
    def test_name_of_a_regex_tag_is_text(
        self, unknown_tags: UnknownTagStrategy, source: str
    ) -> None:
        """Keep a regex tag's name in brackets as text, as a delimited tag's is."""
        bb = BBCode(profile="steam", unknown_tags=unknown_tags)
        expected = source.replace("[", "\\[").replace("]", "\\]")
        assert (bb.convert(source), bb.validate(source), bb.fix(source)) == (
            expected,
            [],
            source,
        )

    def test_name_with_an_underscore_is_reported(self) -> None:
        """Report and close an unknown tag whose name holds ``_``."""
        bb = BBCode(unknown_tags="error")
        source = "[foo_bar]x[/foo_bar] [a_b=1]y"
        with pytest.raises(UnknownTagError, match=r"\[foo_bar\] at position 0"):
            bb.convert(source)
        assert bb.validate(source) == [
            ValidationIssue("foo_bar", "Unknown tag", 0),
            ValidationIssue("a_b", "Unclosed tag", 21),
            ValidationIssue("a_b", "Unknown tag", 21),
        ]
        assert bb.fix(source) == "[foo_bar]x[/foo_bar] [a_b=1]y[/a_b]"

    @pytest.mark.parametrize("value", ["drop", "Strip", ""])
    def test_invalid_value_names_it_and_the_valid_ones(self, value: str) -> None:
        """Reject a value that is not a strategy, as the CLI does."""
        message = (
            f"Invalid unknown_tags value: {value!r} "
            "(expected one of 'error', 'passthrough', 'strip')"
        )
        options: dict[str, Any] = {"unknown_tags": value}
        with pytest.raises(ValueError, match=rf"\A{re.escape(message)}\Z"):
            BBCode(**options)

    def test_value_that_is_not_a_string_raises_type_error(self) -> None:
        """Reject a value that is not a string with a TypeError."""
        message = "'unknown_tags' must be a string, got int: 1"
        options: dict[str, Any] = {"unknown_tags": 1}
        with pytest.raises(TypeError, match=rf"\A{re.escape(message)}\Z"):
            BBCode(**options)


class TestPhpbbAttachment:
    """Test that phpBB's inline attachment names its file."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[attachment=0]file.png[/attachment]",
                "[Attachment: file.png]",
                id="attachment",
            ),
            pytest.param(
                "see [attachment=1]a b.txt[/attachment] here",
                "see [Attachment: a b.txt] here",
                id="inline",
            ),
            pytest.param(
                "[attachment=0]notes[b].txt[/attachment]",
                r"[Attachment: notes\[b\].txt]",
                id="bbcode-like-name",
            ),
        ],
    )
    def test_converts(self, source: str, expected: str) -> None:
        """Replace the tag with a line that names the stored file."""
        assert BBCode(profile="phpbb").convert(source) == expected


class TestGazelleHeadings:
    """Test gazelle heading regex patterns match exact ``=`` counts."""

    @pytest.mark.parametrize(
        ("profile", "source", "expected"),
        [
            pytest.param("gazelle", "==Hello World==", "## Hello World", id="h2"),
            pytest.param(
                "gazelle",
                "===Adding Release to Collage===",
                "### Adding Release to Collage",
                id="h3",
            ),
            pytest.param("gazelle", "====Details====", "#### Details", id="h4"),
            pytest.param(
                SITE_PROFILE,
                "===Adding Release to Collage===",
                "### Adding Release to Collage",
                id="site-h3",
            ),
            pytest.param(SITE_PROFILE, "=====Details=====", "##### Details", id="h5"),
            pytest.param(
                SITE_PROFILE,
                "before\n=====Details=====\nafter",
                "before\n\n##### Details\n\nafter",
                id="h5-between-lines",
            ),
            pytest.param(
                SITE_PROFILE,
                "======Details======",
                "======Details======",
                id="six",
            ),
        ],
    )
    def test_heading(
        self, site_profiles: Path, profile: str, source: str, expected: str
    ) -> None:
        """Render each run of ``=`` as the heading of its level, no ``=`` left."""
        bb = BBCode(profile=profile, profile_dirs=[site_profiles])
        assert bb.convert(source) == expected

    @pytest.mark.parametrize(
        ("source", "fixed", "issues"),
        [
            pytest.param(
                "[b]==x[/b]==",
                "[b]==x==[/b]",
                [("heading_2", "Misnested tag: closed by [/b]")],
                id="closing-tag-inside",
            ),
            pytest.param(
                "==[b]x==\nmore",
                "==[b]x[/b]==\nmore",
                [("b", "Misnested tag: closed by ==")],
                id="tag-left-open-inside",
            ),
            pytest.param("==[b]x[/b]==", "==[b]x[/b]==", [], id="well-formed"),
        ],
    )
    def test_validate_and_fix_read_the_heading(
        self, source: str, fixed: str, issues: list[tuple[str, str]]
    ) -> None:
        """Report and fix the tags in and around a heading, and keep it as typed."""
        bb = BBCode(profile="gazelle")
        assert [(issue.tag, issue.message) for issue in bb.validate(source)] == issues
        assert bb.fix(source) == fixed
        assert bb.convert(fixed) == bb.convert(source)

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[b]==x==[/b]", "## **x**", id="bold"),
            pytest.param("[i]==x==[/i]", "## *x*", id="italic"),
            pytest.param("[u]==x==[/u]", "## <u>x</u>", id="underline"),
            pytest.param("[s]==x==[/s]", "## <del>x</del>", id="strikethrough"),
            pytest.param("[size=5]==x==[/size]", "## x", id="size"),
            pytest.param("[b][headline=2]x[/headline][/b]", "## **x**", id="headline"),
        ],
    )
    def test_heading_in_inline_markup_stays_a_heading(
        self, source: str, expected: str
    ) -> None:
        """Keep the heading's marker at the start of the line, outside the markup."""
        bb = BBCode(profile="gazelle", preset="commonmark")
        assert bb.convert(source) == expected

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[[a[b]]", "a\\[b", id="bracket-in-the-name"),
            pytest.param("[[[Page]]]", "\\[Page\\]", id="brackets-around"),
            pytest.param("[[a [[b]]", "\\[\\[a b", id="innermost"),
            pytest.param("[[==x==]]", "==x==", id="heading-in-the-name-is-text"),
            pytest.param("== ==", "\\== ==", id="blank-heading-is-text"),
        ],
    )
    def test_wiki_link_and_blank_heading(self, source: str, expected: str) -> None:
        """Read a wiki link's name as text, and a heading with no text as text."""
        assert (
            BBCode(profile="gazelle", preset="commonmark").convert(source) == expected
        )

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("==[b]x\ry==\nmore", id="carriage-return"),
            pytest.param("==[b][code]x[/b]=y[/code]==", id="raw-ends-at-parent"),
            pytest.param("==[code]a==b[/code]==", id="raw-closed-on-the-line"),
        ],
    )
    def test_fix_keeps_what_convert_shows(self, source: str) -> None:
        """Read the same headings before and after ``fix``, with a CR or a raw tag."""
        bb = BBCode(profile="gazelle")
        assert bb.convert(bb.fix(source)) == bb.convert(source)

    @pytest.mark.parametrize(
        ("source", "expected", "fixed"),
        [
            pytest.param(
                "==[code][/b]==Q",
                "## `[/b]`\n\nQ",
                "==[code][/b][/code]==Q",
                id="code",
            ),
            pytest.param(
                "==[pre][/b]==Q", "## `[/b]`\n\nQ", "==[pre][/b][/pre]==Q", id="pre"
            ),
            pytest.param(
                "==[plain][/b]==Q",
                "## \\[/b\\]\n\nQ",
                "==[plain][/b][/plain]==Q",
                id="plain",
            ),
            pytest.param(
                "==[tex][/b]==Q",
                "## $$\\[/b\\]$$\n\nQ",
                "==[tex][/b][/tex]==Q",
                id="tex",
            ),
            pytest.param(
                "Intro\n==Setup [code]make [/b]==\nRun it.",
                "Intro\n\n## Setup `make [/b]`\n\nRun it.",
                "Intro\n==Setup [code]make [/b][/code]==\nRun it.",
                id="between-lines",
            ),
            pytest.param(
                "==[code]x[/b]==Q[/code]",
                "## `x[/b]`\n\nQ\\[/code\\]",
                "==[code]x[/b][/code]==Q[/code]",
                id="own-closing-tag-after-the-heading",
            ),
        ],
    )
    def test_raw_tag_left_open_ends_at_the_closing_string(
        self, source: str, expected: str, fixed: str
    ) -> None:
        """End a raw tag's content at the heading's ``==``, and read no text twice.

        A closing tag of no open tag ends no raw tag, but the heading's
        closing string after it ends the heading, and the raw tag with it.
        """
        bb = BBCode(profile="gazelle")
        assert bb.convert(source) == expected
        assert bb.fix(source) == fixed
        assert bb.fix(fixed) == fixed
        assert bb.convert(fixed) == expected

    @pytest.mark.parametrize(
        ("source", "expected", "fixed"),
        [
            pytest.param(
                "[b]==x[/b][plain]y[/u]==[b]Q[/b][/plain]",
                "## **x**y\\[/u\\]==\\[b\\]Q\\[/b\\]",
                "[b]==x==[/b][plain]y[/u]==[b]Q[/b][/plain]",
                id="own-closing-tag",
            ),
            pytest.param(
                "[b]==x[/b][code]y[/u]==[i]Q[/i]",
                "## **x**`y[/u]==[i]Q[/i]`",
                "[b]==x==[/b][code]y[/u]==[i]Q[/i][/code]",
                id="left-open",
            ),
        ],
    )
    def test_raw_tag_runs_past_a_heading_that_a_misnest_ended(
        self, source: str, expected: str, fixed: str
    ) -> None:
        """Read past the ``==`` of a heading that ``[/b]`` closed, as raw text."""
        bb = BBCode(profile="gazelle")
        assert bb.convert(source) == expected
        assert bb.fix(source) == fixed
        assert bb.fix(fixed) == fixed
        assert bb.convert(fixed) == expected

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("==[code]x==Q", "==`x==Q`", id="raw-tag"),
            pytest.param("==[b]x==Q", "## **x**\n\nQ", id="bold"),
        ],
    )
    def test_tag_left_open_without_a_closing_tag(
        self, source: str, expected: str
    ) -> None:
        """Make no heading past a raw tag left open, and end a bold one at ``==``."""
        assert BBCode(profile="gazelle").convert(source) == expected

    @pytest.mark.parametrize(
        "source", ["[b]==[/b]==", "[b]==[/b]x==", "a[u]===[/u]===b"]
    )
    def test_fix_leaves_out_an_empty_heading(self, source: str) -> None:
        """Write no empty heading, whose strings would not read back as one."""
        bb = BBCode(profile="gazelle")
        fixed = bb.fix(source)
        assert "==" not in fixed
        assert bb.convert(fixed) == bb.convert(source)

    def test_heading_holds_no_tag_left_open(self) -> None:
        """End a ``[b]`` left open in a heading with it, not on the next line."""
        assert BBCode(profile="gazelle").convert("==[b]x==\nmore") == "## **x**\n\nmore"

    @pytest.mark.parametrize("operation", ["convert", "validate", "fix"])
    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(lambda n: "==x" * n, id="openers"),
            pytest.param(lambda n: "[[x" * n, id="wiki-openers"),
            pytest.param(lambda n: "== [code] " * n, id="unclosed-raw-tags"),
            pytest.param(
                lambda n: "==[code][/b]==\n" * n, id="raw-tags-left-open-in-headings"
            ),
            pytest.param(lambda n: "==" + "x" * (8 * n), id="long-content"),
            pytest.param(lambda n: "a == b [code]x == y[/code]\n" * n, id="raw-lines"),
            pytest.param(lambda n: "[b]==x[/b]==" * n, id="misnests"),
            pytest.param(lambda n: "[[==x" * n, id="heading-openers-in-wiki-openers"),
            pytest.param(lambda n: "==[[x" * n, id="wiki-openers-in-heading-openers"),
            pytest.param(lambda n: "==[[x]]" * n, id="wiki-links-in-heading-openers"),
            pytest.param(lambda n: "[[" * (4 * n), id="wiki-opener-runs"),
            pytest.param(lambda n: "==x== " * n, id="headings-on-one-line"),
            pytest.param(lambda n: "==x== " * n + "[" * n, id="headings-then-brackets"),
        ],
    )
    def test_time_is_linear(self, operation: str, build: Callable[[int], str]) -> None:
        """Take about four times as long on four times the input, not sixteen."""
        bb = BBCode(profile="gazelle")
        assert_scales_linearly(build, getattr(bb, operation), small=500, large=2_000)


class TestGazelleNoTrigger:
    """Test that ``[n]`` is empty, as in Gazelle, where it only breaks up BBCode."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[[n]b]x[[n]/b]", r"\[b\]x\[/b\]", id="breaks-up-a-tag"),
            pytest.param("a [n]b", "a b", id="writes-nothing"),
            pytest.param("[n][b]x[/b]", "**x**", id="does-not-hold-the-text-after"),
        ],
    )
    def test_converts(self, source: str, expected: str) -> None:
        """Write nothing for ``[n]``, and parse the text around it as usual."""
        assert BBCode(profile="gazelle").convert(source) == expected


class TestGazelleNestedNumberedItem:
    """Test that an inline ``[#]`` nests in a ``[*]`` line, as in Gazelle."""

    @pytest.mark.parametrize("profile", ["gazelle", SITE_PROFILE])
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[*] one\n[*] two [#] two.one",
                "- one\n- two\n  1. two.one",
                id="numbered-in-a-bullet-line",
            ),
            pytest.param(
                "[#] a [*] b\n[#] c",
                "1. a\n   - b\n1. c",
                id="bullet-in-a-numbered-line",
            ),
            pytest.param(
                "[list][#]a[#]b[/list]",
                "1. a\n1. b",
                id="numbered-items-in-a-list",
            ),
            pytest.param(
                "[list][#]a\nmore[#]b[/list]",
                "1. a\\\n   more\n\n1. b",
                id="numbered-item-in-a-list-spans-lines",
            ),
            pytest.param(
                "[#]x\n[#]y\n[*]z",
                "1. x\n1. y\n\n- z",
                id="lines-end-the-items",
            ),
            pytest.param(
                "[list][#]a[list][#]b[/list][#]c[/list]",
                "1. a\n   1. b\n1. c",
                id="nested-lists-of-numbered-items",
            ),
            pytest.param(
                "[list][*]a[list][#]b[/list][*]c[/list]",
                "- a\n  1. b\n- c",
                id="numbered-list-in-a-bullet-item",
            ),
            pytest.param(
                "[list][#]a[list][*]b[*]c[/list][#]d[/list]",
                "1. a\n   - b\n   - c\n1. d",
                id="bullet-list-in-a-numbered-item",
            ),
            pytest.param(
                "[list][#]a[list][#]b[list][#]c[/list][#]d[/list][#]e[/list]",
                "1. a\n   1. b\n      1. c\n   1. d\n1. e",
                id="three-levels",
            ),
        ],
    )
    def test_converts(
        self, site_profiles: Path, profile: str, source: str, expected: str
    ) -> None:
        """Nest the numbered item, and keep the items of a ``[list]`` as items."""
        assert (
            BBCode(profile=profile, profile_dirs=[site_profiles]).convert(source)
            == expected
        )

    @pytest.mark.parametrize(
        "source",
        [
            "[*] one\n[*] two [#] two.one",
            "[list][#]a[#]b[/list]",
            "[#]x\n[*]y",
            "[list][#]a[list][#]b[/list][#]c[/list]",
            "[list][*]a[list][#]b[/list][*]c[/list]",
        ],
    )
    def test_validate_reports_nothing(self, source: str) -> None:
        """Report no issue for a nested item, or an item in a ``[list]``."""
        assert BBCode(profile="gazelle").validate(source) == []


class TestGazelleImageWithUrl:
    """Test that ``[img=URL]`` is one whole tag in Gazelle, with no ``[/img]``."""

    @pytest.mark.parametrize("profile", ["gazelle", SITE_PROFILE])
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "a [img=https://e.com/x.png] b\nnext [b]line[/b]",
                "a ![](https://e.com/x.png) b\\\nnext **line**",
                id="url-then-text",
            ),
            pytest.param("[img=/up/x.png]", "![](/up/x.png)", id="site-path"),
            pytest.param(
                "[img=500]https://e.com/x.png[/img]",
                "![](https://e.com/x.png)",
                id="size-then-content",
            ),
            pytest.param(
                "[plain][img=https://e.com/x.png][/plain]",
                r"\[img=<https://e.com/x.png>\]",
                id="raw-stays-text",
            ),
        ],
    )
    def test_converts(
        self, site_profiles: Path, profile: str, source: str, expected: str
    ) -> None:
        """Write the image at the URL, and keep the text after the tag as text."""
        assert (
            BBCode(profile=profile, profile_dirs=[site_profiles]).convert(source)
            == expected
        )

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize("profile", ["gazelle", SITE_PROFILE])
    @pytest.mark.parametrize(
        "url", ["https://e.com/x.png", "/up/x.png", "http://e.com/a_(b)*.png"]
    )
    def test_renders_through_the_image_role_of_every_preset(
        self, site_profiles: Path, profile: str, preset: str, url: str
    ) -> None:
        """Write what the preset writes for ``[img]URL[/img]``, not a fixed form."""
        bb = BBCode(profile=profile, preset=preset, profile_dirs=[site_profiles])
        assert bb.convert(f"[img={url}]") == bb.convert(f"[img]{url}[/img]")

    @pytest.mark.parametrize(
        ("preset", "expected"),
        [
            pytest.param("reddit", "[image](https://e.com/x.png)", id="reddit"),
            pytest.param("gfm", "![](https://e.com/x.png)", id="gfm"),
        ],
    )
    def test_preset_sets_the_form(self, preset: str, expected: str) -> None:
        """Follow the preset: Reddit has no inline image, so it writes a link."""
        bb = BBCode(profile="gazelle", preset=preset)
        assert bb.convert("[img=https://e.com/x.png]") == expected

    def test_validate_reports_nothing(self) -> None:
        """Report no unclosed ``[img]`` for a tag that needs no closing tag."""
        assert BBCode(profile="gazelle").validate("a [img=https://e.com/x.png] b") == []

    def test_validate_reports_the_tags_around_it(self) -> None:
        """Report an unclosed tag around the image."""
        issues = BBCode(profile="gazelle").validate("[b][img=/up/x.png] bold")
        assert [(issue.tag, issue.message) for issue in issues] == [
            ("b", "Unclosed tag")
        ]

    def test_fix_closes_the_tags_around_it(self) -> None:
        """Close an unclosed tag around the image, and leave the image as it is."""
        source = "[b][img=/up/x.png] bold"
        bb = BBCode(profile="gazelle")
        assert bb.fix(source) == "[b][img=/up/x.png] bold[/b]"
        assert bb.convert(bb.fix(source)) == bb.convert(source)

    @pytest.mark.parametrize("operation", ["convert", "validate", "fix"])
    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(lambda n: "[img=https://e.com/x.png" * n, id="unclosed-tags"),
            pytest.param(lambda n: "[img=https://" + "a" * (20 * n), id="long-url"),
            pytest.param(lambda n: "[img=https://e.com/x.png]" * n, id="whole-tags"),
            pytest.param(lambda n: "[img=/[img=/a.png]" * n, id="nested-openers"),
        ],
    )
    def test_time_is_linear(self, operation: str, build: Callable[[int], str]) -> None:
        """Take about four times as long on four times the input, not sixteen.

        A URL that stops at ``]`` only would scan to the end of the text from
        each unclosed ``[img=``.
        """
        bb = BBCode(profile="gazelle")
        assert_scales_linearly(build, getattr(bb, operation), small=1_000, large=4_000)


class TestSiteLinks:
    """Test that a site's wiki, artist, user and rule tags link to its pages."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[[Tom & Jerry]]",
                "[Tom & Jerry](https://example.org/wiki.php?action=article"
                "&name=Tom%20%26%20Jerry)",
                id="wiki-ampersand",
            ),
            pytest.param(
                "[[a/b+c#d]]",
                "[a/b+c#d](https://example.org/wiki.php?action=article"
                "&name=a%2Fb%2Bc%23d)",
                id="wiki-separators",
            ),
            pytest.param(
                "[artist]A & B[/artist]",
                "[A & B](https://example.org/artist.php?artistname=A%20%26%20B)",
                id="artist",
            ),
            pytest.param(
                "[[Tom &amp; Jerry]]",
                "[Tom & Jerry](https://example.org/wiki.php?action=article"
                "&name=Tom%20%26%20Jerry)",
                id="wiki-entity-is-decoded-then-encoded",
            ),
            pytest.param(
                "[[a &#91;b&#93; c]]",
                r"[a \[b\] c](https://example.org/wiki.php?action=article"
                "&name=a%20%5Bb%5D%20c)",
                id="wiki-bracket-entity-is-percent-encoded",
            ),
            pytest.param(
                "[user]a&#39;b[/user]",
                "[a'b](https://example.org/user.php?action=search&search=a%27b)",
                id="user-entity-is-decoded-then-encoded",
            ),
            pytest.param(
                "[artist]a\nb[/artist]",
                "[a b](https://example.org/artist.php?artistname=a%20b)",
                id="artist-over-two-lines",
            ),
            pytest.param(
                "[user]a\n\nb[/user]",
                "[a b](https://example.org/user.php?action=search&search=a%20b)",
                id="user-over-a-blank-line",
            ),
            pytest.param(
                "[artist]a\n[b]x[/b][/artist]",
                "[a **x**](https://example.org/artist.php?artistname=a%20x)",
                id="artist-with-a-tag-after-a-line-break",
            ),
            pytest.param(
                "[user]a+b#c[/user]",
                "[a+b#c](https://example.org/user.php?action=search&search=a%2Bb%23c)",
                id="user",
            ),
            pytest.param(
                "[rule]2.1.1[/rule]",
                "[2.1.1](https://example.org/rules.php?p=upload#r2.1.1)",
                id="rule-number",
            ),
            pytest.param(
                "[rule]r2.1.1[/rule]",
                "[2.1.1](https://example.org/rules.php?p=upload#r2.1.1)",
                id="rule-with-r",
            ),
            pytest.param(
                "[rule]h1.1[/rule]",
                "[1.1](https://example.org/rules.php?p=upload#h1.1)",
                id="rule-with-h",
            ),
            pytest.param(
                "[rule]a b[/rule]",
                r"\[rule\]a b\[/rule\]",
                id="rule-with-a-space-is-text",
            ),
            pytest.param(
                "[rule]x[/rule]", r"\[rule\]x\[/rule\]", id="rule-not-a-number"
            ),
            pytest.param(
                "[rule]R2.1[/rule]",
                r"\[rule\]R2.1\[/rule\]",
                id="rule-with-an-uppercase-letter",
            ),
            pytest.param("[rule]2.1", r"\[rule\]2.1", id="unclosed-rule"),
            pytest.param(
                "[plain][user]bob[/user][/plain]",
                r"\[user\]bob\[/user\]",
                id="raw-stays-text",
            ),
        ],
    )
    def test_converts(self, site_profiles: Path, source: str, expected: str) -> None:
        """Link the name, encoded so that ``&``, ``#`` and ``+`` stay in it."""
        assert (
            BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles]).convert(source)
            == expected
        )

    @pytest.mark.parametrize(
        "source", ["[artist]x[/artist]", "[user]x[/user]", "[rule]1.1[/rule]"]
    )
    def test_gazelle_keeps_the_text(self, source: str) -> None:
        """Leave the tags unlinked in ``gazelle``, which has no site to link to."""
        assert "](" not in BBCode(profile="gazelle").convert(source)

    @pytest.mark.parametrize(
        "source",
        [
            "[rule]x",
            "[rule]2.1",
            ")][rule](",
            "[rule]2.1 [b]",
            "[artist]x",
            "[user]x",
            "[artist]a[/user]",
        ],
    )
    @pytest.mark.parametrize("escape", [True, False])
    def test_fix_does_not_change_the_conversion(
        self, site_profiles: Path, source: str, *, escape: bool
    ) -> None:
        """Convert the fixed text as the text itself, so ``fix`` makes no link."""
        bb = BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles], escape=escape)
        assert bb.convert(bb.fix(source)) == bb.convert(source)

    @pytest.mark.parametrize(
        "opener",
        [
            pytest.param("[artist]", id="artist"),
            pytest.param("[user]", id="user"),
            pytest.param("[url]", id="url"),
            pytest.param("[artist]a\n", id="artist-with-a-line-break"),
            pytest.param("[url=https://e.com]a\n", id="url-with-a-line-break"),
        ],
    )
    def test_unclosed_link_tags_take_linear_time(
        self, site_profiles: Path, opener: str
    ) -> None:
        """Take about four times as long on four times the unclosed tags.

        The tags nest to the cap. Each nested link writes the text inside it
        again, and a single-line label joins its lines, so a pass over all of
        the nested text at every level would show as a growing cost per tag.
        """
        bb = BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles])
        assert_scales_linearly(
            lambda n: opener * n, bb.convert, small=2_000, large=8_000
        )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[url=https://e.com]a\r\nb[/url]",
                "[a b](https://e.com)",
                id="crlf",
            ),
            pytest.param(
                "[url=https://e.com]a\rb[/url]", "[a b](https://e.com)", id="cr"
            ),
            pytest.param(
                "[url=https://e.com]a\n\n  b  \n[/url]",
                "[a   b  ](https://e.com)",
                id="blank-line-and-edge-spaces",
            ),
            pytest.param(
                "[url=https://e.com]a [b]x\ny[/b][/url]",
                "[a **x** **y**](https://e.com)",
                id="line-break-inside-a-nested-tag",
            ),
            pytest.param(
                "[artist]a\r\n\r\nb[/artist]",
                "[a b](https://example.org/artist.php?artistname=a%20b)",
                id="artist-over-crlf-blank-line",
            ),
        ],
    )
    def test_label_lines_are_joined(
        self, site_profiles: Path, source: str, expected: str
    ) -> None:
        """Join the lines of a link label with single spaces, whatever the break."""
        assert (
            BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles]).convert(source)
            == expected
        )

    def test_validate_reports_nothing(self, site_profiles: Path) -> None:
        """Report no issue for a link tag, a rule or a wiki link."""
        source = "[artist]a[/artist] [user]b[/user] [rule]1.1[/rule] [[c]]"
        assert (
            BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles]).validate(source)
            == []
        )


class TestQueryFilter:
    """Test the ``query`` filter of a template-mode tag."""

    def test_encodes_one_component_of_the_query(self) -> None:
        """Keep ``&``, ``#`` and ``+`` of the value inside its own parameter."""
        tag = TagDef(template="[{content}](https://e.com/?q={text|query}&x=1)")
        bb = BBCode(extra_tags={"find": tag})
        assert bb.convert("[find]a & b#+[/find]") == (
            "[a & b#+](https://e.com/?q=a%20%26%20b%23%2B&x=1)"
        )

    def test_does_not_drop_a_link_that_has_no_scheme_to_check(self) -> None:
        """Encode ``javascript:`` into a path component, which no browser runs."""
        tag = TagDef(template="[{content}](https://e.com/?q={text|query})")
        bb = BBCode(extra_tags={"find": tag})
        assert bb.convert("[find]javascript:x[/find]") == (
            "[javascript:x](https://e.com/?q=javascript%3Ax)"
        )


class TestGazelleQuoteAuthor:
    """Test that a Gazelle quote shows its author without the post number."""

    @pytest.mark.parametrize("profile", ["gazelle", SITE_PROFILE])
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[quote=bob|123]q[/quote]", "**bob:**\n\n> q", id="post"),
            pytest.param("[quote=bob]q[/quote]", "**bob:**\n\n> q", id="name-only"),
            pytest.param(
                "[quote=Bob Smith|123]q[/quote]", "**Bob Smith:**\n\n> q", id="spaces"
            ),
            pytest.param("[QUOTE=bob|123]q[/QUOTE]", "**bob:**\n\n> q", id="upper"),
            pytest.param(
                "[quote=O'Brien|123]q[/quote]", "**O'Brien:**\n\n> q", id="apostrophe"
            ),
        ],
    )
    def test_quote_names_the_author(
        self, site_profiles: Path, profile: str, source: str, expected: str
    ) -> None:
        """Drop the post number that follows the author's name after ``|``."""
        assert (
            BBCode(profile=profile, profile_dirs=[site_profiles]).convert(source)
            == expected
        )

    def test_fix_and_validate_leave_the_quote_as_written(self) -> None:
        """Keep the attribute in ``fix`` and report no issue in ``validate``."""
        bb = BBCode(profile="gazelle")
        source = "[quote=bob|123]q[/quote]"
        assert bb.fix(source) == source
        assert bb.validate(source) == []


class TestDistributeProfilePresetMerge:
    """Test that distribute flag survives profile+preset tag merge."""

    @pytest.mark.parametrize(("tag", "marker"), [("b", "**"), ("i", "*"), ("s", "~~")])
    def test_distribute_survives_merge(self, tag: str, marker: str) -> None:
        """Wrap each paragraph separately when the profile maps the tag to a role."""
        result = BBCode().convert(f"[{tag}]para1\n\npara2[/{tag}]")
        assert result == f"{marker}para1{marker}\n\n{marker}para2{marker}"


class TestBlankInlineRoles:
    """Test that an inline role with empty or whitespace-only content marks nothing."""

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize("tag", ["b", "i", "u", "s", "sub", "sup", "highlight"])
    @pytest.mark.parametrize(
        ("content", "expected"),
        [("", ""), ("\n", None), ("  ", "  ")],
        ids=["empty", "newline", "spaces"],
    )
    def test_blank_content_renders_without_markup(
        self, preset: str, tag: str, content: str, expected: str | None
    ) -> None:
        """Render the blank content alone, in every inline role of every preset.

        A line break between two lines of text is the preset's hard break.
        """
        if expected is None:
            expected = resolve_preset(preset).hard_break + "\n"
        bb = BBCode(preset=preset)
        assert bb.convert(f"a[{tag}]{content}[/{tag}]b") == f"a{expected}b"

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_unclosed_bold_before_a_newline_is_not_a_thematic_break(
        self, preset: str
    ) -> None:
        """Keep ``[b]`` followed by a line break from rendering as ``****``."""
        assert BBCode(preset=preset).convert("[b]\n") == ""


class TestFinalNewlinePastNestingCap:
    """Test the final newline of a text that ends in a raw tag's opening tag."""

    def test_raw_tag_past_the_cap_is_text_and_keeps_the_newline(self) -> None:
        """Keep the final newline, since the raw tag past the cap is plain text."""
        text = "[b]" * MAX_NESTING_DEPTH + "[code]x\n"
        assert BBCode().convert(text).endswith("\n")

    def test_raw_tag_below_the_cap_drops_the_newline(self) -> None:
        """Drop the final newline, since it is content of the unclosed raw tag."""
        text = "[b]" * (MAX_NESTING_DEPTH - 2) + "[code]x\n"
        assert not BBCode().convert(text).endswith("\n")


class TestRawTagIntegration:
    """Verify raw tags work end-to-end through BBCode class."""

    def test_validate_no_false_positives_in_code(self) -> None:
        """Report no issues for bracket text inside [code]."""
        bb = BBCode(profile="gazelle")
        issues = bb.validate("[code][MP3 / 320][/code]")
        assert issues == []

    def test_validate_no_false_positives_bbcode_in_code(self) -> None:
        """Report no issues for BBCode-like text inside [code]."""
        bb = BBCode(profile="common")
        issues = bb.validate("[code][b]not bold[/b][/code]")
        assert issues == []

    def test_convert_preserves_raw_content(self) -> None:
        """Keep BBCode inside a code block as literal text."""
        bb = BBCode(profile="common")
        assert bb.convert("[code][b]not bold[/b][/code]") == (
            "```\n[b]not bold[/b]\n```"
        )

    def test_convert_code_block_with_brackets(self) -> None:
        """Keep brackets inside a code block as written."""
        bb = BBCode(profile="gazelle")
        result = bb.convert("[code]Ra - To Sirius [MP3 / 320][/code]")
        assert result == "```\nRa - To Sirius [MP3 / 320]\n```"

    def test_fix_raw_tag_round_trip(self) -> None:
        """Leave the content of a raw tag alone."""
        bb = BBCode(profile="common")
        assert bb.fix("[code][b]text[/b][/code]") == "[code][b]text[/b][/code]"


class TestRoles:
    """Test binding role-mode tags to the active preset's roles."""

    @pytest.fixture
    def profile_dir(self, tmp_path: Path) -> Path:
        """Write the custom profiles used by the behaviour checks."""
        (tmp_path / "custom.toml").write_text(
            'markdown_preset = "reddit"\n'
            'layers = ["common"]\n\n'
            '[tags.strike]\nrole = "strikethrough"\n\n'
            '[tags.spoiler]\nrole = "spoiler"\n\n'
            '[tags.s]\ntemplate = "-{content}-"\n',
            encoding="utf-8",
        )
        (tmp_path / "bare.toml").write_text(
            '[tags.b]\ntemplate = "**{content}**"\n', encoding="utf-8"
        )
        return tmp_path

    _SAMPLE = "[strike]a[/strike] [spoiler]b[/spoiler] [s]c[/s]"

    def test_profile_default_preset_and_explicit_template(
        self, profile_dir: Path
    ) -> None:
        """Render roles with the profile's default preset; templates win."""
        bb = BBCode(profile="custom", profile_dirs=[profile_dir])
        assert bb.convert(self._SAMPLE) == "~~a~~ >!b!< -c-"

    def test_explicit_preset_beats_profile_default(self, profile_dir: Path) -> None:
        """Let the ``preset`` argument override the profile's default."""
        bb = BBCode(profile="custom", preset="commonmark", profile_dirs=[profile_dir])
        assert bb.convert(self._SAMPLE) == (
            "<del>a</del> <details><summary>Spoiler</summary>b</details> -c-"
        )

    @pytest.mark.parametrize(
        "preset", ["commonmark", "gfm", "github", "reddit", "obsidian"]
    )
    def test_preset_adds_no_tags(self, profile_dir: Path, preset: str) -> None:
        """Pass ``[spoiler]`` through when the profile does not define it."""
        bb = BBCode(profile="bare", preset=preset, profile_dirs=[profile_dir])
        assert bb.convert("[spoiler]x[/spoiler]") == r"\[spoiler\]x\[/spoiler\]"
        assert set(bb.tags) == {"b"}

    def test_role_and_template_in_profile_raises(self, tmp_path: Path) -> None:
        """Reject a profile tag that sets both ``role`` and ``template``."""
        (tmp_path / "both.toml").write_text(
            '[tags.s]\nrole = "strikethrough"\ntemplate = "x"\n', encoding="utf-8"
        )
        with pytest.raises(ValueError, match=r"remove \['template'\] or remove 'role'"):
            BBCode(profile="both", profile_dirs=[tmp_path])

    def test_variant_without_role_in_profile_raises(self, tmp_path: Path) -> None:
        """Reject a profile tag that sets ``variant`` with a template."""
        (tmp_path / "h.toml").write_text(
            '[tags.h2]\ntemplate = "## {content}"\nvariant = "2"\n', encoding="utf-8"
        )
        with pytest.raises(ValueError, match=r"Tag 'h2': .*variant '2' without role"):
            BBCode(profile="h", profile_dirs=[tmp_path])

    def test_with_tags_binds_to_instance_preset(self) -> None:
        """Bind a role tag added by ``with_tags()`` to the instance's preset."""
        bb = BBCode(preset="reddit").with_tags(ispoiler=TagDef(role="spoiler"))
        assert bb.convert("[ispoiler]x[/ispoiler]") == ">!x!<"

    def test_extra_tags_binds_role(self) -> None:
        """Bind a role tag passed as ``extra_tags``."""
        bb = BBCode(preset="obsidian", extra_tags={"mark": TagDef(role="highlight")})
        assert bb.convert("[mark]x[/mark]") == "==x=="

    def test_undefined_role_raises(self, tmp_path: Path) -> None:
        """Reject a tag whose role the preset does not define."""
        (tmp_path / "blink.toml").write_text(
            '[tags.blink]\nrole = "blink"\n', encoding="utf-8"
        )
        with pytest.raises(
            ValueError,
            match="Tag 'blink' uses role 'blink', which preset 'gfm' does not define",
        ):
            BBCode(profile="blink", profile_dirs=[tmp_path])

    def test_with_tags_undefined_role_raises(self) -> None:
        """Reject an undefined role passed to ``with_tags()``."""
        with pytest.raises(ValueError, match="which preset 'reddit' does not define"):
            BBCode(preset="reddit").with_tags(x=TagDef(role="blink"))

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param("[h3]T[/h3]", "### T", id="variant"),
            pytest.param("[h3=1]T[/h3]", "### T", id="attribute-ignored"),
        ],
    )
    def test_variant_picks_the_role_variant(self, source: str, expected: str) -> None:
        """Render the tag with its variant of the role, whatever its attribute."""
        bb = BBCode().with_tags(h3=TagDef(role="heading", variant="3"))
        assert bb.convert(source) == expected

    def test_variant_the_preset_lacks_renders_the_role(self) -> None:
        """Fall back to the role's own definition, not to another variant."""
        bb = BBCode().with_tags(h9=TagDef(role="heading", variant="9"))
        assert bb.convert("[h9=1]T[/h9]") == "**T**"

    def test_variant_of_a_role_without_variants_renders_the_role(self) -> None:
        """Render a role that has no variants, as a custom preset's may not."""
        bb = BBCode().with_tags(strong=TagDef(role="bold", variant="1"))
        assert bb.convert("[strong]x[/strong]") == "**x**"

    def test_bound_tag_keeps_raw_flag(self) -> None:
        """Keep the tag's ``raw`` flag when binding."""
        bb = BBCode().with_tags(src=TagDef(role="code", raw=True))
        assert bb.convert("[src][b]x[/b][/src]") == "```\n[b]x[/b]\n```"

    def test_bound_tag_inherits_role_self_closing(self) -> None:
        """Make a tag self-closing when its role is."""
        bb = BBCode().with_tags(rule=TagDef(role="hr"))
        assert bb.tags["rule"].self_closing
        assert bb.convert("a\n[rule]\nb") == "a\n\n---\n\nb"

    def test_bound_tag_keeps_item_fields(self) -> None:
        """Keep the tag's ``item_of`` and ``line_item`` when binding."""
        bb = BBCode().with_tags(li=TagDef(role="bold", item_of="ul", line_item=True))
        assert (bb.tags["li"].item_of, bb.tags["li"].line_item) == ("ul", True)

    def test_bound_tag_keeps_reopen(self) -> None:
        """Keep the tag's ``reopen`` when binding."""
        bb = BBCode().with_tags(link=TagDef(role="link", reopen=False))
        assert not bb.tags["link"].reopen

    def test_item_tags_reach_fix(self) -> None:
        """End items in ``fix`` as their tags say."""
        bb = BBCode().with_tags(_UL_TAGS)
        assert bb.fix("[ul][li]a[li]b") == "[ul][li]a[li]b[/ul]"

    def test_item_tags_reach_validate(self) -> None:
        """Report an item outside its container in ``validate``."""
        bb = BBCode().with_tags(_UL_TAGS)
        assert [issue.message for issue in bb.validate("[li]a")] == [
            "Item outside [ul]"
        ]

    def test_item_of_ignores_case(self) -> None:
        """Scope an item by a container named in another case, as tags are parsed."""
        bb = BBCode().with_tags(
            ul=TagDef(template="{content}"),
            li=TagDef(template="- {content}\n", item_of="UL"),
        )
        assert bb.validate("[ul][li]a[ul][li]b[/ul][li]c[/ul]") == []

    def test_regex_tags_skip_raw_content_after_an_ended_item(self) -> None:
        """Keep a regex tag out of an unclosed raw tag once a line item has ended."""
        bb = BBCode(
            extra_tags={
                "smile": TagDef(pattern=r":\)", replace="SMILE"),
                "#": TagDef(template="1. {content}", item_of="list", line_item=True),
            }
        )
        assert bb.convert("[#]a\n[code]x[/#] :)") == "1. a\n\n```\nx[/#] :)\n```"

    def test_tags_property_shows_bound_definition(self) -> None:
        """Expose the preset's rendering for role tags in ``tags``."""
        bb = BBCode(preset="reddit").with_tags(up=TagDef(role="superscript"))
        assert bb.tags["up"] == TagDef(template="^({content})", skip_blank=True)

    @pytest.mark.parametrize(
        ("preset", "expected"),
        [
            ("commonmark", "> **Warning:**\\\n> Danger"),
            ("gfm", "> **Warning:**\\\n> Danger"),
            ("reddit", "> **Warning:**  \n> Danger"),
            ("github", "> [!WARNING]\n> Danger"),
            ("obsidian", "> [!warning]\n> Danger"),
        ],
    )
    def test_alert_renders_as_warning(self, preset: str, expected: str) -> None:
        """Render ``[alert]`` through the ``warning`` role."""
        assert BBCode(preset=preset).convert("[alert]Danger[/alert]") == expected

    def test_tag_set_is_independent_of_preset(self) -> None:
        """Recognise the same tags under every preset."""
        tag_sets = {
            preset: frozenset(BBCode(preset=preset).tags)
            for preset in ("commonmark", "gfm", "github", "reddit", "obsidian")
        }
        assert len(set(tag_sets.values())) == 1

    @pytest.mark.parametrize(
        "preset", ["commonmark", "gfm", "github", "reddit", "obsidian"]
    )
    def test_validate_is_independent_of_preset(self, preset: str) -> None:
        """Accept ``[highlight]`` under every preset, not only obsidian."""
        bb = BBCode(preset=preset, unknown_tags="error")
        assert bb.validate("[highlight]x[/highlight]") == []


class TestDeepNesting:
    """Handle input nested far beyond Python's recursion limit."""

    _CAP = MAX_NESTING_DEPTH

    @pytest.fixture
    def bb(self) -> BBCode:
        """Build a BBCode with the default profile."""
        return BBCode()

    def test_convert_at_cap(self, bb: BBCode) -> None:
        """Render every level up to the nesting cap as tags."""
        n = self._CAP
        result = bb.convert("[b]" * n + "x" + "[/b]" * n)
        assert result == "**" * n + "x" + "**" * n

    @pytest.mark.parametrize("extra", [9_000, 99_900], ids=["9k", "100k"])
    def test_convert_past_cap_keeps_excess_as_text(
        self, bb: BBCode, extra: int
    ) -> None:
        """Keep tags past the cap, and their closing tags, as text.

        A hundred thousand levels also checks that conversion does not
        exhaust the stack.
        """
        cap = self._CAP
        n = cap + extra
        result = bb.convert("[b]" * n + "x" + "[/b]" * n)
        excess = r"\[b\]" * extra + "x" + r"\[/b\]" * extra
        assert result == "**" * cap + excess + "**" * cap

    def test_convert_unclosed_past_cap(self, bb: BBCode) -> None:
        """Convert 10,000 unclosed tags without error."""
        cap, extra = self._CAP, 9_000
        result = bb.convert("[b]" * (cap + extra) + "x")
        assert result == "**" * cap + r"\[b\]" * extra + "x" + "**" * cap

    def test_convert_nested_quotes_past_cap(self, bb: BBCode) -> None:
        """Convert quotes nested 10,000 levels deep."""
        cap, extra = self._CAP, 9_000
        n = cap + extra
        result = bb.convert("[quote]" * n + "x" + "[/quote]" * n)
        excess = r"\[quote\]" * extra + "x" + r"\[/quote\]" * extra
        assert result == "> " * cap + excess

    def test_fix_unclosed_past_cap(self, bb: BBCode) -> None:
        """Close every unclosed tag, including those past the cap."""
        n = 10_000
        result = bb.fix("[b]" * n + "x")
        assert result == "[b]" * n + "x" + "[/b]" * n

    def test_fix_round_trips_deep_valid_input(self, bb: BBCode) -> None:
        """Leave valid input past the cap unchanged."""
        n = 10_000
        source = "[b]" * n + "x" + "[/b]" * n
        assert bb.fix(source) == source

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("[b]" * 10_000 + "x", id="unclosed"),
            pytest.param("[b]" * 100 + "[i][u]x", id="unclosed-mixed"),
            pytest.param("[b]" * 10_000 + "x" + "[/b]" * 50, id="partly-closed"),
        ],
    )
    def test_fix_is_idempotent_past_cap(self, bb: BBCode, source: str) -> None:
        """Leave the output of ``fix`` unchanged by a second ``fix``."""
        fixed = bb.fix(source)
        assert bb.fix(fixed) == fixed
        messages = {issue.message for issue in bb.validate(fixed)}
        assert messages == {f"Nesting deeper than {self._CAP} levels; tag kept as text"}

    def test_validate_reports_cap_once_for_siblings(self, bb: BBCode) -> None:
        """Report the cap once for many sibling tags past it."""
        cap = self._CAP
        issues = bb.validate("[b]" * cap + "[i][/i]" * 1_000 + "[/b]" * cap)
        assert issues == [
            ValidationIssue(
                "i",
                f"Nesting deeper than {cap} levels; tag kept as text",
                cap * len("[b]"),
            )
        ]

    def test_deep_quotes_with_large_content_stay_small(self, bb: BBCode) -> None:
        """Bound the output of large content inside quotes nested past the cap.

        Each quote level prefixes every line with ``> ``, so the output
        grows with depth times content. Each line of text, and the ``>``
        line after it, carries the prefix, so at 100 levels 10,000 lines
        give about 4 MB; at 1,000 levels they gave 40 MB.
        """
        lines = 10_000
        depth = 150
        source = "[quote]" * depth + "a\n" * lines + "[/quote]" * depth
        result = bb.convert(source)
        assert len(result) < 2 * lines * (2 * 100 + 10)

    def test_validate_reports_cap_once(self, bb: BBCode) -> None:
        """Report the cap once, at the first tag past it."""
        cap, n = self._CAP, 10_000
        issues = bb.validate("[b]" * n + "x" + "[/b]" * n)
        assert issues == [
            ValidationIssue(
                "b",
                f"Nesting deeper than {cap} levels; tag kept as text",
                cap * len("[b]"),
            )
        ]

    def test_strict_validate_deep_input(self) -> None:
        """Check unknown tags in deep input without recursion errors."""
        bb = BBCode(unknown_tags="error")
        n = self._CAP - 1
        issues = bb.validate("[zz]" * n + "x" + "[/zz]" * n)
        assert len(issues) == n
        assert {issue.message for issue in issues} == {"Unknown tag"}

    def test_strict_validate_past_cap(self) -> None:
        """Validate 100,000 nested known tags with unknown tags as errors."""
        bb = BBCode(unknown_tags="error")
        n = 100_000
        issues = bb.validate("[b]" * n + "x" + "[/b]" * n)
        assert issues == [
            ValidationIssue(
                "b",
                f"Nesting deeper than {self._CAP} levels; tag kept as text",
                self._CAP * len("[b]"),
            )
        ]

    @pytest.mark.parametrize("operation", ["convert", "validate", "fix"])
    @pytest.mark.parametrize(
        ("build", "small", "large"),
        [
            pytest.param(
                lambda n: "[b]" * n + "x" + "[/b]" * n, 1_500, 12_000, id="nested"
            ),
            pytest.param(
                lambda n: "[url]" * n, 1_500, 12_000, id="unclosed-links-without-url"
            ),
            pytest.param(lambda n: "[img]" * n, 1_500, 12_000, id="unclosed-images"),
            pytest.param(lambda n: "[b]" * n + "x", 2_500, 20_000, id="unclosed"),
            pytest.param(
                lambda n: "[b]" * MAX_NESTING_DEPTH + "[/i]" * n,
                2_500,
                20_000,
                id="orphan-closes",
            ),
            pytest.param(
                lambda n: "[b]" * n + "[/i]" * n, 1_500, 12_000, id="overflow-misses"
            ),
            pytest.param(
                lambda n: "[color][/color]" * n, 1_500, 12_000, id="empty-siblings"
            ),
            pytest.param(
                lambda n: "[table][tr][td]x[/td][/tr][/table]\n" * n,
                500,
                4_000,
                id="many-tables",
            ),
            pytest.param(
                lambda n: "[table][tr]" + "[td]x|y[/td]" * n + "[/tr][/table]",
                1_000,
                8_000,
                id="wide-table",
            ),
            pytest.param(
                lambda n: "[table][tr][td]" + "[b]x[/b]" * n + "[/td][/tr][/table]",
                1_000,
                8_000,
                id="inline-cell",
            ),
            pytest.param(
                lambda n: "[table][tr][td]" * n + "x" + "[/td][/tr][/table]" * n,
                500,
                4_000,
                id="nested-tables",
            ),
            pytest.param(
                lambda n: "[list]" + "[*]x\ny" * n + "[/list]",
                1_500,
                12_000,
                id="list-items",
            ),
            pytest.param(
                lambda n: "[list][*]x" * n + "[/list]" * n,
                1_500,
                12_000,
                id="nested-lists",
            ),
            pytest.param(
                lambda n: "[list=1][*]x" * n, 1_500, 12_000, id="unclosed-lists"
            ),
        ],
    )
    def test_time_is_linear(
        self,
        bb: BBCode,
        operation: str,
        build: Callable[[int], str],
        small: int,
        large: int,
    ) -> None:
        """Process hostile input in time that grows linearly with its size.

        The same input is timed at two sizes, in CPU time and as the fastest
        of several runs, so a busy machine does not fail the test and
        quadratic work, which grows far faster, does.
        """
        assert_scales_linearly(build, getattr(bb, operation), small=small, large=large)

    @pytest.mark.parametrize("operation", ["convert", "validate", "fix"])
    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(
                lambda depth: "[b]" * depth + "[/i]" * (_DEPTH_TAGS - depth),
                id="orphan-closes",
            ),
            pytest.param(
                lambda depth: "[b][i]" * (depth // 2) + "[/b]" * (_DEPTH_TAGS - depth),
                id="misnested-closes",
            ),
            pytest.param(
                lambda depth: "[b]" * depth + "[b]x[/b]" * ((_DEPTH_TAGS - depth) // 2),
                id="siblings-at-depth",
            ),
            pytest.param(
                lambda depth: (
                    "[color]" * (depth - 2)
                    + "[list]"
                    + "[*]x\ny" * (_DEPTH_TAGS - depth)
                ),
                id="list-items-at-depth",
            ),
        ],
    )
    def test_cost_does_not_grow_with_depth(
        self,
        bb: BBCode,
        operation: str,
        build: Callable[[int], str],
    ) -> None:
        """Take about as long on tags 100 levels deep as on tags 10 levels deep.

        The depth stops growing at the cap, so the size check cannot see
        work per tag that scans the open tags, or that scans the content
        once per level of nesting. Every input has the same number of tags
        at both depths.
        """
        assert_cost_independent_of_depth(
            build, getattr(bb, operation), shallow=10, deep=MAX_NESTING_DEPTH
        )


class TestOutputGrowth:
    """Bound the output of tags whose templates reuse their content."""

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize("depth", [20, 50, MAX_NESTING_DEPTH])
    def test_nested_email_output_is_linear(self, preset: str, depth: int) -> None:
        """Keep nested ``[email]`` output within twice the input size.

        The address appears in both the link text and the ``mailto:``
        target, and the output stays linear in depth.
        """
        source = "[email]" * depth + "a@b.c" + "[/email]" * depth
        assert len(BBCode(preset=preset).convert(source)) <= 2 * len(source)

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_nested_url_without_attr_keeps_one_target(self, preset: str) -> None:
        """Render nested ``[url]`` with no attribute as one autolink."""
        depth = MAX_NESTING_DEPTH
        source = "[url]" * depth + "https://x.org" + "[/url]" * depth
        assert BBCode(preset=preset).convert(source) == "<https://x.org>"

    def test_extra_tag_repeating_content_raises(self) -> None:
        """Reject an ``extra_tags`` template that uses ``{content}`` twice."""
        with pytest.raises(ValueError, match=r"uses \{content\} 2 times"):
            BBCode(extra_tags={"twice": TagDef(template="{content}{content}")})

    def test_extra_tag_repeating_text_output_is_linear(self) -> None:
        """Keep nested output linear for a template that repeats ``{text}``."""
        bb = BBCode(extra_tags={"twice": TagDef(template="{content}{text}{text}")})
        depth = MAX_NESTING_DEPTH
        source = "[twice]" * depth + "x" + "[/twice]" * depth
        assert len(bb.convert(source)) <= len(source)

    @pytest.mark.parametrize(
        ("preset", "source"),
        [
            pytest.param(
                "gfm",
                "[quote]" * 50
                + "[email]" * 50
                + "\n" * 1000
                + "[/email]" * 50
                + "[/quote]" * 50,
                id="quotes-around-emails-around-newlines",
            ),
            pytest.param(
                "gfm",
                "[quote][email]" * 50 + "\n" * 1000 + "[/email][/quote]" * 50,
                id="quote-email-pairs-around-newlines",
            ),
            pytest.param(
                "gfm",
                "[b][email]" * 50 + "a\n" * 1000 + "[/email][/b]" * 50,
                id="bold-email-pairs-around-lines",
            ),
            pytest.param(
                "gfm",
                "[email]abcdefghij klmnopqrs" * 100 + "x" + "[/email]" * 100,
                id="emails-with-text-at-every-level",
            ),
            pytest.param(
                "reddit",
                "[spoiler=a\nb]" * 16 + "x\ny" + "[/spoiler]" * 16,
                id="reddit-spoilers-with-line-break-attribute",
            ),
            pytest.param(
                "reddit",
                "[spoiler=a\nb]" * 100 + "x\ny" + "[/spoiler]" * 100,
                id="reddit-spoilers-with-line-break-attribute-at-cap",
            ),
        ],
    )
    def test_reported_shapes_grow_with_depth_times_input(
        self, preset: str, source: str
    ) -> None:
        """Keep each reported adversarial input within depth times its size.

        These inputs once grew with the square of the depth, or doubled at
        every level. Each line now gains at most 2 characters per level.
        """
        result = BBCode(preset=preset).convert(source)
        assert len(result) <= 2 * MAX_NESTING_DEPTH * len(source)

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_every_nested_pair_of_tags_stays_within_the_bound(
        self, preset: str
    ) -> None:
        """Keep every pair of built-in tags, nested to the cap, within the bound.

        The cases are every ordered pair from a set of tags with
        attributes, line breaks and placeholders, repeated to the
        nesting cap around each body. The worst case must stay within
        2 characters per level for each input character, and so below
        the default output limit.
        """
        bb = BBCode(preset=preset)
        worst = max(
            (len(bb.convert(source)) / len(source), source[:40])
            for source in _nested_pair_sources()
        )
        assert worst[0] <= 2 * MAX_NESTING_DEPTH, worst


_PAIR_TAGS = (
    ("[quote]", "[/quote]"),
    ("[quote=a\nb]", "[/quote]"),
    ("[email]", "[/email]"),
    ("[url=x\ny]", "[/url]"),
    ("[b]", "[/b]"),
    ("[spoiler]", "[/spoiler]"),
    ("[spoiler=a\nb]", "[/spoiler]"),
    ("[img]", "[/img]"),
)
_PAIR_BODIES = ("a\n" * 150, "\n" * 300, "{content}{text}{attr}\n" * 3)


def _nested_pair_sources() -> list[str]:
    """Build every ordered tag pair, nested to the cap, around every body.

    :returns: One BBCode source per pair and body.
    """
    half = MAX_NESTING_DEPTH // 2
    return [
        (outer[0] + inner[0]) * half + body + (inner[1] + outer[1]) * half
        for outer, inner in itertools.product(_PAIR_TAGS, repeat=2)
        for body in _PAIR_BODIES
    ]


class TestOutputLimit:
    """Stop any conversion whose output would pass the limit."""

    def test_template_repeating_text_raises_past_limit(self) -> None:
        """Stop a template that repeats ``{text}`` 50 times at every level."""
        bb = BBCode(extra_tags={"t": TagDef(template="{content}" + "{text}" * 50)})
        source = "[t]abcdefghij" * MAX_NESTING_DEPTH + "[/t]" * MAX_NESTING_DEPTH
        with pytest.raises(OutputTooLargeError) as info:
            bb.convert(source)
        assert info.value.limit == MIN_OUTPUT_LIMIT

    def test_long_attribute_on_many_lines_raises(self) -> None:
        """Stop a ``distribute`` tag that repeats a long attribute on every line."""
        source = "[spoiler=" + "a" * 1000 + "]" + "x\n" * 10_000 + "[/spoiler]"
        with pytest.raises(OutputTooLargeError) as info:
            BBCode(preset="reddit").convert(source)
        assert info.value.limit == DEFAULT_MAX_OUTPUT_RATIO * len(source)

    def test_larger_ratio_allows_the_output(self) -> None:
        """Convert the long-attribute input with a ratio that allows it."""
        source = "[spoiler=" + "a" * 1000 + "]" + "x\n" * 10_000 + "[/spoiler]"
        bb = BBCode(preset="reddit", max_output_ratio=1_000)
        assert len(bb.convert(source)) > DEFAULT_MAX_OUTPUT_RATIO * len(source)

    def test_with_tags_keeps_the_ratio(self) -> None:
        """Carry ``max_output_ratio`` over to a derived instance."""
        bb = BBCode(max_output_ratio=2).with_tags(
            t=TagDef(template="{content}" + "{text}" * 50)
        )
        with pytest.raises(OutputTooLargeError) as info:
            bb.convert("[t]" + "a" * 1_000_000 + "[/t]")
        assert info.value.limit == 2_000_014

    def test_raw_attribute_in_a_fence_is_counted_as_inserted(self) -> None:
        """Count a fence's info string at its own length, not its escaped one."""
        source = "[code=" + "*" * 600_000 + "]x\ny[/code]"
        assert len(BBCode(max_output_ratio=1).convert(source)) == 600_011

    def test_floor_allows_short_input_with_long_template(self) -> None:
        """Convert a short input whose output is far above the ratio."""
        bb = BBCode(extra_tags={"t": TagDef(template="x" * 10_000 + "{content}")})
        assert bb.convert("[t]a[/t]") == "x" * 10_000 + "a"

    def test_regex_pass_output_is_limited(self) -> None:
        """Stop a regex tag whose replacement repeats its group past the limit."""
        tag = TagDef(pattern=r"\[r\](.*?)\[/r\]", replace="{1}" * 300)
        source = "[r]" + "a" * 10_000 + "[/r]"
        with pytest.raises(OutputTooLargeError):
            BBCode(extra_tags={"r": tag}).convert(source)

    def test_block_spacing_is_counted(self) -> None:
        """Stop output that block spacing takes past the limit.

        The tags render to exactly the limit, with the escaped ``#`` line one
        newline after the text. Block spacing then adds a blank line between
        them, one character past the limit.
        """
        source = "a" * (MIN_OUTPUT_LIMIT - len("\\\n\\# h") + 1) + "\n# h"
        with pytest.raises(OutputTooLargeError) as info:
            BBCode(max_output_ratio=0.5).convert(source)
        assert info.value.limit == MIN_OUTPUT_LIMIT

    def test_block_spacing_may_reach_the_limit(self) -> None:
        """Convert output that block spacing brings exactly to the limit."""
        text = "a" * (MIN_OUTPUT_LIMIT - len("\\\n\\# h"))
        result = BBCode(max_output_ratio=0.5).convert(text + "\n# h")
        assert result == text + "\\\n\\# h"

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("a" * 2_000_000, id="plain-text"),
            pytest.param("[b]" + "a" * 2_000_000 + "[/b]", id="text-in-a-tag"),
        ],
    )
    def test_text_is_counted_once(self, source: str) -> None:
        """Convert text that fits the ratio, counting each character once."""
        bb = BBCode(
            max_output_ratio=1.5, extra_tags={"b": TagDef(template="{content}")}
        )
        assert bb.convert(source) == "a" * 2_000_000

    @pytest.mark.parametrize(
        ("ratio", "source"),
        [
            pytest.param(
                DEFAULT_MAX_OUTPUT_RATIO,
                "[quote]" * 100 + "a\n" * 20_000 + "[/quote]" * 100,
                id="hundred-quotes-default-ratio",
            ),
            pytest.param(
                DEFAULT_MAX_OUTPUT_RATIO,
                "[quote][b]" * 50 + "a\n" * 20_000 + "[/b][/quote]" * 50,
                id="quote-bold-pairs-default-ratio",
            ),
            pytest.param(
                3, "[quote]" + "a\n" * 500_000 + "[/quote]", id="one-quote-ratio-3"
            ),
        ],
    )
    def test_prefixed_content_is_counted_once(self, ratio: float, source: str) -> None:
        """Convert quoted input above the floor whose output fits the ratio."""
        result = BBCode(max_output_ratio=ratio).convert(source)
        assert len(result) <= ratio * len(source)

    @pytest.mark.parametrize("ratio", [1e308, sys.float_info.max, 10**400])
    def test_huge_ratio_converts(self, ratio: float) -> None:
        """Convert with a ratio so large that the limit would overflow a float."""
        assert BBCode(max_output_ratio=ratio).convert("[b]x[/b]") == "**x**"

    @pytest.mark.parametrize("ratio", [0, -1, math.inf, math.nan])
    def test_ratio_that_is_not_positive_and_finite_raises(self, ratio: float) -> None:
        """Reject a ratio that would remove or invert the limit."""
        with pytest.raises(ValueError, match="positive, finite number"):
            BBCode(max_output_ratio=ratio)

    @pytest.mark.parametrize("ratio", [None, "10", True])
    def test_ratio_that_is_not_a_number_raises(self, ratio: object) -> None:
        """Reject a ratio that is not a number, ``None`` included."""
        options: dict[str, Any] = {"max_output_ratio": ratio}
        with pytest.raises(TypeError, match="max_output_ratio must be a number"):
            BBCode(**options)


class TestEscaping:
    """Test that ``convert`` escapes plain text for the preset's Markdown."""

    def test_noncharacters_are_removed_from_the_input(self) -> None:
        """Drop the noncharacters that mark text, so no input can forge a mark."""
        assert BBCode().convert("\ufdd0*x*\ufdd1 a\ufdd2b\ufdd3") == "\\*x\\* ab"

    def test_escaping_can_be_turned_off(self) -> None:
        """Copy plain text unchanged with ``escape=False``, also after ``with_tags``."""
        bb = BBCode(escape=False).with_tags(x=TagDef(template="{content}"))
        assert bb.convert("*a* [x]# b[/x]") == "*a* # b"

    def test_blank_text_before_a_block_is_dropped(self) -> None:
        """Drop text of only spaces before a block that starts a paragraph."""
        bb = BBCode(preset="commonmark")
        assert bb.convert("x[b]y[/b] [quote]q[/quote]") == "x**y**\n\n> q"

    @pytest.mark.parametrize(
        ("preset", "expected"),
        [("gfm", "$5 \\~x\\~"), ("github", "\\$5 \\~x\\~")],
    )
    def test_flavor_syntax_follows_the_preset(self, preset: str, expected: str) -> None:
        """Escape ``$`` only for a preset whose flavor reads it as math."""
        assert BBCode(preset=preset).convert("$5 ~x~") == expected

    def test_trailing_backslash_does_not_escape_the_delimiter(self) -> None:
        """Double a backslash that ends bold text, so ``**`` still closes it."""
        assert BBCode().convert("[b]x\\[/b]") == "**x\\\\**"

    def test_wiki_link_is_not_read_as_tags(self, site_profiles: Path) -> None:
        """Keep a regex tag's Markdown link whole, with no fabricated closing tags."""
        bb = BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles])
        result = bb.convert("[[a b]]")
        assert result == "[a b](https://example.org/wiki.php?action=article&name=a%20b)"

    def test_tex_cannot_close_its_math_block(self) -> None:
        """Break ``$$`` in ``[tex]`` on a math flavor, with HTML and links inert."""
        result = BBCode(profile="gazelle", preset="github").convert(
            "[tex]a$$<b>\n\n[y](javascript:x)[/tex]"
        )
        assert result == "$$a$ $< b> [y] (javascript:x)$$"

    def test_multi_line_table_cell_forms_no_link(self) -> None:
        """Escape a cell's later lines as Markdown, which they become."""
        result = BBCode().convert(
            "[table][tr][td]a\n[x](javascript:y)[/td][/tr][/table]"
        )
        assert result == (
            "<table>\n\n<tr>\n\n<td>\n\na\\\n\\[x\\](javascript:y)\n\n</td></tr>\n\n</table>"
        )


class TestRegexPrePassSpeed:
    """Keep the built-in regex pre-pass linear on hostile input."""

    @pytest.mark.parametrize(
        ("profile", "build", "small", "large"),
        [
            pytest.param(
                "xenforo",
                lambda n: "[heading=1]a" * n,
                1_000,
                8_000,
                id="heading-unclosed",
            ),
            pytest.param(
                "gazelle",
                lambda n: "[headline=1]" * n,
                1_250,
                10_000,
                id="headline-unclosed",
            ),
            pytest.param(
                "common", lambda n: "[list]" * n, 2_500, 20_000, id="list-unclosed-20k"
            ),
            pytest.param(
                "gazelle",
                lambda n: "[headline=1]a" * n,
                2_500,
                20_000,
                id="headline-unclosed-20k",
            ),
            pytest.param(
                "common",
                lambda n: "[list][*]" * n + "x",
                1_250,
                10_000,
                id="list-nested",
            ),
            pytest.param(
                "common",
                lambda n: "[code]x[/code]" * n + "[list][*]a[/list]",
                2_500,
                20_000,
                id="many-raw-tags",
            ),
            pytest.param(
                "phpbb",
                lambda n: "[list=I]a" * n,
                1_250,
                10_000,
                id="list-roman-unclosed",
            ),
            pytest.param(
                "common",
                lambda n: "[list][*]a" + " " * n + "b[/list]",
                12_500,
                100_000,
                id="list-item-space-run",
            ),
            pytest.param(
                "gazelle", lambda n: "[[" * n, 1_250, 10_000, id="wiki-link-brackets"
            ),
            pytest.param(
                "godot_classref",
                lambda n: "[method]" * n + "x`y" + "[/method]" * n,
                1_250,
                10_000,
                id="nested-code-span-templates",
            ),
            pytest.param(
                "godot_classref",
                lambda n: "[Color][method a.b][operator a *]" * n,
                1_250,
                10_000,
                id="class-and-member-references",
            ),
            pytest.param(
                "common",
                lambda n: "[list][*][code]x[/code]" * n,
                1_250,
                10_000,
                id="raw-tags-in-lists",
            ),
            pytest.param(
                "common",
                lambda n: "[list][list=1]" * n,
                1_250,
                10_000,
                id="lists-of-mixed-kinds",
            ),
            pytest.param(
                "gazelle",
                lambda n: "[headline=1]a[headline=2]a" * n,
                1_250,
                10_000,
                id="headlines-of-mixed-levels",
            ),
            pytest.param(
                "xenforo",
                lambda n: "[media=youtube]a:" * n,
                1_250,
                10_000,
                id="media-unclosed",
            ),
            pytest.param(
                "xenforo",
                lambda n: "[media=youtube]" * n + "a" * n + "[/media]" * n,
                1_250,
                10_000,
                id="media-nested",
            ),
            pytest.param(
                "xenforo",
                lambda n: "[media=youtube]" + "a:" * n + " " * n + "[/media]",
                12_500,
                100_000,
                id="media-text-that-fails-late",
            ),
            pytest.param(
                "vbulletin",
                lambda n: "[mention=1]@" * n + "b",
                1_250,
                10_000,
                id="mention-nested",
            ),
            pytest.param(
                "vbulletin",
                lambda n: "[mention=1]" + "@" * n + "[/mention]",
                12_500,
                100_000,
                id="mention-of-many-ats",
            ),
        ],
    )
    @pytest.mark.parametrize("operation", ["convert", "validate", "fix"])
    def test_time_is_linear(
        self,
        profile: str,
        build: Callable[[int], str],
        small: int,
        large: int,
        operation: str,
    ) -> None:
        """Process hostile input in time that grows linearly with its size."""
        method = getattr(BBCode(profile=profile), operation)
        assert_scales_linearly(build, method, small=small, large=large)

    def test_list_items_keep_their_text(self) -> None:
        """Drop whitespace around list items."""
        assert BBCode().convert("[list][*]a  [*]b\n[/list]") == "- a\n- b"


_REGEX_STRETCHES = {
    "common": ("[list][*]a[/list]",),
    "steam": ("[previewyoutube=abc][/previewyoutube]",),
    SITE_PROFILE: ("[youtube=A]", "[vid=Z]t[/vid]"),
}
_STRUCTURE_PIECES = ("[b]", "[/b]", "[i]", "x")
_MAX_PIECES = 4


def _regex_documents(profile: str) -> list[str]:
    """Return every document of up to four pieces, regex stretches among them."""
    pieces = (*_REGEX_STRETCHES[profile], *_STRUCTURE_PIECES)
    return [
        "".join(parts)
        for length in range(1, _MAX_PIECES + 1)
        for parts in itertools.product(pieces, repeat=length)
    ]


_ORPHAN = "Orphan closing tag"


_FIX_CASES = [
    pytest.param("gazelle", "[[Page]]", "[[Page]]", id="wiki-link"),
    pytest.param(
        SITE_PROFILE,
        "[youtube=A] then [b]text[/b]",
        "[youtube=A] then [b]text[/b]",
        id="attribute-only-media",
    ),
    pytest.param(
        SITE_PROFILE,
        "[vid=Z]text[/vid] [b]x",
        "[vid=Z]text[/vid] [b]x[/b]",
        id="paired-media",
    ),
    pytest.param(
        "gazelle",
        "==Head==\n[b]x",
        "==Head==\n[b]x[/b]",
        id="heading",
    ),
    pytest.param(
        "common",
        "[list]\n[*]a\n[*]b\n[/list]\n[b]x",
        "[list]\n[*]a\n[*]b\n[/list]\n[b]x[/b]",
        id="list",
    ),
    pytest.param(
        "gazelle",
        "[headline=1][b][/headline][/b]",
        "[headline=1][b][/headline][/b]",
        id="tags-across-a-headline",
    ),
    pytest.param(
        "gazelle",
        "[*] a ==H==\n[b]x",
        "[*] a ==H==\n[b]x[/b]",
        id="line-break-ends-a-later-match",
    ),
    pytest.param(
        "gazelle",
        "[headline=1][code]x[/headline] tail [b]t",
        "[headline=1][code]x[/headline] tail [b]t[/b]",
        id="raw-tag-opens-inside-a-headline",
    ),
]


class TestBuiltinProfileIgnoresUserLayers:
    """Test that the user's profile directory does not change a built-in profile."""

    def test_user_common_does_not_change_the_output(self, tmp_path: Path) -> None:
        """Convert with ``xenforo`` as if the user had no ``common.toml``."""
        (tmp_path / "common.toml").write_text(
            '[tags.b]\ntemplate = "USER {content}"\n', encoding="utf-8"
        )
        text = "[b]x[/b] [size=5]y[/size]"
        plain = BBCode(profile="xenforo").convert(text)
        assert BBCode(profile="xenforo", profile_dirs=[tmp_path]).convert(text) == plain


class TestRegexTagsInValidateAndFix:
    """Test that ``validate`` and ``fix`` leave the text that regex tags match alone."""

    @pytest.mark.parametrize(("profile", "source", "fixed"), _FIX_CASES)
    def test_fix_keeps_the_regex_markup(
        self, site_profiles: Path, profile: str, source: str, fixed: str
    ) -> None:
        """Return BBCode with the regex markup as written."""
        bb = BBCode(
            profile=profile, profile_dirs=[site_profiles], extra_tags=REGEX_HEADINGS
        )
        assert bb.fix(source) == fixed

    @pytest.mark.parametrize(("profile", "source", "fixed"), _FIX_CASES)
    def test_fixed_text_converts_as_the_source(
        self, site_profiles: Path, profile: str, source: str, fixed: str
    ) -> None:
        """Render the fixed text as the source."""
        bb = BBCode(
            profile=profile, profile_dirs=[site_profiles], extra_tags=REGEX_HEADINGS
        )
        assert bb.convert(fixed) == bb.convert(source)

    def test_a_text_that_holds_every_filler_is_an_error(self) -> None:
        """Raise ``BBCodexError`` when no character is left to hide a match."""
        text = "".join(map(chr, range(0xE000, sys.maxunicode + 1)))
        text += "[previewyoutube=abc][/previewyoutube]"
        with pytest.raises(BBCodexError, match="cannot be hidden"):
            BBCode(profile="steam").validate(text)

    @pytest.mark.parametrize(
        ("profile", "source", "tag"),
        [
            pytest.param(
                "common", "[list]\n[*]a\n[*]b\n[/list]\n\n[b]x", "[b]", id="list"
            ),
            pytest.param("gazelle", "==Head==\n[[Page]] [b]x", "[b]", id="gazelle"),
            pytest.param(
                SITE_PROFILE, "[youtube=A] [vid=Z]t[/vid] [i]x", "[i]", id="site"
            ),
            pytest.param("common", "[list][*]a[/list][/b]", "[/b]", id="orphan"),
        ],
    )
    def test_validate_positions_index_the_source(
        self, site_profiles: Path, profile: str, source: str, tag: str
    ) -> None:
        """Report each position as an offset into the text that was passed in."""
        (issue,) = BBCode(profile=profile, profile_dirs=[site_profiles]).validate(
            source
        )
        assert issue.position == source.index(tag)

    @pytest.mark.parametrize("profile", list(_REGEX_STRETCHES))
    def test_every_stretch_survives_fix(
        self, site_profiles: Path, profile: str
    ) -> None:
        """Keep each stretch that a regex tag matches, as written."""
        bb = BBCode(profile=profile, profile_dirs=[site_profiles])
        lost = [
            source
            for source in _regex_documents(profile)
            for stretch in _REGEX_STRETCHES[profile]
            if bb.fix(source).count(stretch) != source.count(stretch)
        ]
        assert lost == []

    @pytest.mark.parametrize("profile", list(_REGEX_STRETCHES))
    def test_fix_leaves_nothing_but_orphans(
        self, site_profiles: Path, profile: str
    ) -> None:
        """Leave only orphan closing tags, which ``fix`` keeps as written."""
        bb = BBCode(profile=profile, profile_dirs=[site_profiles])
        left = [
            source
            for source in _regex_documents(profile)
            if {i.message for i in bb.validate(bb.fix(source))} - {_ORPHAN}
        ]
        assert left == []

    @pytest.mark.parametrize("profile", list(_REGEX_STRETCHES))
    def test_fix_is_idempotent(self, site_profiles: Path, profile: str) -> None:
        """Change nothing when fixing the fixed text."""
        bb = BBCode(profile=profile, profile_dirs=[site_profiles])
        changed = [
            source
            for source in _regex_documents(profile)
            if bb.fix(bb.fix(source)) != bb.fix(source)
        ]
        assert changed == []

    @pytest.mark.parametrize("profile", list(_REGEX_STRETCHES))
    def test_every_position_indexes_a_tag_of_the_source(
        self, site_profiles: Path, profile: str
    ) -> None:
        """Point each issue at the opening or closing tag it names."""
        bb = BBCode(profile=profile, profile_dirs=[site_profiles])
        misplaced = [
            (source, issue)
            for source in _regex_documents(profile)
            for issue in bb.validate(source)
            if not source[issue.position :]
            .lower()
            .startswith((f"[{issue.tag}", f"[/{issue.tag}"))
        ]
        assert misplaced == []


class TestPipeTables:
    """Write a table whose cells each hold one line as a pipe table."""

    _TABLE = (
        "[table]\n[tr][th]Name[/th][th]Size[/th][/tr]\n"
        "[tr][td]foo.zip[/td][td][b]12[/b] MB[/td][/tr]\n[/table]"
    )

    @pytest.mark.parametrize("preset", ["gfm", "github", "obsidian", "reddit"])
    def test_writes_a_pipe_table(self, preset: str) -> None:
        """Write the first row as the header, then the delimiter row."""
        assert BBCode(preset=preset).convert(self._TABLE) == (
            "| Name | Size |\n| --- | --- |\n| foo.zip | **12** MB |"
        )

    def test_commonmark_writes_html(self) -> None:
        """Keep the HTML table on a flavor without pipe tables."""
        assert BBCode(preset="commonmark").convert(self._TABLE).startswith("<table>")

    def test_pads_short_rows(self) -> None:
        """Give every row the cells of the widest row, which the header needs."""
        source = "[table][tr][td]a[/td][/tr][tr][td]b[/td][td]c[/td][/tr][/table]"
        assert BBCode().convert(source) == "| a |  |\n| --- | --- |\n| b | c |"

    @pytest.mark.parametrize(
        ("cell", "expected"),
        [
            pytest.param("a|b", "a\\|b", id="text"),
            pytest.param("[c]a|b[/c]", "`a\\|b`", id="code-span"),
            pytest.param(
                "[url=https://x.test/a|b]l|k[/url]",
                "[l\\|k](https://x.test/a\\|b)",
                id="link",
            ),
        ],
    )
    def test_escapes_pipes_in_cells(self, cell: str, expected: str) -> None:
        """Escape each ``|`` of a cell, which would end the cell even in code."""
        bb = BBCode().with_tags(c=TagDef(template="`{content}`"))
        source = f"[table][tr][td]{cell}[/td][/tr][/table]"
        assert bb.convert(source) == f"| {expected} |\n| --- |"

    def test_escapes_pipes_without_escaping(self) -> None:
        """Escape a cell's ``|`` when plain text is not escaped, too."""
        source = "[table][tr][td]a|*b*[/td][/tr][/table]"
        assert BBCode(escape=False).convert(source) == "| a\\|*b* |\n| --- |"

    def test_keeps_a_delimiter_shaped_row_in_the_table(self) -> None:
        """Keep a body row that reads like a delimiter row in its table."""
        source = (
            "[table][tr][td]a[/td][/tr][tr][td]b[/td][/tr][tr][td]---[/td][/tr][/table]"
        )
        assert BBCode().convert(source) == "| a |\n| --- |\n| b |\n| --- |"

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[table][tr][td]a[/td][/tr][/table]\n| x |",
                "| a |\n| --- |\n\n| x |",
                id="pipe-line",
            ),
            pytest.param(
                "[quote][table][tr][td]a[/td][/tr][/table]\ny[/quote]",
                "> | a |\n> | --- |\n>\n> y",
                id="in-quote",
            ),
        ],
    )
    def test_ends_with_a_blank_line(self, source: str, expected: str) -> None:
        """Put a blank line after the table, so the next line isn't read as a row."""
        assert BBCode().convert(source) == expected

    def test_separates_adjacent_tables(self) -> None:
        """Keep two tables on consecutive lines apart, with a blank line."""
        table = "[table][tr][td]x[/td][/tr][/table]"
        assert BBCode().convert(f"{table}\n{table}") == (
            "| x |\n| --- |\n\n| x |\n| --- |"
        )

    def test_breaks_from_text(self) -> None:
        """Put a blank line between the table and the text on its line."""
        source = "before [table][tr][td]x[/td][/tr][/table] after"
        assert BBCode().convert(source) == "before\n\n| x |\n| --- |\n\nafter"

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param(
                "[table][tr][td][quote]q[/quote][/td][/tr][/table]", id="block"
            ),
            pytest.param("[table][tr][td]a\nb[/td][/tr][/table]", id="line-break"),
            pytest.param("[table][tr][td][hr][/td][/tr][/table]", id="rule"),
            pytest.param("[table]x[tr][td]a[/td][/tr][/table]", id="text-in-table"),
            pytest.param("[table][tr]x[td]a[/td][/tr][/table]", id="text-in-row"),
            pytest.param("[table][tr][/tr][/table]", id="empty-row"),
            pytest.param("[table][/table]", id="empty-table"),
            pytest.param("[table][td]a[/td][/table]", id="cell-without-row"),
            pytest.param("[b][table][tr][td]a[/td][/tr][/table][/b]", id="in-bold"),
            pytest.param(
                "[table][tr][td][table][tr][td]a[/td][/tr][/table][/td][/tr][/table]",
                id="table-in-cell",
            ),
        ],
    )
    def test_falls_back_to_html(self, source: str) -> None:
        """Keep the HTML table when a part of it holds more than inline text."""
        assert "<table>" in BBCode().convert(source)

    def test_reddit_falls_back_to_text(self) -> None:
        """Write the text of each row on its own line, with no line break first."""
        source = (
            "[table]\n[tr][td]a\nb[/td][td]c[/td][/tr]\n[tr][td]d[/td][/tr]\n[/table]"
        )
        assert BBCode(preset="reddit").convert(source) == "a  \nb c  \nd"


class TestLinkAroundAnAutolink:
    """Test that a link whose URL is already an autolink writes one autolink."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[url]<https://example.com>[/url]", "<https://example.com>", id="text"
            ),
            pytest.param(
                "[url=<https://example.com>]x[/url]",
                "[x](https://example.com)",
                id="attribute",
            ),
            pytest.param(
                "[url]<javascript:alert(1)>[/url]",
                "&lt;javascript:alert(1)>",
                id="unsafe-stays-text",
            ),
            pytest.param("[url]<a b>[/url]", "&lt;a b>", id="not-a-url"),
        ],
    )
    def test_converts(self, source: str, expected: str) -> None:
        """Take the URL inside the brackets, and check it as any other URL."""
        assert BBCode().convert(source) == expected
