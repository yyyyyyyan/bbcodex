"""End-to-end and integration tests for the full bbcodex pipeline."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

from bbcodex import BBCode
from bbcodex.cli import app
from bbcodex.profiles import load_profile
from bbcodex.transform import name_text_tag, TagDef
from tests.conftest import (
    ALL_PRESETS,
    ALL_PROFILES,
    assert_golden,
    COMMON_PROFILES,
    FIXTURES_DIR,
    golden_cases,
    MATRIX_NAME,
    PRESET_FIXTURES,
    read_fixture,
    REGEX_HEADINGS,
    SITE_PROFILE,
)

if TYPE_CHECKING:
    from pathlib import Path

runner = CliRunner()

_NOT_FIXABLE = frozenset(
    {
        "Orphan closing tag",
        "Empty item",
        "Item outside [list]",
        "Content outside an item",
    }
)
"""Issues that ``fix`` leaves, since repairing them would change the text's meaning."""

_GAZELLE_PROFILES = ("gazelle",)
"""The built-in profiles that never open a tag again after a misnest."""


class TestGoldenProfiles:
    """Verify every profile fixture converts to its golden file."""

    @pytest.mark.parametrize(("profile", "name"), golden_cases())
    def test_fixture_matches_golden(
        self, site_profiles: Path, profile: str, name: str
    ) -> None:
        """Convert a profile fixture with the ``gfm`` preset and match its ``.md``."""
        bb = BBCode(profile=profile, preset="gfm", profile_dirs=[site_profiles])
        result = bb.convert(read_fixture(profile, name, "bbcode"))
        assert_golden(FIXTURES_DIR / profile / f"{name}.md", result)


class TestProfilePresetMatrix:
    """Verify every built-in profile renders its matrix sample under every preset."""

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_matrix_matches_golden(self, profile: str, preset: str) -> None:
        """Convert the profile's matrix sample with a preset and match its golden."""
        source = read_fixture(profile, MATRIX_NAME, "bbcode")
        result = BBCode(profile=profile, preset=preset).convert(source)
        assert_golden(FIXTURES_DIR / profile / f"{MATRIX_NAME}.{preset}.md", result)

    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_presets_render_the_sample_differently(self, profile: str) -> None:
        """Render the matrix sample differently under every preset."""
        source = read_fixture(profile, MATRIX_NAME, "bbcode")
        outputs = {
            preset: BBCode(profile=profile, preset=preset).convert(source)
            for preset in ALL_PRESETS
        }
        assert len(set(outputs.values())) == len(ALL_PRESETS)

    def test_no_stale_golden_files(self) -> None:
        """Leave no ``.md`` file in a profile's fixtures that no test compares."""
        compared = {f"{profile}/{name}.md" for profile, name in golden_cases()} | {
            f"{profile}/{MATRIX_NAME}.{preset}.md"
            for profile in ALL_PROFILES
            for preset in ALL_PRESETS
        }
        found = {
            f"{directory.name}/{golden.name}"
            for directory in FIXTURES_DIR.iterdir()
            if directory.is_dir() and directory.name != PRESET_FIXTURES
            for golden in directory.glob("*.md")
        }
        assert sorted(found - compared) == []


class TestSelfClosingEmbeds:
    """Verify a self-closing embed ends at its bracket and keeps the text after."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[youtube=dQw4w9WgXcQ&t=30]\nNext [b]bold[/b]",
                "<https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=30>\\\nNext **bold**",
                id="youtube-timestamp",
            ),
            pytest.param(
                "[vimeo=123456/abcdef]\nNext",
                "<https://vimeo.com/123456/abcdef>\\\nNext",
                id="vimeo-unlisted",
            ),
            pytest.param(
                "[twitch=videos/12345]\nNext",
                "<https://www.twitch.tv/videos/12345>\\\nNext",
                id="twitch-video",
            ),
            pytest.param(
                "[vid=//cdn.example.com/x.mp4]\nNext",
                "//cdn.example.com/x.mp4\\\nNext",
                id="vid-without-scheme",
            ),
            pytest.param(
                "[youtube=x\n# INJECT]\nNext",
                "<https://www.youtube.com/watch?v=x%0A#%20INJECT>\\\nNext",
                id="line-break-in-the-id",
            ),
            pytest.param(
                "[vid=javascript:alert(1)]\nNext",
                "javascript%3Aalert%281%29\\\nNext",
                id="javascript-vid",
            ),
        ],
    )
    def test_convert_keeps_the_text_after_the_embed(
        self, site_profiles: Path, source: str, expected: str
    ) -> None:
        """Encode the id, never start a block from it, and keep what follows."""
        bb = BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles])
        assert bb.convert(source) == expected


class TestPreformattedAndMediaOutput:
    """Pin the output of ``[pre]`` in every built-in profile."""

    @pytest.mark.parametrize("profile", COMMON_PROFILES)
    def test_pre_keeps_its_content_verbatim(self, profile: str) -> None:
        """Render ``[pre]`` content between the fences with no extra blank lines."""
        result = BBCode(profile=profile, preset="gfm").convert(
            "[pre]\npreformatted\ntext\n[/pre]"
        )
        assert result == "```\npreformatted\ntext\n```"

    @pytest.mark.parametrize("newline", ["\r\n", "\r"], ids=["crlf", "cr"])
    def test_pre_reads_every_line_ending_as_one_newline(self, newline: str) -> None:
        """Read CRLF and a bare CR as one line break, as Markdown does."""
        source = f"[pre]{newline}A{newline}B{newline}[/pre]"
        result = BBCode(profile="phpbb", preset="gfm").convert(source)
        assert result == "```\nA\nB\n```"


class TestXenforoMedia:
    """Keep a XenForo ``[media]`` tag out of raw tags, ``fix`` and ``validate``."""

    @pytest.mark.parametrize(
        ("tag", "expected"),
        [
            pytest.param("code", "```\n[media=youtube]abc[/media]\n```", id="code"),
            pytest.param("plain", r"\[media=youtube\]abc\[/media\]", id="plain"),
        ],
    )
    def test_media_inside_a_raw_tag_is_shown_as_typed(
        self, tag: str, expected: str
    ) -> None:
        """Show a ``[media]`` example inside a raw tag as the author wrote it."""
        result = BBCode(profile="xenforo", preset="gfm").convert(
            f"[{tag}][media=youtube]abc[/media][/{tag}]"
        )
        assert result == expected

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            pytest.param(
                "[media=youtube][b]abc[/b][/media]",
                "<https://www.youtube.com/watch?v=abc>",
                id="id-in-a-tag",
            ),
            pytest.param(
                "[b][media=youtube]abc[/b][/media]",
                "**<https://www.youtube.com/watch?v=abc>**",
                id="misnested",
            ),
            pytest.param(
                "[url][media=youtube]abc[/media][/url]",
                "<https://www.youtube.com/watch?v=abc>",
                id="inside-a-link",
            ),
            pytest.param(
                "[url]see [media=youtube]abc[/media][/url]",
                "see &lt;<https://www.youtube.com/watch?v=abc>>",
                id="inside-a-link-with-text",
            ),
            pytest.param(
                "[img][media=youtube]abc[/media][/img]",
                "![](https://www.youtube.com/watch?v=abc)",
                id="inside-an-image",
            ),
            pytest.param(
                "[media=youtube][media=vimeo]1[/media][/media]",
                "Media (youtube): <https://vimeo.com/1>",
                id="inside-another-embed",
            ),
            pytest.param(
                "[media=youtube] abc:12 [/media]",
                "<https://www.youtube.com/watch?v=abc&t=12>",
                id="spaces-around-the-id",
            ),
        ],
    )
    def test_media_reads_the_text_of_its_tag(self, source: str, expected: str) -> None:
        """Read the id from the tag's text, whatever tags it holds or sits in."""
        assert BBCode(profile="xenforo").convert(source) == expected

    @pytest.mark.parametrize("escape", [True, False])
    def test_link_around_an_unsafe_autolink_keeps_it_as_text(
        self, *, escape: bool
    ) -> None:
        """Keep an unsafe ``<…>`` in a link as text, with escaping on or off."""
        bb = BBCode(profile="xenforo", escape=escape)
        assert (
            bb.convert("[url]<javascript:alert(1)>[/url]") == "&lt;javascript:alert(1)>"
        )

    def test_fix_writes_the_media_tag_in_lowercase(self) -> None:
        """Write ``[MEDIA]`` in lowercase, as ``fix`` writes every tag."""
        result = BBCode(profile="xenforo").fix("[MEDIA=YouTube]abc[/MEDIA]")
        assert result == "[media=YouTube]abc[/media]"

    def test_fix_returns_the_media_tag_as_bbcode(self) -> None:
        """Return BBCode from ``fix``, with the embed still a ``[media]`` tag."""
        result = BBCode(profile="xenforo").fix("[b]x[/b] [media=youtube]abc[/media]")
        assert result == "[b]x[/b] [media=youtube]abc[/media]"

    def test_validate_reports_offsets_in_the_source(self) -> None:
        """Report an issue at its offset in the text the caller passed."""
        issues = BBCode(profile="xenforo").validate(
            "[media=vimeo]\n76979871\n[/media]\n[b]x"
        )
        assert [issue.position for issue in issues] == [32]


class TestLineEndings:
    """Keep a bare CR from ending a Markdown line where a block or span goes on."""

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize(
        "source",
        [
            "[list][*][code]\nx\r# INJECT\n[/code][/list]\n# AFTER",
            "[code]\nx\r```\r# INJECT\n[/code]\n# AFTER",
            "x [code]a`\r# INJECT`[/code] y\n# AFTER",
        ],
        ids=["list-item", "fence", "span"],
    )
    def test_cr_gives_the_same_output_as_lf(self, preset: str, source: str) -> None:
        """Convert a bare CR exactly as the same text with an LF."""
        converter = BBCode(profile="common", preset=preset)
        assert converter.convert(source) == converter.convert(
            source.replace("\r", "\n")
        )


class TestTableCellMarkdown:
    """Render the content of a table cell as Markdown."""

    def test_markup_in_a_cell_is_parsed(self) -> None:
        """Put blank lines around the content, so CommonMark parses it."""
        source = "[table][tr][td][b]x[/b][/td][/tr][/table]"
        assert BBCode(profile="common", preset="commonmark").convert(source) == (
            "<table>\n\n<tr>\n\n<td>\n\n**x**\n\n</td></tr>\n\n</table>"
        )

    @pytest.mark.parametrize("indent", ["    ", "\t"], ids=["spaces", "tab"])
    def test_indented_cell_text_is_not_a_code_block(self, indent: str) -> None:
        """Keep the indentation of a cell's first line under four columns."""
        source = f"[table][tr][td]{indent}x[/td][/tr][/table]"
        assert BBCode(profile="common", preset="commonmark").convert(source) == (
            "<table>\n\n<tr>\n\n<td>\n\n   x\n\n</td></tr>\n\n</table>"
        )


class TestPresetComparison:
    """Verify the same input produces distinct output per preset."""

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_preset_matches_golden(self, preset: str) -> None:
        """Convert through each preset and verify against expected output."""
        bbcode_input = read_fixture(PRESET_FIXTURES, "input", "bbcode")
        result = BBCode(profile="common", preset=preset).convert(bbcode_input)
        assert_golden(FIXTURES_DIR / PRESET_FIXTURES / f"{preset}.md", result)

    def test_presets_produce_distinct_outputs(self) -> None:
        """Verify every preset produces different Markdown for the fixture."""
        bbcode_input = read_fixture(PRESET_FIXTURES, "input", "bbcode")
        outputs = {
            preset: BBCode(profile="common", preset=preset).convert(bbcode_input)
            for preset in ALL_PRESETS
        }
        assert len(set(outputs.values())) == len(ALL_PRESETS)


_SAMPLE = (
    "[b]bold[/b] [s]strike[/s] [u]under[/u] [sup]2[/sup] [highlight]hl[/highlight]"
    "\n\n[spoiler]x[/spoiler]\n\n[note]heads up[/note]"
)
_DETAILS = "<details><summary>Spoiler</summary>\n\nx\n\n</details>"
_SAMPLE_BY_PRESET = {
    "commonmark": (
        "**bold** <del>strike</del> <u>under</u> <sup>2</sup> <mark>hl</mark>"
        f"\n\n{_DETAILS}\n\n> **Note:**\\\n> heads up"
    ),
    "gfm": (
        "**bold** ~~strike~~ <u>under</u> <sup>2</sup> <mark>hl</mark>"
        f"\n\n{_DETAILS}\n\n> **Note:**\\\n> heads up"
    ),
    "github": (
        "**bold** ~~strike~~ <ins>under</ins> <sup>2</sup> <mark>hl</mark>"
        f"\n\n{_DETAILS}\n\n> [!NOTE]\n> heads up"
    ),
    "reddit": (
        "**bold** ~~strike~~ under ^(2) hl\n\n>!x!<\n\n> **Note:**  \n> heads up"
    ),
    "obsidian": (
        "**bold** ~~strike~~ <u>under</u> <sup>2</sup> ==hl=="
        "\n\n> [!info]- Spoiler\n> x\n\n> [!note]\n> heads up"
    ),
}


class TestPresetsRenderEveryProfile:
    """Guard against profiles overriding preset rendering of standard tags."""

    @pytest.mark.parametrize("profile", COMMON_PROFILES)
    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_preset_flavor_reaches_profile(self, profile: str, preset: str) -> None:
        """Render the sample in the preset's flavor on every profile."""
        result = BBCode(profile=profile, preset=preset).convert(_SAMPLE)
        assert result == _SAMPLE_BY_PRESET[preset]

    @pytest.mark.parametrize(
        ("profile", "alias", "standard"),
        [
            ("gazelle", "[hide]x[/hide]", "[spoiler]x[/spoiler]"),
            ("xenforo", "[ispoiler]x[/ispoiler]", "[spoiler]x[/spoiler]"),
            ("xenforo", "a [icode]x[/icode]", "a [code]x[/code]"),
            (SITE_PROFILE, "[important]x[/important]", "[b]x[/b]"),
        ],
    )
    @pytest.mark.parametrize("preset", ALL_PRESETS)
    def test_alias_follows_preset(
        self, site_profiles: Path, profile: str, alias: str, standard: str, preset: str
    ) -> None:
        """Render a platform alias exactly like the standard tag it maps to."""
        bb = BBCode(profile=profile, preset=preset, profile_dirs=[site_profiles])
        assert bb.convert(alias) == bb.convert(standard)


class TestLayerComposition:
    """Verify profile layering and tag inheritance."""

    def test_gazelle_inherits_common_tags(self) -> None:
        """Verify gazelle has all common tags plus its own."""
        bb_common = BBCode(profile="common", preset="gfm")
        bb_gazelle = BBCode(profile="gazelle", preset="gfm")
        common_tags = set(bb_common.tags.keys())
        gazelle_tags = set(bb_gazelle.tags.keys())
        assert common_tags.issubset(gazelle_tags)

    def test_gazelle_has_platform_specific_tags(self) -> None:
        """Verify gazelle includes platform-specific tags not in common."""
        tags = BBCode(profile="gazelle", preset="gfm").tags.keys()
        assert {"hide", "artist", "user", "tex"} <= tags

    def test_exclude_tags_removes_inherited_tags(self, tmp_path: Path) -> None:
        """Verify ``exclude_tags`` removes tags from the profile layer.

        Tags excluded from the profile are absent in the resolved profile,
        so the converter falls through to passthrough behaviour for them.
        """
        profile_toml = tmp_path / "test_profile.toml"
        profile_toml.write_text(
            'description = "Test profile"\n'
            'layers = ["gazelle"]\n'
            'exclude_tags = ["hide", "artist", "tex"]\n',
            encoding="utf-8",
        )
        bb = BBCode(profile="test_profile", preset="gfm", profile_dirs=[tmp_path])
        gazelle = BBCode(profile="gazelle", preset="gfm")
        assert bb.tags.keys() == gazelle.tags.keys() - {"hide", "artist", "tex"}


def _raw_tag_pairs() -> list[tuple[str, str]]:
    """List every ``(profile, raw tag)`` pair the built-in profiles define.

    A raw tag written between two strings, such as Gazelle's ``[[Page]]``,
    has no ``[name]`` form to leave unclosed, so it is left out.

    :returns: Sorted pairs, one per raw tag of each profile.
    """
    return [
        (profile, tag)
        for profile in ALL_PROFILES
        for tag in sorted(
            name
            for name, tag_def in BBCode(profile=profile).tags.items()
            if tag_def.raw and tag_def.open is None
        )
    ]


_TAG_NAMES_IN_CAPITALS = [
    profile
    for profile in ALL_PROFILES
    if (found := name_text_tag(load_profile(profile, []).tags)) is None
    or found[1].fullmatch("CODE") is None
]
"""The built-in profiles that read ``[CODE]`` as the ``code`` tag.

A profile whose ``name_as_text`` pattern matches ``CODE``, as
``godot_classref``'s does, reads ``[CODE]`` as that tag instead, as Godot
reads ``[CODE]`` as a class.
"""

_UNCLOSED_RAW_MARKDOWN = {
    "code": "```\n[b]x\n```",
    "php": "```php\n[b]x\n```",
    "html": "```html\n[b]x\n```",
    "pre": "```\n[b]x\n```",
    "plain": r"\[b\]x",
    "tex": r"$$\[b\]x$$",
    "attachment": r"[Attachment: \[b\]x]",
    "noparse": r"\[b\]x",
    "attach": r"[Attachment: \[b\]x]",
    "kbd": r"<kbd>\[b\]x</kbd>",
    "codeblock": "```gdscript\n[b]x\n```",
    "gdscript": "```gdscript\n[b]x\n```",
    "csharp": "```csharp\n[b]x\n```",
}
"""Markdown of ``[<tag>][b]x`` for each raw tag, the same in every profile."""


class TestUnclosedRawTag:
    """Verify an unclosed raw tag holds its content raw, and where it ends."""

    @pytest.mark.parametrize(("profile", "tag"), _raw_tag_pairs())
    def test_convert_keeps_the_content_raw(self, profile: str, tag: str) -> None:
        """Render the rest of the text as the raw tag's content, as written."""
        assert tag in _UNCLOSED_RAW_MARKDOWN, (
            f"add {tag!r} to _UNCLOSED_RAW_MARKDOWN: the Markdown of [{tag}][b]x"
        )
        result = BBCode(profile=profile).convert(f"[{tag}][b]x")
        assert result == _UNCLOSED_RAW_MARKDOWN[tag]

    @pytest.mark.parametrize(("profile", "tag"), _raw_tag_pairs())
    def test_validate_reports_only_the_unclosed_tag(
        self, profile: str, tag: str
    ) -> None:
        """Report the raw tag as unclosed and nothing inside it."""
        issues = BBCode(profile=profile).validate(f"[{tag}][b]x")
        assert [(issue.tag, issue.message) for issue in issues] == [
            (tag, "Unclosed tag")
        ]

    @pytest.mark.parametrize(("profile", "tag"), _raw_tag_pairs())
    def test_fix_closes_the_raw_tag_and_is_stable(self, profile: str, tag: str) -> None:
        """Append the closing tag, leave the content alone, and fix to a fixed point."""
        bb = BBCode(profile=profile)
        fixed = bb.fix(f"[{tag}][b]x")
        assert fixed == f"[{tag}][b]x[/{tag}]"
        assert bb.validate(fixed) == []
        assert bb.fix(fixed) == fixed

    @pytest.mark.parametrize("profile", COMMON_PROFILES)
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("[pre]\n[i]a\n[b]b", "[pre]\n[i]a\n[b]b[/pre]"),
            ("a [b]b[/b] [code][i]x[b]", "a [b]b[/b] [code][i]x[b][/code]"),
            ("[code]a[/code] [code][b]c", "[code]a[/code] [code][b]c[/code]"),
            ("[pre]a[code]b", "[pre]a[code]b[/pre]"),
            ("[code]a[pre]b[/pre]c", "[code]a[pre]b[/pre]c[/code]"),
            ("[Code][b]x", "[code][b]x[/code]"),
        ],
        ids=[
            "multi-line",
            "after-text",
            "after-closed-raw-tag",
            "raw-tag-in-raw-tag",
            "closed-raw-tag-in-unclosed-one",
            "mixed-case",
        ],
    )
    def test_fix_handles_the_edge_cases(
        self, profile: str, source: str, expected: str
    ) -> None:
        """Fix nested raw tags, text around them and a mixed-case tag, stably."""
        bb = BBCode(profile=profile)
        fixed = bb.fix(source)
        assert fixed == expected
        assert bb.validate(fixed) == []
        assert bb.fix(fixed) == fixed

    @pytest.mark.parametrize("profile", _TAG_NAMES_IN_CAPITALS)
    def test_closing_tag_in_a_different_case_still_closes_it(
        self, profile: str
    ) -> None:
        """Treat ``[CODE]...[/Code]`` as a closed raw tag."""
        bb = BBCode(profile=profile)
        assert bb.convert("[CODE][b]x[/Code]") == "```\n[b]x\n```"
        assert bb.validate("[CODE][b]x[/Code]") == []

    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_closing_tag_in_capitals_closes_a_lowercase_one(self, profile: str) -> None:
        """Treat ``[code]...[/CODE]`` as a closed raw tag in every profile."""
        bb = BBCode(profile=profile)
        assert (bb.convert("[code][b]x[/CODE]"), bb.validate("[code][b]x[/CODE]")) == (
            "```\n[b]x\n```",
            [],
        )

    @pytest.mark.parametrize("profile", COMMON_PROFILES)
    def test_the_closing_tag_of_an_enclosing_tag_ends_it(self, profile: str) -> None:
        """End the raw content at the closing tag of a tag open around it."""
        bb = BBCode(profile=profile)
        source = "[quote][code]x[/quote] after [b]bold[/b]"
        assert bb.convert(source) == "> ```\n> x\n> ```\n\nafter **bold**"
        fixed = bb.fix(source)
        assert fixed == "[quote][code]x[/code][/quote] after [b]bold[/b]"
        assert bb.validate(fixed) == []
        assert bb.fix(fixed) == fixed

    @pytest.mark.parametrize("profile", _GAZELLE_PROFILES)
    def test_gazelle_ends_it_before_its_own_closing_tag(self, profile: str) -> None:
        """End the raw content at the parent's closing tag, as Gazelle does.

        ``gazelle/raw_ends_at_parent`` holds the Markdown of such a case.
        """
        bb = BBCode(profile=profile)
        source = "[hide=t][code]a[/hide]\nb\n[code]c[/code]"
        assert [(issue.tag, issue.message) for issue in bb.validate(source)] == [
            ("code", "Unclosed tag")
        ]
        fixed = bb.fix(source)
        assert fixed == "[hide=t][code]a[/code][/hide]\nb\n[code]c[/code]"
        assert bb.validate(fixed) == []
        assert bb.fix(fixed) == fixed
        assert bb.convert(fixed) == bb.convert(source)

    def test_gazelle_raw_tag_after_a_misnest_keeps_its_content(self) -> None:
        """Keep ``[u]`` closed after a misnest, so its closing tag stays raw content.

        ``gazelle/raw_ends_at_parent`` holds the Markdown of this case.
        """
        bb = BBCode(profile="gazelle")
        source = "[b][u]x[/b] [plain][u]y[/u][/plain]"
        fixed = bb.fix(source)
        assert fixed == "[b][u]x[/u][/b] [plain][u]y[/u][/plain]"
        assert bb.validate(fixed) == []

    @pytest.mark.parametrize(
        ("profile", "source", "expected"),
        [
            pytest.param(
                "gazelle",
                "[u][b][u]x[/b][plain]a[/u]\n==Next==\n[/plain][/u]",
                "[u][b][u]x[/u][/b][plain]a[/plain]\n==Next==\n[/plain][/u]",
                id="closing-tag-of-a-kept-closed-tag",
            ),
            pytest.param(
                "gazelle",
                "[headline=1][code]a[/headline] b [code]c[/code]",
                "[headline=1][code]a[/headline] b [code]c[/code]",
                id="regex-parent",
            ),
            pytest.param(
                "gazelle",
                "[headline=1][code][/headline] b [code]c[/code]",
                "[headline=1][code][/headline] b [code]c[/code]",
                id="regex-parent-empty-content",
            ),
            pytest.param(
                "xenforo",
                "[b][i]x[/b][code]y[/i] [heading=1]H[/heading]",
                "[b][i]x[/i][/b][i][code]y[/code][/i] [heading=1]H[/heading]",
                id="reopened-parent-then-regex-tag",
            ),
            pytest.param(
                "xenforo",
                "[heading=1][code]a[/heading] b",
                "[heading=1][code]a[/heading] b",
                id="regex-parent-no-own-closing-tag",
            ),
            pytest.param(
                "gazelle",
                "[img=https://e.com/a.png] [plain][img]https://e.com/b.png[/img][/plain]",
                "[img=https://e.com/a.png] [plain][img]https://e.com/b.png[/img][/plain]",
                id="regex-tag-that-looks-open",
            ),
        ],
    )
    def test_fix_keeps_where_the_parent_ends_it(
        self, profile: str, source: str, expected: str
    ) -> None:
        """Keep the raw content's end where the parser puts it, through ``fix``.

        The regex pre-pass finds the raw content as the parser does, and
        keeps the boundary when a regex tag rewrites the parent.
        """
        bb = BBCode(profile=profile, extra_tags=REGEX_HEADINGS)
        fixed = bb.fix(source)
        assert fixed == expected
        assert bb.fix(fixed) == fixed
        assert bb.convert(fixed) == bb.convert(source)
        assert {issue.message for issue in bb.validate(fixed)} <= _NOT_FIXABLE

    def test_gazelle_validate_sees_a_regex_tag_after_the_parent_ends_it(
        self,
    ) -> None:
        """Report only the raw tag when a heading follows the parent's closing tag."""
        bb = BBCode(profile="gazelle")
        source = "[hide][code]a[/hide]\n==Next==\n[code]c[/code]"
        assert [(issue.tag, issue.message) for issue in bb.validate(source)] == [
            ("code", "Unclosed tag")
        ]

    def test_common_keeps_the_raw_tag_open_to_its_own_closing_tag(self) -> None:
        """Keep a later ``[/code]`` as the end on a phpBB-like platform.

        ``common/raw_tag_past_parent`` holds the Markdown of this case.
        """
        bb = BBCode(profile="common")
        assert bb.validate("[quote][code]x [/quote] y[/code][/quote]") == []

    def test_the_closing_tag_of_a_distant_enclosing_tag_ends_it(self) -> None:
        """End the raw content at an enclosing tag, past other tags that closed."""
        bb = BBCode(profile="common")
        fixed = bb.fix("[quote][b][code]x[/b]y[/quote]z")
        assert fixed == "[quote][b][code]x[/code][/b]y[/quote]z"
        assert bb.fix(fixed) == fixed

    @pytest.mark.parametrize("profile", COMMON_PROFILES)
    def test_the_enclosing_close_ends_it_behind_a_tag_shaped_match(
        self, profile: str
    ) -> None:
        """End the raw content at an enclosing close that an attribute spans."""
        bb = BBCode(profile=profile)
        source = "[quote][code]a[b [/quote] x] after"
        assert bb.convert(source) == "> ```\n> a[b \n> ```\n\nx\\] after"
        fixed = bb.fix(source)
        assert fixed == "[quote][code]a[b [/code][/quote] x] after"
        assert bb.validate(fixed) == []
        assert bb.fix(fixed) == fixed

    @pytest.mark.parametrize("profile", COMMON_PROFILES)
    def test_validate_calls_a_raw_tag_ended_by_an_enclosing_close_unclosed(
        self, profile: str
    ) -> None:
        """Report the raw tag as unclosed, as it is when nothing encloses it."""
        issues = BBCode(profile=profile).validate("[quote][code]x[/QUOTE]y")
        assert [(issue.tag, issue.message) for issue in issues] == [
            ("code", "Unclosed tag")
        ]

    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_the_close_of_a_reopened_tag_ends_it_in_fix(self, profile: str) -> None:
        """End the raw content at the close of a tag that ``fix`` opens again.

        The Gazelle profiles don't open ``[i]`` again, so its late closing
        tag is part of the code.
        """
        bb = BBCode(profile=profile)
        fixed = bb.fix("[b][i]a[/b][code]x[/i] [u]y[/u]")
        if profile in _GAZELLE_PROFILES:
            assert fixed == "[b][i]a[/i][/b][code]x[/i] [u]y[/u][/code]"
        else:
            assert fixed == "[b][i]a[/i][/b][i][code]x[/code][/i] [u]y[/u]"
        assert bb.validate(fixed) == []
        assert bb.fix(fixed) == fixed

    @pytest.mark.parametrize(
        "profile", [p for p in COMMON_PROFILES if p not in _GAZELLE_PROFILES]
    )
    def test_a_closed_raw_tag_after_the_enclosing_close_still_closes_it(
        self, profile: str
    ) -> None:
        """Keep the raw tag's own closing tag, past the close of its enclosing tag.

        Documentation of BBCode inside a code block depends on this, so the
        raw content of ``[quote][code]x[/quote] [code]y[/code]`` runs to the
        last ``[/code]`` and the quote is never closed. The Gazelle profiles
        set ``raw_ends_at_parent`` and end it at ``[/quote]`` instead.
        """
        bb = BBCode(profile=profile)
        assert bb.convert("[quote][code]x[/quote] [code]y[/code]") == (
            "> ```\n> x[/quote] [code]y\n> ```"
        )

    def test_a_raw_tag_inside_a_table_cell_ends_at_the_cell(self) -> None:
        """End the raw content at the closing tag of the table cell around it."""
        bb = BBCode(profile="common")
        source = "[table][tr][td][code]x[/td][/tr][/table] tail [b]t[/b]"
        assert bb.convert(source) == (
            "<table>\n\n<tr>\n\n<td>\n\n```\nx\n```\n\n</td></tr>\n\n</table>"
            "\n\ntail **t**"
        )
        assert bb.fix(source) == (
            "[table][tr][td][code]x[/code][/td][/tr][/table] tail [b]t[/b]"
        )

    @pytest.mark.parametrize("profile", COMMON_PROFILES)
    def test_a_raw_tag_inside_a_list_ends_at_the_list(self, profile: str) -> None:
        """End an unclosed raw tag in a list item at the list's closing tag."""
        bb = BBCode(profile=profile)
        source = "[list][*][code]x[/list] tail [b]t[/b]"
        assert bb.convert(source) == "- ```\n  x\n  ```\n\ntail **t**"
        assert bb.fix(source) == "[list][*][code]x[/code][/list] tail [b]t[/b]"

    def test_the_text_before_a_closing_tag_of_a_closed_tag_stays_raw(self) -> None:
        """Do not end the raw content at the closing tag of a tag that is shut."""
        bb = BBCode(profile="common")
        assert bb.convert("[b]a[/b][code][/b]x") == "**a**`[/b]x`"

    def test_a_regex_tag_before_the_raw_tag_still_applies(self) -> None:
        """Apply a profile's regex tag in the text before an unclosed raw tag."""
        bb = BBCode(profile="gazelle")
        assert bb.convert("==H==\n[code][b]x") == "## H\n\n```\n[b]x\n```"

    def test_a_tag_that_is_raw_and_self_closing_does_not_stop_parsing(self) -> None:
        """Let a self-closing tag win over raw, so the rest of the text is parsed."""
        bb = BBCode(
            extra_tags={"br": TagDef(template="\n", self_closing=True, raw=True)}
        )
        assert bb.convert("a[br]b [b]c[/b]") == "a\\\nb **c**"
        assert bb.validate("a[br]b [b]c[/b]") == []


class TestRoundTrip:
    """Verify the validate-fix-validate cycle resolves fixable issues."""

    @pytest.mark.parametrize(
        ("broken_input", "expected"),
        [
            ("[b]unclosed", "[b]unclosed[/b]"),
            ("[b][i]nested[/b]", "[b][i]nested[/i][/b]"),
            ("[b]one [i]two [u]three", "[b]one [i]two [u]three[/u][/i][/b]"),
        ],
        ids=["unclosed-bold", "unclosed-nested", "multiple-unclosed"],
    )
    def test_fix_resolves_unclosed_tags(self, broken_input: str, expected: str) -> None:
        """Close every tag, so ``validate`` then reports nothing."""
        bb = BBCode(profile="common")
        fixed = bb.fix(broken_input)
        assert fixed == expected
        assert bb.validate(fixed) == []

    @pytest.mark.parametrize(
        ("broken_input", "expected"),
        [
            pytest.param(
                "[b][url=https://e.com]x[/b]y[/url]",
                "[b][url=https://e.com]x[/url][/b]y",
                id="link",
            ),
            pytest.param(
                "[b][email=a@e.com]x[/b]y[/email]",
                "[b][email=a@e.com]x[/email][/b]y",
                id="email",
            ),
            pytest.param(
                "[quote][list][*]a[/quote]b[/list]",
                "[quote][list][*]a[/list][/quote]b",
                id="list",
            ),
            pytest.param(
                "[quote][table][tr][td]a[/quote]b[/td][/tr][/table]",
                "[quote][table][tr][td]a[/td][/tr][/table][/quote]b",
                id="table",
            ),
            pytest.param(
                "[list][*]a[quote][list][*]b[/quote][/list][*]c[/list]",
                "[list][*]a[quote][list][*]b[/list][/quote][*]c[/list]",
                id="inner-list-takes-its-closing-tag",
            ),
            pytest.param(
                "[b][url=u]x[/b]y\n[/url]",
                "[b][url=u]x[/url][/b]y",
                id="no-line-break-left-at-the-end",
            ),
            pytest.param(
                "[b][url=u]x[/b]y\r\n[/url]",
                "[b][url=u]x[/url][/b]y",
                id="no-crlf-left-at-the-end",
            ),
        ],
    )
    def test_fix_does_not_reopen_a_link_or_container(
        self, broken_input: str, expected: str
    ) -> None:
        """End a link or container at the misnest, as ``convert`` does, cleanly."""
        bb = BBCode(profile="common")
        fixed = bb.fix(broken_input)
        assert fixed == expected
        assert bb.validate(fixed) == []
        assert bb.fix(fixed) == fixed
        assert bb.convert(fixed) == bb.convert(broken_input)

    def test_fix_keeps_a_closing_tag_that_would_make_a_tag(self) -> None:
        """Keep ``[/url]`` between ``[i`` and ``]y``, so no ``[i]`` appears."""
        bb = BBCode(profile="common")
        source = "[b][url=u]x[/b][i[/url]]y"
        fixed = bb.fix(source)
        assert fixed == "[b][url=u]x[/url][/b][i[/url]]y"
        assert bb.fix(fixed) == fixed
        assert bb.convert(fixed) == bb.convert(source)
        assert [issue.message for issue in bb.validate(fixed)] == ["Orphan closing tag"]

    @pytest.mark.parametrize(
        ("broken_input", "expected"),
        [
            pytest.param(
                "[b][i][u]x[/b] after",
                "[b][i][u]x[/u][/i][/b] after",
                id="closed-by-the-outer-tag",
            ),
            pytest.param(
                "[b][i][u]x[/i][/b]. after",
                "[b][i][u]x[/u][/i][/b]. after",
                id="closed-by-a-middle-tag",
            ),
            pytest.param(
                "[quote][b]x[/quote] y[/b]",
                "[quote][b]x[/b][/quote] y",
                id="late-closing-tag-dropped",
            ),
        ],
    )
    @pytest.mark.parametrize("profile", _GAZELLE_PROFILES)
    def test_gazelle_closes_tags_for_good(
        self, profile: str, broken_input: str, expected: str
    ) -> None:
        """End the inner tags at the misnest and keep them closed, as Gazelle does.

        ``gazelle/misnest`` holds the Markdown of these cases.
        """
        bb = BBCode(profile=profile)
        fixed = bb.fix(broken_input)
        assert fixed == expected
        assert bb.validate(fixed) == []
        assert bb.fix(fixed) == fixed
        assert bb.convert(fixed) == bb.convert(broken_input)

    @pytest.mark.parametrize(
        ("profile", "name"),
        [*golden_cases(), *((profile, MATRIX_NAME) for profile in ALL_PROFILES)],
    )
    def test_fix_of_a_fixture_is_valid_and_stable(
        self, site_profiles: Path, profile: str, name: str
    ) -> None:
        """Fix every fixture into BBCode that is stable and has no fixable issue."""
        bb = BBCode(profile=profile, profile_dirs=[site_profiles])
        fixed = bb.fix(read_fixture(profile, name, "bbcode"))
        assert {issue.message for issue in bb.validate(fixed)} <= _NOT_FIXABLE
        assert bb.fix(fixed) == fixed

    def test_orphan_closing_tags_preserved(self) -> None:
        """Verify orphan closing tags are kept as literal text by fix."""
        bb = BBCode(profile="common")
        assert bb.fix("[/b]orphan") == "[/b]orphan"


class TestCLIEndToEnd:
    """End-to-end tests of the CLI via ``CliRunner``."""

    def test_convert_stdin(self) -> None:
        """Convert BBCode from stdin with default settings."""
        result = runner.invoke(app, ["convert"], input="[b]hello[/b]")
        assert (result.exit_code, result.output) == (0, "**hello**")

    def test_convert_file(self, tmp_path: Path) -> None:
        """Convert BBCode from a file argument."""
        src = tmp_path / "input.bbcode"
        bbcode_input = read_fixture("common", "basic", "bbcode")
        src.write_text(bbcode_input, encoding="utf-8")
        result = runner.invoke(app, ["convert", str(src)])
        expected = read_fixture("common", "basic", "md")
        assert (result.exit_code, result.output) == (0, expected)

    def test_convert_with_profile(self) -> None:
        """Convert with an explicit ``--profile`` flag."""
        result = runner.invoke(
            app, ["convert", "--profile", "gazelle"], input="[b]bold[/b]"
        )
        assert (result.exit_code, result.output) == (0, "**bold**")

    def test_convert_with_preset(self) -> None:
        """Convert with an explicit ``--preset`` flag."""
        result = runner.invoke(
            app, ["convert", "--preset", "reddit"], input="[b]bold[/b]"
        )
        assert (result.exit_code, result.output) == (0, "**bold**")

    def test_validate_clean_exits_0(self) -> None:
        """Exit 0 for valid BBCode input."""
        result = runner.invoke(app, ["validate"], input="[b]hello[/b]")
        assert result.exit_code == 0

    def test_validate_issues_exits_1(self) -> None:
        """Exit 1 for BBCode with structural issues."""
        result = runner.invoke(app, ["validate"], input="[b]unclosed")
        assert result.exit_code == 1

    def test_fix_output(self) -> None:
        """Fix unclosed tags and write corrected BBCode to stdout."""
        result = runner.invoke(app, ["fix"], input="[b]unclosed")
        assert (result.exit_code, result.stdout) == (0, "[b]unclosed[/b]")

    def test_profiles_list(self) -> None:
        """List all built-in profiles and presets."""
        result = runner.invoke(app, ["profiles", "list"])
        assert result.exit_code == 0
        assert "common" in result.output
        assert "gazelle" in result.output
        assert "gfm" in result.output

    def test_profiles_show(self) -> None:
        """Show details for a specific profile."""
        result = runner.invoke(app, ["profiles", "show", "common"])
        assert result.exit_code == 0
        assert "common" in result.output


class TestUserConfig:
    """Verify user ``config.toml`` loading via ``XDG_CONFIG_HOME``."""

    def test_default_profile_from_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Apply ``default_profile`` from config.toml to CLI.

        Use ``[hide]`` which gazelle converts to ``<details>`` but common
        passes through, proving the config was loaded.
        """
        config_dir = tmp_path / "bbcodex"
        config_dir.mkdir()
        (config_dir / "config.toml").write_text(
            'default_profile = "gazelle"\n', encoding="utf-8"
        )
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(app, ["convert"], input="[hide]secret[/hide]")
        assert (result.exit_code, result.output) == (
            0,
            "<details><summary>Spoiler</summary>\n\nsecret\n\n</details>",
        )

    def test_cli_flag_overrides_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """CLI ``--profile`` flag overrides config.toml.

        Config sets gazelle (which converts ``[hide]``), but the flag
        overrides to common (which passes it through).
        """
        config_dir = tmp_path / "bbcodex"
        config_dir.mkdir()
        (config_dir / "config.toml").write_text(
            'default_profile = "gazelle"\n', encoding="utf-8"
        )
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(
            app,
            ["convert", "--profile", "common"],
            input="[hide]secret[/hide]",
        )
        assert (result.exit_code, result.output) == (0, r"\[hide\]secret\[/hide\]")


_UNKNOWN_TAG_SOURCES = [
    'AT&T support said "use [brackets] carefully".',
    "[[Wiki]] text",
    "[Foo=1]x [FOO]y",
    "[foo]x [/FOO] y",
    "[b]bold[/b] [foo]",
]
_UNKNOWN_TAG_IDS = [
    "brackets",
    "wiki-link",
    "mixed-case",
    "stray-close",
    "after-known-tag",
]


class TestUnknownTags:
    """Verify the three ``unknown_tags`` strategies."""

    @pytest.mark.parametrize("source", _UNKNOWN_TAG_SOURCES, ids=_UNKNOWN_TAG_IDS)
    def test_passthrough_convert_keeps_unknown_tags_as_written(
        self, source: str
    ) -> None:
        """Keep an unknown tag as text: no closing tag added, case unchanged."""
        bb = BBCode(profile="common", unknown_tags="passthrough")
        written = source.replace("[b]bold[/b]", "**bold**")
        assert bb.convert(source) == written.replace("[", r"\[").replace("]", r"\]")

    @pytest.mark.parametrize("source", _UNKNOWN_TAG_SOURCES, ids=_UNKNOWN_TAG_IDS)
    def test_passthrough_validate_reports_no_unknown_tag(self, source: str) -> None:
        """Report no unclosed tag for an unknown tag, which is text."""
        bb = BBCode(profile="common", unknown_tags="passthrough")
        assert bb.validate(source) == []

    @pytest.mark.parametrize("source", _UNKNOWN_TAG_SOURCES, ids=_UNKNOWN_TAG_IDS)
    def test_passthrough_fix_leaves_unknown_tags_alone(self, source: str) -> None:
        """Add no closing tag to an unknown tag."""
        bb = BBCode(profile="common", unknown_tags="passthrough")
        assert bb.fix(source) == source

    def test_an_unknown_tag_still_ends_an_unclosed_raw_tag(self) -> None:
        """End the raw content at the closing tag of an unknown tag around it."""
        bb = BBCode(profile="common", unknown_tags="passthrough")
        source = "[foo][code]a[/foo] after [b]bold[/b]"
        assert bb.convert(source) == r"\[foo\]`a`\[/foo\] after **bold**"
        assert bb.fix(source) == "[foo][code]a[/code][/foo] after [b]bold[/b]"
        assert [(i.tag, i.message) for i in bb.validate(source)] == [
            ("code", "Unclosed tag")
        ]

    def test_a_tag_that_is_only_a_regex_pattern_is_not_a_known_tag(self) -> None:
        """Keep a tag as written when only a regex pattern defines its name."""
        bb = BBCode(
            profile="common",
            extra_tags={
                "youtube": TagDef(
                    pattern=r"\[youtube\](.*?)\[/youtube\]", replace="Y{1}"
                )
            },
        )
        assert bb.convert("[YouTube]abc") == r"\[YouTube\]abc"
        assert bb.fix("[YouTube]abc") == "[YouTube]abc"

    def test_empty_input(self) -> None:
        """Convert empty input returns empty string."""
        assert BBCode(profile="common").convert("") == ""


class TestRegexTagsLeakIntoRawTags:
    """Keep regex tags from rewriting the content of raw tags."""

    def test_char_stays_literal_in_codeblock(self, site_profiles: Path) -> None:
        """Keep ``[char]`` markup verbatim inside a raw ``[codeblock]``."""
        bb = BBCode(profile=SITE_PROFILE, profile_dirs=[site_profiles])
        result = bb.convert("[codeblock][char]heart[/char][/codeblock]")
        assert result == "```\n[char]heart[/char]\n```"

    def test_gazelle_heading_stays_literal_in_pre(self) -> None:
        """Keep heading markup verbatim inside a Gazelle ``[pre]``."""
        result = BBCode(profile="gazelle").convert("[pre]==x==[/pre]")
        assert result == "```\n==x==\n```"

    def test_list_stays_literal_in_code(self) -> None:
        """Keep list markup verbatim inside ``[code]``."""
        result = BBCode().convert("[code][list][*]x[/list][/code]")
        assert result == "```\n[list][*]x[/list]\n```"

    @pytest.mark.parametrize(
        ("profile", "source", "expected"),
        [
            pytest.param(
                "common",
                "[list][*][code][list][/code][/list]",
                "- ```\n  [list]\n  ```",
                id="list-in-code-in-list",
            ),
            pytest.param(
                "common",
                "[list][*]a [code][list][*]x[/code][*]b[/list]",
                "- a `[list][*]x`\n- b",
                id="list-items-around-code",
            ),
            pytest.param(
                "xenforo",
                "[heading=1]a [code][heading=2][/code][/heading]",
                "# a `[heading=2]`",
                id="xenforo-heading-in-code",
            ),
            pytest.param(
                "gazelle",
                "[headline=1]a [code][headline=2][/code][/headline]",
                "# a `[headline=2]`",
                id="gazelle-headline-in-code",
            ),
        ],
    )
    def test_outer_tag_matches_around_raw_tag(
        self, profile: str, source: str, expected: str
    ) -> None:
        """Match the outer regex tag across a raw tag holding the same opener."""
        bb = BBCode(profile=profile, extra_tags=REGEX_HEADINGS)
        assert bb.convert(source) == expected

    def test_text_with_placeholder_character_converts(self) -> None:
        """Convert text that already holds the placeholder character."""
        result = BBCode(profile="gazelle", extra_tags=REGEX_HEADINGS).convert(
            "\ue0000\ue000 [headline=1]a[/headline] [code]b[/code]"
        )
        assert result == "\ue0000\ue000 # a `b`"

    @pytest.mark.parametrize(
        ("profile", "source", "expected"),
        [
            pytest.param(
                "common",
                "[code][list][*]x[/list]",
                "```\n[list][*]x[/list]\n```",
                id="list-in-code",
            ),
            pytest.param(
                "common",
                "[quote][code][list][*]x[/list][/quote]after",
                "> ```\n> [list][*]x[/list]\n> ```\n\nafter",
                id="ended-by-enclosing-close",
            ),
            pytest.param(
                "gazelle", "[pre]==x==", "```\n==x==\n```", id="gazelle-heading"
            ),
            pytest.param(
                SITE_PROFILE,
                "[codeblock][char]heart[/char]",
                "```\n[char]heart[/char]\n```",
                id="char",
            ),
            pytest.param(
                "common",
                "[hr][code][/hr][list][*]a[/list]",
                "---\n\n`[/hr][list][*]a[/list]`",
                id="after-self-closing-tag",
            ),
            pytest.param(
                "common",
                "[list][*][code]x[/*][*]b[/list]",
                "- ```\n  x\n  ```\n- b",
                id="ended-by-the-item-closing-tag",
            ),
        ],
    )
    def test_unclosed_raw_tag_stays_literal(
        self, site_profiles: Path, profile: str, source: str, expected: str
    ) -> None:
        """Keep regex tags out of a raw tag that is never closed."""
        bb = BBCode(profile=profile, profile_dirs=[site_profiles])
        assert bb.convert(source) == expected

    def test_raw_self_closing_tag_hides_nothing(self) -> None:
        """Run regex tags after a tag that is both raw and self-closing."""
        bb = BBCode(
            profile="gazelle",
            extra_tags={
                **REGEX_HEADINGS,
                "hrx": TagDef(template="HR", self_closing=True, raw=True),
            },
        )
        assert bb.convert("[hrx][headline=1]a[/headline]") == "HR# a"

    def test_placeholder_character_keeps_raw_tags_literal(self) -> None:
        """Keep raw content literal in text that holds the placeholder character."""
        result = BBCode().convert("\ue000[code][list][*]x[/list][/code]")
        assert result == "\ue000`[list][*]x[/list]`"

    def test_url_group_encodes_raw_content(self) -> None:
        """Percent-encode the raw content that a ``{N|url}`` group holds."""
        link = TagDef(pattern=r"\[link\](.*?)\[/link\]", replace="<{1|url}>")
        bb = BBCode(extra_tags={"link": link})
        assert bb.convert("[link]a[code]x y[/code][/link]") == "<a`x%20y`>"
