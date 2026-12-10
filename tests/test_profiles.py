"""Test profile loading, merging, and resolution."""

from __future__ import annotations

import copy
import dataclasses
import re
import tomllib
import types
from typing import TYPE_CHECKING

import pytest

import bbcodex.profiles as profiles_mod
from bbcodex import BBCode
from bbcodex.escape import SYNTAX_EXTENSIONS
from bbcodex.exceptions import (
    CircularLayerError,
    InvalidNameError,
    PresetNotFoundError,
    ProfileNotFoundError,
)
from bbcodex.profiles import (
    _parse_role_def,
    _parse_tag_def,
    load_preset,
    load_profile,
    Preset,
    PresetDef,
    Profile,
    ProfileDef,
    resolve_preset,
    resolve_profile,
    ResolvedProfile,
)
from bbcodex.transform import apply_regex_tags, item_rules, TagDef
from tests.conftest import (
    ALL_PRESETS,
    ALL_PROFILES,
    assert_scales_linearly,
    SITE_PROFILE,
    SITE_TOML,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from enum import StrEnum
    from pathlib import Path
    from typing import Any


def _write_toml(path: Path, content: str) -> Path:
    """Write a TOML string to a file and return the path."""
    path.write_text(content, encoding="utf-8")
    return path


def _write_files(directory: Path, files: dict[str, str]) -> None:
    """Write each TOML body to ``<name>.toml`` in ``directory``."""
    for name, content in files.items():
        _write_toml(directory / f"{name}.toml", content)


_B_TOML = '[tags.b]\ntemplate = "**{content}**"\n'


class TestSingleProfile:
    """Test profiles without layers."""

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param(f'unknown_tags = "strip"\n\n{_B_TOML}', "strip", id="strip"),
            pytest.param(_B_TOML, "passthrough", id="default"),
        ],
    )
    def test_unknown_tags(self, tmp_path: Path, content: str, expected: str) -> None:
        """Read ``unknown_tags``, and default it to ``passthrough``."""
        _write_toml(tmp_path / "top.toml", content)
        assert load_profile("top", [tmp_path]).unknown_tags == expected

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param(f"html_entities = true\n\n{_B_TOML}", True, id="on"),
            pytest.param(_B_TOML, False, id="default"),
        ],
    )
    def test_html_entities(
        self, tmp_path: Path, content: str, *, expected: bool
    ) -> None:
        """Read ``html_entities``, and default it to ``false``."""
        _write_toml(tmp_path / "top.toml", content)
        assert load_profile("top", [tmp_path]).html_entities is expected

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                {"base": "html_entities = true\n", "top": 'layers = ["base"]\n'},
                True,
                id="from-a-layer",
            ),
            pytest.param(
                {
                    "inner": "html_entities = true\n",
                    "base": 'layers = ["inner"]\n',
                    "top": 'layers = ["base"]\n',
                },
                True,
                id="from-a-layer-of-a-layer",
            ),
            pytest.param(
                {
                    "inner": "html_entities = true\n",
                    "base": 'layers = ["inner"]\nhtml_entities = false\n',
                    "top": 'layers = ["base"]\n',
                },
                False,
                id="layer-over-its-own-layer",
            ),
            pytest.param(
                {
                    "base": "html_entities = true\n",
                    "top": 'layers = ["base"]\nhtml_entities = false\n',
                },
                False,
                id="profile-over-its-layer",
            ),
            pytest.param(
                {
                    "first": "html_entities = true\n",
                    "second": "html_entities = false\n",
                    "top": 'layers = ["first", "second"]\n',
                },
                False,
                id="later-layer-wins",
            ),
            pytest.param({"top": 'layers = ["gazelle"]\n'}, True, id="from-gazelle"),
            pytest.param(
                {"top": 'layers = ["gazelle"]\nhtml_entities = false\n'},
                False,
                id="profile-over-gazelle",
            ),
        ],
    )
    def test_html_entities_through_layers(
        self, tmp_path: Path, files: dict[str, str], *, expected: bool
    ) -> None:
        """Take ``html_entities`` from the profile, else from its layers."""
        for name, content in files.items():
            _write_toml(tmp_path / f"{name}.toml", content)
        assert load_profile("top", [tmp_path]).html_entities is expected

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param({"top": _B_TOML}, None, id="default"),
            pytest.param({"top": 'stored_form = "phpbb"\n'}, "phpbb", id="own"),
            pytest.param({"top": 'layers = ["phpbb"]\n'}, "phpbb", id="from-phpbb"),
            pytest.param(
                {"base": 'stored_form = "phpbb"\n', "top": 'layers = ["base"]\n'},
                "phpbb",
                id="from-a-layer",
            ),
        ],
    )
    def test_stored_form(
        self, tmp_path: Path, files: dict[str, str], expected: str | None
    ) -> None:
        """Read ``stored_form`` from the profile or its layers, else ``None``."""
        _write_files(tmp_path, files)
        assert load_profile("top", [tmp_path]).stored_form == expected

    def test_entities_stay_as_written_over_gazelle(self, tmp_path: Path) -> None:
        """Keep an entity as written in a profile that turns decoding off."""
        _write_toml(
            tmp_path / "top.toml", 'layers = ["gazelle"]\nhtml_entities = false\n'
        )
        bb = BBCode(profile="top", profile_dirs=[tmp_path])
        assert bb.convert("It&#39;s") == "It&amp;#39;s"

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

    def test_resolved_profile_immutable(self, tmp_path: Path) -> None:
        """Verify ResolvedProfile uses immutable types."""
        _write_toml(tmp_path / "immut.toml", _B_TOML)
        profile = load_profile("immut", [tmp_path])
        assert isinstance(profile.tags, types.MappingProxyType)

    def test_self_closing_flag_is_read(self, tmp_path: Path) -> None:
        """Read ``self_closing = true`` into the tag, and leave other tags unset."""
        _write_toml(
            tmp_path / "sc.toml", f"[tags.hr]\nself_closing = true\n\n{_B_TOML}"
        )
        assert dict(load_profile("sc", [tmp_path]).tags) == {
            "hr": TagDef(self_closing=True),
            "b": TagDef(template="**{content}**"),
        }


class TestLayerResolution:
    """Test how layers, a profile's own tags and ``exclude_tags`` combine."""

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                {"top": f'{_B_TOML}\n[tags.i]\ntemplate = "*{{content}}*"\n'},
                {"b": "**{content}**", "i": "*{content}*"},
                id="own-tags",
            ),
            pytest.param(
                {
                    "base": f'{_B_TOML}\n[tags.i]\ntemplate = "*{{content}}*"\n',
                    "override": '[tags.b]\ntemplate = "__override__"\n',
                    "top": 'layers = ["base", "override"]\n',
                },
                {"b": "__override__", "i": "*{content}*"},
                id="later-layer-wins",
            ),
            pytest.param(
                {
                    "l1": '[tags.a]\ntemplate = "L1a"\n',
                    "l2": '[tags.a]\ntemplate = "L2a"\n\n[tags.b]\ntemplate = "L2b"\n',
                    "l3": '[tags.b]\ntemplate = "L3b"\n\n[tags.c]\ntemplate = "L3c"\n',
                    "top": 'layers = ["l1", "l2", "l3"]\n',
                },
                {"a": "L2a", "b": "L3b", "c": "L3c"},
                id="three-layers-in-order",
            ),
            pytest.param(
                {
                    "first": '[tags.x]\ntemplate = "X"\n',
                    "second": '[tags.y]\ntemplate = "Y"\n',
                    "top": 'layers = ["first", "second"]\n',
                },
                {"x": "X", "y": "Y"},
                id="layers-add-tags",
            ),
            pytest.param(
                {
                    "inner": '[tags.x]\ntemplate = "X"\n',
                    "outer": 'layers = ["inner"]\n\n[tags.y]\ntemplate = "Y"\n',
                    "top": 'layers = ["outer"]\n',
                },
                {"x": "X", "y": "Y"},
                id="layer-of-a-layer",
            ),
            pytest.param(
                {
                    "a": '[tags.t]\ntemplate = "A"\n',
                    "b": 'layers = ["a"]\n\n[tags.t]\ntemplate = "B"\n',
                    "c": 'layers = ["b"]\n\n[tags.t]\ntemplate = "C"\n',
                    "top": 'layers = ["c"]\n',
                },
                {"t": "C"},
                id="outermost-layer-wins",
            ),
            pytest.param(
                {
                    "top": 'exclude_tags = ["size", "color"]\n\n'
                    f'{_B_TOML}\n[tags.size]\ntemplate = "{{content}}"\n\n'
                    '[tags.color]\ntemplate = "{content}"\n'
                },
                {"b": "**{content}**"},
                id="exclude",
            ),
            pytest.param(
                {"top": f'exclude_tags = ["nonexistent"]\n\n{_B_TOML}'},
                {"b": "**{content}**"},
                id="exclude-missing-tag",
            ),
            pytest.param(
                {
                    "base": f'[tags.aud]\ntemplate = "audio"\n\n{_B_TOML}',
                    "top": 'layers = ["base"]\nexclude_tags = ["aud"]\n',
                },
                {"b": "**{content}**"},
                id="exclude-a-layer-tag",
            ),
            pytest.param(
                {
                    "base": f'exclude_tags = ["b"]\n\n{_B_TOML}',
                    "top": 'layers = ["base"]\n',
                },
                {},
                id="a-layer-excludes-its-own-tag",
            ),
            pytest.param(
                {
                    "inner": f'[tags.aud]\ntemplate = "audio"\n\n{_B_TOML}',
                    "outer": 'layers = ["inner"]\nexclude_tags = ["aud"]\n',
                    "top": 'layers = ["outer"]\n',
                },
                {"b": "**{content}**"},
                id="a-layer-excludes-a-tag-of-its-layer",
            ),
            pytest.param(
                {
                    "inner": '[tags.aud]\ntemplate = "audio"\n',
                    "outer": 'layers = ["inner"]\nexclude_tags = ["aud"]\n',
                    "top": 'layers = ["outer"]\n\n[tags.aud]\ntemplate = "mine"\n',
                },
                {"aud": "mine"},
                id="the-profile-defines-an-excluded-tag-again",
            ),
            pytest.param(
                {
                    "first": 'exclude_tags = ["t"]\n\n[tags.t]\ntemplate = "A"\n',
                    "second": '[tags.t]\ntemplate = "B"\n',
                    "top": 'layers = ["first", "second"]\n',
                },
                {"t": "B"},
                id="a-later-layer-defines-an-excluded-tag-again",
            ),
            pytest.param(
                {
                    "first": '[tags.t]\ntemplate = "A"\n',
                    "second": 'exclude_tags = ["t"]\n',
                    "top": 'layers = ["first", "second"]\n',
                },
                {},
                id="a-later-layer-excludes-an-earlier-layer-tag",
            ),
            pytest.param(
                {
                    "first": '[tags.t]\ntemplate = "A"\n',
                    "dropper": 'exclude_tags = ["t"]\n',
                    "wrapper": 'layers = ["dropper"]\n',
                    "top": 'layers = ["first", "wrapper"]\n',
                },
                {},
                id="a-nested-layer-excludes-an-earlier-sibling-tag",
            ),
            pytest.param(
                {
                    "dropper": 'exclude_tags = ["t"]\n',
                    "wrapper": 'layers = ["dropper"]\n\n[tags.t]\ntemplate = "W"\n',
                    "top": 'layers = ["wrapper"]\n',
                },
                {"t": "W"},
                id="a-layer-defines-a-tag-its-own-layer-excludes",
            ),
            pytest.param(
                {
                    "first": '[tags.t]\ntemplate = "A"\n',
                    "dropper": 'exclude_tags = ["t"]\n',
                    "wrapper": 'layers = ["dropper"]\n',
                    "last": '[tags.t]\ntemplate = "L"\n',
                    "top": 'layers = ["first", "wrapper", "last"]\n',
                },
                {"t": "L"},
                id="a-later-sibling-defines-the-tag-again",
            ),
        ],
    )
    def test_resolves(
        self, tmp_path: Path, files: dict[str, str], expected: dict[str, str]
    ) -> None:
        """Merge the layers in order, then the profile's own tags, then exclude."""
        _write_files(tmp_path, files)
        tags = load_profile("top", [tmp_path]).tags
        assert {name: tag.template for name, tag in tags.items()} == expected

    @pytest.mark.parametrize(
        ("files", "layer", "chain"),
        [
            pytest.param(
                {
                    "cyc_a": 'layers = ["cyc_b"]\n',
                    "cyc_b": 'layers = ["cyc_a"]\n',
                    "top": 'layers = ["cyc_a"]\n',
                },
                "cyc_a",
                ("cyc_a", "cyc_b"),
                id="mutual",
            ),
            pytest.param({"top": 'layers = ["top"]\n'}, "top", ("top",), id="self"),
            pytest.param(
                {
                    "ca": 'layers = ["cb"]\n',
                    "cb": 'layers = ["cc"]\n',
                    "cc": 'layers = ["ca"]\n',
                    "top": 'layers = ["ca"]\n',
                },
                "ca",
                ("ca", "cb", "cc"),
                id="three-in-resolution-order",
            ),
        ],
    )
    def test_cycle_raises(
        self,
        tmp_path: Path,
        files: dict[str, str],
        layer: str,
        chain: tuple[str, ...],
    ) -> None:
        """Name the layer that closes the cycle and the chain that led to it."""
        _write_files(tmp_path, files)
        with pytest.raises(CircularLayerError) as info:
            load_profile("top", [tmp_path])
        assert (info.value.layer, info.value.chain) == (layer, chain)


class TestInvalidProfile:
    """Test that a profile or layer with a bad value or key is rejected."""

    @pytest.mark.parametrize(
        ("files", "error", "match"),
        [
            pytest.param(
                {"top": 'layers = "common"\n'},
                TypeError,
                "'layers' must be a list of strings",
                id="layers-string",
            ),
            pytest.param(
                {"top": "layers = [1, 2]\n"},
                TypeError,
                "'layers' must be a list of strings",
                id="layers-non-strings",
            ),
            pytest.param(
                {"top": f'exclude_tags = "b"\n\n{_B_TOML}'},
                TypeError,
                "'exclude_tags' must be a list",
                id="exclude-tags-string",
            ),
            pytest.param(
                {"top": f'unknown_tags = ["strip"]\n\n{_B_TOML}'},
                TypeError,
                "'unknown_tags' must be a string",
                id="unknown-tags-list",
            ),
            pytest.param(
                {"top": f"unknown_tags = 42\n\n{_B_TOML}"},
                TypeError,
                "'unknown_tags' must be a string",
                id="unknown-tags-int",
            ),
            pytest.param(
                {"top": f'unknown_tags = "ignore"\n\n{_B_TOML}'},
                ValueError,
                "Invalid unknown_tags",
                id="unknown-tags-invalid",
            ),
            pytest.param(
                {"top": "markdown_preset = 3\n"},
                TypeError,
                "'markdown_preset' must be a string",
                id="markdown-preset-int",
            ),
            pytest.param(
                {"top": 'html_entities = "yes"\n'},
                TypeError,
                "'html_entities' must be a boolean, got str: 'yes'",
                id="html-entities-string",
            ),
            pytest.param(
                {
                    "base": 'html_entities = "yes"\n',
                    "top": 'layers = ["base"]\nhtml_entities = false\n',
                },
                TypeError,
                "'html_entities' must be a boolean, got str: 'yes'",
                id="html-entities-string-in-a-replaced-layer",
            ),
            pytest.param(
                {"top": "stored_form = 1\n"},
                TypeError,
                "'stored_form' must be a string, got int: 1",
                id="stored-form-int",
            ),
            pytest.param(
                {"top": 'stored_form = "smf"\n'},
                ValueError,
                "Unknown stored_form 'smf'; valid values are 'phpbb'",
                id="stored-form-unknown",
            ),
            pytest.param(
                {"base": 'stored_form = "smf"\n', "top": 'layers = ["base"]\n'},
                ValueError,
                "Unknown stored_form 'smf'",
                id="stored-form-unknown-in-a-layer",
            ),
            pytest.param(
                {
                    "base": f'exclude_tags = "b"\n\n{_B_TOML}',
                    "top": 'layers = ["base"]\n',
                },
                TypeError,
                "'exclude_tags' must be a list",
                id="exclude-tags-in-layer-not-a-list",
            ),
            pytest.param(
                {
                    "base": f'markdown_preset = "gfm"\n\n{_B_TOML}',
                    "top": 'layers = ["base"]\n',
                },
                ValueError,
                "unsupported top-level keys",
                id="markdown-preset-in-layer",
            ),
            pytest.param(
                {
                    "base": f'unknown_tags = "strip"\n\n{_B_TOML}',
                    "top": 'layers = ["base"]\n',
                },
                ValueError,
                "unsupported top-level keys",
                id="unknown-tags-in-layer",
            ),
            pytest.param(
                {
                    "base": '[roles.bold]\ntemplate = "x"\n',
                    "top": 'layers = ["base"]\n',
                },
                ValueError,
                r"Layer 'base'.*'roles'",
                id="roles-in-layer",
            ),
            pytest.param(
                {"top": '[tags.font-size]\ntemplate = "{content}"\n'},
                ValueError,
                r"^Tag 'font-size' can't be written as \[font-size\]",
                id="tag-name-the-parser-cant-read",
            ),
            pytest.param(
                {
                    "base": '[tags."x y"]\nrole = "bold"\n',
                    "top": 'layers = ["base"]\n',
                },
                ValueError,
                r"^Tag 'x y' can't be written as \[x y\]",
                id="tag-name-the-parser-cant-read-in-a-layer",
            ),
        ],
    )
    def test_rejected(
        self,
        tmp_path: Path,
        files: dict[str, str],
        error: type[Exception],
        match: str,
    ) -> None:
        """Raise an error that names the bad key."""
        _write_files(tmp_path, files)
        with pytest.raises(error, match=match):
            load_profile("top", [tmp_path])


class TestBuiltinProfileLayers:
    """Test that a built-in profile builds on built-in profiles only."""

    @pytest.mark.parametrize(
        ("layer", "profile", "tag"),
        [
            pytest.param("common", "xenforo", "b", id="common-b"),
            pytest.param("common", "xenforo", "size", id="common-size"),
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
        builtin = load_profile("xenforo", [])
        assert dict(load_profile("mine", [tmp_path]).tags) == {
            **builtin.tags,
            "b": TagDef(template="MINE {content}"),
        }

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
        assert dict(load_profile("mine", [tmp_path]).tags) == {
            **builtin.tags,
            "mark": TagDef(template="MARK {content}"),
        }

    def test_user_copy_of_a_builtin_name_is_the_users_profile(
        self, tmp_path: Path
    ) -> None:
        """Take ``xenforo.toml`` from the user's directory over the built-in one."""
        _write_toml(tmp_path / "xenforo.toml", '[tags.x]\ntemplate = "X"\n')
        assert list(load_profile("xenforo", [tmp_path]).tags) == ["x"]


class TestGazelleTagsStayClosed:
    """Test that the Gazelle profile never opens a tag again after a misnest."""

    def test_every_parsed_tag_sets_reopen_false(self) -> None:
        """Set ``reopen = false`` on each tag that the parser could open again."""
        tags = load_profile("gazelle", []).tags
        items = item_rules(tags)
        containers = {name for rule in items.values() for name in rule.containers}
        reopened = [
            name
            for name, tag in tags.items()
            if tag.reopen
            and tag.pattern is None
            and not (tag.raw or tag.self_closing)
            and name not in items
            and name not in containers
        ]
        assert reopened == []

    @pytest.mark.parametrize("tag", ["b", "sub", "size", "spoiler"])
    def test_tag_from_common_changes_only_in_reopen(self, tag: str) -> None:
        """Take ``common``'s definition as it is, with ``reopen`` turned off."""
        gazelle = load_profile("gazelle", []).tags[tag]
        assert gazelle == dataclasses.replace(
            load_profile("common", []).tags[tag], reopen=False
        )


class TestProfileReopen:
    """Test the profile-level ``reopen`` key and how layers pass it on."""

    def test_default_keeps_reopen_on(self) -> None:
        """Leave ``reopen`` as each tag sets it when no file sets the key."""
        tags = load_profile("common", []).tags
        assert tags["b"].reopen
        assert not tags["url"].reopen

    def test_user_tag_takes_it_from_the_layer(self, tmp_path: Path) -> None:
        """Turn ``reopen`` off on a tag that a profile on ``gazelle`` adds."""
        _write_toml(
            tmp_path / "mine.toml",
            'layers = ["gazelle"]\n[tags.mark]\ntemplate = "{content}"\n',
        )
        assert not load_profile("mine", [tmp_path]).tags["mark"].reopen

    def test_tag_that_sets_reopen_keeps_it(self, tmp_path: Path) -> None:
        """Let a tag's own ``reopen = true`` win over the profile's."""
        _write_toml(
            tmp_path / "mine.toml",
            'layers = ["gazelle"]\n[tags.b]\nrole = "bold"\nreopen = true\n',
        )
        tags = load_profile("mine", [tmp_path]).tags
        assert tags["b"].reopen
        assert not tags["i"].reopen

    def test_profile_turns_it_back_on(self, tmp_path: Path) -> None:
        """Reopen the tags that don't set ``reopen`` themselves, and only those."""
        _write_toml(tmp_path / "mine.toml", 'layers = ["gazelle"]\nreopen = true\n')
        tags = load_profile("mine", [tmp_path]).tags
        assert tags["b"].reopen
        assert tags["hide"].reopen
        assert not tags["url"].reopen

    def test_later_layer_wins(self, tmp_path: Path) -> None:
        """Take the value of the last layer that sets the key."""
        _write_toml(tmp_path / "on.toml", "reopen = true\n")
        _write_toml(tmp_path / "mine.toml", 'layers = ["gazelle", "on"]\n')
        assert load_profile("mine", [tmp_path]).tags["b"].reopen

    def test_layer_without_the_key_keeps_the_earlier_value(
        self, tmp_path: Path
    ) -> None:
        """Keep ``gazelle``'s value through a later layer that doesn't set it."""
        _write_toml(tmp_path / "extra.toml", '[tags.mark]\ntemplate = "{content}"\n')
        _write_toml(tmp_path / "mine.toml", 'layers = ["gazelle", "extra"]\n')
        tags = load_profile("mine", [tmp_path]).tags
        assert not tags["b"].reopen
        assert not tags["mark"].reopen

    def test_redefined_tag_loses_an_earlier_own_value(self, tmp_path: Path) -> None:
        """Use the profile's value for a tag whose last definition doesn't set it."""
        _write_toml(
            tmp_path / "mine.toml",
            'layers = ["gazelle"]\n[tags.url]\nrole = "link"\n',
        )
        assert not load_profile("mine", [tmp_path]).tags["url"].reopen
        _write_toml(
            tmp_path / "mine.toml",
            'layers = ["gazelle"]\nreopen = true\n[tags.url]\nrole = "link"\n',
        )
        assert load_profile("mine", [tmp_path]).tags["url"].reopen

    def test_regex_tag_is_left_alone(self, tmp_path: Path) -> None:
        """Leave a regex tag as it is, since the parser never sees it."""
        _write_toml(
            tmp_path / "mine.toml",
            'layers = ["gazelle"]\n[tags.x]\npattern = "a"\nreplace = "b"\n',
        )
        assert load_profile("mine", [tmp_path]).tags["x"].reopen

    @pytest.mark.parametrize("where", ["profile", "layer"])
    def test_rejects_a_value_that_is_not_a_boolean(
        self, tmp_path: Path, where: str
    ) -> None:
        """Raise ``TypeError`` for a string, in a profile or in a layer."""
        if where == "layer":
            _write_toml(tmp_path / "base.toml", 'reopen = "no"\n')
            _write_toml(tmp_path / "mine.toml", 'layers = ["base"]\n')
        else:
            _write_toml(tmp_path / "mine.toml", 'reopen = "no"\n')
        with pytest.raises(
            TypeError, match="'reopen' must be a boolean, got str: 'no'"
        ):
            load_profile("mine", [tmp_path])


class TestRawEndsAtParent:
    """Test the ``raw_ends_at_parent`` key and how layers pass it on."""

    @pytest.mark.parametrize(
        ("profile", "expected"),
        [
            ("gazelle", True),
            ("common", False),
            ("phpbb", False),
        ],
    )
    def test_builtin_profiles(self, profile: str, *, expected: bool) -> None:
        """Turn it on in ``gazelle`` only."""
        assert load_profile(profile, []).raw_ends_at_parent is expected

    def test_user_profile_takes_it_from_its_layer(self, tmp_path: Path) -> None:
        """Pass the layer's value on to a profile that doesn't set it."""
        _write_toml(tmp_path / "mine.toml", 'layers = ["gazelle"]\n')
        assert load_profile("mine", [tmp_path]).raw_ends_at_parent

    def test_profile_overrides_its_layer(self, tmp_path: Path) -> None:
        """Let a profile turn off what its layer turns on."""
        _write_toml(
            tmp_path / "mine.toml", 'layers = ["gazelle"]\nraw_ends_at_parent = false\n'
        )
        assert not load_profile("mine", [tmp_path]).raw_ends_at_parent

    def test_later_layer_overrides_an_earlier_one(self, tmp_path: Path) -> None:
        """Take the value of the last layer that sets it."""
        _write_toml(tmp_path / "off.toml", "raw_ends_at_parent = false\n")
        _write_toml(tmp_path / "mine.toml", 'layers = ["gazelle", "off"]\n')
        assert not load_profile("mine", [tmp_path]).raw_ends_at_parent

    def test_layer_that_does_not_set_it_keeps_the_earlier_value(
        self, tmp_path: Path
    ) -> None:
        """Leave the value alone when a later layer doesn't set it."""
        _write_toml(tmp_path / "extra.toml", '[tags.x]\ntemplate = "X"\n')
        _write_toml(tmp_path / "mine.toml", 'layers = ["gazelle", "extra"]\n')
        assert load_profile("mine", [tmp_path]).raw_ends_at_parent

    @pytest.mark.parametrize("where", ["profile", "layer"])
    def test_rejects_a_value_that_is_not_a_boolean(
        self, tmp_path: Path, where: str
    ) -> None:
        """Raise ``TypeError`` for a string, in a profile or in a layer."""
        if where == "layer":
            _write_toml(tmp_path / "base.toml", 'raw_ends_at_parent = "yes"\n')
            _write_toml(tmp_path / "mine.toml", 'layers = ["base"]\n')
        else:
            _write_toml(tmp_path / "mine.toml", 'raw_ends_at_parent = "yes"\n')
        with pytest.raises(
            TypeError, match="'raw_ends_at_parent' must be a boolean, got str: 'yes'"
        ):
            load_profile("mine", [tmp_path])


class TestPresetLayersInline:
    """Test resolution order: layers -> inline, with no preset tags."""

    @pytest.fixture
    def preset_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Point the built-in presets path at a preset with ``b`` and ``i`` roles."""
        preset_dir = tmp_path / "presets"
        preset_dir.mkdir()
        _write_toml(
            preset_dir / "test_preset.toml",
            '[roles.bold]\ntemplate = "preset_b"\n\n'
            '[roles.italic]\ntemplate = "preset_i"\n',
        )
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: preset_dir)
        return preset_dir

    @pytest.mark.parametrize(
        ("own_tags", "expected"),
        [
            pytest.param({"b": {"template": "inline_b"}}, "inline_b", id="inline-wins"),
            pytest.param({}, "layer_b", id="layer-without-inline"),
        ],
    )
    @pytest.mark.usefixtures("preset_dir")
    def test_preset_adds_no_tags(
        self, tmp_path: Path, own_tags: dict[str, dict[str, str]], expected: str
    ) -> None:
        """Let inline tags win over a layer, and add none from the preset."""
        profile_dir = tmp_path / "profiles"
        profile_dir.mkdir()
        _write_toml(profile_dir / "layer1.toml", '[tags.b]\ntemplate = "layer_b"\n')
        data = {
            "markdown_preset": "test_preset",
            "layers": ["layer1"],
            "tags": own_tags,
        }
        profile = resolve_profile(data, [profile_dir])
        assert dict(profile.tags) == {"b": TagDef(template=expected)}
        assert profile.default_preset == "test_preset"


class TestLayerThatExcludesTags:
    """Test a profile that builds on a layer whose ``exclude_tags`` drops tags."""

    @pytest.fixture
    def layered(self, tmp_path: Path) -> Path:
        """Write ``site`` on ``gazelle``, without ``[mp3]``, and ``mine`` on it."""
        _write_files(
            tmp_path,
            {
                "site": 'layers = ["gazelle"]\nexclude_tags = ["mp3"]\n',
                "mine": 'layers = ["site"]\n',
            },
        )
        return tmp_path

    def test_keeps_the_tags_its_layer_excludes_out(self, layered: Path) -> None:
        """Load a profile on ``site`` that has no ``[mp3]`` tag."""
        tags = load_profile("mine", [layered]).tags
        assert "mp3" not in tags
        assert "code" in tags

    def test_converts_like_its_layer(self, layered: Path) -> None:
        """Read ``[MP3 / 320]`` as text and ``[code]`` as ``site`` does."""
        source = "Album [MP3 / 320] [code]x[/code]"
        expected = BBCode(profile="site", profile_dirs=[layered]).convert(source)
        mine = BBCode(profile="mine", profile_dirs=[layered])
        assert mine.convert(source) == expected

    def test_a_profile_can_define_an_excluded_tag_again(self, layered: Path) -> None:
        """Let the profile's own ``[mp3]`` replace the exclusion of the layer."""
        toml = 'layers = ["site"]\n\n[tags.mp3]\ntemplate = "<{content}>"\n'
        _write_files(layered, {"mine": toml})
        bb = BBCode(profile="mine", profile_dirs=[layered])
        assert bb.convert("[mp3]x[/mp3]") == "<x>"


class TestBuiltinAttrPatterns:
    """Test the ``attr_pattern`` of every built-in profile."""

    _UNITS = ("a", '"', "'", ", post: ", "|", ";", " ", "=", "[")

    def test_each_pattern_scales_linearly(self) -> None:
        """Take time linear in the attribute, whatever its characters repeat."""
        tags = [
            (profile, name)
            for profile in ALL_PROFILES
            for name, tag in load_profile(profile, []).tags.items()
            if tag.attr_pattern is not None
        ]
        for profile, name in tags:
            bb = BBCode(profile=profile)
            for unit in self._UNITS:
                assert_scales_linearly(
                    lambda n, unit=unit, name=name: f"[{name}={unit * n}]x[/{name}]",
                    bb.convert,
                    small=1_000,
                    large=4_000,
                )

    def test_a_preset_role_may_not_set_it(self) -> None:
        """Keep the picking of an attribute in the profile, which does the parsing."""
        with pytest.raises(ValueError, match=r"Role 'quote' sets \['attr_pattern'\]"):
            _parse_role_def("quote", {"template": "{content}", "attr_pattern": "(a)"})


class TestParseTagDef:
    """Test tag definition parsing and validation."""

    @pytest.mark.parametrize(
        ("config", "expected"),
        [
            pytest.param(
                {"template": "**{content}**"},
                TagDef(template="**{content}**"),
                id="template",
            ),
            pytest.param(
                {"pattern": r"\[hr\]", "replace": "---", "self_closing": True},
                TagDef(pattern=r"\[hr\]", replace="---", self_closing=True),
                id="regex",
            ),
            pytest.param(
                {
                    "pattern": r"\[list\](.*?)\[/list\]",
                    "replace": "{1}",
                    "sub_pattern": r"\[\*\](.*?)(?=\[\*\]|\s*$)",
                    "sub_replace": "- {1}\n",
                },
                TagDef(
                    pattern=r"\[list\](.*?)\[/list\]",
                    replace="{1}",
                    sub_pattern=r"\[\*\](.*?)(?=\[\*\]|\s*$)",
                    sub_replace="- {1}\n",
                ),
                id="regex-with-sub-pattern",
            ),
            pytest.param(
                {"self_closing": True}, TagDef(self_closing=True), id="self-closing"
            ),
            pytest.param(
                {
                    "template_no_attr": "[{content}]({text})",
                    "template_with_attr": "[{content}]({attr})",
                },
                TagDef(
                    template_no_attr="[{content}]({text})",
                    template_with_attr="[{content}]({attr})",
                ),
                id="attr-variants",
            ),
            pytest.param(
                {"template": "{content}", "content_prefix": "> "},
                TagDef(template="{content}", content_prefix="> "),
                id="content-prefix",
            ),
            pytest.param(
                {"role": "strikethrough"}, TagDef(role="strikethrough"), id="role"
            ),
            pytest.param(
                {"role": "code", "raw": True},
                TagDef(role="code", raw=True),
                id="role-raw",
            ),
            pytest.param(
                {"role": "hr", "self_closing": True},
                TagDef(role="hr", self_closing=True),
                id="role-self-closing",
            ),
        ],
    )
    def test_parses(self, config: dict[str, object], expected: TagDef) -> None:
        """Build the TagDef that the table describes."""
        assert _parse_tag_def("t", config) == expected

    @pytest.mark.parametrize(
        ("config", "match"),
        [
            pytest.param(
                {"template": "x", "pattern": "y", "replace": "z"},
                "mixes template and regex",
                id="template-and-regex",
            ),
            pytest.param(
                {"template": "x", "pattern": "y"},
                r"^Tag 'bad': a definition mixes",
                id="template-and-pattern-only",
            ),
            pytest.param(
                {"template": "x", "sub_pattern": "y"},
                r"^Tag 'bad': a definition mixes",
                id="template-and-sub-pattern-only",
            ),
            pytest.param(
                {"template": "x", "sub_pattern": "y", "sub_replace": "z"},
                "mixes template and regex",
                id="template-and-sub-pattern",
            ),
            pytest.param({"pattern": "x"}, "missing 'replace'", id="no-replace"),
            pytest.param({"replace": "x"}, "missing 'pattern'", id="no-pattern"),
            pytest.param(
                {"pattern": r"\[x\](.*?)\[/x\]", "replace": "{1}", "sub_pattern": "y"},
                "missing 'sub_replace'",
                id="no-sub-replace",
            ),
            pytest.param(
                {"pattern": r"\[x\](.*?)\[/x\]", "replace": "{1}", "sub_replace": "y"},
                "missing 'sub_pattern'",
                id="no-sub-pattern",
            ),
            pytest.param({}, "no template or regex", id="empty"),
            pytest.param(
                {"content_prefix": "> "},
                "no template or regex",
                id="content-prefix-only",
            ),
            pytest.param(
                {"template": "{content}{content}"},
                r"^Tag 'bad': TagDef template ",
                id="repeated-content",
            ),
            pytest.param(
                {"role": "strikethrough", "template": "x"},
                r"Tag 'bad' sets role 'strikethrough' and also \['template'\]; "
                r".*remove \['template'\] or remove 'role'",
                id="role-and-template",
            ),
            pytest.param(
                {"role": "x", "pattern": "a", "replace": "b"},
                r"\['replace'\]",
                id="role-and-replacement",
            ),
        ],
    )
    def test_rejected(self, config: dict[str, str], match: str) -> None:
        """Raise ``ValueError`` that names the tag and the conflict."""
        with pytest.raises(ValueError, match=match):
            _parse_tag_def("bad", config)

    def test_role_must_be_string(self) -> None:
        """Reject a non-string ``role``."""
        with pytest.raises(TypeError, match="'role' must be a string"):
            _parse_tag_def("s", {"role": 1})

    @pytest.mark.parametrize(
        ("parse", "label", "valid_keys"),
        [
            (
                _parse_tag_def,
                "Tag",
                "'attr_after_space', 'attr_as_text', 'attr_pattern', 'attr_words', "
                "'close', "
                "'content_prefix', "
                "'distribute', 'item_of', "
                "'line_item', 'line_items', 'name_as_text', 'open', 'own_template', "
                "'pattern', "
                "'pipe_table', 'raw', "
                "'reopen', 'replace', 'role', 'self_closing', 'single_line', "
                "'skip_blank', "
                "'sub_pattern', 'sub_replace', 'template', 'template_block', "
                "'template_inline', 'template_item', 'template_no_attr', "
                "'template_with_attr', 'text_pattern', 'variant', 'variants'",
            ),
            (
                _parse_role_def,
                "Role",
                "'content_prefix', 'distribute', 'own_template', 'pipe_table', "
                "'self_closing', "
                "'single_line', 'skip_blank', 'template', 'template_block', "
                "'template_inline', 'template_item', 'template_no_attr', "
                "'template_with_attr', 'text_pattern', 'variants'",
            ),
        ],
        ids=["tag", "role"],
    )
    def test_unknown_key_names_the_key_and_lists_the_valid_ones(
        self,
        parse: Callable[[str, dict[str, Any]], TagDef],
        label: str,
        valid_keys: str,
    ) -> None:
        """List only the keys the definition accepts, so not ``raw`` for a role."""
        message = (
            f"{label} 'b' has unknown keys 'skipblank'; valid keys are {valid_keys}"
        )
        with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
            parse("b", {"template": "**{content}**", "skipblank": True})

    def test_unknown_key_in_a_profile_file_raises(self, tmp_path: Path) -> None:
        """Reject a profile whose ``[tags.x]`` table has a misspelled key."""
        _write_toml(
            tmp_path / "typo.toml",
            '[tags.b]\ntemplate = "**{content}**"\nskipblank = true\n',
        )
        with pytest.raises(ValueError, match=r"Tag 'b' has unknown keys 'skipblank'"):
            load_profile("typo", [tmp_path])

    def test_repeated_content_error_names_the_role(self) -> None:
        """Call a preset role a role when its template repeats ``{content}``."""
        with pytest.raises(ValueError, match=r"^Role 'email': TagDef template "):
            _parse_role_def("email", {"template": "{content}{content}"})

    def test_role_tag_in_profile_file(self, tmp_path: Path) -> None:
        """Load a role tag from a profile file unbound."""
        _write_toml(tmp_path / "r.toml", '[tags.strike]\nrole = "strikethrough"\n')
        profile = load_profile("r", [tmp_path])
        assert profile.tags["strike"] == TagDef(role="strikethrough")

    def test_role_definition_reads_variants(self) -> None:
        """Convert a role's ``variants`` table into one definition per value."""
        role = _parse_role_def(
            "list",
            {"template": "{content}", "variants": {"1": {"template": "<{content}>"}}},
        )
        assert role.variants == {"1": TagDef(template="<{content}>")}

    @pytest.mark.parametrize(
        ("variants", "error", "match"),
        [
            pytest.param(
                ["a"],
                TypeError,
                r"must hold one table per attribute value, got list: \['a'\]",
                id="not-a-table",
            ),
            pytest.param(
                {"a": "x"},
                TypeError,
                "variant 'a' must be a table or an array of tables, got str: 'x'",
                id="variant-not-a-table",
            ),
            pytest.param(
                {"a": {"raw": True, "template": "x"}},
                ValueError,
                r"Role 'list': variant 'a' sets 'raw'; a variant sets only how",
                id="parse-field",
            ),
            pytest.param(
                {"a": {"skip_blank": True}},
                ValueError,
                "Role 'list': variant 'a' has no template fields",
                id="no-template",
            ),
        ],
    )
    def test_bad_variants_raise(
        self, variants: object, error: type[Exception], match: str
    ) -> None:
        """Reject a ``variants`` value that is not a table of role tables."""
        with pytest.raises(error, match=match):
            _parse_role_def("list", {"template": "{content}", "variants": variants})

    def test_an_array_of_variant_tables_is_a_list(self, tmp_path: Path) -> None:
        """Read ``[[tags.NAME.variants.KEY]]`` as a list that the text picks from."""
        _write_toml(
            tmp_path / "site.toml",
            '[tags.e]\ntemplate = "{content}"\n\n'
            "[[tags.e.variants.yt]]\n"
            "text_pattern = '(\\d+)'\n"
            'template = "number {text.1}"\n\n'
            "[[tags.e.variants.yt]]\n"
            "text_pattern = '(\\w+)'\n"
            'template = "word {text.1}"\n',
        )
        bb = BBCode(profile="site", profile_dirs=[tmp_path])
        assert [bb.convert(f"[e=yt]{t}[/e]") for t in ("12", "ab", "a b")] == [
            "number 12",
            "word ab",
            "a b",
        ]

    @pytest.mark.parametrize(
        "variant",
        [
            pytest.param(
                (TagDef(template="w {text.1}", text_pattern=r"(\d+)"),), id="list"
            ),
            pytest.param(
                TagDef(template="w {text.1}", text_pattern=r"(\d+)"), id="one"
            ),
        ],
    )
    def test_role_tag_cannot_name_a_variant_that_reads_the_text(
        self, variant: TagDef | tuple[TagDef, ...]
    ) -> None:
        """Reject a ``variant`` field that names a variant the text decides on."""
        roles = {"box": TagDef(template="box {content}", variants={"w": variant})}
        preset = PresetDef(roles=roles, layers=["gfm"])
        with pytest.raises(ValueError, match="applies only when the tag's text"):
            BBCode(preset=preset, extra_tags={"x": TagDef(role="box", variant="w")})
        bb = BBCode(preset=preset, extra_tags={"x": TagDef(role="box")})
        assert [bb.convert(f"[x=w]{t}[/x]") for t in ("12", "ab")] == ["w 12", "box ab"]

    def test_item_cannot_take_a_role_that_reads_the_text(self) -> None:
        """Reject an item whose role sets ``text_pattern``, naming the tag and role."""
        roles = {"at": TagDef(template="@{text.1}", text_pattern="@?+(.*+)")}
        preset = PresetDef(roles=roles, layers=["gfm"])
        with pytest.raises(ValueError, match=r"^Tag 'x' is an item, but role 'at'"):
            BBCode(preset=preset, extra_tags={"x": TagDef(role="at", item_of="l")})

    def test_variant_error_on_a_profile_tag_names_the_tag(self) -> None:
        """Call a profile's tag a tag, not a preset role, in a variant's error."""
        with pytest.raises(ValueError, match=r"^Tag 'ul': variant 'a' sets 'raw'"):
            _parse_tag_def(
                "ul",
                {"template": "{content}", "variants": {"a": {"raw": True}}},
            )

    def test_role_tag_keeps_item_fields(self) -> None:
        """Read ``item_of`` and ``line_item`` on a role tag."""
        tag_def = _parse_tag_def(
            "*", {"role": "list_item", "item_of": "list", "line_item": True}
        )
        assert tag_def == TagDef(role="list_item", item_of="list", line_item=True)

    def test_item_field_of_the_wrong_type_names_the_tag(self) -> None:
        """Name the tag when an item field has the wrong type."""
        with pytest.raises(TypeError, match=r"^Tag 'li': TagDef item_of must be"):
            _parse_tag_def("li", {"role": "x", "item_of": 3})

    def test_role_tag_item_contradiction_names_the_tag(self) -> None:
        """Name the tag when its item fields contradict how it parses."""
        with pytest.raises(ValueError, match=r"^Tag 'li': TagDef sets item_of"):
            _parse_tag_def("li", {"role": "x", "item_of": "list", "raw": True})

    def test_role_tag_keeps_reopen(self) -> None:
        """Read ``reopen`` on a role tag."""
        tag_def = _parse_tag_def("url", {"role": "link", "reopen": False})
        assert tag_def == TagDef(role="link", reopen=False)

    def test_role_definition_rejects_reopen(self) -> None:
        """Keep ``reopen`` out of a preset's role, as it sets how a tag parses."""
        with pytest.raises(ValueError, match=r"Role 'x' sets \['reopen'\]"):
            _parse_role_def("x", {"template": "{content}", "reopen": False})

    @pytest.mark.parametrize("key", ["item_of", "line_item"])
    def test_role_definition_rejects_item_fields(self, key: str) -> None:
        """Keep how a tag parses out of a preset's role."""
        with pytest.raises(ValueError, match=rf"Role 'x' sets \['{key}'\]"):
            _parse_role_def("x", {"template": "{content}", key: "list"})


class TestErrorCases:
    """Test error handling for missing profiles and presets."""

    def test_profile_not_found(self) -> None:
        """Raise ProfileNotFoundError that names the missing profile."""
        with pytest.raises(ProfileNotFoundError) as info:
            load_profile("nonexistent", [])
        assert info.value.name == "nonexistent"

    def test_preset_not_found(self) -> None:
        """Raise PresetNotFoundError that names the missing preset."""
        with pytest.raises(PresetNotFoundError) as info:
            load_preset("nonexistent")
        assert info.value.name == "nonexistent"

    def test_builtin_profile_fallback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Find profile in builtin profiles directory as fallback."""
        builtin_dir = tmp_path / "builtins"
        builtin_dir.mkdir()
        _write_toml(builtin_dir / "fallback.toml", _B_TOML)
        monkeypatch.setattr(
            profiles_mod,
            "builtin_profiles_path",
            lambda: builtin_dir,
        )
        profile = load_profile("fallback", [])
        assert dict(profile.tags) == {"b": TagDef(template="**{content}**")}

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
            unknown_tags="passthrough",
        )
        with pytest.raises(AttributeError):
            rp.unknown_tags = "strip"  # ty: ignore[invalid-assignment]


_BUILTIN_REGEX_TAGS = {"steam": {"hr_pair", "previewyoutube"}}
"""The regex tags of the built-in profiles, by profile.

Steam's two read an opening and a closing tag with nothing between them,
``[hr][/hr]`` and ``[previewyoutube=ID][/previewyoutube]``, as one tag. No
other mode reads such a pair as one tag.
"""


class TestBuiltinProfilesAndPresets:
    """Test the contents of the built-in profiles and presets."""

    @pytest.mark.parametrize("name", ALL_PROFILES)
    def test_regex_tags_are_only_steams_two(self, name: str) -> None:
        """Define no regex tag in a built-in profile or its layers but Steam's."""
        tags = load_profile(name, []).tags
        found = {tag for tag, tag_def in tags.items() if tag_def.pattern is not None}
        assert found == _BUILTIN_REGEX_TAGS.get(name, set())

    @pytest.mark.parametrize(
        ("names", "builtins"),
        [
            pytest.param(Profile, ALL_PROFILES, id="profiles"),
            pytest.param(Preset, ALL_PRESETS, id="presets"),
        ],
    )
    def test_enum_names_each_builtin(
        self, names: type[StrEnum], builtins: list[str]
    ) -> None:
        """Have one enum member for each built-in TOML file, and no other."""
        assert sorted(names) == builtins

    @pytest.mark.parametrize("names", [Profile, Preset], ids=["profiles", "presets"])
    def test_enum_member_is_named_for_its_value(self, names: type[StrEnum]) -> None:
        """Name each member for its built-in in upper case, as the docstrings say."""
        assert [m.name for m in names] == [m.value.upper() for m in names]

    @pytest.mark.parametrize(
        ("name", "present", "absent"),
        [
            pytest.param(
                "common",
                {"b", "i", "u", "s", "url", "img", "quote", "code", "spoiler"}
                | {"color", "hr"},
                set(),
                id="common",
            ),
            pytest.param(
                "gazelle",
                {"b", "i", "url", "hide", "artist", "tex", "aud"},
                set(),
                id="gazelle",
            ),
            pytest.param(
                "unit3d",
                {"h1", "h2", "h3", "h4", "h5", "h6", "youtube", "video", "table"}
                | {"sub", "sup", "small"},
                set(),
                id="unit3d",
            ),
            pytest.param(
                "steam",
                {"h1", "h2", "h3", "strike", "olist", "noparse", "hr_pair", "*"}
                | {"previewyoutube", "spoiler", "table", "quote"},
                {"h4"},
                id="steam",
            ),
            pytest.param(
                "godot",
                {"b", "u", "s", "url", "img", "code", "hr", "bgcolor", "br"}
                | {"lb", "rb", "char", "zwj", "lrm", "ul", "ol", "table", "cell"}
                | {"font_size", "outline_color", "opentype_features", "wave"},
                {"quote", "list", "*", "spoiler", "size", "td"},
                id="godot",
            ),
            pytest.param(
                "godot_classref",
                {"class", "method", "member", "signal", "constant", "enum"}
                | {"annotation", "constructor", "operator", "theme_item", "param"}
                | {"kbd", "codeblock", "codeblocks", "gdscript", "csharp", "wave"},
                {"quote", "list", "*"},
                id="godot_classref",
            ),
        ],
    )
    def test_profile_defines_its_tags(
        self, name: str, present: set[str], absent: set[str]
    ) -> None:
        """Define the platform's own tags, and leave out the ones it excludes."""
        tags = load_profile(name, []).tags.keys()
        assert (present - tags, absent & tags) == (set(), set())

    @pytest.mark.parametrize(
        ("name", "tag", "self_closing", "raw"),
        [
            ("common", "hr", True, False),
            ("common", "code", False, True),
            ("gazelle", "code", False, True),
            ("godot", "code", False, True),
            ("godot", "br", True, False),
            ("godot", "char", True, False),
            ("godot_classref", "code", False, True),
            ("godot_classref", "kbd", False, True),
            ("godot_classref", "codeblock", False, True),
        ],
    )
    def test_parsing_flags(
        self, name: str, tag: str, *, self_closing: bool, raw: bool
    ) -> None:
        """Mark ``[hr]`` self-closing and the code tags raw."""
        tag_def = load_profile(name, []).tags[tag]
        assert (tag_def.self_closing, tag_def.raw) == (self_closing, raw)

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("gazelle", True),
            ("common", False),
        ],
    )
    def test_html_entities(self, name: str, *, expected: bool) -> None:
        """Decode entities in ``gazelle``, which stores them, not in ``common``."""
        assert load_profile(name, []).html_entities is expected

    @pytest.mark.parametrize(
        ("preset", "role", "template", "content_prefix"),
        [
            ("gfm", "strikethrough", "~~{content}~~", None),
            ("github", "strikethrough", "~~{content}~~", None),
            ("reddit", "spoiler", ">!{content}!<", None),
            ("commonmark", "note", "> **Note:**\n{content}", "> "),
            ("commonmark", "warning", "> **Warning:**\n{content}", "> "),
            ("commonmark", "important", "> **Important:**\n{content}", "> "),
            ("github", "note", "> [!NOTE]\n{content}", "> "),
            ("github", "warning", "> [!WARNING]\n{content}", "> "),
            ("github", "important", "> [!IMPORTANT]\n{content}", "> "),
        ],
    )
    def test_preset_renders_role(
        self, preset: str, role: str, template: str, content_prefix: str | None
    ) -> None:
        """Render a role with the preset's own template, or one from its layers."""
        role_def = load_preset(preset)[role]
        assert (role_def.template, role_def.content_prefix) == (
            template,
            content_prefix,
        )

    @pytest.mark.parametrize(
        "layer", ["nonexistent", "common"], ids=["missing", "profile-name"]
    )
    def test_preset_layer_must_be_a_preset(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layer: str
    ) -> None:
        """Raise PresetNotFoundError for a layer that is not a preset."""
        _write_toml(
            tmp_path / "broken.toml",
            f'layers = ["{layer}"]\n\n[roles.bold]\ntemplate = "**{{content}}**"\n',
        )
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        with pytest.raises(PresetNotFoundError) as info:
            load_preset("broken")
        assert info.value.name == layer


class TestPresetRendering:
    """Test preset output that the preset golden files do not show."""

    @pytest.mark.parametrize(
        ("profile", "preset", "source", "expected"),
        [
            pytest.param(
                "common",
                "obsidian",
                "[spoiler]line1\nline2[/spoiler]",
                "> [!info]- Spoiler\n> line1  \n> line2",
                id="obsidian-multiline-spoiler",
            ),
            pytest.param(
                "common",
                "github",
                "[important]Read this[/important]",
                "> [!IMPORTANT]\n> Read this",
                id="github-important",
            ),
            pytest.param(
                "common",
                "github",
                "[alert]Danger[/alert]",
                "> [!WARNING]\n> Danger",
                id="github-alert",
            ),
            pytest.param(
                "gazelle",
                "github",
                "[important]This endpoint is restricted[/important]\n[b]URL:[/b]",
                "> [!IMPORTANT]\n> This endpoint is restricted\n\n**URL:**",
                id="blockquote-then-inline",
            ),
        ],
    )
    def test_converts(
        self, profile: str, preset: str, source: str, expected: str
    ) -> None:
        """Render the input with the preset's role templates."""
        assert BBCode(profile=profile, preset=preset).convert(source) == expected


class TestPresetRoles:
    """Test loading ``[roles.x]`` tables from presets."""

    @pytest.fixture
    def preset_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Point the built-in presets path at an empty temporary directory."""
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        return tmp_path

    def test_roles_keyed_by_role_name(self, preset_dir: Path) -> None:
        """Return role definitions keyed by role name."""
        _write_toml(preset_dir / "p.toml", '[roles.bold]\ntemplate = "B{content}"\n')
        assert load_preset("p") == {"bold": TagDef(template="B{content}")}

    def test_preset_layers_merge_roles(self, preset_dir: Path) -> None:
        """Let a preset's own roles override its layers' roles."""
        _write_files(
            preset_dir,
            {
                "base": '[roles.bold]\ntemplate = "base"\n\n'
                '[roles.italic]\ntemplate = "i"\n',
                "top": 'layers = ["base"]\n\n[roles.bold]\ntemplate = "top"\n',
            },
        )
        assert load_preset("top") == {
            "bold": TagDef(template="top"),
            "italic": TagDef(template="i"),
        }

    def test_role_definition_keeps_self_closing(self, preset_dir: Path) -> None:
        """Allow ``self_closing`` on a role that takes no content."""
        _write_toml(
            preset_dir / "p.toml",
            '[roles.hr]\ntemplate = "---"\nself_closing = true\n',
        )
        assert load_preset("p")["hr"].self_closing

    @pytest.mark.parametrize(
        ("files", "match"),
        [
            pytest.param(
                {"top": '[tags.b]\ntemplate = "x"\n'},
                r"Preset 'top' contains unsupported top-level keys",
                id="tags-table",
            ),
            pytest.param(
                {
                    "base": '[tags.b]\ntemplate = "x"\n',
                    "top": 'layers = ["base"]\n',
                },
                r"Preset 'base'.*'tags'",
                id="tags-table-in-layer",
            ),
            *[
                pytest.param(
                    {"top": f"[roles.bold]\n{body}"},
                    "presets only render roles",
                    id=f"role-sets-{field}",
                )
                for field, body in [
                    ("role", 'role = "bold"\ntemplate = "x"\n'),
                    ("variant", 'template = "x"\nvariant = "1"\n'),
                    ("raw", 'template = "x"\nraw = true\n'),
                    ("regex", 'pattern = "a"\nreplace = "b"\n'),
                ]
            ],
            pytest.param(
                {"top": "[roles.bold]\ndistribute = true\n"},
                "Role 'bold' has no template fields",
                id="role-without-template",
            ),
            pytest.param(
                {"top": "[roles.hr]\nself_closing = true\n"},
                "Role 'hr' has no template fields",
                id="self-closing-role-without-template",
            ),
        ],
    )
    def test_rejected(
        self, preset_dir: Path, files: dict[str, str], match: str
    ) -> None:
        """Raise ``ValueError`` for a preset that does more than render roles."""
        _write_files(preset_dir, files)
        with pytest.raises(ValueError, match=match):
            load_preset("top")


class TestPresetDef:
    """Test presets built in Python with ``PresetDef``."""

    @pytest.fixture
    def preset_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Point the built-in presets path at an empty temporary directory."""
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        return tmp_path

    def test_builds_on_a_builtin_preset_by_name(self) -> None:
        """Take a built-in layer's roles, and replace them with the preset's own."""
        preset = PresetDef(
            layers=[Preset.GFM], roles={"bold": TagDef(template="__{content}__")}
        )
        assert BBCode(preset=preset).convert("[b]x[/b] [s]y[/s]") == "__x__ ~~y~~"

    def test_later_preset_def_layer_wins(self) -> None:
        """Take a role from the last ``PresetDef`` layer that defines it."""
        first = PresetDef(
            layers=["commonmark"], roles={"bold": TagDef(template="1{content}")}
        )
        second = PresetDef(roles={"bold": TagDef(template="2{content}")})
        preset = PresetDef(layers=[first, second])
        assert BBCode(preset=preset).convert("[b]x[/b] [i]y[/i]") == "2x *y*"

    def test_resolves_as_the_builtin_it_layers_on(self) -> None:
        """Resolve a preset that only layers on a built-in to that built-in."""
        assert resolve_preset(PresetDef(layers=[Preset.GITHUB])) == resolve_preset(
            "github"
        )

    def test_syntax_adds_to_the_layers(self) -> None:
        """Add the preset's own extensions to those of its layers."""
        preset = PresetDef(layers=["gfm"], syntax={"math"})
        assert resolve_preset(preset).syntax == {
            "autolinks",
            "strikethrough",
            "tables",
            "math",
        }

    @pytest.mark.parametrize(
        ("hard_break", "expected"),
        [
            pytest.param(None, "\\", id="from-the-layer"),
            pytest.param("  ", "  ", id="own"),
            pytest.param("", "", id="own-empty"),
        ],
    )
    def test_hard_break_is_its_own_or_its_layers(
        self, hard_break: str | None, expected: str
    ) -> None:
        """Take the preset's own ``hard_break``, or else its last layer's."""
        preset = PresetDef(layers=["gfm"], hard_break=hard_break)
        assert resolve_preset(preset).hard_break == expected

    def test_roles_are_copied_read_only(self) -> None:
        """Keep the roles as they were built, whatever happens to the dict."""
        roles = {"bold": TagDef(template="B")}
        preset = PresetDef(roles=roles)
        roles["italic"] = TagDef(template="I")
        assert (type(preset.roles), dict(preset.roles)) == (
            types.MappingProxyType,
            {"bold": TagDef(template="B")},
        )

    def test_shared_layer_is_resolved_once(self) -> None:
        """Resolve a layer that many layers share once, so a deep chain stays fast."""
        preset = PresetDef(layers=["commonmark"])
        for _ in range(40):
            preset = PresetDef(layers=[preset, preset])
        assert resolve_preset(preset) == resolve_preset("commonmark")

    def test_deep_copy_equals_the_original(self) -> None:
        """Copy a preset and its ``PresetDef`` layers whole, as ``pickle`` does."""
        inner = PresetDef(layers=["gfm"], roles={"bold": TagDef(template="B")})
        preset = PresetDef(layers=[inner], syntax={"math"}, hard_break="  ")
        assert copy.deepcopy(preset) == preset

    def test_with_tags_binds_roles_from_the_preset_def(self) -> None:
        """Render a tag added later with the role that the ``PresetDef`` gives."""
        preset = PresetDef(
            layers=["gfm"], roles={"bold": TagDef(template="__{content}__")}
        )
        bb = BBCode(preset=preset).with_tags(strong=TagDef(role="bold"))
        assert bb.convert("[strong]x[/strong]") == "__x__"

    def test_undefined_role_names_the_preset_def(self) -> None:
        """Name the ``PresetDef`` when a tag uses a role that it lacks."""
        preset = PresetDef(roles={"bold": TagDef(template="**{content}**")})
        with pytest.raises(
            ValueError,
            match=r"^Tag '\w+' uses role '\w+', which the PresetDef does not define$",
        ):
            BBCode(preset=preset)

    def test_missing_layer_raises_when_bbcode_is_created(self) -> None:
        """Look up a layer name when ``BBCode`` is created, not when it is built."""
        preset = PresetDef(layers=["no_such_preset"])
        with pytest.raises(PresetNotFoundError) as info:
            BBCode(preset=preset)
        assert info.value.name == "no_such_preset"

    def test_invalid_layer_name_raises_when_built(self) -> None:
        """Reject a layer name that is not a plain name when the preset is built."""
        with pytest.raises(InvalidNameError) as info:
            PresetDef(layers=["../gfm"])
        assert (info.value.name, info.value.kind) == ("../gfm", "layer")

    @pytest.mark.parametrize(
        ("kwargs", "error", "match"),
        [
            pytest.param(
                {"roles": {"bold": {"template": "x"}}},
                TypeError,
                r"^PresetDef role 'bold' must be a TagDef",
                id="role-not-a-tagdef",
            ),
            pytest.param(
                {"roles": [("bold", TagDef(template="x"))]},
                TypeError,
                r"^PresetDef roles must map role names to TagDef",
                id="roles-not-a-mapping",
            ),
            pytest.param(
                {"roles": {"bold": TagDef(role="bold")}},
                ValueError,
                r"^Role 'bold' sets \['role'\]; presets only render roles",
                id="role-sets-role",
            ),
            pytest.param(
                {"roles": {"bold": TagDef(pattern="a", replace="b")}},
                ValueError,
                r"^Role 'bold' sets \['pattern', 'replace'\]",
                id="role-sets-regex",
            ),
            pytest.param(
                {"layers": "gfm"},
                TypeError,
                r"^PresetDef layers must be a list of preset names",
                id="layers-a-string",
            ),
            pytest.param(
                {"layers": [1]},
                TypeError,
                r"^PresetDef layer must be a preset name or a PresetDef",
                id="layer-not-a-name",
            ),
            pytest.param(
                {"syntax": "math"},
                TypeError,
                r"^PresetDef syntax must be a collection of strings",
                id="syntax-a-string",
            ),
            pytest.param(
                {"syntax": ["emoji"]},
                ValueError,
                r"^PresetDef names unknown syntax 'emoji'; valid values are ",
                id="unknown-syntax",
            ),
            pytest.param(
                {"hard_break": "<br>"},
                ValueError,
                r"^PresetDef has hard_break '<br>'; valid values are ",
                id="unknown-hard-break",
            ),
            pytest.param(
                {"hard_break": 0},
                TypeError,
                r"^PresetDef hard_break must be a string or None, got int: 0$",
                id="hard-break-not-a-string",
            ),
        ],
    )
    def test_rejected_when_built(
        self, kwargs: dict[str, Any], error: type[Exception], match: str
    ) -> None:
        """Raise where the preset is built, with the message a preset file gets."""
        with pytest.raises(error, match=match):
            PresetDef(**kwargs)

    @pytest.mark.parametrize(
        ("table", "role_def"),
        [
            pytest.param(
                'template = "x"\nraw = true\n',
                TagDef(template="x", raw=True),
                id="raw",
            ),
            pytest.param(
                'template = "x"\nreopen = false\n',
                TagDef(template="x", reopen=False),
                id="reopen",
            ),
            pytest.param(
                "self_closing = true\n", TagDef(self_closing=True), id="no-template"
            ),
        ],
    )
    def test_role_error_matches_a_preset_file(
        self, preset_dir: Path, table: str, role_def: TagDef
    ) -> None:
        """Give a role definition the message that the same table gets in a file."""
        _write_toml(preset_dir / "p.toml", f"[roles.bold]\n{table}")
        with pytest.raises(ValueError, match=r"^Role 'bold' ") as from_file:
            load_preset("p")
        with pytest.raises(ValueError, match=r"^Role 'bold' ") as from_code:
            PresetDef(roles={"bold": role_def})
        assert str(from_code.value) == str(from_file.value)


_LAYER_FILES = {
    "a": '[tags.p]\ntemplate = "p"\nself_closing = true\n\n'
    '[tags.q]\ntemplate = "q"\nself_closing = true\n',
    "b": 'exclude_tags = ["p"]\n\n[tags.r]\ntemplate = "r"\nself_closing = true\n',
    "c": '[tags.p]\ntemplate = "P"\nself_closing = true\n',
    "top": 'layers = ["a", "b", "c", "a"]\n',
}
"""Layers that define, remove and define again, so the order of the tags moves."""
_MERGED_ORDER = [("q", "q"), ("r", "r"), ("p", "p")]
"""The tags that ``_LAYER_FILES`` merge into, in order: ``p`` moves to the end."""
_NOT_A_STRING: Any = 1
"""A ``role`` of the wrong type, typed ``Any`` to reach the runtime check."""


class TestProfileDef:
    """Test profiles built in Python with ``ProfileDef``."""

    def test_builds_on_a_builtin_profile_by_name(self) -> None:
        """Take a built-in layer's tags, and add the profile's own."""
        profile = ProfileDef(
            layers=[Profile.PHPBB],
            tags={"kbd": TagDef(template="<kbd>{content}</kbd>")},
        )
        assert BBCode(profile).convert("[b]x[/b] [kbd]C[/kbd]") == "**x** <kbd>C</kbd>"

    def test_resolves_as_the_builtin_it_layers_on(self) -> None:
        """Take a built-in layer's tags in order, and its flags."""
        built = load_profile(ProfileDef(layers=[Profile.GAZELLE]), [])
        named = load_profile("gazelle", [])
        assert (
            list(built.tags.items()),
            built.html_entities,
            built.raw_ends_at_parent,
        ) == (list(named.tags.items()), named.html_entities, named.raw_ends_at_parent)

    @pytest.mark.parametrize(
        "name",
        [pytest.param("top", id="file"), pytest.param(None, id="profile-def")],
    )
    def test_file_layers_merge_in_order(self, tmp_path: Path, name: str | None) -> None:
        """Move a tag that is removed and defined again after the others."""
        _write_files(tmp_path, _LAYER_FILES)
        profile = name or ProfileDef(layers=["a", "b", "c", "a"])
        tags = load_profile(profile, [tmp_path]).tags
        assert [(n, t.template) for n, t in tags.items()] == _MERGED_ORDER

    def test_profile_def_layers_merge_as_files_do(self, tmp_path: Path) -> None:
        """Merge ``ProfileDef`` layers as the layer files that hold the same do."""
        _write_files(tmp_path, _LAYER_FILES)
        a = ProfileDef(
            tags={
                "p": TagDef(template="p", self_closing=True),
                "q": TagDef(template="q", self_closing=True),
            }
        )
        b = ProfileDef(
            exclude_tags=["p"], tags={"r": TagDef(template="r", self_closing=True)}
        )
        c = ProfileDef(tags={"p": TagDef(template="P", self_closing=True)})
        built = load_profile(ProfileDef(layers=[a, b, c, a]), [])
        assert list(built.tags.items()) == list(
            load_profile("top", [tmp_path]).tags.items()
        )
        assert [(n, t.template) for n, t in built.tags.items()] == _MERGED_ORDER

    def test_shared_layer_is_merged_once(self) -> None:
        """Merge a layer that two layers share once, so a chain of them is linear."""

        def chain(depth: int) -> ProfileDef:
            profile = ProfileDef(layers=["common"])
            for _ in range(depth):
                profile = ProfileDef(layers=[profile, profile])
            return profile

        assert_scales_linearly(
            chain, lambda profile: load_profile(profile, []), small=6, large=12
        )

    def test_builtin_layer_is_parsed_once(self) -> None:
        """Share a built-in layer's definitions between ``ProfileDef`` resolutions."""
        first = load_profile(ProfileDef(layers=["phpbb"]), []).tags["b"]
        assert load_profile(ProfileDef(layers=["phpbb"]), []).tags["b"] is first

    def test_reopen_false_spares_regex_and_kept_tags(self) -> None:
        """Turn off ``reopen`` but on a regex tag and a tag in ``keep_reopen``."""
        profile = ProfileDef(
            layers=["common"],
            reopen=False,
            tags={
                "z": TagDef(template="z{content}"),
                "k": TagDef(template="k{content}"),
                "y": TagDef(pattern="a", replace="b"),
            },
            keep_reopen=["k"],
        )
        tags = load_profile(profile, []).tags
        assert [tags[name].reopen for name in ("b", "z", "k", "y")] == [
            False,
            False,
            True,
            True,
        ]

    def test_keep_reopen_matches_a_tag_table_that_sets_reopen(
        self, tmp_path: Path
    ) -> None:
        """Keep a tag reopening on ``gazelle``, as ``reopen = true`` in a file does."""
        _write_toml(
            tmp_path / "mine.toml",
            'layers = ["gazelle"]\n\n[tags.zz]\nrole = "bold"\nreopen = true\n',
        )
        profile = ProfileDef(
            layers=[Profile.GAZELLE],
            tags={"zz": TagDef(role="bold")},
            keep_reopen=["zz"],
        )
        source = "[i]a[zz]b[/i]c[/zz]"
        assert BBCode(profile).convert(source) == BBCode(
            "mine", profile_dirs=[tmp_path]
        ).convert(source)

    def test_layer_file_tag_keeps_its_own_reopen(self, tmp_path: Path) -> None:
        """Keep the ``reopen`` of a layer file's tag whose table sets it."""
        _write_toml(
            tmp_path / "base.toml",
            '[tags.zz]\ntemplate = "z{content}"\nreopen = true\n',
        )
        profile = ProfileDef(layers=["base"], reopen=False)
        assert load_profile(profile, [tmp_path]).tags["zz"].reopen

    def test_markdown_preset_can_be_a_preset_def(self) -> None:
        """Render with the ``PresetDef`` that the profile names, by default."""
        preset = PresetDef(
            layers=["gfm"], roles={"bold": TagDef(template="__{content}__")}
        )
        profile = ProfileDef(layers=["common"], markdown_preset=preset)
        assert BBCode(profile).convert("[b]x[/b]") == "__x__"

    def test_unknown_tags_is_the_profiles_default(self) -> None:
        """Apply the profile's ``unknown_tags`` when the caller sets none."""
        profile = ProfileDef(layers=["common"], unknown_tags="strip")
        assert BBCode(profile).convert("[zz]x[/zz]") == "x"

    def test_stored_form_comes_from_a_layer(self) -> None:
        """Decode the stored form that a layer names."""
        bb = BBCode(ProfileDef(layers=[Profile.PHPBB]), stored=True)
        assert bb.convert("[b:1abcd2ef]x[/b:1abcd2ef]") == "**x**"

    def test_stored_without_a_stored_form_names_the_profile_def(self) -> None:
        """Name the ``ProfileDef`` when it has no stored form to decode."""
        with pytest.raises(
            ValueError, match=r"^The ProfileDef has no stored_form to decode$"
        ):
            BBCode(ProfileDef(layers=["common"]), stored=True)

    def test_layer_name_is_found_in_profile_dirs(self, tmp_path: Path) -> None:
        """Look a layer name up in ``profile_dirs`` before the built-ins."""
        _write_toml(tmp_path / "mine.toml", '[tags.z]\ntemplate = "Z{content}"\n')
        bb = BBCode(ProfileDef(layers=["mine"]), profile_dirs=[tmp_path])
        assert bb.convert("[z]x[/z]") == "Zx"

    def test_missing_layer_raises_when_bbcode_is_created(self) -> None:
        """Look a layer name up when ``BBCode`` is created, not when it is built."""
        profile = ProfileDef(layers=["no_such_profile"])
        with pytest.raises(ProfileNotFoundError) as info:
            BBCode(profile)
        assert info.value.name == "no_such_profile"

    def test_invalid_layer_name_raises_when_built(self) -> None:
        """Reject a layer name that is not a plain name when the profile is built."""
        with pytest.raises(InvalidNameError) as info:
            ProfileDef(layers=["../common"])
        assert (info.value.name, info.value.kind) == ("../common", "layer")

    def test_deep_copy_equals_the_original(self) -> None:
        """Copy a profile and what it holds whole, as ``pickle`` does."""
        inner = ProfileDef(layers=["common"], tags={"z": TagDef(template="z")})
        profile = ProfileDef(
            layers=[inner],
            exclude_tags=["b"],
            markdown_preset=PresetDef(layers=["gfm"]),
            reopen=False,
        )
        assert copy.deepcopy(profile) == profile

    @pytest.mark.parametrize(
        ("kwargs", "error", "match"),
        [
            pytest.param(
                {"tags": [("b", TagDef(template="x"))]},
                TypeError,
                r"^ProfileDef tags must map tag names to TagDef",
                id="tags-not-a-mapping",
            ),
            pytest.param(
                {"tags": {"b": {"template": "x"}}},
                TypeError,
                r"^ProfileDef tags\['b'\] must be a TagDef, got dict",
                id="tag-not-a-tagdef",
            ),
            pytest.param(
                {"layers": "common"},
                TypeError,
                r"^ProfileDef layers must be a list of profile names",
                id="layers-a-string",
            ),
            pytest.param(
                {"layers": [1]},
                TypeError,
                r"^ProfileDef layer must be a profile name or a ProfileDef",
                id="layer-not-a-name",
            ),
            pytest.param(
                {"layers": [ProfileDef(unknown_tags="strip")]},
                ValueError,
                r"^Layer 1 of the ProfileDef sets 'unknown_tags', which only the "
                r"profile that you select may set$",
                id="layer-sets-unknown-tags",
            ),
            pytest.param(
                {"exclude_tags": "b"},
                TypeError,
                r"^ProfileDef exclude_tags must be a collection of strings",
                id="exclude-tags-a-string",
            ),
            pytest.param(
                {"markdown_preset": 1},
                TypeError,
                r"^ProfileDef markdown_preset must be a preset name or a PresetDef",
                id="markdown-preset-not-a-preset",
            ),
            pytest.param(
                {"unknown_tags": "drop"},
                ValueError,
                r"^Invalid unknown_tags value: 'drop'",
                id="unknown-tags",
            ),
            pytest.param(
                {"reopen": "no"},
                TypeError,
                r"^'reopen' must be a boolean, got str: 'no'$",
                id="flag-not-a-boolean",
            ),
            pytest.param(
                {"stored_form": "nope"},
                ValueError,
                r"^Unknown stored_form 'nope'",
                id="unknown-stored-form",
            ),
            pytest.param(
                {"tags": {"z": TagDef(role=_NOT_A_STRING)}},
                TypeError,
                r"^Tag 'z': 'role' must be a string, got int$",
                id="role-not-a-string",
            ),
            pytest.param(
                {"tags": {"z": TagDef(template="z")}, "keep_reopen": ["z", "w"]},
                ValueError,
                r"^ProfileDef keep_reopen names 'w', which its tags don't define$",
                id="keep-reopen-undefined",
            ),
        ],
    )
    def test_rejected_when_built(
        self, kwargs: dict[str, Any], error: type[Exception], match: str
    ) -> None:
        """Raise where the profile is built, with the message a profile file gets."""
        with pytest.raises(error, match=match):
            ProfileDef(**kwargs)

    @pytest.mark.parametrize(
        ("table", "tag_def"),
        [
            pytest.param(
                "distribute = true\n", TagDef(distribute=True), id="no-template"
            ),
            pytest.param('pattern = "a"\n', TagDef(pattern="a"), id="regex-half"),
            pytest.param(
                'pattern = "a"\nreplace = "b"\nsub_pattern = "c"\n',
                TagDef(pattern="a", replace="b", sub_pattern="c"),
                id="sub-regex-half",
            ),
        ],
    )
    def test_tag_error_matches_a_profile_file(
        self, table: str, tag_def: TagDef
    ) -> None:
        """Give a tag definition the message that the same table gets in a file."""
        with pytest.raises(ValueError, match=r"^Tag 'z' ") as from_file:
            resolve_profile({"tags": {"z": tomllib.loads(table)}}, [])
        with pytest.raises(ValueError, match=r"^Tag 'z' ") as from_code:
            ProfileDef(tags={"z": tag_def})
        assert str(from_code.value) == str(from_file.value)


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
        "inline_code",
        "kbd",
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
        "list",
        "list_ordered",
        "list_item",
        "heading",
    }
)
_NOT_STANDARD = frozenset({("godot", "table"), ("godot_classref", "table")})
"""Tags named as a standard tag that mean something else on their platform.

Godot's ``[table=N]`` ends a row every N ``[cell]`` tags, which the
``table`` role, built from rows, can't render.
"""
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
        "list",
        "*",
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
            tag
            for tag in _STANDARD_TAGS & tags.keys()
            if tags[tag].role is None and (name, tag) not in _NOT_STANDARD
        )
        assert templated == []


class TestPresetSyntax:
    """Test the flavor extensions that presets declare in ``syntax``."""

    @pytest.mark.parametrize(
        ("preset", "expected"),
        [
            ("commonmark", set()),
            ("gfm", {"autolinks", "strikethrough", "tables"}),
            ("github", {"autolinks", "strikethrough", "tables", "math"}),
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
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        with pytest.raises(ValueError, match=r"unknown syntax 'emoji'"):
            resolve_preset("odd")

    @pytest.mark.parametrize(
        ("preset", "expected"),
        [
            ("commonmark", "\\"),
            ("gfm", "\\"),
            ("github", "\\"),
            ("reddit", "  "),
            ("obsidian", "  "),
        ],
    )
    def test_hard_break_comes_from_the_preset_or_its_layers(
        self, preset: str, expected: str
    ) -> None:
        """Take the preset's own ``hard_break``, or else its last layer's."""
        assert resolve_preset(preset).hard_break == expected

    def test_last_layer_with_a_hard_break_wins(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Take the hard break of the last layer that sets one."""
        role = '\n[roles.bold]\ntemplate = "**{content}**"\n'
        _write_toml(tmp_path / "a.toml", 'hard_break = "  "\n' + role)
        _write_toml(tmp_path / "b.toml", role)
        _write_toml(tmp_path / "c.toml", 'layers = ["a", "b"]\n' + role)
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        assert resolve_preset("c").hard_break == "  "

    def test_no_hard_break_gives_paragraphs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Give an empty hard break when no layer sets one."""
        _write_toml(
            tmp_path / "plain.toml", '[roles.bold]\ntemplate = "**{content}**"\n'
        )
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        assert resolve_preset("plain").hard_break == ""

    def test_invalid_layer_hard_break_raises_under_an_override(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject a layer's invalid ``hard_break`` that a later value would hide."""
        role = '\n[roles.bold]\ntemplate = "**{content}**"\n'
        _write_toml(tmp_path / "bad.toml", 'hard_break = "<br>"\n' + role)
        _write_toml(tmp_path / "good.toml", 'hard_break = "  "\n' + role)
        _write_toml(
            tmp_path / "top.toml",
            'layers = ["bad", "good"]\nhard_break = "\\\\"\n' + role,
        )
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        with pytest.raises(ValueError, match=r"Preset 'bad' has hard_break"):
            resolve_preset("top")

    @pytest.mark.parametrize("value", ['"<br>"', '" "', "1"])
    def test_unknown_hard_break_raises(
        self, value: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject a ``hard_break`` that is not a backslash, two spaces or empty."""
        _write_toml(
            tmp_path / "odd.toml",
            f'hard_break = {value}\n\n[roles.bold]\ntemplate = "**{{content}}**"\n',
        )
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        with pytest.raises(ValueError, match=r"Preset 'odd' has hard_break"):
            resolve_preset("odd")

    def test_layer_cycle_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject presets whose layers lead back to themselves."""
        _write_toml(tmp_path / "a.toml", 'layers = ["b"]\n')
        _write_toml(tmp_path / "b.toml", 'layers = ["a"]\n')
        monkeypatch.setattr(profiles_mod, "builtin_presets_path", lambda: tmp_path)
        with pytest.raises(CircularLayerError) as info:
            resolve_preset("a")
        assert (info.value.layer, info.value.chain) == ("b", ("b", "a"))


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

    def test_preset_def_layer_is_parsed_once(self) -> None:
        """Share a built-in layer's roles between ``PresetDef`` resolutions."""
        first = resolve_preset(PresetDef(layers=["gfm"])).roles["bold"]
        assert resolve_preset(PresetDef(layers=["gfm"])).roles["bold"] is first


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


def _profile_patterns() -> dict[str, str]:
    """Map each distinct pattern of the profiles to where it first appears.

    The profiles are the built-in ones and ``site``, which adds patterns
    that only a site's own profile writes, such as video embeds.
    """
    profiles = {name: load_profile(name, []) for name in ALL_PROFILES}
    profiles[SITE_PROFILE] = resolve_profile(tomllib.loads(SITE_TOML), [])
    found: dict[str, str] = {}
    for name, profile in profiles.items():
        for tag, tag_def in profile.tags.items():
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


_PROFILE_PATTERNS = _profile_patterns()


class TestProfilePatternsScaleLinearly:
    """Test that every regex pattern of a profile takes time linear in its input."""

    @pytest.mark.parametrize(
        ("pattern", "shape"),
        [
            pytest.param(pattern, shape, id=f"{where}-{shape}")
            for pattern, where in _PROFILE_PATTERNS.items()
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
