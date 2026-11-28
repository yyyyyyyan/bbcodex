"""Test the BBCode public API class."""

from __future__ import annotations

import itertools
import math
import re
import sys
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

import bbcodex
from bbcodex import (
    BBCode,
    BBCodexError,
    CircularLayerError,
    DEFAULT_MAX_OUTPUT_RATIO,
    InvalidNameError,
    MIN_OUTPUT_LIMIT,
    Node,
    OutputTooLargeError,
    PresetNotFoundError,
    ProfileNotFoundError,
    TagDef,
    TagNode,
    TextNode,
    UnknownTagError,
    ValidationIssue,
)
from bbcodex.parser import MAX_NESTING_DEPTH, parse
from tests.conftest import (
    ALL_PRESETS,
    assert_cost_independent_of_depth,
    assert_scales_linearly,
)

_DEPTH_TAGS = 10_000

_PUBLIC_NAMES = [
    "BBCode",
    "BBCodexError",
    "CircularLayerError",
    "InvalidNameError",
    "Node",
    "OutputTooLargeError",
    "PresetNotFoundError",
    "ProfileNotFoundError",
    "TagDef",
    "TagNode",
    "TextNode",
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

    def test_parser_builds_nodes_from_the_root_exports(self) -> None:
        """Give the parser's tree the same classes as the root exports."""
        tree = (TagNode("b", None, (TextNode("hi", 3),), position=0),)
        assert parse("[b]hi[/b]") == tree

    def test_text_and_tag_nodes_are_nodes(self) -> None:
        """Accept both node classes where a ``Node`` is expected."""
        assert all(
            isinstance(node, Node)
            for node in (TextNode("x", 0), TagNode("b", None, (), position=0))
        )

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

    def test_image_with_a_data_url_is_not_linked(self, bb: BBCode) -> None:
        """Drop the link for a ``data:`` image, which reddit renders as a link."""
        assert bb.convert("[img]data:image/svg+xml,x[/img]") == "data:image/svg+xml,x"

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

    def test_mixed_mode_extra_tag_raises(self) -> None:
        """Reject an ``extra_tags`` definition that mixes template and regex."""
        with pytest.raises(ValueError, match="mixes template and regex fields"):
            BBCode(
                extra_tags={
                    "zz": TagDef(template="T{content}", pattern="x", replace="y")
                },
            )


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
            ("xenforo", "[media=youtube]abc[/media]"),
            ("ggn", "[char]heart[/char]"),
        ],
        ids=[
            "common-list",
            "unit3d-list",
            "gazelle-heading",
            "gazelle-star-list",
            "gazelle-hash-list",
            "xenforo-media",
            "ggn-char",
        ],
    )
    def test_regex_mode_markup_is_left_as_bbcode(
        self, profile: str, source: str
    ) -> None:
        """Return well-formed BBCode unchanged, not rewritten into Markdown."""
        assert BBCode(profile=profile).fix(source) == source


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
        """Pass through unknown tags as text, their brackets escaped."""
        result = BBCode(unknown_tags="passthrough").convert("[foo]bar[/foo]")
        assert result == r"\[foo\]bar\[/foo\]"

    def test_default_is_passthrough(self) -> None:
        """Verify default unknown_tags is passthrough (from common profile)."""
        result = BBCode().convert("[foo]bar[/foo]")
        assert result == r"\[foo\]bar\[/foo\]"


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


class TestBlankInlineRoles:
    """Test that an inline role with empty or whitespace-only content marks nothing."""

    @pytest.mark.parametrize("preset", ALL_PRESETS)
    @pytest.mark.parametrize("tag", ["b", "i", "u", "s", "sub", "sup", "highlight"])
    @pytest.mark.parametrize(
        ("content", "expected"),
        [("", ""), ("\n", "\n\n"), ("  ", "  ")],
        ids=["empty", "newline", "spaces"],
    )
    def test_blank_content_renders_without_markup(
        self, preset: str, tag: str, content: str, expected: str
    ) -> None:
        """Render the blank content alone, in every inline role of every preset."""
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
        assert bb.tags["up"] == TagDef(template="^({content})", skip_blank=True)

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
        ("build", "small", "large"),
        [
            pytest.param(
                lambda n: "[b]" * n + "x" + "[/b]" * n, 1_500, 12_000, id="nested"
            ),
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

    def test_convert_100k_nesting_completes(self, bb: BBCode) -> None:
        """Convert 100,000 nested tags without exhausting the stack."""
        assert "x" in bb.convert("[b]" * 100_000 + "x" + "[/b]" * 100_000)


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
        source = "a" * (MIN_OUTPUT_LIMIT - len("\n\n\\# h") + 1) + "\n# h"
        with pytest.raises(OutputTooLargeError) as info:
            BBCode(max_output_ratio=0.5).convert(source)
        assert info.value.limit == MIN_OUTPUT_LIMIT

    def test_block_spacing_may_reach_the_limit(self) -> None:
        """Convert output that block spacing brings exactly to the limit."""
        text = "a" * (MIN_OUTPUT_LIMIT - len("\n\n\\# h"))
        result = BBCode(max_output_ratio=0.5).convert(text + "\n# h")
        assert result == text + "\n\n\\# h"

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

    def test_wiki_link_is_not_read_as_tags(self) -> None:
        """Keep a regex tag's Markdown link whole, with no fabricated closing tags."""
        result = BBCode(profile="red").convert("[[a b]]")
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
        assert "\\[x\\](javascript:y)" in result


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
    "gazelle": ("[[Page]]", "==Head==\n"),
    "ggn": ("[youtube=A]", "[vid=Z]t[/vid]"),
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
        "ggn",
        "[youtube=A] then [b]text[/b]",
        "[youtube=A] then [b]text[/b]",
        id="attribute-only-media",
    ),
    pytest.param(
        "ggn",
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
        "common",
        "[list][b][/list][/b]",
        "[list][b][/list][/b]",
        id="tags-across-a-list",
    ),
    pytest.param(
        "gazelle",
        "[*] a ==H==\n[b]x",
        "[*] a ==H==\n[b]x[/b]",
        id="line-break-ends-a-later-match",
    ),
    pytest.param(
        "common",
        "[list][*][code]x[/list] tail [b]t",
        "[list][*][code]x[/list] tail [b]t",
        id="raw-tag-opens-inside-a-list",
    ),
]


class TestRegexTagsInValidateAndFix:
    """Test that ``validate`` and ``fix`` leave the text that regex tags match alone."""

    @pytest.mark.parametrize(("profile", "source", "fixed"), _FIX_CASES)
    def test_fix_keeps_the_regex_markup(
        self, profile: str, source: str, fixed: str
    ) -> None:
        """Return BBCode with the regex markup as written."""
        assert BBCode(profile=profile).fix(source) == fixed

    @pytest.mark.parametrize(("profile", "source", "fixed"), _FIX_CASES)
    def test_fixed_text_converts_as_the_source(
        self, profile: str, source: str, fixed: str
    ) -> None:
        """Render the fixed text as the source."""
        bb = BBCode(profile=profile)
        assert bb.convert(fixed) == bb.convert(source)

    def test_a_text_that_holds_every_filler_is_an_error(self) -> None:
        """Raise ``BBCodexError`` when no character is left to hide a match."""
        text = "".join(map(chr, range(0xE000, sys.maxunicode + 1))) + "[[P]]"
        with pytest.raises(BBCodexError, match="cannot be hidden"):
            BBCode(profile="gazelle").validate(text)

    @pytest.mark.parametrize(
        ("profile", "source", "tag"),
        [
            pytest.param(
                "common", "[list]\n[*]a\n[*]b\n[/list]\n\n[b]x", "[b]", id="list"
            ),
            pytest.param("gazelle", "==Head==\n[[Page]] [b]x", "[b]", id="gazelle"),
            pytest.param("ggn", "[youtube=A] [vid=Z]t[/vid] [i]x", "[i]", id="ggn"),
            pytest.param("common", "[list][*]a[/list][/b]", "[/b]", id="orphan"),
        ],
    )
    def test_validate_positions_index_the_source(
        self, profile: str, source: str, tag: str
    ) -> None:
        """Report each position as an offset into the text that was passed in."""
        (issue,) = BBCode(profile=profile).validate(source)
        assert issue.position == source.index(tag)

    @pytest.mark.parametrize("profile", list(_REGEX_STRETCHES))
    def test_every_stretch_survives_fix(self, profile: str) -> None:
        """Keep each stretch that a regex tag matches, as written."""
        bb = BBCode(profile=profile)
        lost = [
            source
            for source in _regex_documents(profile)
            for stretch in _REGEX_STRETCHES[profile]
            if bb.fix(source).count(stretch) != source.count(stretch)
        ]
        assert lost == []

    @pytest.mark.parametrize("profile", list(_REGEX_STRETCHES))
    def test_fix_leaves_nothing_but_orphans(self, profile: str) -> None:
        """Leave only orphan closing tags, which ``fix`` keeps as written."""
        bb = BBCode(profile=profile)
        left = [
            source
            for source in _regex_documents(profile)
            if {i.message for i in bb.validate(bb.fix(source))} - {_ORPHAN}
        ]
        assert left == []

    @pytest.mark.parametrize("profile", list(_REGEX_STRETCHES))
    def test_fix_is_idempotent(self, profile: str) -> None:
        """Change nothing when fixing the fixed text."""
        bb = BBCode(profile=profile)
        changed = [
            source
            for source in _regex_documents(profile)
            if bb.fix(bb.fix(source)) != bb.fix(source)
        ]
        assert changed == []

    @pytest.mark.parametrize("profile", list(_REGEX_STRETCHES))
    def test_every_position_indexes_a_tag_of_the_source(self, profile: str) -> None:
        """Point each issue at the opening or closing tag it names."""
        bb = BBCode(profile=profile)
        misplaced = [
            (source, issue)
            for source in _regex_documents(profile)
            for issue in bb.validate(source)
            if not source[issue.position :]
            .lower()
            .startswith((f"[{issue.tag}", f"[/{issue.tag}"))
        ]
        assert misplaced == []
