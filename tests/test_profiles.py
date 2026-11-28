"""Test profile loading, merging, and resolution."""

from __future__ import annotations

import re
import types
from typing import TYPE_CHECKING

import pytest

import bbcodex.profiles as profiles_mod
from bbcodex import BBCode
from bbcodex.escape import SYNTAX_EXTENSIONS
from bbcodex.exceptions import (
    CircularLayerError,
    PresetNotFoundError,
    ProfileNotFoundError,
)
from bbcodex.profiles import (
    _parse_role_def,
    _parse_tag_def,
    load_preset,
    load_profile,
    resolve_preset,
    resolve_profile,
    ResolvedProfile,
)
from bbcodex.transform import apply_regex_tags, TagDef
from tests.conftest import ALL_PRESETS, ALL_PROFILES, assert_scales_linearly

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def _write_toml(path: Path, content: str) -> Path:
    """Write a TOML string to a file and return the path."""
    path.write_text(content, encoding="utf-8")
    return path


class TestSingleProfile:
    """Test profiles without layers."""

    def test_inline_tags_only(self, tmp_path: Path) -> None:
        """Parse a profile with only inline tags."""
        _write_toml(
            tmp_path / "simple.toml",
            """
[tags.b]
template = "**{content}**"

[tags.i]
template = "*{content}*"
""",
        )
        profile = load_profile("simple", [tmp_path])
        assert "b" in profile.tags
        assert profile.tags["b"].template == "**{content}**"
        assert "i" in profile.tags
        assert profile.tags["i"].template == "*{content}*"

    def test_unknown_tags_strip(self, tmp_path: Path) -> None:
        """Propagate the unknown_tags setting."""
        _write_toml(
            tmp_path / "strict.toml",
            """
unknown_tags = "strip"

[tags.b]
template = "**{content}**"
""",
        )
        profile = load_profile("strict", [tmp_path])
        assert profile.unknown_tags == "strip"

    def test_unknown_tags_default_passthrough(self, tmp_path: Path) -> None:
        """Default unknown_tags to passthrough."""
        _write_toml(
            tmp_path / "default.toml",
            """
[tags.b]
template = "**{content}**"
""",
        )
        profile = load_profile("default", [tmp_path])
        assert profile.unknown_tags == "passthrough"

    def test_markdown_preset_only(self, tmp_path: Path) -> None:
        """Record ``markdown_preset`` as the default preset, adding no tags."""
        _write_toml(
            tmp_path / "preset_only.toml",
            'markdown_preset = "reddit"\n',
        )
        profile = load_profile("preset_only", [tmp_path])
        assert profile.default_preset == "reddit"
        assert dict(profile.tags) == {}

    def test_no_markdown_preset_means_no_default(self, tmp_path: Path) -> None:
        """Leave ``default_preset`` unset when the profile names none."""
        _write_toml(tmp_path / "plain.toml", '[tags.b]\ntemplate = "x"\n')
        assert load_profile("plain", [tmp_path]).default_preset is None

    def test_markdown_preset_must_be_string(self, tmp_path: Path) -> None:
        """Reject a non-string ``markdown_preset``."""
        _write_toml(tmp_path / "bad.toml", "markdown_preset = 3\n")
        with pytest.raises(TypeError, match="'markdown_preset' must be a string"):
            load_profile("bad", [tmp_path])

    def test_resolved_profile_immutable(self, tmp_path: Path) -> None:
        """Verify ResolvedProfile uses immutable types."""
        _write_toml(
            tmp_path / "immut.toml",
            """
[tags.b]
template = "**{content}**"
""",
        )
        profile = load_profile("immut", [tmp_path])
        assert isinstance(profile.tags, types.MappingProxyType)
        assert isinstance(profile.self_closing_tags, frozenset)


class TestLayerMerging:
    """Test layer resolution and merging."""

    def test_two_layers_last_wins(self, tmp_path: Path) -> None:
        """Verify later layers override earlier ones on conflict."""
        _write_toml(
            tmp_path / "base.toml",
            """
[tags.b]
template = "**{content}**"

[tags.i]
template = "*{content}*"
""",
        )
        _write_toml(
            tmp_path / "override.toml",
            """
[tags.b]
template = "__override__"
""",
        )
        _write_toml(
            tmp_path / "combo.toml",
            """
layers = ["base", "override"]
""",
        )
        profile = load_profile("combo", [tmp_path])
        assert profile.tags["b"].template == "__override__"
        assert profile.tags["i"].template == "*{content}*"

    def test_three_layers_full_merge(self, tmp_path: Path) -> None:
        """Verify three layers merge in correct order."""
        _write_toml(tmp_path / "l1.toml", '[tags.a]\ntemplate = "L1a"\n')
        _write_toml(
            tmp_path / "l2.toml",
            '[tags.a]\ntemplate = "L2a"\n\n[tags.b]\ntemplate = "L2b"\n',
        )
        _write_toml(
            tmp_path / "l3.toml",
            '[tags.b]\ntemplate = "L3b"\n\n[tags.c]\ntemplate = "L3c"\n',
        )
        _write_toml(
            tmp_path / "three.toml",
            'layers = ["l1", "l2", "l3"]\n',
        )
        profile = load_profile("three", [tmp_path])
        assert profile.tags["a"].template == "L2a"
        assert profile.tags["b"].template == "L3b"
        assert profile.tags["c"].template == "L3c"

    def test_layer_adds_new_tags(self, tmp_path: Path) -> None:
        """Verify layers can add tags not in earlier layers (union)."""
        _write_toml(tmp_path / "first.toml", '[tags.x]\ntemplate = "X"\n')
        _write_toml(tmp_path / "second.toml", '[tags.y]\ntemplate = "Y"\n')
        _write_toml(
            tmp_path / "union.toml",
            'layers = ["first", "second"]\n',
        )
        profile = load_profile("union", [tmp_path])
        assert "x" in profile.tags
        assert "y" in profile.tags


class TestBuiltinProfileLayers:
    """Test that a built-in profile builds on built-in profiles only."""

    @pytest.mark.parametrize(
        ("layer", "profile", "tag"),
        [
            pytest.param("common", "xenforo", "b", id="common-b"),
            pytest.param("common", "xenforo", "size", id="common-size"),
            pytest.param("gazelle", "ggn", "spoiler", id="gazelle"),
        ],
    )
    def test_user_layer_does_not_change_a_builtin_profile(
        self, tmp_path: Path, layer: str, profile: str, tag: str
    ) -> None:
        """Keep a built-in profile as it is, with a user file named like its layer."""
        _write_toml(
            tmp_path / f"{layer}.toml",
            f'[tags.{tag}]\ntemplate = "USER {{content}}"\n',
        )
        assert load_profile(profile, [tmp_path]) == load_profile(profile, [])

    def test_user_profile_layers_on_the_users_own_files_first(
        self, tmp_path: Path
    ) -> None:
        """Let a profile of the user's find its layers in the user's directory first."""
        _write_toml(tmp_path / "common.toml", '[tags.b]\ntemplate = "USER {content}"\n')
        _write_toml(tmp_path / "mine.toml", 'layers = ["common"]\n')
        profile = load_profile("mine", [tmp_path])
        assert profile.tags["b"].template == "USER {content}"

    def test_user_profile_can_layer_on_a_builtin_profile(self, tmp_path: Path) -> None:
        """Let a profile of the user's build on ``xenforo`` and change one tag."""
        _write_toml(
            tmp_path / "mine.toml",
            'layers = ["xenforo"]\n[tags.b]\ntemplate = "MINE {content}"\n',
        )
        profile = load_profile("mine", [tmp_path])
        builtin = load_profile("xenforo", [])
        assert profile.tags["b"].template == "MINE {content}"
        assert profile.tags["i"] == builtin.tags["i"]

    def test_user_common_does_not_change_a_builtin_layer_of_a_user_profile(
        self, tmp_path: Path
    ) -> None:
        """Keep the layers of ``xenforo`` built-in when a user profile builds on it."""
        _write_toml(tmp_path / "common.toml", '[tags.i]\ntemplate = "USER {content}"\n')
        _write_toml(tmp_path / "mine.toml", 'layers = ["xenforo"]\n')
        builtin = load_profile("xenforo", [])
        assert load_profile("mine", [tmp_path]).tags == builtin.tags

    def test_user_common_over_a_builtin_profile_over_the_builtin_common(
        self, tmp_path: Path
    ) -> None:
        """Accept a user ``common`` on ``xenforo``, which has the built-in one."""
        _write_toml(
            tmp_path / "common.toml",
            'layers = ["xenforo"]\n[tags.mark]\ntemplate = "MARK {content}"\n',
        )
        _write_toml(tmp_path / "mine.toml", 'layers = ["common"]\n')
        builtin = load_profile("xenforo", [])
        tags = load_profile("mine", [tmp_path]).tags
        assert tags["mark"].template == "MARK {content}"
        assert {name: tag for name, tag in tags.items() if name != "mark"} == (
            dict(builtin.tags)
        )

    def test_user_copy_of_a_builtin_name_is_the_users_profile(
        self, tmp_path: Path
    ) -> None:
        """Take ``xenforo.toml`` from the user's directory over the built-in one."""
        _write_toml(tmp_path / "xenforo.toml", '[tags.x]\ntemplate = "X"\n')
        assert list(load_profile("xenforo", [tmp_path]).tags) == ["x"]


class TestPresetLayersInline:
    """Test resolution order: layers -> inline, with no preset tags."""

    def test_inline_overrides_layer_overrides_preset(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify inline wins over layer and the preset adds no tags."""
        preset_dir = tmp_path / "presets"
        preset_dir.mkdir()
        _write_toml(
            preset_dir / "test_preset.toml",
            '[roles.bold]\ntemplate = "preset_b"\n\n'
            '[roles.italic]\ntemplate = "preset_i"\n',
        )

        profile_dir = tmp_path / "profiles"
        profile_dir.mkdir()
        _write_toml(
            profile_dir / "layer1.toml",
            '[tags.b]\ntemplate = "layer_b"\n',
        )

        data = {
            "markdown_preset": "test_preset",
            "layers": ["layer1"],
            "tags": {"b": {"template": "inline_b"}},
        }

        monkeypatch.setattr(
            profiles_mod,
            "_builtin_presets_path",
            lambda: preset_dir,
        )
        profile = resolve_profile(data, [profile_dir])

        assert profile.tags["b"].template == "inline_b"
        assert "i" not in profile.tags
        assert profile.default_preset == "test_preset"

    def test_preset_tag_preserved_through_layers(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify a preset contributes no tags beneath the layers."""
        preset_dir = tmp_path / "presets"
        preset_dir.mkdir()
        _write_toml(
            preset_dir / "keep.toml",
            '[roles.bold]\ntemplate = "preset_b"\n\n'
            '[roles.underline]\ntemplate = "preset_u"\n',
        )

        profile_dir = tmp_path / "profiles"
        profile_dir.mkdir()
        _write_toml(
            profile_dir / "layer_only_b.toml",
            '[tags.b]\ntemplate = "layer_b"\n',
        )

        data = {
            "markdown_preset": "keep",
            "layers": ["layer_only_b"],
        }

        monkeypatch.setattr(
            profiles_mod,
            "_builtin_presets_path",
            lambda: preset_dir,
        )
        profile = resolve_profile(data, [profile_dir])

        assert profile.tags["b"].template == "layer_b"
        assert "u" not in profile.tags


class TestExcludeTags:
    """Test exclude_tags filtering."""

    def test_exclude_removes_tags(self, tmp_path: Path) -> None:
        """Remove excluded tags from the result."""
        _write_toml(
            tmp_path / "excl.toml",
            """
exclude_tags = ["size", "color"]

[tags.b]
template = "**{content}**"

[tags.size]
template = "{content}"

[tags.color]
template = "{content}"
""",
        )
        profile = load_profile("excl", [tmp_path])
        assert "b" in profile.tags
        assert "size" not in profile.tags
        assert "color" not in profile.tags

    def test_exclude_nonexistent_silent(self, tmp_path: Path) -> None:
        """Exclude a tag that does not exist without error."""
        _write_toml(
            tmp_path / "ghost.toml",
            """
exclude_tags = ["nonexistent"]

[tags.b]
template = "**{content}**"
""",
        )
        profile = load_profile("ghost", [tmp_path])
        assert "b" in profile.tags

    def test_exclude_tag_from_layer(self, tmp_path: Path) -> None:
        """Exclude a tag that came from a layer."""
        _write_toml(
            tmp_path / "base_layer.toml",
            '[tags.aud]\ntemplate = "audio"\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        _write_toml(
            tmp_path / "strip_aud.toml",
            'layers = ["base_layer"]\nexclude_tags = ["aud"]\n',
        )
        profile = load_profile("strip_aud", [tmp_path])
        assert "aud" not in profile.tags
        assert "b" in profile.tags


class TestRecursiveLayers:
    """Test recursive layer resolution."""

    def test_layer_includes_another_layer(self, tmp_path: Path) -> None:
        """Resolve layer A that includes layer B."""
        _write_toml(tmp_path / "inner.toml", '[tags.x]\ntemplate = "X"\n')
        _write_toml(
            tmp_path / "outer.toml",
            'layers = ["inner"]\n\n[tags.y]\ntemplate = "Y"\n',
        )
        _write_toml(tmp_path / "top.toml", 'layers = ["outer"]\n')
        profile = load_profile("top", [tmp_path])
        assert "x" in profile.tags
        assert "y" in profile.tags

    def test_three_level_chain(self, tmp_path: Path) -> None:
        """Resolve C -> B -> A with correct precedence."""
        _write_toml(
            tmp_path / "a.toml",
            '[tags.t]\ntemplate = "A"\n',
        )
        _write_toml(
            tmp_path / "b.toml",
            'layers = ["a"]\n\n[tags.t]\ntemplate = "B"\n',
        )
        _write_toml(
            tmp_path / "c.toml",
            'layers = ["b"]\n\n[tags.t]\ntemplate = "C"\n',
        )
        _write_toml(tmp_path / "main.toml", 'layers = ["c"]\n')
        profile = load_profile("main", [tmp_path])
        assert profile.tags["t"].template == "C"


class TestCycleDetection:
    """Test circular layer dependency detection."""

    def test_mutual_cycle(self, tmp_path: Path) -> None:
        """Detect A -> B -> A cycle."""
        _write_toml(tmp_path / "cyc_a.toml", 'layers = ["cyc_b"]\n')
        _write_toml(tmp_path / "cyc_b.toml", 'layers = ["cyc_a"]\n')
        _write_toml(tmp_path / "cyc_top.toml", 'layers = ["cyc_a"]\n')
        with pytest.raises(CircularLayerError) as exc_info:
            load_profile("cyc_top", [tmp_path])
        assert exc_info.value.layer == "cyc_a"
        assert exc_info.value.chain == ("cyc_a", "cyc_b")

    def test_self_referencing(self, tmp_path: Path) -> None:
        """Detect self-referencing layer."""
        _write_toml(
            tmp_path / "self_ref.toml",
            'layers = ["self_ref"]\n',
        )
        with pytest.raises(CircularLayerError) as exc_info:
            load_profile("self_ref", [tmp_path])
        assert exc_info.value.layer == "self_ref"
        assert exc_info.value.chain == ("self_ref",)

    def test_cycle_chain_is_ordered(self, tmp_path: Path) -> None:
        """Verify cycle error message shows deterministic resolution order."""
        _write_toml(tmp_path / "ca.toml", 'layers = ["cb"]\n')
        _write_toml(tmp_path / "cb.toml", 'layers = ["cc"]\n')
        _write_toml(tmp_path / "cc.toml", 'layers = ["ca"]\n')
        _write_toml(tmp_path / "cyc_root.toml", 'layers = ["ca"]\n')
        with pytest.raises(CircularLayerError) as exc_info:
            load_profile("cyc_root", [tmp_path])
        assert exc_info.value.chain == ("ca", "cb", "cc")


class TestParseTagDef:
    """Test tag definition parsing and validation."""

    def test_valid_template_mode(self) -> None:
        """Parse a valid template-mode tag."""
        result = _parse_tag_def("b", {"template": "**{content}**"})
        assert result == TagDef(template="**{content}**")

    def test_valid_regex_mode(self) -> None:
        """Parse a valid regex-mode tag."""
        result = _parse_tag_def(
            "hr",
            {
                "pattern": r"\[hr\]",
                "replace": "---",
                "self_closing": True,
            },
        )
        assert result.pattern == r"\[hr\]"
        assert result.replace == "---"
        assert result.self_closing is True

    def test_mixed_mode_raises(self) -> None:
        """Reject a tag with both template and regex fields."""
        with pytest.raises(ValueError, match="mixes template and regex"):
            _parse_tag_def(
                "bad",
                {"template": "x", "pattern": "y", "replace": "z"},
            )

    @pytest.mark.parametrize(
        "config",
        [
            {"template": "x", "pattern": "y"},
            {"template": "x", "sub_pattern": "y"},
        ],
        ids=["pattern", "sub_pattern"],
    )
    def test_mixed_mode_with_incomplete_pair_reports_the_mix(
        self, config: dict[str, str]
    ) -> None:
        """Report the mixed modes, not the missing half of the regex pair."""
        with pytest.raises(ValueError, match=r"^Tag 'bad': a definition mixes"):
            _parse_tag_def("bad", config)

    def test_pattern_without_replace_raises(self) -> None:
        """Reject a tag with pattern but no replace."""
        with pytest.raises(ValueError, match="missing 'replace'"):
            _parse_tag_def("bad", {"pattern": "x"})

    def test_replace_without_pattern_raises(self) -> None:
        """Reject a tag with replace but no pattern."""
        with pytest.raises(ValueError, match="missing 'pattern'"):
            _parse_tag_def("bad", {"replace": "x"})

    def test_empty_tag_raises(self) -> None:
        """Reject a tag with no fields."""
        with pytest.raises(ValueError, match="no template or regex"):
            _parse_tag_def("bad", {})

    def test_repeated_content_error_names_the_role(self) -> None:
        """Call a preset role a role when its template repeats ``{content}``."""
        with pytest.raises(ValueError, match=r"^Role 'email': TagDef template "):
            _parse_role_def("email", {"template": "{content}{content}"})

    def test_repeated_content_error_names_the_tag(self) -> None:
        """Name the tag when its template repeats ``{content}``."""
        with pytest.raises(ValueError, match=r"^Tag 'bad': TagDef template "):
            _parse_tag_def("bad", {"template": "{content}{content}"})

    def test_self_closing_only(self) -> None:
        """Accept a self-closing tag with no template or regex fields."""
        result = _parse_tag_def("hr", {"self_closing": True})
        assert result.self_closing is True

    def test_template_with_attr_variants(self) -> None:
        """Parse template_no_attr and template_with_attr fields."""
        result = _parse_tag_def(
            "url",
            {
                "template_no_attr": "[{content}]({text})",
                "template_with_attr": "[{content}]({attr})",
            },
        )
        assert result.template_no_attr == "[{content}]({text})"
        assert result.template_with_attr == "[{content}]({attr})"

    def test_content_prefix(self) -> None:
        """Parse a tag with content_prefix."""
        result = _parse_tag_def(
            "quote",
            {"template": "{content}", "content_prefix": "> "},
        )
        assert result.content_prefix == "> "

    def test_content_prefix_only_raises(self) -> None:
        """Reject a tag with only content_prefix and no template."""
        with pytest.raises(ValueError, match="no template or regex"):
            _parse_tag_def("bad", {"content_prefix": "> "})

    def test_sub_pattern_without_sub_replace_raises(self) -> None:
        """Reject a regex tag with sub_pattern but no sub_replace."""
        with pytest.raises(ValueError, match="missing 'sub_replace'"):
            _parse_tag_def(
                "bad",
                {"pattern": r"\[x\](.*?)\[/x\]", "replace": "{1}", "sub_pattern": "y"},
            )

    def test_sub_replace_without_sub_pattern_raises(self) -> None:
        """Reject a regex tag with sub_replace but no sub_pattern."""
        with pytest.raises(ValueError, match="missing 'sub_pattern'"):
            _parse_tag_def(
                "bad",
                {"pattern": r"\[x\](.*?)\[/x\]", "replace": "{1}", "sub_replace": "y"},
            )

    def test_sub_pattern_with_template_raises(self) -> None:
        """Reject a tag mixing sub_pattern with template fields."""
        with pytest.raises(ValueError, match="mixes template and regex"):
            _parse_tag_def(
                "bad",
                {"template": "x", "sub_pattern": "y", "sub_replace": "z"},
            )

    def test_valid_sub_pattern_pair(self) -> None:
        """Accept a regex tag with valid sub_pattern/sub_replace pair."""
        result = _parse_tag_def(
            "list",
            {
                "pattern": r"\[list\](.*?)\[/list\]",
                "replace": "{1}",
                "sub_pattern": r"\[\*\](.*?)(?=\[\*\]|\s*$)",
                "sub_replace": "- {1}\n",
            },
        )
        assert result.sub_pattern == r"\[\*\](.*?)(?=\[\*\]|\s*$)"
        assert result.sub_replace == "- {1}\n"


class TestSelfClosingTags:
    """Test self_closing_tags collection in ResolvedProfile."""

    def test_self_closing_collected(self, tmp_path: Path) -> None:
        """Collect self-closing tags into the frozenset."""
        _write_toml(
            tmp_path / "sc.toml",
            """
[tags.hr]
self_closing = true

[tags.b]
template = "**{content}**"
""",
        )
        profile = load_profile("sc", [tmp_path])
        assert "hr" in profile.self_closing_tags
        assert "b" not in profile.self_closing_tags

    def test_multiple_self_closing(self, tmp_path: Path) -> None:
        """Collect multiple self-closing tags."""
        _write_toml(
            tmp_path / "multi_sc.toml",
            """
[tags.hr]
self_closing = true

[tags.br]
self_closing = true

[tags.b]
template = "**{content}**"
""",
        )
        profile = load_profile("multi_sc", [tmp_path])
        assert profile.self_closing_tags == frozenset({"hr", "br"})


class TestErrorCases:
    """Test error handling for missing profiles and presets."""

    def test_profile_not_found(self) -> None:
        """Raise ProfileNotFoundError for missing profile."""
        with pytest.raises(ProfileNotFoundError):
            load_profile("nonexistent", [])

    def test_preset_not_found(self) -> None:
        """Raise PresetNotFoundError for missing preset."""
        with pytest.raises(PresetNotFoundError):
            load_preset("nonexistent")

    def test_invalid_unknown_tags_raises(self, tmp_path: Path) -> None:
        """Reject an invalid unknown_tags value from TOML."""
        _write_toml(
            tmp_path / "bad_unknown_tags.toml",
            'unknown_tags = "ignore"\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        with pytest.raises(ValueError, match="Invalid unknown_tags"):
            load_profile("bad_unknown_tags", [tmp_path])

    def test_builtin_profile_fallback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Find profile in builtin profiles directory as fallback."""
        builtin_dir = tmp_path / "builtins"
        builtin_dir.mkdir()
        _write_toml(
            builtin_dir / "fallback.toml",
            '[tags.b]\ntemplate = "**{content}**"\n',
        )
        monkeypatch.setattr(
            profiles_mod,
            "_builtin_profiles_path",
            lambda: builtin_dir,
        )
        profile = load_profile("fallback", [])
        assert "b" in profile.tags

    def test_profile_search_order(self, tmp_path: Path) -> None:
        """Search profile_dirs in order, first match wins."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        _write_toml(dir_a / "found.toml", '[tags.x]\ntemplate = "A"\n')
        _write_toml(dir_b / "found.toml", '[tags.x]\ntemplate = "B"\n')
        profile = load_profile("found", [dir_a, dir_b])
        assert profile.tags["x"].template == "A"


class TestResolvedProfile:
    """Test ResolvedProfile construction."""

    def test_frozen(self) -> None:
        """Verify ResolvedProfile is frozen."""
        rp = ResolvedProfile(
            tags=types.MappingProxyType({}),
            self_closing_tags=frozenset(),
            raw_tags=frozenset(),
            unknown_tags="passthrough",
        )
        with pytest.raises(AttributeError):
            rp.unknown_tags = "strip"  # ty: ignore[invalid-assignment]


class TestLayerFieldValidation:
    """Test that unsupported fields in layer files are rejected."""

    def test_exclude_tags_in_layer_raises(self, tmp_path: Path) -> None:
        """Reject exclude_tags in a layer file."""
        _write_toml(
            tmp_path / "bad_layer.toml",
            'exclude_tags = ["b"]\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        _write_toml(
            tmp_path / "parent.toml",
            'layers = ["bad_layer"]\n',
        )
        with pytest.raises(ValueError, match="unsupported top-level keys"):
            load_profile("parent", [tmp_path])

    def test_markdown_preset_in_layer_raises(self, tmp_path: Path) -> None:
        """Reject markdown_preset in a layer file."""
        _write_toml(
            tmp_path / "preset_layer.toml",
            'markdown_preset = "gfm"\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        _write_toml(
            tmp_path / "parent.toml",
            'layers = ["preset_layer"]\n',
        )
        with pytest.raises(ValueError, match="unsupported top-level keys"):
            load_profile("parent", [tmp_path])

    def test_unknown_tags_in_layer_raises(self, tmp_path: Path) -> None:
        """Reject unknown_tags in a layer file."""
        _write_toml(
            tmp_path / "unknown_tags_layer.toml",
            'unknown_tags = "strip"\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        _write_toml(
            tmp_path / "parent.toml",
            'layers = ["unknown_tags_layer"]\n',
        )
        with pytest.raises(ValueError, match="unsupported top-level keys"):
            load_profile("parent", [tmp_path])

    def test_valid_layer_keys_accepted(self, tmp_path: Path) -> None:
        """Accept a layer with only layers and tags keys."""
        _write_toml(
            tmp_path / "inner.toml",
            '[tags.x]\ntemplate = "X"\n',
        )
        _write_toml(
            tmp_path / "valid_layer.toml",
            'layers = ["inner"]\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        _write_toml(
            tmp_path / "parent.toml",
            'layers = ["valid_layer"]\n',
        )
        profile = load_profile("parent", [tmp_path])
        assert "b" in profile.tags
        assert "x" in profile.tags


class TestTomlTypeValidation:
    """Test that TOML values with wrong types are rejected."""

    def test_layers_as_string_raises(self, tmp_path: Path) -> None:
        """Reject layers = 'common' (string instead of list)."""
        _write_toml(
            tmp_path / "bad.toml",
            'layers = "common"\n',
        )
        with pytest.raises(TypeError, match="'layers' must be a list of strings"):
            load_profile("bad", [tmp_path])

    def test_exclude_tags_as_string_raises(self, tmp_path: Path) -> None:
        """Reject exclude_tags = 'b' (string instead of list)."""
        _write_toml(
            tmp_path / "bad.toml",
            'exclude_tags = "b"\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        with pytest.raises(TypeError, match="'exclude_tags' must be a list"):
            load_profile("bad", [tmp_path])

    def test_unknown_tags_as_list_raises(self, tmp_path: Path) -> None:
        """Reject unknown_tags = ['strip'] (list instead of string)."""
        _write_toml(
            tmp_path / "bad.toml",
            'unknown_tags = ["strip"]\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        with pytest.raises(TypeError, match="'unknown_tags' must be a string"):
            load_profile("bad", [tmp_path])

    def test_unknown_tags_as_int_raises(self, tmp_path: Path) -> None:
        """Reject unknown_tags = 42 (integer instead of string)."""
        _write_toml(
            tmp_path / "bad.toml",
            "unknown_tags = 42\n\n[tags.b]\ntemplate = '**{content}**'\n",
        )
        with pytest.raises(TypeError, match="'unknown_tags' must be a string"):
            load_profile("bad", [tmp_path])

    def test_layers_with_non_string_elements_raises(self, tmp_path: Path) -> None:
        """Reject layers = [1, 2] (list of non-strings)."""
        _write_toml(
            tmp_path / "bad.toml",
            "layers = [1, 2]\n",
        )
        with pytest.raises(TypeError, match="'layers' must be a list of strings"):
            load_profile("bad", [tmp_path])


class TestBuiltinProfilesAndPresets:
    """Test loading all built-in profiles and presets."""

    @pytest.mark.parametrize("name", ALL_PROFILES)
    def test_all_profiles_load(self, name: str) -> None:
        """Load built-in profile without error."""
        profile = load_profile(name, [])
        assert len(profile.tags) > 0

    @pytest.mark.parametrize("name", ALL_PRESETS)
    def test_all_presets_load(self, name: str) -> None:
        """Load built-in preset without error."""
        tags = load_preset(name)
        assert len(tags) > 0

    def test_common_profile_has_expected_tags(self) -> None:
        """Verify common profile contains core tag definitions."""
        profile = load_profile("common", [])
        expected = {
            "b",
            "i",
            "u",
            "s",
            "url",
            "img",
            "quote",
            "code",
            "spoiler",
            "color",
            "hr",
        }
        assert expected <= profile.tags.keys()

    def test_gazelle_inherits_common_tags(self) -> None:
        """Verify gazelle profile has both common and gazelle-specific tags."""
        profile = load_profile("gazelle", [])
        common_tags = {"b", "i", "url"}
        gazelle_tags = {"hide", "artist", "tex", "aud"}
        assert common_tags <= profile.tags.keys()
        assert gazelle_tags <= profile.tags.keys()

    def test_gfm_preset_layers_on_commonmark(self) -> None:
        """Verify gfm preset inherits commonmark and overrides strikethrough."""
        roles = load_preset("gfm")
        commonmark_roles = {"bold", "italic", "link", "image"}
        assert commonmark_roles <= roles.keys()
        assert roles["strikethrough"].template == "~~{content}~~"

    def test_reddit_preset_has_spoiler_override(self) -> None:
        """Verify reddit preset overrides spoiler template."""
        tags = load_preset("reddit")
        assert tags["spoiler"].template == ">!{content}!<"

    def test_hr_self_closing_in_common(self) -> None:
        """Verify hr is in self_closing_tags for common profile."""
        profile = load_profile("common", [])
        assert "hr" in profile.self_closing_tags

    def test_common_profile_code_is_raw(self) -> None:
        """Verify common profile marks [code] as raw."""
        profile = load_profile("common", [])
        assert "code" in profile.raw_tags

    def test_red_profile_php_is_raw(self) -> None:
        """Verify red profile marks [php] as raw."""
        profile = load_profile("red", [])
        assert "php" in profile.raw_tags
        assert "code" in profile.raw_tags

    def test_preset_missing_layer_raises_preset_error(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Raise PresetNotFoundError when a preset layer is missing."""
        preset_dir = tmp_path / "presets"
        preset_dir.mkdir()
        _write_toml(
            preset_dir / "broken.toml",
            'layers = ["nonexistent"]\n\n[roles.bold]\ntemplate = "**{content}**"\n',
        )
        monkeypatch.setattr(
            profiles_mod,
            "_builtin_presets_path",
            lambda: preset_dir,
        )
        with pytest.raises(PresetNotFoundError):
            load_preset("broken")

    def test_preset_layer_does_not_fallback_to_profiles(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Ensure preset layers only resolve from presets, not profiles."""
        preset_dir = tmp_path / "presets"
        preset_dir.mkdir()
        _write_toml(
            preset_dir / "leaky.toml",
            'layers = ["common"]\n\n[roles.bold]\ntemplate = "**{content}**"\n',
        )
        monkeypatch.setattr(
            profiles_mod,
            "_builtin_presets_path",
            lambda: preset_dir,
        )
        with pytest.raises(PresetNotFoundError):
            load_preset("leaky")

    def test_unit3d_has_expected_tags(self) -> None:
        """Verify unit3d profile contains UNIT3D-specific tags."""
        profile = load_profile("unit3d", [])
        expected = {
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "youtube",
            "video",
            "table",
            "sub",
            "sup",
            "small",
        }
        assert expected <= profile.tags.keys()

    def test_commonmark_preset_has_callout_tags(self) -> None:
        """Verify commonmark preset defines callout role templates."""
        roles = load_preset("commonmark")
        for name in ("note", "warning", "important"):
            assert name in roles
            assert roles[name].content_prefix == "> "

    def test_github_preset_layers_on_gfm(self) -> None:
        """Verify github preset inherits gfm and overrides callout roles."""
        roles = load_preset("github")
        gfm_roles = {"bold", "italic", "link", "image", "strikethrough"}
        assert gfm_roles <= roles.keys()
        assert roles["strikethrough"].template == "~~{content}~~"
        assert roles["note"].template == "> [!NOTE]\n{content}"
        assert roles["warning"].template == "> [!WARNING]\n{content}"
        assert roles["important"].template == "> [!IMPORTANT]\n{content}"

    def test_red_has_expected_tags(self) -> None:
        """Verify red profile has RED-specific tags and excludes others."""
        profile = load_profile("red", [])
        expected = {"pad", "php", "spoiler"}
        assert expected <= profile.tags.keys()
        excluded = {"aud", "audio", "mp3"}
        assert excluded.isdisjoint(profile.tags.keys())

    def test_ops_has_expected_tags(self) -> None:
        """Verify ops profile has OPS-specific tags and excludes others."""
        profile = load_profile("ops", [])
        expected = {"pl", "box", "collage", "forum", "thread"}
        assert expected <= profile.tags.keys()
        excluded = {"aud", "audio", "mp3"}
        assert excluded.isdisjoint(profile.tags.keys())


class TestObsidianPreset:
    """Test Obsidian Flavored Markdown preset conversions."""

    @pytest.fixture
    def bb(self) -> BBCode:
        """Build a BBCode with the default profile and the obsidian preset."""
        return BBCode(preset="obsidian")

    def test_strikethrough(self) -> None:
        """Convert strikethrough to Obsidian double-tilde syntax."""
        bb = BBCode(preset="obsidian")
        assert bb.convert("[s]text[/s]") == "~~text~~"

    def test_highlight(self) -> None:
        """Convert highlight to Obsidian double-equals syntax."""
        bb = BBCode(preset="obsidian")
        assert bb.convert("[highlight]text[/highlight]") == "==text=="

    def test_spoiler_single_line(self, bb: BBCode) -> None:
        """Convert spoiler to Obsidian callout with single line."""
        assert bb.convert("[spoiler]text[/spoiler]") == "> [!info]- Spoiler\n> text"

    def test_spoiler_multiline(self, bb: BBCode) -> None:
        """Convert spoiler with multiline content to Obsidian callout."""
        result = bb.convert("[spoiler]line1\nline2[/spoiler]")
        assert result == "> [!info]- Spoiler\n> line1\n> line2"

    def test_inherited_bold(self) -> None:
        """Verify bold is inherited from commonmark."""
        bb = BBCode(preset="obsidian")
        assert bb.convert("[b]text[/b]") == "**text**"

    def test_inherited_url(self) -> None:
        """Verify url is inherited from commonmark."""
        bb = BBCode(preset="obsidian")
        result = bb.convert("[url=https://example.com]link[/url]")
        assert result == "[link](https://example.com)"


class TestGitHubPreset:
    """Test GitHub Markdown preset conversions.

    GitHub supports native alert syntax (``> [!NOTE]``, ``> [!WARNING]``,
    etc.) that the github preset uses for callout tags.
    """

    @pytest.fixture
    def bb(self) -> BBCode:
        """Build a BBCode instance with github preset."""
        return BBCode(preset="github")

    def test_note(self, bb: BBCode) -> None:
        """Convert note tag to GitHub alert syntax."""
        assert bb.convert("[note]Hello[/note]") == "> [!NOTE]\n> Hello"

    def test_warning(self, bb: BBCode) -> None:
        """Convert warning tag to GitHub alert syntax."""
        assert bb.convert("[warning]Careful[/warning]") == "> [!WARNING]\n> Careful"

    def test_important(self, bb: BBCode) -> None:
        """Convert important tag to GitHub alert syntax."""
        assert (
            bb.convert("[important]Read this[/important]")
            == "> [!IMPORTANT]\n> Read this"
        )

    def test_alert(self, bb: BBCode) -> None:
        """Convert alert tag to GitHub WARNING alert syntax."""
        assert bb.convert("[alert]Danger[/alert]") == "> [!WARNING]\n> Danger"

    def test_note_multiline(self, bb: BBCode) -> None:
        """Convert multiline note to GitHub alert with prefixed lines."""
        result = bb.convert("[note]line1\nline2[/note]")
        assert result == "> [!NOTE]\n> line1\n> line2"

    def test_inherited_bold(self, bb: BBCode) -> None:
        """Verify bold is inherited from commonmark via gfm."""
        assert bb.convert("[b]text[/b]") == "**text**"

    def test_inherited_strikethrough(self, bb: BBCode) -> None:
        """Verify strikethrough uses gfm double-tilde syntax."""
        assert bb.convert("[s]text[/s]") == "~~text~~"

    def test_inherited_url(self, bb: BBCode) -> None:
        """Verify url is inherited from commonmark."""
        result = bb.convert("[url=https://example.com]link[/url]")
        assert result == "[link](https://example.com)"


class TestCalloutPresetInteraction:
    """Test that callout tags from presets work correctly with profiles."""

    def test_commonmark_note_rendering(self) -> None:
        """Verify commonmark preset renders note with bold label."""
        bb = BBCode(preset="commonmark")
        assert bb.convert("[note]Hello[/note]") == "> **Note:**\n> Hello"

    def test_github_note_rendering(self) -> None:
        """Verify github preset renders note with alert syntax."""
        bb = BBCode(preset="github")
        assert bb.convert("[note]Hello[/note]") == "> [!NOTE]\n> Hello"

    def test_profile_no_longer_overrides_callout(self) -> None:
        """Verify profiles without callout tags use preset rendering."""
        bb = BBCode(profile="vbulletin", preset="github")
        assert bb.convert("[note]Hello[/note]") == "> [!NOTE]\n> Hello"

    def test_vbulletin_commonmark_note(self) -> None:
        """Verify vbulletin with commonmark uses generic callout rendering."""
        bb = BBCode(profile="vbulletin", preset="commonmark")
        assert bb.convert("[note]Hello[/note]") == "> **Note:**\n> Hello"

    def test_blockquote_followed_by_inline_gets_blank_line(self) -> None:
        """Verify blank line inserted after blockquote before inline content."""
        bb = BBCode(profile="red", preset="github")
        result = bb.convert(
            "[important]This endpoint is restricted[/important]\n[b]URL:[/b]"
        )
        assert result == "> [!IMPORTANT]\n> This endpoint is restricted\n\n**URL:**"


class TestRoleTagParsing:
    """Test parsing role-mode ``[tags.x]`` tables in profiles."""

    def test_role_tag(self) -> None:
        """Parse a tag that names a role."""
        assert _parse_tag_def("s", {"role": "strikethrough"}) == TagDef(
            role="strikethrough"
        )

    def test_role_tag_keeps_parsing_flags(self) -> None:
        """Keep ``raw`` and ``self_closing`` on a role tag."""
        tag_def = _parse_tag_def("code", {"role": "code", "raw": True})
        assert tag_def == TagDef(role="code", raw=True)
        tag_def = _parse_tag_def("hr", {"role": "hr", "self_closing": True})
        assert tag_def == TagDef(role="hr", self_closing=True)

    def test_role_and_template_raises(self) -> None:
        """Reject a tag with both ``role`` and ``template``."""
        with pytest.raises(
            ValueError,
            match=r"Tag 's' sets role 'strikethrough' and also \['template'\]; "
            r".*remove \['template'\] or remove 'role'",
        ):
            _parse_tag_def("s", {"role": "strikethrough", "template": "x"})

    def test_role_and_regex_raises(self) -> None:
        """Reject a tag with both ``role`` and regex fields."""
        with pytest.raises(ValueError, match=r"\['pattern', 'replace'\]"):
            _parse_tag_def("s", {"role": "x", "pattern": "a", "replace": "b"})

    def test_role_must_be_string(self) -> None:
        """Reject a non-string ``role``."""
        with pytest.raises(TypeError, match="'role' must be a string"):
            _parse_tag_def("s", {"role": 1})

    def test_role_tag_in_profile_file(self, tmp_path: Path) -> None:
        """Load a role tag from a profile file unbound."""
        _write_toml(tmp_path / "r.toml", '[tags.strike]\nrole = "strikethrough"\n')
        profile = load_profile("r", [tmp_path])
        assert profile.tags["strike"] == TagDef(role="strikethrough")

    def test_profile_layer_rejects_roles_table(self, tmp_path: Path) -> None:
        """Reject a ``[roles]`` table in a profile layer."""
        _write_toml(tmp_path / "base.toml", '[roles.bold]\ntemplate = "x"\n')
        _write_toml(tmp_path / "top.toml", 'layers = ["base"]\n')
        with pytest.raises(ValueError, match=r"Layer 'base'.*\['roles'\]"):
            load_profile("top", [tmp_path])


class TestPresetRoles:
    """Test loading ``[roles.x]`` tables from presets."""

    @pytest.fixture
    def preset_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Point the built-in presets path at an empty temporary directory."""
        monkeypatch.setattr(profiles_mod, "_builtin_presets_path", lambda: tmp_path)
        return tmp_path

    def test_roles_keyed_by_role_name(self, preset_dir: Path) -> None:
        """Return role definitions keyed by role name."""
        _write_toml(preset_dir / "p.toml", '[roles.bold]\ntemplate = "B{content}"\n')
        assert load_preset("p") == {"bold": TagDef(template="B{content}")}

    def test_preset_layers_merge_roles(self, preset_dir: Path) -> None:
        """Let a preset's own roles override its layers' roles."""
        _write_toml(
            preset_dir / "base.toml",
            '[roles.bold]\ntemplate = "base"\n\n[roles.italic]\ntemplate = "i"\n',
        )
        _write_toml(
            preset_dir / "top.toml",
            'layers = ["base"]\n\n[roles.bold]\ntemplate = "top"\n',
        )
        roles = load_preset("top")
        assert roles["bold"].template == "top"
        assert roles["italic"].template == "i"

    def test_role_definition_keeps_self_closing(self, preset_dir: Path) -> None:
        """Allow ``self_closing`` on a role that takes no content."""
        _write_toml(
            preset_dir / "p.toml",
            '[roles.hr]\ntemplate = "---"\nself_closing = true\n',
        )
        assert load_preset("p")["hr"].self_closing

    def test_preset_rejects_tags_table(self, preset_dir: Path) -> None:
        """Reject the old ``[tags]`` shape in a preset."""
        _write_toml(preset_dir / "old.toml", '[tags.b]\ntemplate = "x"\n')
        with pytest.raises(
            ValueError, match=r"Preset 'old' contains unsupported top-level keys"
        ):
            load_preset("old")

    def test_preset_layer_rejects_tags_table(self, preset_dir: Path) -> None:
        """Reject a ``[tags]`` table in a preset layer."""
        _write_toml(preset_dir / "base.toml", '[tags.b]\ntemplate = "x"\n')
        _write_toml(preset_dir / "top.toml", 'layers = ["base"]\n')
        with pytest.raises(ValueError, match=r"Preset 'base'.*\['tags'\]"):
            load_preset("top")

    @pytest.mark.parametrize(
        "body",
        [
            'role = "bold"\ntemplate = "x"\n',
            'template = "x"\nraw = true\n',
            'pattern = "a"\nreplace = "b"\n',
        ],
    )
    def test_role_definition_rejects_parsing_fields(
        self, preset_dir: Path, body: str
    ) -> None:
        """Reject ``role``, ``raw`` and regex fields on a preset role."""
        _write_toml(preset_dir / "p.toml", f"[roles.bold]\n{body}")
        with pytest.raises(ValueError, match="presets only render roles"):
            load_preset("p")

    def test_role_definition_needs_template(self, preset_dir: Path) -> None:
        """Reject a role with no template."""
        _write_toml(preset_dir / "p.toml", "[roles.bold]\ndistribute = true\n")
        with pytest.raises(ValueError, match="Role 'bold' has no template fields"):
            load_preset("p")

    def test_self_closing_role_definition_needs_template(
        self, preset_dir: Path
    ) -> None:
        """Reject a self-closing role with no template."""
        _write_toml(preset_dir / "p.toml", "[roles.hr]\nself_closing = true\n")
        with pytest.raises(ValueError, match="Role 'hr' has no template fields"):
            load_preset("p")


_ROLE_VOCABULARY = frozenset(
    {
        "bold",
        "italic",
        "underline",
        "strikethrough",
        "superscript",
        "subscript",
        "highlight",
        "link",
        "email",
        "image",
        "quote",
        "code",
        "preformatted",
        "spoiler",
        "hr",
        "note",
        "tip",
        "important",
        "warning",
        "caution",
        "table",
        "table_row",
        "table_header",
        "table_cell",
    }
)
_STANDARD_TAGS = frozenset(
    {
        "b",
        "i",
        "u",
        "s",
        "sup",
        "sub",
        "highlight",
        "url",
        "email",
        "img",
        "quote",
        "code",
        "pre",
        "spoiler",
        "hr",
        "note",
        "important",
        "warning",
        "alert",
        "table",
        "tr",
        "th",
        "td",
    }
)


class TestBuiltinRoleInvariants:
    """Keep built-in profiles and presets consistent under the roles design."""

    @pytest.mark.parametrize("name", ALL_PRESETS)
    def test_preset_defines_full_vocabulary(self, name: str) -> None:
        """Define exactly the built-in role vocabulary in every preset."""
        assert load_preset(name).keys() == _ROLE_VOCABULARY

    @pytest.mark.parametrize("name", ALL_PROFILES)
    def test_profile_roles_are_in_vocabulary(self, name: str) -> None:
        """Use only built-in roles, so every preset can render the profile."""
        roles = {
            d.role for d in load_profile(name, []).tags.values() if d.role is not None
        }
        assert roles <= _ROLE_VOCABULARY

    @pytest.mark.parametrize("name", ALL_PROFILES)
    def test_standard_tags_are_role_mapped(self, name: str) -> None:
        """Map every standard tag a profile defines to a role, not a template."""
        tags = load_profile(name, []).tags
        templated = sorted(
            tag for tag in _STANDARD_TAGS & tags.keys() if tags[tag].role is None
        )
        assert templated == []


class TestPresetSyntax:
    """Test the flavor extensions that presets declare in ``syntax``."""

    @pytest.mark.parametrize(
        ("preset", "expected"),
        [
            ("commonmark", set()),
            ("gfm", {"strikethrough", "tables"}),
            ("github", {"strikethrough", "tables", "math"}),
        ],
    )
    def test_syntax_is_unioned_through_layers(
        self, preset: str, expected: set[str]
    ) -> None:
        """Add each layer's extensions to the preset's own."""
        assert resolve_preset(preset).syntax == expected

    @pytest.mark.parametrize("name", ALL_PRESETS)
    def test_builtin_syntax_is_known(self, name: str) -> None:
        """Name only extensions that the escaper has a rule for."""
        assert resolve_preset(name).syntax <= SYNTAX_EXTENSIONS

    def test_unknown_syntax_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject a ``syntax`` name that no escaping rule handles."""
        _write_toml(
            tmp_path / "odd.toml",
            'syntax = ["emoji"]\n\n[roles.bold]\ntemplate = "**{content}**"\n',
        )
        monkeypatch.setattr(profiles_mod, "_builtin_presets_path", lambda: tmp_path)
        with pytest.raises(ValueError, match=r"unknown syntax \['emoji'\]"):
            resolve_preset("odd")

    def test_layer_cycle_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject presets whose layers lead back to themselves."""
        _write_toml(tmp_path / "a.toml", 'layers = ["b"]\n')
        _write_toml(tmp_path / "b.toml", 'layers = ["a"]\n')
        monkeypatch.setattr(profiles_mod, "_builtin_presets_path", lambda: tmp_path)
        with pytest.raises(CircularLayerError) as info:
            resolve_preset("a")
        assert (info.value.layer, info.value.chain) == ("b", ("b", "a"))

    def test_missing_preset_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Raise ``PresetNotFoundError`` for a layer that does not exist."""
        _write_toml(tmp_path / "a.toml", 'layers = ["gone"]\n')
        monkeypatch.setattr(profiles_mod, "_builtin_presets_path", lambda: tmp_path)
        with pytest.raises(PresetNotFoundError):
            resolve_preset("a")


class TestBuiltinLoadedOnce:
    """Parse each built-in profile and preset once and share the result."""

    def test_profile_is_shared(self) -> None:
        """Return the same immutable profile for every built-in load."""
        assert load_profile("phpbb", []) is load_profile("phpbb", [])

    def test_user_directory_shadows_a_cached_profile(self, tmp_path: Path) -> None:
        """Read a profile directory even after the built-in of that name is cached."""
        load_profile("phpbb", [])
        _write_toml(tmp_path / "phpbb.toml", '[tags.x]\ntemplate = "X{content}"\n')
        assert load_profile("phpbb", [tmp_path]).tags.keys() == {"x"}

    def test_preset_roles_are_a_fresh_dict(self) -> None:
        """Give each caller its own dict, so a change never reaches the next."""
        first = load_preset("gfm")
        first.clear()
        assert load_preset("gfm").keys() == _ROLE_VOCABULARY

    def test_preset_roles_are_shared(self) -> None:
        """Share each role definition between loads, so a preset is parsed once."""
        assert load_preset("gfm")["bold"] is load_preset("gfm")["bold"]


_LITERAL_PREFIX_RE = re.compile(r"(?:\\[^\w\s]|[\w=/:#])*")
_CLOSING_TAG_RE = re.compile(r"\\\[/(\w+)\\\]")
_SHAPES: dict[str, Callable[[str, str, int], str]] = {
    "prefix-repeated": lambda p, _c, n: p * (n // len(p)),
    "prefix-and-x-repeated": lambda p, _c, n: (p + "x") * (n // (len(p) + 1)),
    "opener-repeated": lambda p, _c, n: (p + "x]") * (n // (len(p) + 2)),
    "opener-and-text-repeated": lambda p, _c, n: (p + "x]a") * (n // (len(p) + 3)),
    "prefix-then-spaces": lambda p, _c, n: p + " " * n,
    "prefix-then-newlines": lambda p, _c, n: p + "\n" * n,
    "prefix-then-text": lambda p, _c, n: p + "x" * n,
    "prefix-url-then-text": lambda p, _c, n: p + "http://" + "x" * n,
    "prefix-url-then-spaces": lambda p, _c, n: p + "http://x" + " " * n,
    "prefix-text-spaces-text": lambda p, _c, n: p + "a" + " " * n + "x",
    "prefix-text-newlines-text": lambda p, _c, n: p + "a" + "\n" * n + "x",
    "prefix-and-spaces-repeated": lambda p, _c, n: (
        (p + " " * 32) * (n // (len(p) + 32))
    ),
    "brackets": lambda _p, _c, n: "[" * n,
    "equals": lambda _p, _c, n: "=" * n,
    "equals-pairs": lambda _p, _c, n: "==x" * (n // 3),
    "item-then-spaces": lambda _p, _c, n: "[*]" + " " * n,
    "items-and-spaces-repeated": lambda _p, _c, n: ("[*]" + " " * 16) * (n // 19),
    "prefixes-then-closing": lambda p, c, n: p * (n // len(p)) + c,
    "closed-repeated": lambda p, c, n: (p + "x" + c) * (n // (len(p) + len(c) + 1)),
}
"""Inputs that make a backtracking pattern scan again from many starts.

Each builds about ``n`` characters from the pattern's literal prefix and
closing tag: unclosed openers, openers completed with ``x]`` as an
attribute opener such as ``[youtube=x]`` is, long runs of whitespace or
text after one, and the runs of ``[``, ``=`` and ``[*]`` that the built-in
patterns start with.
"""
_SMALL_INPUT = 4000
_LARGE_INPUT = 16000


def _builtin_patterns() -> dict[str, str]:
    """Map each distinct pattern of the built-in profiles to where it first appears."""
    found: dict[str, str] = {}
    for name in ALL_PROFILES:
        for tag, tag_def in load_profile(name, []).tags.items():
            for field in ("pattern", "sub_pattern"):
                pattern = getattr(tag_def, field)
                if pattern is not None:
                    found.setdefault(pattern, f"{name}.{tag}.{field}")
    return found


def _literal_prefix(pattern: str) -> str:
    """Return the text a pattern's match starts with, or ``==`` if it has none.

    The prefix pattern matches the empty string, so its first match is at
    the start of every pattern.
    """
    literal = next(_LITERAL_PREFIX_RE.finditer(pattern)).group()
    return re.sub(r"\\(.)", r"\1", literal) or "=="


def _closing_tag(pattern: str) -> str:
    """Return the first closing tag that a pattern names, or ``""``."""
    m = _CLOSING_TAG_RE.search(pattern)
    return f"[/{m.group(1)}]" if m else ""


_BUILTIN_PATTERNS = _builtin_patterns()


class TestBuiltinPatternsScaleLinearly:
    """Test that every built-in regex pattern takes time linear in its input."""

    @pytest.mark.parametrize(
        ("pattern", "shape"),
        [
            pytest.param(pattern, shape, id=f"{where}-{shape}")
            for pattern, where in _BUILTIN_PATTERNS.items()
            for shape in _SHAPES
        ],
    )
    def test_pattern_scales_linearly(self, pattern: str, shape: str) -> None:
        """Take about four times as long on four times the input, not sixteen."""
        tags = {"t": TagDef(pattern=pattern, replace="")}
        prefix, closing = _literal_prefix(pattern), _closing_tag(pattern) or "[/x]"
        assert_scales_linearly(
            lambda n: _SHAPES[shape](prefix, closing, n),
            lambda text: apply_regex_tags(text, tags),
            small=_SMALL_INPUT,
            large=_LARGE_INPUT,
        )
