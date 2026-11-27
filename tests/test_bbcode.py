"""Test the BBCode public API class."""

from __future__ import annotations

import time
from types import MappingProxyType
from typing import TYPE_CHECKING

import pytest

import bbcodex

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

from bbcodex import (
    BBCode,
    BBCodexError,
    CircularLayerError,
    Node,
    PresetNotFoundError,
    ProfileNotFoundError,
    TagDef,
    TagNode,
    TextNode,
    UnknownTagError,
    ValidationIssue,
)
from bbcodex.parser import MAX_NESTING_DEPTH


class TestReExports:
    """Verify that public names are importable from ``bbcodex``."""

    def test_all_names_importable(self) -> None:
        """Verify all __all__ names resolve to non-None objects."""
        for name in bbcodex.__all__:
            assert getattr(bbcodex, name) is not None

    def test_ast_types(self) -> None:
        """Verify AST types are re-exported."""
        assert TextNode is not None
        assert TagNode is not None
        assert Node is not None

    def test_exception_types(self) -> None:
        """Verify exception types are re-exported."""
        assert issubclass(BBCodexError, Exception)
        assert issubclass(UnknownTagError, BBCodexError)
        assert issubclass(ProfileNotFoundError, BBCodexError)
        assert issubclass(CircularLayerError, BBCodexError)
        assert issubclass(PresetNotFoundError, BBCodexError)

    def test_tagdef_type(self) -> None:
        """Verify TagDef is re-exported."""
        assert TagDef is not None

    def test_validation_issue_type(self) -> None:
        """Verify ValidationIssue is re-exported."""
        assert ValidationIssue is not None


class TestBasicConversion:
    """Test basic BBCode-to-Markdown conversion."""

    def test_bold(self) -> None:
        """Convert bold tag to Markdown."""
        assert BBCode().convert("[b]hello[/b]") == "**hello**"

    def test_italic(self) -> None:
        """Convert italic tag to Markdown."""
        assert BBCode().convert("[i]hello[/i]") == "*hello*"

    def test_url_with_attr(self) -> None:
        """Convert URL tag with attribute to Markdown link."""
        result = BBCode().convert("[url=https://x.com]link[/url]")
        assert result == "[link](https://x.com)"

    def test_plain_text(self) -> None:
        """Pass through plain text unchanged."""
        assert BBCode().convert("plain text") == "plain text"

    def test_nested_tags(self) -> None:
        """Convert nested formatting tags."""
        result = BBCode().convert("[b][i]bold italic[/i][/b]")
        assert result == "***bold italic***"

    def test_url_without_attr(self) -> None:
        """Convert URL tag without attribute to auto-link."""
        result = BBCode().convert("[url]https://x.com[/url]")
        assert result == "<https://x.com>"

    def test_image(self) -> None:
        """Convert image tag to Markdown image."""
        result = BBCode().convert("[img]https://example.com/pic.png[/img]")
        assert result == "![image](https://example.com/pic.png)"


class TestCodeLanguage:
    """Test code block language info preservation."""

    def test_code_block_with_language(self) -> None:
        """Preserve language info on fenced code blocks."""
        result = BBCode().convert("[code=python]\nx = 1\n[/code]")
        assert "```python" in result

    def test_code_block_without_language(self) -> None:
        """Render code block without language when no attr."""
        result = BBCode().convert("[code]\nx = 1\n[/code]")
        assert result.startswith("```\n")

    def test_inline_code_unchanged(self) -> None:
        """Render single-line code as inline backticks."""
        assert BBCode().convert("[code]x = 1[/code]") == "`x = 1`"


class TestOrderedLists:
    """Test ordered and unordered list conversion."""

    def test_ordered_list(self) -> None:
        """Convert ordered list items to numbered markers."""
        result = BBCode().convert("[list=1][*]first[*]second[*]third[/list]")
        assert "1. first" in result
        assert "1. second" in result
        assert "1. third" in result

    def test_unordered_list(self) -> None:
        """Convert unordered list items to dash markers."""
        result = BBCode().convert("[list][*]a[*]b[/list]")
        assert "- a" in result
        assert "- b" in result

    def test_mixed_lists_in_document(self) -> None:
        """Handle mixed ordered and unordered lists in same document."""
        text = "[list][*]bullet[/list]\n[list=1][*]numbered[/list]"
        result = BBCode().convert(text)
        assert "- bullet" in result
        assert "1. numbered" in result


class TestDefaults:
    """Test default profile and preset configuration."""

    def test_default_profile_is_common(self) -> None:
        """Verify default instance uses common profile tags."""
        bb = BBCode()
        assert "b" in bb.tags
        assert "i" in bb.tags
        assert "u" in bb.tags
        assert "s" in bb.tags
        assert "url" in bb.tags
        assert "img" in bb.tags
        assert "quote" in bb.tags
        assert "code" in bb.tags
        assert "spoiler" in bb.tags
        assert "color" in bb.tags
        assert "hr" in bb.tags

    def test_default_preset_is_gfm(self) -> None:
        """Verify default instance uses GFM preset for strikethrough."""
        bb = BBCode()
        assert bb.convert("[s]struck[/s]") == "~~struck~~"


class TestProfileLoading:
    """Test loading different profiles."""

    def test_gazelle_profile(self) -> None:
        """Load gazelle profile with its specific tags."""
        bb = BBCode(profile="gazelle")
        assert "hide" in bb.tags
        assert "artist" in bb.tags

    def test_phpbb_profile(self) -> None:
        """Load phpbb profile with its specific tags."""
        bb = BBCode(profile="phpbb")
        assert "email" in bb.tags
        assert "sub" in bb.tags
        assert "sup" in bb.tags

    def test_nonexistent_profile(self) -> None:
        """Raise ProfileNotFoundError for nonexistent profile."""
        with pytest.raises(ProfileNotFoundError):
            BBCode(profile="nonexistent")


class TestPresetOverride:
    """Test preset parameter overrides."""

    def test_reddit_spoiler(self) -> None:
        """Convert spoiler with the reddit preset."""
        result = BBCode(preset="reddit").convert("[spoiler]text[/spoiler]")
        assert result == ">!text!<"

    def test_gfm_spoiler(self) -> None:
        """Convert spoiler with gfm preset uses details element."""
        result = BBCode(preset="gfm").convert("[spoiler]text[/spoiler]")
        assert "<details>" in result

    def test_nonexistent_preset(self) -> None:
        """Raise PresetNotFoundError for nonexistent preset."""
        with pytest.raises(PresetNotFoundError):
            BBCode(preset="nonexistent")


class TestRedditPreset:
    """Test reddit preset converts unsupported features gracefully."""

    @pytest.fixture
    def bb(self) -> BBCode:
        """Build a BBCode with the default profile and the reddit preset."""
        return BBCode(preset="reddit")

    def test_underline_stripped(self, bb: BBCode) -> None:
        """Strip underline tags to plain text."""
        assert bb.convert("[u]text[/u]") == "text"

    def test_img_to_link(self, bb: BBCode) -> None:
        """Convert image embed to a plain link."""
        result = bb.convert("[img]https://example.com/pic.jpg[/img]")
        assert result == "[image](https://example.com/pic.jpg)"

    def test_spoiler(self, bb: BBCode) -> None:
        """Convert spoiler to reddit syntax."""
        assert bb.convert("[spoiler]text[/spoiler]") == ">!text!<"

    def test_subscript_stripped(self, bb: BBCode) -> None:
        """Strip subscript tags to plain text."""
        assert bb.convert("[sub]text[/sub]") == "text"

    def test_email_with_attr_stripped(self, bb: BBCode) -> None:
        """Strip email tag with attribute to plain text."""
        assert bb.convert("[email=foo@example.com]Email[/email]") == "Email"

    def test_email_without_attr_stripped(self, bb: BBCode) -> None:
        """Strip email tag without attribute to plain text."""
        assert bb.convert("[email]foo@example.com[/email]") == "foo@example.com"

    def test_table_degrades(self, bb: BBCode) -> None:
        """Degrade table to plain text without HTML."""
        result = bb.convert("[table][tr][td]cell[/td][/tr][/table]")
        assert "<" not in result
        assert "cell" in result

    def test_th_bold(self, bb: BBCode) -> None:
        """Render table header cells as bold text."""
        assert bb.convert("[th]Header[/th]") == "**Header**"

    def test_strikethrough(self, bb: BBCode) -> None:
        """Verify strikethrough renders correctly."""
        assert bb.convert("[s]text[/s]") == "~~text~~"

    def test_superscript(self, bb: BBCode) -> None:
        """Verify superscript renders correctly."""
        assert bb.convert("[sup]text[/sup]") == "^(text)"

    @pytest.mark.parametrize("separator", ["\n", "\n\n"])
    def test_multiline_spoiler_wraps_each_paragraph(
        self, bb: BBCode, separator: str
    ) -> None:
        """Wrap every output paragraph in its own spoiler markers."""
        result = bb.convert(f"[spoiler]one{separator}two[/spoiler]")
        assert result == ">!one!<\n\n>!two!<"

    def test_titled_spoiler_keeps_title(self, bb: BBCode) -> None:
        """Keep a spoiler title as a visible label before the spoiler."""
        assert bb.convert("[spoiler=Plot]twist[/spoiler]") == "Plot: >!twist!<"

    def test_multiline_bold_wraps_each_paragraph(self, bb: BBCode) -> None:
        """Wrap every output paragraph of distributed emphasis separately."""
        assert bb.convert("[b]one\ntwo[/b]") == "**one**\n\n**two**"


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
        assert "mytag" in bb.tags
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
        assert "strtag" in bb.tags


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

    def test_extra_tags_do_not_remove_existing(self) -> None:
        """Verify extra_tags only adds/overrides, does not remove."""
        bb = BBCode(extra_tags={"custom": TagDef(template="[{content}]")})
        assert "b" in bb.tags
        assert "custom" in bb.tags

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


class TestWithTags:
    """Test the with_tags() derivation method."""

    def test_add_new_tag(self) -> None:
        """Add a new tag via with_tags()."""
        base = BBCode()
        custom = base.with_tags(x=TagDef(template="[{content}]"))
        assert "x" in custom.tags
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
        assert "x" not in base.tags
        assert dict(base.tags) == original_tags

    def test_returns_new_instance(self) -> None:
        """Verify with_tags() returns a new instance."""
        base = BBCode()
        custom = base.with_tags(x=TagDef(template="[{content}]"))
        assert base is not custom

    def test_preserves_unknown_tags_strategy(self) -> None:
        """Verify with_tags() preserves unknown_tags setting."""
        base = BBCode(unknown_tags="error")
        custom = base.with_tags(x=TagDef(template="[{content}]"))
        with pytest.raises(UnknownTagError):
            custom.convert("[foo]bar[/foo]")

    def test_dict_with_non_identifier_tag_name(self) -> None:
        """Accept non-identifier tag names via the dict parameter."""
        custom = BBCode().with_tags({"*": TagDef(template="- {content}")})
        assert "*" in custom.tags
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
        assert "x" in custom.tags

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
        """Detect unclosed tag."""
        issues = BBCode().validate("[b]unclosed")
        assert len(issues) == 1
        assert issues[0].tag == "b"

    def test_unknown_tag_error_mode(self) -> None:
        """Detect unknown tag in error mode."""
        issues = BBCode(unknown_tags="error").validate("[foo]x[/foo]")
        assert len(issues) >= 1
        assert any(issue.tag == "foo" for issue in issues)

    def test_unknown_tag_passthrough_mode(self) -> None:
        """Ignore unknown tags in passthrough mode."""
        issues = BBCode(unknown_tags="passthrough").validate("[foo]x[/foo]")
        assert all(issue.tag != "foo" for issue in issues)

    def test_strip_maps_to_passthrough(self) -> None:
        """Verify strip mode maps to passthrough for validation."""
        issues = BBCode(unknown_tags="strip").validate("[foo]x[/foo]")
        assert all(issue.tag != "foo" for issue in issues)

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
        """Fix misnested tags by reordering.

        The parser auto-closes ``[i]`` when ``[/b]`` is encountered,
        so the orphan ``[/i]`` is preserved as literal text.
        """
        result = BBCode().fix("[b][i]text[/b][/i]")
        assert result == "[b][i]text[/i][/b][/i]"

    def test_already_valid(self) -> None:
        """Return valid BBCode unchanged."""
        assert BBCode().fix("[b]text[/b]") == "[b]text[/b]"

    def test_no_mangling_of_regex_markers(self) -> None:
        """Run regex preprocessing before fixing."""
        bb = BBCode(profile="common")
        text = "[list][*]a[*]b[/list]"
        result = bb.fix(text)
        assert "[list]" not in result
        assert "[*]" not in result
        assert "- a\n" in result
        assert "- b\n" in result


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
        """Verify tags property includes ``extra_tags``."""
        bb = BBCode(extra_tags={"custom": TagDef(template="[{content}]")})
        assert "custom" in bb.tags

    def test_reflects_with_tags(self) -> None:
        """Verify tags property includes tags added via ``with_tags()``."""
        bb = BBCode().with_tags(x=TagDef(template="[{content}]"))
        assert "x" in bb.tags


class TestImmutability:
    """Test that BBCode instances are immutable after construction."""

    def test_multiple_converts_same_result(self) -> None:
        """Verify same instance produces same results across calls."""
        bb = BBCode()
        result1 = bb.convert("[b]hello[/b]")
        result2 = bb.convert("[b]hello[/b]")
        assert result1 == result2 == "**hello**"

    def test_with_tags_does_not_mutate_original(self) -> None:
        """Verify with_tags() does not mutate the original instance."""
        base = BBCode()
        base_tag_count = len(base.tags)
        base.with_tags(newtag=TagDef(template="---"))
        assert len(base.tags) == base_tag_count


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
        """Pass through unknown tags unchanged."""
        result = BBCode(unknown_tags="passthrough").convert("[foo]bar[/foo]")
        assert result == "[foo]bar[/foo]"

    def test_default_is_passthrough(self) -> None:
        """Verify default unknown_tags is passthrough (from common profile)."""
        result = BBCode().convert("[foo]bar[/foo]")
        assert result == "[foo]bar[/foo]"


class TestGazelleHeadings:
    """Test gazelle heading regex patterns match exact ``=`` counts."""

    @pytest.fixture
    def bb(self) -> BBCode:
        """Create a BBCode instance with gazelle profile."""
        return BBCode(profile="gazelle")

    def test_heading_2(self, bb: BBCode) -> None:
        """Convert ``==text==`` to h2."""
        assert bb.convert("==Hello World==") == "## Hello World"

    def test_heading_3(self, bb: BBCode) -> None:
        """Convert ``===text===`` to h3."""
        assert (
            bb.convert("===Adding Release to Collage===")
            == "### Adding Release to Collage"
        )

    def test_heading_4(self, bb: BBCode) -> None:
        """Convert ``====text====`` to h4."""
        assert bb.convert("====Details====") == "#### Details"

    def test_heading_3_no_stray_equals(self, bb: BBCode) -> None:
        """Ensure ``===text===`` does not leave stray ``=`` from heading_2."""
        result = bb.convert("===Adding Release to Collage===")
        assert "=" not in result

    def test_heading_4_no_stray_equals(self, bb: BBCode) -> None:
        """Ensure ``====text====`` has no stray ``=`` from other headings."""
        result = bb.convert("====Details====")
        assert "=" not in result

    def test_red_heading_3(self) -> None:
        """Convert heading_3 with red profile."""
        bb = BBCode(profile="red")
        assert (
            bb.convert("===Adding Release to Collage===")
            == "### Adding Release to Collage"
        )


class TestDistributeProfilePresetMerge:
    """Test that distribute flag survives profile+preset tag merge."""

    def test_bold_distribute_survives_merge(self) -> None:
        """Distribute flag must not be lost when profile overrides preset tags."""
        bb = BBCode()
        result = bb.convert("[b]para1\n\npara2[/b]")
        assert result == "**para1**\n\n**para2**"

    def test_italic_distribute_survives_merge(self) -> None:
        """Distribute flag on italic must survive profile+preset merge."""
        bb = BBCode()
        result = bb.convert("[i]para1\n\npara2[/i]")
        assert result == "*para1*\n\n*para2*"

    def test_strikethrough_distribute_survives_merge(self) -> None:
        """Distribute flag on strikethrough must survive profile+preset merge."""
        bb = BBCode()
        result = bb.convert("[s]para1\n\npara2[/s]")
        assert result == "~~para1~~\n\n~~para2~~"


class TestRawTagIntegration:
    """Verify raw tags work end-to-end through BBCode class."""

    def test_validate_no_false_positives_in_code(self) -> None:
        """Report no issues for bracket text inside [code]."""
        bb = BBCode(profile="red")
        issues = bb.validate("[php][MP3 / 320][/php]")
        assert issues == []

    def test_validate_no_false_positives_bbcode_in_code(self) -> None:
        """Report no issues for BBCode-like text inside [code]."""
        bb = BBCode(profile="common")
        issues = bb.validate("[code][b]not bold[/b][/code]")
        assert issues == []

    def test_convert_preserves_raw_content(self) -> None:
        """Convert preserves literal text inside code block."""
        bb = BBCode(profile="common")
        result = bb.convert("[code][b]not bold[/b][/code]")
        assert "[b]not bold[/b]" in result
        assert "**not bold**" not in result

    def test_convert_code_block_with_brackets(self) -> None:
        """Convert preserves brackets in code block."""
        bb = BBCode(profile="red")
        result = bb.convert("[php]Ra - To Sirius [MP3 / 320][/php]")
        assert "[MP3 / 320]" in result

    def test_fix_raw_tag_round_trip(self) -> None:
        """Fix preserves content inside raw tags."""
        bb = BBCode(profile="common")
        result = bb.fix("[code][b]text[/b][/code]")
        assert "[b]text[/b]" in result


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
            "<del>a</del> <details><summary>Spoiler</summary>\n\nb\n\n</details> -c-"
        )

    @pytest.mark.parametrize(
        "preset", ["commonmark", "gfm", "github", "reddit", "obsidian"]
    )
    def test_preset_adds_no_tags(self, profile_dir: Path, preset: str) -> None:
        """Pass ``[spoiler]`` through when the profile does not define it."""
        bb = BBCode(profile="bare", preset=preset, profile_dirs=[profile_dir])
        assert bb.convert("[spoiler]x[/spoiler]") == "[spoiler]x[/spoiler]"
        assert set(bb.tags) == {"b"}

    def test_role_and_template_in_profile_raises(self, tmp_path: Path) -> None:
        """Reject a profile tag that sets both ``role`` and ``template``."""
        (tmp_path / "both.toml").write_text(
            '[tags.s]\nrole = "strikethrough"\ntemplate = "x"\n', encoding="utf-8"
        )
        with pytest.raises(ValueError, match=r"remove \['template'\] or remove 'role'"):
            BBCode(profile="both", profile_dirs=[tmp_path])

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

    def test_bound_tag_keeps_raw_flag(self) -> None:
        """Keep the tag's ``raw`` flag when binding."""
        bb = BBCode().with_tags(src=TagDef(role="code", raw=True))
        assert bb.convert("[src][b]x[/b][/src]") == "`[b]x[/b]`"

    def test_bound_tag_inherits_role_self_closing(self) -> None:
        """Make a tag self-closing when its role is."""
        bb = BBCode().with_tags(rule=TagDef(role="hr"))
        assert bb.tags["rule"].self_closing
        assert bb.convert("a\n[rule]\nb") == "a\n\n---\n\nb"

    def test_tags_property_shows_bound_definition(self) -> None:
        """Expose the preset's rendering for role tags in ``tags``."""
        bb = BBCode(preset="reddit").with_tags(up=TagDef(role="superscript"))
        assert bb.tags["up"] == TagDef(template="^({content})")

    @pytest.mark.parametrize(
        ("preset", "expected"),
        [
            ("commonmark", "> **Warning:**\n> Danger"),
            ("gfm", "> **Warning:**\n> Danger"),
            ("reddit", "> **Warning:**\n> Danger"),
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


def _seconds(call: Callable[[], object]) -> float:
    """Return how long ``call`` takes, in seconds.

    :param call: The call to time.
    :returns: The elapsed wall-clock time.
    """
    start = time.perf_counter()
    call()
    return time.perf_counter() - start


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

    def test_convert_past_cap_keeps_excess_as_text(self, bb: BBCode) -> None:
        """Keep tags past the cap, and their closing tags, as text."""
        cap, extra = self._CAP, 9_000
        n = cap + extra
        result = bb.convert("[b]" * n + "x" + "[/b]" * n)
        assert result == "**" * cap + "[b]" * extra + "x" + "[/b]" * extra + "**" * cap

    def test_convert_unclosed_past_cap(self, bb: BBCode) -> None:
        """Convert 10,000 unclosed tags without error."""
        cap, extra = self._CAP, 9_000
        result = bb.convert("[b]" * (cap + extra) + "x")
        assert result == "**" * cap + "[b]" * extra + "x" + "**" * cap

    def test_convert_nested_quotes_past_cap(self, bb: BBCode) -> None:
        """Convert quotes nested 10,000 levels deep."""
        cap, extra = self._CAP, 9_000
        n = cap + extra
        result = bb.convert("[quote]" * n + "x" + "[/quote]" * n)
        assert result == "> " * cap + "[quote]" * extra + "x" + "[/quote]" * extra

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
        assert len(issues) == 1

    def test_deep_quotes_with_large_content_stay_small(self, bb: BBCode) -> None:
        """Bound the output of large content inside quotes nested past the cap.

        Each quote level prefixes every line with ``> ``, so the output
        grows with depth times content. At 100 levels, 10,000 lines give
        about 2 MB; at 1,000 levels they gave 20 MB.
        """
        lines = 10_000
        depth = 150
        source = "[quote]" * depth + "a\n" * lines + "[/quote]" * depth
        result = bb.convert(source)
        assert len(result) < lines * (2 * 100 + 10)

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
        assert len(issues) == 1

    @pytest.mark.parametrize("operation", ["convert", "validate", "fix"])
    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("[b]" * 20_000 + "x" + "[/b]" * 20_000, id="nested"),
            pytest.param("[b]" * 40_000 + "x", id="unclosed"),
            pytest.param(
                "[b]" * MAX_NESTING_DEPTH + "[/i]" * 39_000, id="orphan-closes"
            ),
            pytest.param("[b]" * 20_000 + "[/i]" * 20_000, id="overflow-misses"),
            pytest.param("[color][/color]" * 20_000, id="empty-siblings"),
        ],
    )
    def test_time_is_linear(self, bb: BBCode, operation: str, source: str) -> None:
        """Process 40,000 hostile tags in time close to flat input.

        Flat input with the same number of tags sets the baseline, so the
        bound holds on slow machines; quadratic work takes several times
        as long at this size.
        """
        flat = "[b]x[/b]" * (source.count("[") // 2)
        method = getattr(bb, operation)
        baseline = _seconds(lambda: method(flat))
        assert _seconds(lambda: method(source)) < 3 * baseline + 0.5

    def test_convert_100k_nesting_is_linear(self, bb: BBCode) -> None:
        """Convert 100,000 nested tags in time close to flat input."""
        n = 100_000
        baseline = _seconds(lambda: bb.convert("[b]x[/b]" * n))
        nested = _seconds(lambda: bb.convert("[b]" * n + "x" + "[/b]" * n))
        assert nested < 3 * baseline + 0.5
