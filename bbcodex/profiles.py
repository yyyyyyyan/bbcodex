"""Load, merge, and resolve BBCode profile configurations."""

from __future__ import annotations

import dataclasses
import functools
import importlib.resources
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast, get_args

from bbcodex.escape import SYNTAX_EXTENSIONS
from bbcodex.exceptions import (
    CircularLayerError,
    InvalidNameError,
    PresetNotFoundError,
    ProfileNotFoundError,
)
from bbcodex.transform import (
    REGEX_FIELDS,
    ROLE_COMPATIBLE_FIELDS,
    TagDef,
    TEMPLATE_FIELDS,
    UnknownTagStrategy,
)

_VALID_UNKNOWN_TAGS = frozenset(get_args(UnknownTagStrategy))
_ROLE_FORBIDDEN_FIELDS = frozenset(REGEX_FIELDS) | {"raw", "role"}
_FORBIDDEN_NAME_CHARS = frozenset("/\\:")
_WINDOWS_DEVICE_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"{device}{number}" for device in ("com", "lpt") for number in range(1, 10)}
)
_TAGS_SECTION = "tags"
_ROLES_SECTION = "roles"
_SYNTAX_KEY = "syntax"


@dataclass(frozen=True, slots=True)
class ResolvedProfile:
    """Represent a fully resolved profile ready for use by the transform engine.

    :param tags: Immutable mapping of tag name to tag definition.
    :param self_closing_tags: Set of tag names that are self-closing.
    :param raw_tags: Set of tag names whose content is not parsed as BBCode.
    :param unknown_tags: How to handle unknown tags: ``passthrough``,
        ``strip``, or ``error``.
    :param default_preset: Preset to use when the caller names none
        (the profile's ``markdown_preset``), or ``None``.
    """

    tags: MappingProxyType[str, TagDef]
    self_closing_tags: frozenset[str]
    raw_tags: frozenset[str]
    unknown_tags: UnknownTagStrategy
    default_preset: str | None = None


@dataclass(frozen=True, slots=True)
class ResolvedPreset:
    """Represent a preset with its layers resolved.

    :param roles: Role definitions keyed by role name.
    :param syntax: The flavor extensions, from
        ``bbcodex.escape.SYNTAX_EXTENSIONS``, that the preset's Markdown
        reads as syntax.
    """

    roles: dict[str, TagDef]
    syntax: frozenset[str]


def load_profile(
    name: str,
    profile_dirs: list[Path],
) -> ResolvedProfile:
    """Load and resolve a profile by name.

    Search ``profile_dirs`` in order, with built-in profiles as the last
    fallback. The first match wins for file location. The layers of a
    profile from ``profile_dirs`` are searched in ``profile_dirs`` first,
    then among the built-in profiles. The layers of a built-in profile are
    built-in profiles only, also when a profile from ``profile_dirs`` builds
    on it, so a ``common.toml`` in ``profile_dirs`` does not change
    ``xenforo``. A profile name or layer name that is not a plain name
    raises ``InvalidNameError``. A built-in profile is parsed once per
    process.

    :param name: Profile name (without ``.toml`` extension).
    :param profile_dirs: Directories to search, in priority order.
    :returns: The fully resolved profile.
    """
    if profile_dirs:
        path = _find_profile_file(name, profile_dirs)
        if path.parent != _builtin_profiles_path():
            with path.open("rb") as f:
                profile_data = tomllib.load(f)
            return resolve_profile(profile_data, profile_dirs)
    return _load_builtin_profile(_builtin_profiles_path(), name)


def load_preset(name: str) -> dict[str, TagDef]:
    """Load a markdown preset's role definitions by name.

    Presets are built-in TOML files that define, in ``[roles.<name>]``
    tables, how each semantic role renders in a specific Markdown flavor.
    A preset may declare ``layers`` to inherit roles from other presets.

    :param name: Preset name (e.g. ``gfm``, ``reddit``).
    :returns: Role definitions keyed by role name.
    """
    return resolve_preset(name).roles


def resolve_preset(name: str) -> ResolvedPreset:
    """Load a markdown preset's role definitions and flavor syntax by name.

    The syntax is the union of the preset's ``syntax`` list and those of
    the presets it layers on, read in the same walk as the roles.

    :param name: Preset name (e.g. ``gfm``, ``reddit``).
    :returns: The preset's roles and syntax.
    :raises InvalidNameError: If ``name`` is not a plain name.
    :raises PresetNotFoundError: If the preset or one of its layers is
        not found.
    """
    if not is_valid_name(name):
        raise InvalidNameError(name, "preset")
    directory = _builtin_presets_path()
    if not (directory / f"{name}.toml").is_file():
        raise PresetNotFoundError(name)
    roles, syntax = _load_builtin_preset(directory, name)
    return ResolvedPreset(dict(roles), syntax)


def _syntax_of(name: str, data: dict[str, Any]) -> set[str]:
    """Read one preset file's ``syntax`` list.

    :param name: Preset or layer name, for the error message.
    :param data: Parsed TOML content of the file.
    :returns: The extension names it lists.
    :raises ValueError: If a name is not in ``SYNTAX_EXTENSIONS``.
    """
    syntax = set(_validate_string_list(data, _SYNTAX_KEY))
    unknown = sorted(syntax - SYNTAX_EXTENSIONS)
    if unknown:
        msg = (
            f"Preset '{name}' names unknown syntax {unknown}; "
            f"valid values are {sorted(SYNTAX_EXTENSIONS)}"
        )
        raise ValueError(msg)
    return syntax


def resolve_profile(
    profile_data: dict[str, Any],
    profile_dirs: list[Path],
) -> ResolvedProfile:
    """Resolve a parsed profile TOML dict into a ``ResolvedProfile``.

    Handle layer merging, inline tag overrides, and ``exclude_tags``
    removal. The profile's ``markdown_preset`` is recorded as its default
    preset; it contributes no tags.

    :param profile_data: Parsed TOML content of the profile file.
    :param profile_dirs: Directories to search for layers.
    :returns: The fully resolved profile.
    :raises TypeError: If ``markdown_preset`` is not a string.
    """
    default_preset = profile_data.get("markdown_preset")
    if default_preset is not None and not isinstance(default_preset, str):
        msg = (
            "'markdown_preset' must be a string, "
            f"got {type(default_preset).__name__}: {default_preset!r}"
        )
        raise TypeError(msg)

    tags = _resolve_layers(
        profile_data,
        profile_dirs,
        _builtin_profiles_path(),
        (),
        _TAGS_SECTION,
    )
    tags.update(_parse_section(profile_data, _TAGS_SECTION))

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
        default_preset=default_preset,
    )


@functools.cache
def _load_builtin_profile(directory: Path, name: str) -> ResolvedProfile:
    """Load a built-in profile once per directory and name.

    The result is immutable, so every caller can share it. A failure is not
    cached.
    """
    path = _find_toml_file(name, [], directory, "profile")
    with path.open("rb") as f:
        profile_data = tomllib.load(f)
    return resolve_profile(profile_data, [])


@functools.cache
def _load_builtin_preset(
    directory: Path, name: str
) -> tuple[MappingProxyType[str, TagDef], frozenset[str]]:
    """Load a built-in preset's roles and syntax once per directory and name.

    The result is immutable, so every caller can share it. A failure is not
    cached.
    """
    with (directory / f"{name}.toml").open("rb") as f:
        data = tomllib.load(f)

    _validate_layer_keys(name, data, _ROLES_SECTION)
    syntax = _syntax_of(name, data)
    try:
        roles = _resolve_layers(data, [directory], None, (), _ROLES_SECTION, syntax)
    except ProfileNotFoundError as exc:
        raise PresetNotFoundError(exc.name) from exc
    roles.update(_parse_section(data, _ROLES_SECTION))
    return MappingProxyType(roles), frozenset(syntax)


def _find_profile_file(name: str, profile_dirs: list[Path]) -> Path:
    """Find a profile TOML file by name across search directories.

    Search ``profile_dirs`` in order, then built-in profiles as fallback.

    :param name: Profile name (without ``.toml`` extension).
    :param profile_dirs: Directories to search.
    :returns: Path to the profile TOML file.
    """
    return _find_toml_file(name, profile_dirs, _builtin_profiles_path(), "profile")


def is_valid_name(name: str) -> bool:
    """Report whether ``name`` is a plain profile, preset, or layer name.

    A plain name stays inside the directory it is looked up in. It is not
    empty, does not start with ``.`` (which rules out ``.`` and ``..``),
    equals its own final path component, contains no slash, backslash or
    colon and no control character, and is not a Windows device name such
    as ``nul``. Letters in any script, digits, ``.``, ``_`` and ``-`` are
    fine.

    :param name: The name to check.
    :returns: ``True`` if ``name`` is a plain name.
    """
    return (
        name != ""
        and not name.startswith(".")
        and Path(name).name == name
        and name.split(".", 1)[0].casefold() not in _WINDOWS_DEVICE_NAMES
        and not any(
            char in _FORBIDDEN_NAME_CHARS or unicodedata.category(char)[0] == "C"
            for char in name
        )
    )


def _find_toml_file(
    name: str,
    search_dirs: list[Path],
    builtin_fallback: Path | None,
    kind: str,
) -> Path:
    """Find a TOML file by name across search directories.

    Reject a name that is not a plain name before it touches the file
    system. The directories themselves are trusted: a symbolic link inside
    one is followed, so a link can lead to a file outside it.

    :param name: File stem (without ``.toml`` extension).
    :param search_dirs: Directories to search, in priority order.
    :param builtin_fallback: Optional built-in directory to search last.
    :param kind: What the name identifies, for the error message.
    :returns: Path to the TOML file.
    :raises InvalidNameError: If ``name`` is not a plain name.
    :raises ProfileNotFoundError: If not found in any directory.
    """
    if not is_valid_name(name):
        raise InvalidNameError(name, kind)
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


def _resolve_layers(
    profile_data: dict[str, Any],
    search_dirs: list[Path],
    builtin_fallback: Path | None,
    path: tuple[Path, ...],
    section: str,
    syntax: set[str] | None = None,
) -> dict[str, TagDef]:
    """Recursively resolve layers, merging definitions with last-writer-wins.

    The layers of a layer that is a built-in file are looked up among the
    built-ins only.

    :param profile_data: Parsed TOML content of a profile, preset, or layer.
    :param search_dirs: Directories to search for layers.
    :param builtin_fallback: Optional built-in directory to search last.
    :param path: Ordered layer files already in the resolution chain, for
        cycle detection and deterministic error messages. Files, not names:
        a user's ``common.toml`` and the built-in one are different layers.
    :param section: Table holding the definitions: ``tags`` for profiles,
        ``roles`` for presets.
    :param syntax: For presets, the set that each layer's ``syntax`` list is
        added to, in place.
    :returns: Merged definitions from all layers.
    :raises CircularLayerError: If a circular dependency is detected.
    """
    layers = _validate_string_list(profile_data, "layers")
    accumulated: dict[str, TagDef] = {}

    for layer_name in layers:
        layer_path = _find_toml_file(layer_name, search_dirs, builtin_fallback, "layer")
        if layer_path in path:
            raise CircularLayerError(layer_name, tuple(p.stem for p in path))

        with layer_path.open("rb") as f:
            layer_data = tomllib.load(f)

        _validate_layer_keys(layer_name, layer_data, section)
        if syntax is not None:
            syntax |= _syntax_of(layer_name, layer_data)

        new_path = (*path, layer_path)
        inner = _resolve_layers(
            layer_data,
            [] if layer_path.parent == builtin_fallback else search_dirs,
            builtin_fallback,
            new_path,
            section,
            syntax,
        )
        accumulated.update(inner)

        accumulated.update(_parse_section(layer_data, section))

    return accumulated


def _validate_layer_keys(
    layer_name: str, layer_data: dict[str, Any], section: str
) -> None:
    """Raise ``ValueError`` if a layer file contains unsupported top-level keys.

    :param layer_name: Layer or preset name (for error messages).
    :param layer_data: Parsed TOML content of the file.
    :param section: Table holding the definitions (``tags`` or ``roles``).
    :raises ValueError: If unsupported keys are found.
    """
    allowed = {"description", "layers", section}
    if section == _ROLES_SECTION:
        allowed.add(_SYNTAX_KEY)
    unsupported = layer_data.keys() - allowed
    if unsupported:
        kind = "Preset" if section == _ROLES_SECTION else "Layer"
        msg = (
            f"{kind} '{layer_name}' contains unsupported top-level keys: "
            f"{sorted(unsupported)}. {kind}s only support {sorted(allowed)}."
        )
        raise ValueError(msg)


def _parse_section(data: dict[str, Any], section: str) -> dict[str, TagDef]:
    """Parse all entries in a ``[tags]`` or ``[roles]`` TOML table.

    :param data: Parsed TOML dict containing an optional ``section`` key.
    :param section: ``tags`` (profile tag definitions) or ``roles``
        (preset role definitions).
    :returns: Mapping of tag or role name to ``TagDef``.
    """
    parse = _parse_role_def if section == _ROLES_SECTION else _parse_tag_def
    return {name: parse(name, config) for name, config in data.get(section, {}).items()}


def _parse_role_def(name: str, config: dict[str, Any]) -> TagDef:
    """Convert a TOML ``[roles.x]`` dict from a preset to a ``TagDef``.

    A role definition is a template-mode definition. Parsing behaviour
    (``raw``) and regex passes belong to the profile, so presets may not
    set them.

    :param name: Role name (for error messages).
    :param config: The TOML dict for this role.
    :returns: A ``TagDef`` instance.
    :raises ValueError: If the role definition sets a forbidden field or
        has no template.
    """
    forbidden = sorted(_ROLE_FORBIDDEN_FIELDS & config.keys())
    if forbidden:
        msg = (
            f"Role '{name}' sets {forbidden}; presets only render roles, "
            "so set these on the profile's tag instead"
        )
        raise ValueError(msg)
    if not config.keys() & TEMPLATE_FIELDS:
        msg = f"Role '{name}' has no template fields"
        raise ValueError(msg)
    return _parse_tag_def(name, config, label="Role")


def _parse_tag_def(name: str, config: dict[str, Any], *, label: str = "Tag") -> TagDef:
    """Convert a TOML ``[tags.x]`` dict to a ``TagDef``.

    Validate that the tag definition uses exactly one of role, template,
    or regex mode.

    :param name: Tag name (for error messages).
    :param config: The TOML dict for this tag.
    :param label: What the error messages call the definition: ``Tag``, or
        ``Role`` for a preset's ``[roles.x]`` table.
    :returns: A ``TagDef`` instance.
    :raises ValueError: If the tag definition is invalid.
    """
    if "role" in config:
        return _parse_role_tag(name, config)

    has_template = bool(config.keys() & TEMPLATE_FIELDS)
    has_regex = bool(config.keys() & REGEX_FIELDS)

    if has_regex and not has_template:
        has_pattern = "pattern" in config
        has_replace = "replace" in config
        if has_pattern != has_replace:
            missing = "replace" if has_pattern else "pattern"
            msg = f"{label} '{name}' has regex mode but is missing '{missing}'"
            raise ValueError(msg)

        has_sub_pattern = "sub_pattern" in config
        has_sub_replace = "sub_replace" in config
        if has_sub_pattern != has_sub_replace:
            missing = "sub_replace" if has_sub_pattern else "sub_pattern"
            msg = f"{label} '{name}' has regex mode but is missing '{missing}'"
            raise ValueError(msg)

    if not has_template and not has_regex and not config.get("self_closing", False):
        msg = f"{label} '{name}' has no template or regex fields"
        raise ValueError(msg)

    kwargs: dict[str, Any] = {
        f.name: config[f.name] for f in dataclasses.fields(TagDef) if f.name in config
    }
    try:
        return TagDef(**kwargs)
    except ValueError as exc:
        msg = f"{label} '{name}': {exc}"
        raise ValueError(msg) from exc


def _parse_role_tag(name: str, config: dict[str, Any]) -> TagDef:
    """Convert a role-mode TOML ``[tags.x]`` dict to a ``TagDef``.

    :param name: Tag name (for error messages).
    :param config: The TOML dict for this tag; it contains ``role``.
    :returns: A role-mode ``TagDef``.
    :raises ValueError: If any field besides ``raw`` and ``self_closing``
        is set alongside ``role``.
    :raises TypeError: If ``role`` is not a string.
    """
    role = config["role"]
    if not isinstance(role, str):
        msg = f"Tag '{name}': 'role' must be a string, got {type(role).__name__}"
        raise TypeError(msg)
    extra = sorted(config.keys() - ROLE_COMPATIBLE_FIELDS)
    if extra:
        msg = (
            f"Tag '{name}' sets role '{role}' and also {extra}; the preset "
            f"renders the role, so remove {extra} or remove 'role'"
        )
        raise ValueError(msg)
    return TagDef(
        role=role,
        raw=config.get("raw", False),
        self_closing=config.get("self_closing", False),
    )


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
    return cast("list[str]", value)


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
