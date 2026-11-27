"""Test profile loading, merging, and resolution."""

from __future__ import annotations

import types
from typing import TYPE_CHECKING

import pytest

import bbcodex.profiles as profiles_mod
from bbcodex import BBCode
from bbcodex.exceptions import (
    CircularLayerError,
    PresetNotFoundError,
    ProfileNotFoundError,
)
from bbcodex.profiles import (
    _parse_tag_def,
    load_preset,
    load_profile,
    resolve_profile,
    ResolvedProfile,
)
from bbcodex.transform import TagDef

if TYPE_CHECKING:
    from pathlib import Path


def _write_toml(path: Path, content: str) -> Path:
    """Write a TOML string to a file and return the path."""
    path.write_text(content, encoding="utf-8")
    return path


# --- Single profile (no layers) ---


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

    def test_markdown_preset_only(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Load a profile that only specifies a markdown preset."""
        preset_dir = tmp_path / "presets"
        preset_dir.mkdir()
        _write_toml(
            preset_dir / "mypreset.toml",
            '[tags.b]\ntemplate = "**{content}**"\n\n'
            '[tags.i]\ntemplate = "*{content}*"\n',
        )

        _write_toml(
            tmp_path / "preset_only.toml",
            'markdown_preset = "mypreset"\n',
        )

        monkeypatch.setattr(
            profiles_mod,
            "_builtin_presets_path",
            lambda: preset_dir,
        )
        profile = load_profile("preset_only", [tmp_path])
        assert "b" in profile.tags
        assert profile.tags["b"].template == "**{content}**"
        assert "i" in profile.tags
        assert profile.tags["i"].template == "*{content}*"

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


# --- Layer merging ---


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


# --- Preset + layers + inline ---


class TestPresetLayersInline:
    """Test full resolution order: preset -> layers -> inline."""

    def test_inline_overrides_layer_overrides_preset(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify inline wins over layer wins over preset."""
        preset_dir = tmp_path / "presets"
        preset_dir.mkdir()
        _write_toml(
            preset_dir / "test_preset.toml",
            '[tags.b]\ntemplate = "preset_b"\n\n[tags.i]\ntemplate = "preset_i"\n',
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
        assert profile.tags["i"].template == "preset_i"

    def test_preset_tag_preserved_through_layers(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify preset tags not overridden are preserved."""
        preset_dir = tmp_path / "presets"
        preset_dir.mkdir()
        _write_toml(
            preset_dir / "keep.toml",
            '[tags.b]\ntemplate = "preset_b"\n\n[tags.u]\ntemplate = "preset_u"\n',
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
        assert profile.tags["u"].template == "preset_u"


# --- exclude_tags ---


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


# --- Recursive layers ---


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


# --- Cycle detection ---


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


# --- _parse_tag_def validation ---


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

    def test_self_closing_only(self) -> None:
        """Accept a self-closing tag with no template or regex fields."""
        result = _parse_tag_def("hr", {"self_closing": True})
        assert result.self_closing is True

    def test_template_with_attr_variants(self) -> None:
        """Parse template_no_attr and template_with_attr fields."""
        result = _parse_tag_def(
            "url",
            {
                "template_no_attr": "[{content}]({content})",
                "template_with_attr": "[{content}]({attr})",
            },
        )
        assert result.template_no_attr == "[{content}]({content})"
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


# --- self_closing_tags collection ---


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


# --- Error cases ---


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
            tmp_path / "bad_strat.toml",
            'unknown_tags = "ignore"\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        with pytest.raises(ValueError, match="Invalid unknown_tags"):
            load_profile("bad_strat", [tmp_path])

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


# --- ResolvedProfile dataclass ---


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


# --- Layer field validation ---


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
            tmp_path / "strat_layer.toml",
            'unknown_tags = "strip"\n\n[tags.b]\ntemplate = "**{content}**"\n',
        )
        _write_toml(
            tmp_path / "parent.toml",
            'layers = ["strat_layer"]\n',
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


# --- TOML type validation ---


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


# --- Built-in profiles and presets ---


_ALL_PROFILES = [
    "common",
    "bbcode_org",
    "phpbb",
    "xenforo",
    "vbulletin",
    "gazelle",
    "ggn",
    "unit3d",
    "red",
    "ops",
]
_ALL_PRESETS = ["commonmark", "gfm", "github", "reddit", "obsidian"]


class TestBuiltinProfilesAndPresets:
    """Test loading all built-in profiles and presets."""

    @pytest.mark.parametrize("name", _ALL_PROFILES)
    def test_all_profiles_load(self, name: str) -> None:
        """Load built-in profile without error."""
        profile = load_profile(name, [])
        assert len(profile.tags) > 0

    @pytest.mark.parametrize("name", _ALL_PRESETS)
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
        tags = load_preset("gfm")
        commonmark_tags = {"b", "i", "url", "img"}
        assert commonmark_tags <= tags.keys()
        assert tags["s"].template == "~~{content}~~"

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
            'layers = ["nonexistent"]\n\n[tags.b]\ntemplate = "**{content}**"\n',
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
            'layers = ["common"]\n\n[tags.b]\ntemplate = "**{content}**"\n',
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
        """Verify commonmark preset defines callout tag templates."""
        tags = load_preset("commonmark")
        for name in ("note", "warning", "important", "alert"):
            assert name in tags
            assert tags[name].content_prefix == "> "

    def test_github_preset_layers_on_gfm(self) -> None:
        """Verify github preset inherits gfm and overrides callout tags."""
        tags = load_preset("github")
        gfm_tags = {"b", "i", "url", "img", "s"}
        assert gfm_tags <= tags.keys()
        assert tags["s"].template == "~~{content}~~"
        assert tags["note"].template == "> [!NOTE]\n{content}"
        assert tags["warning"].template == "> [!WARNING]\n{content}"
        assert tags["important"].template == "> [!IMPORTANT]\n{content}"
        assert tags["alert"].template == "> [!WARNING]\n{content}"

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


# --- Obsidian preset ---


class TestObsidianPreset:
    """Test Obsidian Flavored Markdown preset conversions.

    The common profile defines templates for spoiler that override preset
    values (profile wins in merge order). Spoiler tests use a minimal
    profile so the obsidian preset's callout template shines through.
    """

    @pytest.fixture
    def bb(self, tmp_path: Path) -> BBCode:
        """Build a BBCode with minimal profile so obsidian preset shines through.

        The common profile defines a spoiler template that overrides the
        preset value. Using a minimal profile ensures only preset templates
        apply for spoiler tests.
        """
        profile_file = tmp_path / "minimal.toml"
        profile_file.write_text(
            '[tags.b]\ntemplate = "**{content}**"\n', encoding="utf-8"
        )
        return BBCode(profile="minimal", preset="obsidian", profile_dirs=[tmp_path])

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


# --- GitHub preset ---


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
