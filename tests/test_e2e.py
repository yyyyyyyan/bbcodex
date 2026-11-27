"""End-to-end and integration tests for the full bbcodex pipeline."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

from bbcodex import BBCode
from bbcodex.cli import app
from bbcodex.exceptions import UnknownTagError
from tests.conftest import golden_ids, golden_pairs, read_fixture

if TYPE_CHECKING:
    from pathlib import Path

runner = CliRunner()

_ALL_PRESETS = ("commonmark", "gfm", "reddit", "obsidian", "github")


# ===================================================================
# Golden file profile tests
# ===================================================================


class TestGoldenProfiles:
    """Verify every built-in profile converts correctly against golden files."""

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("common"),
        ids=golden_ids("common"),
    )
    def test_golden_common(self, bbcode_input: str, expected: str) -> None:
        """Convert common profile fixture and match expected output."""
        bb = BBCode(profile="common", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("bbcode_org"),
        ids=golden_ids("bbcode_org"),
    )
    def test_golden_bbcode_org(self, bbcode_input: str, expected: str) -> None:
        """Convert bbcode_org profile fixture and match expected output."""
        bb = BBCode(profile="bbcode_org", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("phpbb"),
        ids=golden_ids("phpbb"),
    )
    def test_golden_phpbb(self, bbcode_input: str, expected: str) -> None:
        """Convert phpbb profile fixture and match expected output."""
        bb = BBCode(profile="phpbb", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("vbulletin"),
        ids=golden_ids("vbulletin"),
    )
    def test_golden_vbulletin(self, bbcode_input: str, expected: str) -> None:
        """Convert vbulletin profile fixture and match expected output."""
        bb = BBCode(profile="vbulletin", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("xenforo"),
        ids=golden_ids("xenforo"),
    )
    def test_golden_xenforo(self, bbcode_input: str, expected: str) -> None:
        """Convert xenforo profile fixture and match expected output."""
        bb = BBCode(profile="xenforo", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("gazelle"),
        ids=golden_ids("gazelle"),
    )
    def test_golden_gazelle(self, bbcode_input: str, expected: str) -> None:
        """Convert gazelle profile fixture and match expected output."""
        bb = BBCode(profile="gazelle", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("ggn"),
        ids=golden_ids("ggn"),
    )
    def test_golden_ggn(self, bbcode_input: str, expected: str) -> None:
        """Convert ggn profile fixture and match expected output."""
        bb = BBCode(profile="ggn", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("unit3d"),
        ids=golden_ids("unit3d"),
    )
    def test_golden_unit3d(self, bbcode_input: str, expected: str) -> None:
        """Convert unit3d profile fixture and match expected output."""
        bb = BBCode(profile="unit3d", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("ops"),
        ids=golden_ids("ops"),
    )
    def test_golden_ops(self, bbcode_input: str, expected: str) -> None:
        """Convert ops profile fixture and match expected output."""
        bb = BBCode(profile="ops", preset="gfm")
        assert bb.convert(bbcode_input) == expected

    @pytest.mark.parametrize(
        ("bbcode_input", "expected"),
        golden_pairs("red"),
        ids=golden_ids("red"),
    )
    def test_golden_red(self, bbcode_input: str, expected: str) -> None:
        """Convert red profile fixture and match expected output."""
        bb = BBCode(profile="red", preset="gfm")
        assert bb.convert(bbcode_input) == expected


# ===================================================================
# Preset comparison tests
# ===================================================================


class TestPresetComparison:
    """Verify the same input produces distinct output per preset."""

    @pytest.mark.parametrize("preset", _ALL_PRESETS)
    def test_preset_matches_golden(self, preset: str) -> None:
        """Convert through each preset and verify against expected output."""
        bbcode_input = read_fixture("presets", "input", "bbcode")
        expected = read_fixture("presets", preset, "md")
        result = BBCode(profile="common", preset=preset).convert(bbcode_input)
        assert result == expected

    def test_presets_produce_distinct_outputs(self) -> None:
        """Verify every preset produces different Markdown for the fixture."""
        bbcode_input = read_fixture("presets", "input", "bbcode")
        outputs = {
            preset: BBCode(profile="common", preset=preset).convert(bbcode_input)
            for preset in _ALL_PRESETS
        }
        assert len(set(outputs.values())) == len(_ALL_PRESETS)


# ===================================================================
# Presets render every profile
# ===================================================================

_SAMPLE = (
    "[b]bold[/b] [s]strike[/s] [u]under[/u] [sup]2[/sup] [highlight]hl[/highlight]"
    "\n\n[spoiler]x[/spoiler]\n\n[note]heads up[/note]"
)
_DETAILS = "<details><summary>Spoiler</summary>\n\nx\n\n</details>"
_SAMPLE_BY_PRESET = {
    "commonmark": (
        "**bold** <del>strike</del> <u>under</u> <sup>2</sup> <mark>hl</mark>"
        f"\n\n{_DETAILS}\n\n> **Note:**\n> heads up"
    ),
    "gfm": (
        "**bold** ~~strike~~ <u>under</u> <sup>2</sup> <mark>hl</mark>"
        f"\n\n{_DETAILS}\n\n> **Note:**\n> heads up"
    ),
    "github": (
        "**bold** ~~strike~~ <ins>under</ins> <sup>2</sup> <mark>hl</mark>"
        f"\n\n{_DETAILS}\n\n> [!NOTE]\n> heads up"
    ),
    "reddit": ("**bold** ~~strike~~ under ^(2) hl\n\n>!x!<\n\n> **Note:**\n> heads up"),
    "obsidian": (
        "**bold** ~~strike~~ <u>under</u> <sup>2</sup> ==hl=="
        "\n\n> [!info]- Spoiler\n> x\n\n> [!note]\n> heads up"
    ),
}
_SAMPLE_PROFILES = ("common", "phpbb", "vbulletin", "xenforo", "gazelle", "unit3d")


class TestPresetsRenderEveryProfile:
    """Guard against profiles overriding preset rendering of standard tags."""

    @pytest.mark.parametrize("profile", _SAMPLE_PROFILES)
    @pytest.mark.parametrize("preset", _ALL_PRESETS)
    def test_preset_flavor_reaches_profile(self, profile: str, preset: str) -> None:
        """Render the sample in the preset's flavor on every profile."""
        result = BBCode(profile=profile, preset=preset).convert(_SAMPLE)
        assert result == _SAMPLE_BY_PRESET[preset]

    def test_flavors_all_differ(self) -> None:
        """Keep the expected sample output distinct for every preset."""
        assert len(set(_SAMPLE_BY_PRESET.values())) == len(_ALL_PRESETS)

    @pytest.mark.parametrize(
        ("profile", "alias", "standard"),
        [
            ("gazelle", "[hide]x[/hide]", "[spoiler]x[/spoiler]"),
            ("xenforo", "[ispoiler]x[/ispoiler]", "[spoiler]x[/spoiler]"),
            ("xenforo", "[icode]x[/icode]", "[code]x[/code]"),
            ("ggn", "[important]x[/important]", "[b]x[/b]"),
        ],
    )
    @pytest.mark.parametrize("preset", _ALL_PRESETS)
    def test_alias_follows_preset(
        self, profile: str, alias: str, standard: str, preset: str
    ) -> None:
        """Render a platform alias exactly like the standard tag it maps to."""
        bb = BBCode(profile=profile, preset=preset)
        assert bb.convert(alias) == bb.convert(standard)

    def test_inline_spoiler_reddit(self) -> None:
        """Keep XenForo's inline spoiler inside the sentence on Reddit."""
        bb = BBCode(profile="xenforo", preset="reddit")
        result = bb.convert("text [ispoiler]secret[/ispoiler] more")
        assert result == "text >!secret!< more"

    @pytest.mark.xfail(
        strict=True,
        reason="block roles have no inline form yet; the spoiler breaks the line",
    )
    @pytest.mark.parametrize("preset", ["commonmark", "gfm", "github", "obsidian"])
    def test_inline_spoiler_stays_in_paragraph(self, preset: str) -> None:
        """Keep XenForo's inline spoiler within one paragraph."""
        bb = BBCode(profile="xenforo", preset=preset)
        result = bb.convert("text [ispoiler]secret[/ispoiler] more")
        assert "\n" not in result


# ===================================================================
# Layer composition tests
# ===================================================================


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
        bb_gazelle = BBCode(profile="gazelle", preset="gfm")
        gazelle_tags = set(bb_gazelle.tags.keys())
        for tag in ("hide", "artist", "user", "tex", "heading_2"):
            assert tag in gazelle_tags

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
        # Excluded tags are gone (gazelle-specific, not in presets)
        for tag in ("hide", "artist", "tex"):
            assert tag not in bb.tags
        # Other gazelle tags survive
        assert "user" in bb.tags
        assert "heading_2" in bb.tags

    def test_ops_excludes_gazelle_tags(self) -> None:
        """Verify ops excludes specific gazelle tags."""
        bb_ops = BBCode(profile="ops", preset="gfm")
        ops_tags = set(bb_ops.tags.keys())
        for tag in ("aud", "audio", "mp3", "headline_1", "headline_2"):
            assert tag not in ops_tags


# ===================================================================
# Validate -> fix -> validate round-trip
# ===================================================================


class TestRoundTrip:
    """Verify the validate-fix-validate cycle resolves fixable issues."""

    @pytest.mark.parametrize(
        "broken_input",
        [
            "[b]unclosed",
            "[b][i]nested[/b]",
            "[b]one [i]two [u]three",
        ],
        ids=["unclosed-bold", "unclosed-nested", "multiple-unclosed"],
    )
    def test_fix_resolves_unclosed_tags(self, broken_input: str) -> None:
        """Fix unclosed tags and verify second validate returns zero issues."""
        bb = BBCode(profile="common")
        issues_before = bb.validate(broken_input)
        assert len(issues_before) > 0
        fixed = bb.fix(broken_input)
        issues_after = bb.validate(fixed)
        assert issues_after == []

    def test_orphan_closing_tags_preserved(self) -> None:
        """Verify orphan closing tags are kept as literal text by fix."""
        bb = BBCode(profile="common")
        fixed = bb.fix("[/b]orphan")
        assert "[/b]" in fixed


# ===================================================================
# CLI end-to-end
# ===================================================================


class TestCLIEndToEnd:
    """End-to-end tests of the CLI via ``CliRunner``."""

    def test_convert_stdin(self) -> None:
        """Convert BBCode from stdin with default settings."""
        result = runner.invoke(app, ["convert"], input="[b]hello[/b]")
        assert result.exit_code == 0
        assert "**hello**" in result.output

    def test_convert_file(self, tmp_path: Path) -> None:
        """Convert BBCode from a file argument."""
        src = tmp_path / "input.bbcode"
        bbcode_input = read_fixture("common", "basic", "bbcode")
        src.write_text(bbcode_input, encoding="utf-8")
        result = runner.invoke(app, ["convert", str(src)])
        assert result.exit_code == 0
        expected = read_fixture("common", "basic", "md")
        assert expected in result.output

    def test_convert_with_profile(self) -> None:
        """Convert with an explicit ``--profile`` flag."""
        result = runner.invoke(
            app, ["convert", "--profile", "gazelle"], input="[b]bold[/b]"
        )
        assert result.exit_code == 0
        assert "**bold**" in result.output

    def test_convert_with_preset(self) -> None:
        """Convert with an explicit ``--preset`` flag."""
        result = runner.invoke(
            app, ["convert", "--preset", "reddit"], input="[b]bold[/b]"
        )
        assert result.exit_code == 0
        assert "**bold**" in result.output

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
        assert result.exit_code == 0
        assert "[b]unclosed[/b]" in result.output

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


# ===================================================================
# User config
# ===================================================================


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
        assert result.exit_code == 0
        assert "<details>" in result.output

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
        assert result.exit_code == 0
        assert "[hide]secret[/hide]" in result.output


# ===================================================================
# Unknown tag handling
# ===================================================================


class TestUnknownTags:
    """Verify the three ``unknown_tags`` strategies."""

    def test_passthrough_keeps_unknown_tags(self) -> None:
        """Passthrough mode preserves unknown tags as-is."""
        bb = BBCode(profile="common", unknown_tags="passthrough")
        result = bb.convert("[custom]text[/custom]")
        assert result == "[custom]text[/custom]"

    def test_strip_removes_tags_keeps_content(self) -> None:
        """Strip mode removes unknown tag markup but keeps inner text."""
        bb = BBCode(profile="common", unknown_tags="strip")
        result = bb.convert("[custom]text[/custom]")
        assert result == "text"

    def test_error_raises_on_unknown_tag(self) -> None:
        """Error mode raises ``UnknownTagError`` for unknown tags."""
        bb = BBCode(profile="common", unknown_tags="error")
        with pytest.raises(UnknownTagError):
            bb.convert("[custom]text[/custom]")

    def test_empty_input(self) -> None:
        """Convert empty input returns empty string."""
        assert BBCode(profile="common").convert("") == ""

    def test_plain_text_unchanged(self) -> None:
        """Convert plain text with no tags returns input unchanged."""
        text = "Just some text with no BBCode tags."
        assert BBCode(profile="common").convert(text) == text


def _char_keyword(pattern: str) -> str:
    """Extract the keyword a GGn ``char_*`` regex tag matches.

    :param pattern: The tag's regex, with its brackets escaped.
    :returns: The keyword between ``[char]`` and ``[/char]``.
    """
    unescaped = re.sub(r"\\(.)", r"\1", pattern)
    return unescaped.removeprefix("[char]").removesuffix("[/char]")


class TestGgnCharFixture:
    """Verify the GGn ``chars`` golden pair lists exactly the profile's mappings."""

    def test_fixture_lists_every_char_tag(self) -> None:
        """List each ``char_*`` keyword of the profile once, and no other."""
        profile_keywords = sorted(
            _char_keyword(tag_def.pattern)
            for name, tag_def in BBCode(profile="ggn").tags.items()
            if name.startswith("char_") and tag_def.pattern is not None
        )
        source = read_fixture("ggn", "chars", "bbcode")
        fixture_keywords = sorted(re.findall(r"\[char\](.+?)\[/char\]", source))
        assert fixture_keywords == profile_keywords


class TestRegexTagsLeakIntoRawTags:
    """Document that regex tags still rewrite the content of raw tags."""

    @pytest.mark.xfail(
        strict=True,
        reason="the regex pre-pass runs inside raw tags, so the character is replaced",
    )
    def test_ggn_char_stays_literal_in_codeblock(self) -> None:
        """Keep ``[char]`` markup verbatim inside a GGn ``[codeblock]``."""
        result = BBCode(profile="ggn").convert(
            "[codeblock][char]heart[/char][/codeblock]"
        )
        assert result == "```\n[char]heart[/char]\n```"

    @pytest.mark.xfail(
        strict=True,
        reason="the regex pre-pass runs inside raw tags, so the heading is rewritten",
    )
    def test_gazelle_heading_stays_literal_in_pre(self) -> None:
        """Keep heading markup verbatim inside a Gazelle ``[pre]``."""
        result = BBCode(profile="gazelle").convert("[pre]==x==[/pre]")
        assert result == "```\n==x==\n```"
