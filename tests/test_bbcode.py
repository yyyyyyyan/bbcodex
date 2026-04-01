"""Test the BBCode public API class."""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

import pytest

import bbcodex

if TYPE_CHECKING:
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

    def test_reddit_spoiler(self, tmp_path: Path) -> None:
        """Convert spoiler with reddit preset.

        Use a minimal profile without a spoiler definition so the
        reddit preset's spoiler tag shines through.
        """
        profile_file = tmp_path / "minimal.toml"
        profile_file.write_text(
            '[tags.b]\ntemplate = "**{content}**"\n',
            encoding="utf-8",
        )

        result = BBCode(
            profile="minimal", preset="reddit", profile_dirs=[tmp_path]
        ).convert("[spoiler]text[/spoiler]")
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
    """Test reddit preset converts unsupported features gracefully.

    The common profile defines templates for some tags (u, img, spoiler)
    that override preset values (profile wins in merge order). Tests for
    those tags use a minimal profile so the reddit preset shines through.
    Tags not in common (sub, email, table, tr, td, th) can be tested
    directly with the default profile.
    """

    @pytest.fixture
    def bb(self, tmp_path: Path) -> BBCode:
        """Build a BBCode with minimal profile so reddit preset shines through.

        The common profile defines templates for u, img, and spoiler that
        override preset values (profile wins in merge order). Using a
        minimal profile ensures only preset templates apply.
        """
        profile_file = tmp_path / "minimal.toml"
        profile_file.write_text(
            '[tags.b]\ntemplate = "**{content}**"\n', encoding="utf-8"
        )
        return BBCode(profile="minimal", preset="reddit", profile_dirs=[tmp_path])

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
