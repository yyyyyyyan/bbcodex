"""Load, merge, and resolve BBCode profile configurations."""

from __future__ import annotations

import dataclasses
import importlib.resources
import tomllib
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast, get_args

from bbcodex.exceptions import (
    CircularLayerError,
    PresetNotFoundError,
    ProfileNotFoundError,
)
from bbcodex.transform import TagDef, UnknownTagStrategy

_TAG_DEF_FIELDS = frozenset(f.name for f in dataclasses.fields(TagDef))
# Convention: all template-mode fields on TagDef are named "template*".
_TEMPLATE_FIELDS = frozenset(
    name for name in _TAG_DEF_FIELDS if name.startswith("template")
)
_REGEX_FIELDS = frozenset({"pattern", "replace", "sub_pattern", "sub_replace"})
_VALID_UNKNOWN_TAGS = frozenset(get_args(UnknownTagStrategy))


@dataclass(frozen=True, slots=True)
class ResolvedProfile:
    """Represent a fully resolved profile ready for use by the transform engine.

    :param tags: Immutable mapping of tag name to tag definition.
    :param self_closing_tags: Set of tag names that are self-closing.
    :param raw_tags: Set of tag names whose content is not parsed as BBCode.
    :param unknown_tags: How to handle unknown tags: ``passthrough``,
        ``strip``, or ``error``.
    """

    tags: MappingProxyType[str, TagDef]
    self_closing_tags: frozenset[str]
    raw_tags: frozenset[str]
    unknown_tags: UnknownTagStrategy


def load_profile(
    name: str,
    profile_dirs: list[Path],
) -> ResolvedProfile:
    """Load and resolve a profile by name.

    Search ``profile_dirs`` in order, with built-in profiles as the last
    fallback. The first match wins for file location; layer resolution then
    searches all dirs.

    :param name: Profile name (without ``.toml`` extension).
    :param profile_dirs: Directories to search, in priority order.
    :returns: The fully resolved profile.
    """
    path = _find_profile_file(name, profile_dirs)
    with path.open("rb") as f:
        profile_data = tomllib.load(f)
    return resolve_profile(profile_data, profile_dirs)


def load_preset(name: str) -> dict[str, TagDef]:
    """Load a markdown preset by name.

    Presets are built-in TOML files that define how tags render in a
    specific Markdown flavor. A preset may declare ``layers`` to inherit
    tag definitions from other presets.

    :param name: Preset name (e.g. ``gfm``, ``reddit``).
    :returns: Tag definitions from the preset.
    :raises PresetNotFoundError: If the preset is not found.
    """
    preset_path = _builtin_presets_path() / f"{name}.toml"
    if not preset_path.is_file():
        raise PresetNotFoundError(name)
    with preset_path.open("rb") as f:
        data = tomllib.load(f)

    try:
        tags = _resolve_layers(data, [_builtin_presets_path()], None, frozenset(), ())
    except ProfileNotFoundError as exc:
        raise PresetNotFoundError(exc.name) from exc
    tags.update(_parse_tags_section(data))
    return tags


def resolve_profile(
    profile_data: dict[str, Any],
    profile_dirs: list[Path],
) -> ResolvedProfile:
    """Resolve a parsed profile TOML dict into a ``ResolvedProfile``.

    Handle layer merging, preset application, inline tag overrides,
    and ``exclude_tags`` removal.

    :param profile_data: Parsed TOML content of the profile file.
    :param profile_dirs: Directories to search for layers.
    :returns: The fully resolved profile.
    """
    tags: dict[str, TagDef] = {}

    preset_name = profile_data.get("markdown_preset")
    if preset_name is not None:
        tags.update(load_preset(preset_name))

    layer_tags = _resolve_layers(
        profile_data, profile_dirs, _builtin_profiles_path(), frozenset(), ()
    )
    tags.update(layer_tags)

    tags.update(_parse_tags_section(profile_data))

    exclude = _validate_string_list(profile_data, "exclude_tags")
    for tag_name in exclude:
        tags.pop(tag_name, None)

    self_closing = frozenset(
        name for name, tag_def in tags.items() if tag_def.self_closing
    )
    raw = frozenset(name for name, tag_def in tags.items() if tag_def.raw)

    unknown_tags = _validate_unknown_tags(
        profile_data.get("unknown_tags", "passthrough")
    )

    return ResolvedProfile(
        tags=MappingProxyType(tags),
        self_closing_tags=self_closing,
        raw_tags=raw,
        unknown_tags=unknown_tags,
    )


def _find_profile_file(name: str, profile_dirs: list[Path]) -> Path:
    """Find a profile TOML file by name across search directories.

    Search ``profile_dirs`` in order, then built-in profiles as fallback.

    :param name: Profile name (without ``.toml`` extension).
    :param profile_dirs: Directories to search.
    :returns: Path to the profile TOML file.
    """
    return _find_toml_file(name, profile_dirs, _builtin_profiles_path())


def _find_toml_file(
    name: str,
    search_dirs: list[Path],
    builtin_fallback: Path | None,
) -> Path:
    """Find a TOML file by name across search directories.

    :param name: File stem (without ``.toml`` extension).
    :param search_dirs: Directories to search, in priority order.
    :param builtin_fallback: Optional built-in directory to search last.
    :returns: Path to the TOML file.
    :raises ProfileNotFoundError: If not found in any directory.
    """
    filename = f"{name}.toml"
    for directory in search_dirs:
        candidate = directory / filename
        if candidate.is_file():
            return candidate
    if builtin_fallback is not None:
        builtin = builtin_fallback / filename
        if builtin.is_file():
            return builtin
    raise ProfileNotFoundError(name)


_LAYER_ALLOWED_KEYS = frozenset({"description", "layers", "tags"})


def _resolve_layers(
    profile_data: dict[str, Any],
    search_dirs: list[Path],
    builtin_fallback: Path | None,
    seen: frozenset[str],
    path: tuple[str, ...],
) -> dict[str, TagDef]:
    """Recursively resolve layers, merging tags with last-writer-wins.

    :param profile_data: Parsed TOML content of a profile/layer.
    :param search_dirs: Directories to search for layers.
    :param builtin_fallback: Optional built-in directory to search last.
    :param seen: Layer names already in the resolution chain (cycle detection).
    :param path: Ordered resolution path for deterministic error messages.
    :returns: Merged tag definitions from all layers.
    :raises CircularLayerError: If a circular dependency is detected.
    """
    layers = _validate_string_list(profile_data, "layers")
    accumulated: dict[str, TagDef] = {}

    for layer_name in layers:
        if layer_name in seen:
            raise CircularLayerError(layer_name, path)

        layer_path = _find_toml_file(layer_name, search_dirs, builtin_fallback)
        with layer_path.open("rb") as f:
            layer_data = tomllib.load(f)

        _validate_layer_keys(layer_name, layer_data)

        new_path = (*path, layer_name)
        inner_tags = _resolve_layers(
            layer_data, search_dirs, builtin_fallback, seen | {layer_name}, new_path
        )
        accumulated.update(inner_tags)

        accumulated.update(_parse_tags_section(layer_data))

    return accumulated


def _validate_layer_keys(layer_name: str, layer_data: dict[str, Any]) -> None:
    """Raise ``ValueError`` if a layer file contains unsupported top-level keys.

    :param layer_name: Layer name (for error messages).
    :param layer_data: Parsed TOML content of the layer file.
    :raises ValueError: If unsupported keys are found.
    """
    unsupported = layer_data.keys() - _LAYER_ALLOWED_KEYS
    if unsupported:
        allowed = sorted(_LAYER_ALLOWED_KEYS)
        msg = (
            f"Layer '{layer_name}' contains unsupported top-level keys: "
            f"{sorted(unsupported)}. Layers only support {allowed}."
        )
        raise ValueError(msg)


def _parse_tags_section(data: dict[str, Any]) -> dict[str, TagDef]:
    """Parse all entries in a ``[tags]`` TOML section into ``TagDef`` instances.

    :param data: Parsed TOML dict containing an optional ``tags`` key.
    :returns: Mapping of tag name to ``TagDef``.
    """
    return {
        tag_name: _parse_tag_def(tag_name, config)
        for tag_name, config in data.get("tags", {}).items()
    }


def _parse_tag_def(name: str, config: dict[str, Any]) -> TagDef:
    """Convert a TOML ``[tags.x]`` dict to a ``TagDef``.

    Validate that the tag definition uses either template mode or regex mode,
    not both.

    :param name: Tag name (for error messages).
    :param config: The TOML dict for this tag.
    :returns: A ``TagDef`` instance.
    :raises ValueError: If the tag definition is invalid.
    """
    has_template = bool(_TEMPLATE_FIELDS & config.keys())
    has_regex = bool(_REGEX_FIELDS & config.keys())

    if has_template and has_regex:
        msg = f"Tag '{name}' mixes template and regex fields"
        raise ValueError(msg)

    if has_regex:
        has_pattern = "pattern" in config
        has_replace = "replace" in config
        if has_pattern != has_replace:
            missing = "replace" if has_pattern else "pattern"
            msg = f"Tag '{name}' has regex mode but is missing '{missing}'"
            raise ValueError(msg)

        has_sub_pattern = "sub_pattern" in config
        has_sub_replace = "sub_replace" in config
        if has_sub_pattern != has_sub_replace:
            missing = "sub_replace" if has_sub_pattern else "sub_pattern"
            msg = f"Tag '{name}' has regex mode but is missing '{missing}'"
            raise ValueError(msg)

    if not has_template and not has_regex and not config.get("self_closing", False):
        msg = f"Tag '{name}' has no template or regex fields"
        raise ValueError(msg)

    kwargs: dict[str, Any] = {
        f.name: config[f.name] for f in dataclasses.fields(TagDef) if f.name in config
    }
    return TagDef(**kwargs)


def _validate_string_list(data: dict[str, Any], key: str) -> list[str]:
    """Validate that a TOML key is a list of strings, defaulting to empty.

    :param data: Parsed TOML dict.
    :param key: The key to validate.
    :returns: The validated list.
    :raises TypeError: If the value is not a list of strings.
    """
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        msg = (
            f"'{key}' must be a list of strings, got {type(value).__name__}: {value!r}"
        )
        raise TypeError(msg)
    return value


def _validate_unknown_tags(value: object) -> UnknownTagStrategy:
    """Validate and return an ``unknown_tags`` strategy value.

    :param value: The raw value from TOML config.
    :returns: The validated strategy.
    :raises TypeError: If the value is not a string.
    :raises ValueError: If the value is not a valid strategy.
    """
    if not isinstance(value, str):
        msg = f"'unknown_tags' must be a string, got {type(value).__name__}: {value!r}"
        raise TypeError(msg)
    if value not in _VALID_UNKNOWN_TAGS:
        valid = sorted(_VALID_UNKNOWN_TAGS)
        msg = f"Invalid unknown_tags value: {value!r} (expected one of {valid})"
        raise ValueError(msg)
    return cast("UnknownTagStrategy", value)


def _builtin_profiles_path() -> Path:
    """Return the path to built-in profile TOML files."""
    return Path(str(importlib.resources.files("bbcodex.builtins.profiles")))


def _builtin_presets_path() -> Path:
    """Return the path to built-in preset TOML files."""
    return Path(str(importlib.resources.files("bbcodex.builtins.presets")))
