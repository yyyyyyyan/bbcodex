"""Load, merge, and resolve BBCode profile configurations."""

from __future__ import annotations

import functools
import importlib.resources
import tomllib
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast, get_args, override, TYPE_CHECKING

from bbcodex.escape import SYNTAX_EXTENSIONS
from bbcodex.exceptions import (
    CircularLayerError,
    InvalidNameError,
    PresetNotFoundError,
    ProfileNotFoundError,
)
from bbcodex.stored import STORED_FORMS
from bbcodex.transform import (
    quoted_names,
    REGEX_FIELDS,
    ROLE_COMPATIBLE_FIELDS,
    TagDef,
    TEMPLATE_FIELDS,
    UnknownTagStrategy,
    VARIANT_FIELDS,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from collections.abc import Set as AbstractSet

_VALID_UNKNOWN_TAGS = frozenset(get_args(UnknownTagStrategy))
_ROLE_FORBIDDEN_FIELDS = frozenset(REGEX_FIELDS) | (
    ROLE_COMPATIBLE_FIELDS - {"self_closing"}
)
_FORBIDDEN_NAME_CHARS = frozenset("/\\:")
_WINDOWS_DEVICE_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"{device}{number}" for device in ("com", "lpt") for number in range(1, 10)}
)
_TAGS_SECTION = "tags"
_ROLES_SECTION = "roles"
_SYNTAX_KEY = "syntax"
_EXCLUDE_KEY = "exclude_tags"
_PROFILE_FLAGS = {"html_entities": False, "raw_ends_at_parent": False, "reopen": True}
"""The flags that a profile or a layer may set, with their defaults."""
_STORED_FORM_KEY = "stored_form"
_HARD_BREAK_KEY = "hard_break"
HARD_BREAKS = ("\\", "  ", "")
"""The values a preset's ``hard_break`` may take: a backslash, two spaces, or none."""
_TAG_DEF_FIELDS = frozenset(f.name for f in fields(TagDef))
_REGEX_PAIRS = (("pattern", "replace"), ("sub_pattern", "sub_replace"))


class Profile(StrEnum):
    """Names that match the built-in profiles.

    Each member is named for a profile in upper case, such as
    ``Profile.BBCODE_ORG`` for ``bbcode_org``. [Built-in
    profiles][built-in-profiles] lists them. A member is a string equal to
    the profile's name, so it goes wherever a profile name does:
    ``BBCode(Profile.PHPBB)`` is ``BBCode("phpbb")``. Like the name, it
    loads a profile of that name from ``profile_dirs`` when one is there.
    """

    COMMON = "common"
    BBCODE_ORG = "bbcode_org"
    PHPBB = "phpbb"
    XENFORO = "xenforo"
    VBULLETIN = "vbulletin"
    GAZELLE = "gazelle"
    UNIT3D = "unit3d"


class Preset(StrEnum):
    """The names of the built-in presets.

    Each member is named for a preset in upper case, such as
    ``Preset.COMMONMARK`` for ``commonmark``. [Built-in
    presets][built-in-presets] lists them. A member is a string equal to the
    preset's name, so it goes wherever a preset name does:
    ``BBCode(preset=Preset.REDDIT)`` is ``BBCode(preset="reddit")``.
    """

    COMMONMARK = "commonmark"
    GFM = "gfm"
    GITHUB = "github"
    REDDIT = "reddit"
    OBSIDIAN = "obsidian"


@dataclass(frozen=True, slots=True)
class ResolvedProfile:
    """Represent a fully resolved profile ready for use by the transform engine.

    :param tags: Immutable mapping of tag name to tag definition.
    :param unknown_tags: How to handle unknown tags: ``passthrough``,
        ``strip``, or ``error``.
    :param default_preset: Preset to use when the caller names none
        (the profile's ``markdown_preset``), or ``None``.
    :param html_entities: Whether the profile's text is HTML-escaped once,
        so that ``convert`` decodes its entities (the ``html_entities``
        key).
    :param raw_ends_at_parent: Whether the content of a raw tag ends at
        the closing tag of a tag open around it, before its own closing
        tag (the ``raw_ends_at_parent`` key).
    :param stored_form: The form in which the platform stores its posts,
        a key of ``bbcodex.stored.STORED_FORMS``, or ``None`` (the
        ``stored_form`` key).
    """

    tags: MappingProxyType[str, TagDef]
    unknown_tags: UnknownTagStrategy
    default_preset: str | None = None
    html_entities: bool = False

    raw_ends_at_parent: bool = False
    stored_form: str | None = None


@dataclass(slots=True)
class _Flags:
    """Collect the flags of a profile and its layers, a later file over an earlier one.

    :param values: The value of each flag that a file sets.
    :param own_reopen: The tags whose definition, in the last file that
        defines them, sets ``reopen`` itself, so the profile's ``reopen``
        doesn't change them.
    :param stored_form: The ``stored_form`` of the last file that sets one.
    """

    values: dict[str, bool] = field(default_factory=dict)
    own_reopen: set[str] = field(default_factory=set)
    stored_form: str | None = None

    def read(self, data: dict[str, Any]) -> None:
        """Take the flags and the tag definitions of a file, after its layers.

        A ``stored_form`` that is not a string raises ``TypeError``, and one
        that names no stored form raises ``ValueError``.

        :param data: The parsed TOML content of the file.
        :raises TypeError: If a flag is not a boolean.
        """
        for key in sorted(_PROFILE_FLAGS.keys() & data.keys()):
            value = data[key]
            if not isinstance(value, bool):
                msg = (
                    f"'{key}' must be a boolean, got {type(value).__name__}: {value!r}"
                )
                raise TypeError(msg)
            self.values[key] = value
        if _STORED_FORM_KEY in data:
            self.stored_form = _stored_form_of(data[_STORED_FORM_KEY])
        for name, config in data.get(_TAGS_SECTION, {}).items():
            if "reopen" in config:
                self.own_reopen.add(name)
            else:
                self.own_reopen.discard(name)

    def get(self, key: str) -> bool:
        """Return a flag's value, or its default when no file sets it."""
        return self.values.get(key, _PROFILE_FLAGS[key])

    def apply(self, tags: dict[str, TagDef]) -> dict[str, TagDef]:
        """Return the tags, with ``reopen = false`` where the profile says so.

        The profile's ``reopen`` goes on each tag but a regex tag and a tag
        whose own definition sets ``reopen``.

        :param tags: The resolved tag definitions.
        :returns: The definitions, changed where the profile's value applies.
        """
        reopen = self.get("reopen")
        return {
            name: tag
            if reopen or tag.pattern is not None or name in self.own_reopen
            else replace(tag, reopen=False)
            for name, tag in tags.items()
        }


def _stored_form_of(value: object) -> str:
    """Check a ``stored_form`` value against the stored forms that bbcodex decodes."""
    if not isinstance(value, str):
        msg = (
            f"'{_STORED_FORM_KEY}' must be a string, "
            f"got {type(value).__name__}: {value!r}"
        )
        raise TypeError(msg)
    if value not in STORED_FORMS:
        msg = (
            f"Unknown {_STORED_FORM_KEY} {value!r}; "
            f"valid values are {quoted_names(sorted(STORED_FORMS))}"
        )
        raise ValueError(msg)
    return value


@dataclass(frozen=True, slots=True)
class ResolvedPreset:
    r"""Represent a preset with its layers resolved.

    :param roles: Role definitions keyed by role name.
    :param syntax: The flavor extensions, from
        ``bbcodex.escape.SYNTAX_EXTENSIONS``, that the preset's Markdown
        reads as syntax.
    :param hard_break: What ends a line of a paragraph that the next line
        goes on: ``\`` or two spaces, a Markdown hard break. An empty
        string puts each line in a paragraph of its own.
    """

    roles: dict[str, TagDef]
    syntax: frozenset[str]
    hard_break: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class PresetDef:
    r"""A preset built in Python, which ``BBCode`` takes in place of a preset name.

    Each field is the key of the same name in a preset file, and works the
    same way. [Presets in Python][presets-in-python] has an example. The
    preset is checked when it is built, by the rules of a preset file, where
    a role field counts as set when it differs from its default. The names
    in ``layers`` are looked up when ``BBCode`` is created. A
    ``PresetDef`` can be pickled and copied when its role definitions can.

    :param roles: Role definitions by role name, as a preset file's
        ``[roles.<name>]`` tables. A role definition holds templates: it may
        set ``self_closing``, but not ``role``, ``raw``, the regex fields or
        the item fields, which belong to a profile's tag. The mapping is
        stored read-only and takes no part in the hash.
    :param layers: The presets this one builds on, in order. Each is the
        name of a built-in preset, such as ``Preset.GFM``, or another
        ``PresetDef``. A later layer's role replaces an earlier one's, and
        the preset's own roles replace both.
    :param syntax: The flavor extensions that the preset's Markdown reads as
        syntax, added to those of its layers.
    :param hard_break: What ends a line of a paragraph that the next line
        goes on: ``"\\"``, two spaces, or ``""`` for a paragraph of its own.
        ``None`` takes the value of the last layer that sets one, else
        ``""``.
    :raises TypeError: If a field holds a value of the wrong type.
    :raises ValueError: If a role definition sets a field that belongs to a
        profile's tag or has no template field, or if ``syntax`` or
        ``hard_break`` holds an unknown value.
    :raises InvalidNameError: If a layer name is not a plain name.
    """

    roles: Mapping[str, TagDef] = field(default_factory=dict, hash=False)
    layers: Sequence[str | PresetDef] = ()
    syntax: Collection[str] = frozenset()
    hard_break: str | None = None

    def __post_init__(self) -> None:
        """Check every field, and store the collections read-only."""
        object.__setattr__(self, "roles", _checked_roles(self.roles))
        object.__setattr__(self, "layers", _checked_layers(self.layers))
        syntax = _checked_strings("syntax", self.syntax)
        _check_syntax(_PRESET_DEF, syntax)
        object.__setattr__(self, "syntax", syntax)
        if self.hard_break is not None:
            if not isinstance(self.hard_break, str):
                msg = (
                    f"{_PRESET_DEF} hard_break must be a string or None, "
                    f"got {type(self.hard_break).__name__}: {self.hard_break!r}"
                )
                raise TypeError(msg)
            _check_hard_break(_PRESET_DEF, self.hard_break)

    @override
    def __reduce__(self) -> tuple[Callable[..., PresetDef], tuple[object, ...]]:
        """Rebuild from a dict of the roles, as ``pickle`` can't store a proxy."""
        return _rebuild_preset_def, (
            dict(self.roles),
            self.layers,
            self.syntax,
            self.hard_break,
        )


def _rebuild_preset_def(
    roles: Mapping[str, TagDef],
    layers: Sequence[str | PresetDef],
    syntax: Collection[str],
    hard_break: str | None,
) -> PresetDef:
    """Build a ``PresetDef`` from its fields in order, for ``copy`` and ``pickle``."""
    return PresetDef(roles=roles, layers=layers, syntax=syntax, hard_break=hard_break)


_PRESET_DEF = "PresetDef"


def _checked_roles(roles: object) -> MappingProxyType[str, TagDef]:
    """Check a ``PresetDef``'s roles as a preset file's are, and copy them read-only."""
    if not isinstance(roles, Mapping):
        msg = (
            f"{_PRESET_DEF} roles must map role names to TagDef, "
            f"got {type(roles).__name__}: {roles!r}"
        )
        raise TypeError(msg)
    checked: dict[str, TagDef] = {}
    for name, role_def in cast("Mapping[object, object]", roles).items():
        if not isinstance(name, str) or not isinstance(role_def, TagDef):
            msg = (
                f"{_PRESET_DEF} role {name!r} must be a TagDef under a string "
                f"name, got {type(role_def).__name__}: {role_def!r}"
            )
            raise TypeError(msg)
        _check_role_fields(name, _set_fields(role_def))
        checked[name] = role_def
    return MappingProxyType(checked)


def _set_fields(tag_def: TagDef) -> frozenset[str]:
    """Return the fields of a definition that differ from their defaults."""
    return frozenset(
        f.name for f in fields(TagDef) if getattr(tag_def, f.name) != f.default
    )


def _checked_layers(layers: object) -> tuple[str | PresetDef, ...]:
    """Check a ``PresetDef``'s layers, and copy them into a tuple."""
    if isinstance(layers, str) or not isinstance(layers, Sequence):
        msg = (
            f"{_PRESET_DEF} layers must be a list of preset names and "
            f"PresetDef objects, got {type(layers).__name__}: {layers!r}"
        )
        raise TypeError(msg)
    checked: list[str | PresetDef] = []
    for layer in cast("Sequence[object]", layers):
        if isinstance(layer, str):
            if not is_valid_name(layer):
                raise InvalidNameError(layer, "layer")
            checked.append(layer)
        elif isinstance(layer, PresetDef):
            checked.append(layer)
        else:
            msg = (
                f"{_PRESET_DEF} layer must be a preset name or a PresetDef, "
                f"got {type(layer).__name__}: {layer!r}"
            )
            raise TypeError(msg)
    return tuple(checked)


def _checked_strings(key: str, values: object) -> frozenset[str]:
    """Check that a ``PresetDef`` field holds strings, and copy them to a frozenset."""
    if (
        isinstance(values, str)
        or not isinstance(values, Collection)
        or not all(isinstance(v, str) for v in cast("Collection[object]", values))
    ):
        msg = (
            f"{_PRESET_DEF} {key} must be a collection of strings, "
            f"got {type(values).__name__}: {values!r}"
        )
        raise TypeError(msg)
    return frozenset(cast("Collection[str]", values))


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
        path = find_profile_file(name, profile_dirs)
        if path.parent != builtin_profiles_path():
            return resolve_profile(read_toml(path), profile_dirs)
    return _load_builtin_profile(builtin_profiles_path(), name)


def load_preset(name: str) -> dict[str, TagDef]:
    """Load a markdown preset's role definitions by name.

    Presets are built-in TOML files that define, in ``[roles.<name>]``
    tables, how each semantic role renders in a specific Markdown flavor.
    A preset may declare ``layers`` to inherit roles from other presets.

    :param name: Preset name (e.g. ``gfm``, ``reddit``).
    :returns: Role definitions keyed by role name.
    """
    return resolve_preset(name).roles


def resolve_preset(preset: str | PresetDef) -> ResolvedPreset:
    """Resolve a preset, named or built in Python, with its layers.

    The syntax is the union of the preset's ``syntax`` and those of the
    presets it layers on, read in the same walk as the roles. The
    ``hard_break`` is the preset's own, or else that of its last layer that
    has one. A built-in preset is parsed once per process. A preset or a
    layer that is not found raises ``PresetNotFoundError``.

    :param preset: Preset name (e.g. ``gfm``, ``reddit``), or a
        ``PresetDef``.
    :returns: The preset's roles, syntax and hard break.
    :raises InvalidNameError: If ``preset`` is not a plain name.
    """
    directory = builtin_presets_path()
    if isinstance(preset, PresetDef):
        roles, syntax, hard_break = _resolve_preset(preset, directory, ())
    elif not is_valid_name(preset):
        raise InvalidNameError(preset, "preset")
    else:
        roles, syntax, hard_break = _load_builtin_preset(directory, preset)
    return ResolvedPreset(dict(roles), syntax, hard_break or "")


type _Flavor = tuple[MappingProxyType[str, TagDef], frozenset[str], str | None]
"""A preset's roles, syntax and hard break, which is ``None`` when no layer sets it."""


def _resolve_preset(
    preset: PresetDef,
    directory: Path,
    path: tuple[str, ...],
    done: dict[int, _Flavor] | None = None,
) -> _Flavor:
    """Merge the layers under its roles, resolving a shared ``PresetDef`` once."""
    if done is None:
        done = {}
    roles: dict[str, TagDef] = {}
    syntax = set(preset.syntax)
    layer_break: str | None = None
    for layer in preset.layers:
        if isinstance(layer, PresetDef):
            if id(layer) not in done:
                done[id(layer)] = _resolve_preset(layer, directory, path, done)
            layer_roles, layer_syntax, found = done[id(layer)]
        elif layer in path:
            raise CircularLayerError(layer, path)
        else:
            layer_roles, layer_syntax, found = _resolve_preset(
                _read_preset(directory, layer), directory, (*path, layer), done
            )
        roles.update(layer_roles)
        syntax |= layer_syntax
        if found is not None:
            layer_break = found
    roles.update(preset.roles)
    return (
        MappingProxyType(roles),
        frozenset(syntax),
        layer_break if preset.hard_break is None else preset.hard_break,
    )


@functools.cache
def _read_preset(directory: Path, name: str) -> PresetDef:
    """Parse a built-in preset file once, with error messages that name it.

    The result is immutable, so every preset that layers on the file can
    share it. A failure is not cached.
    """
    path = directory / f"{name}.toml"
    if not path.is_file():
        raise PresetNotFoundError(name)
    data = read_toml(path)
    _validate_layer_keys(name, data, _ROLES_SECTION)
    owner = f"Preset '{name}'"
    syntax = _validate_string_list(data, _SYNTAX_KEY)
    _check_syntax(owner, syntax)
    hard_break = data.get(_HARD_BREAK_KEY)
    if hard_break is not None:
        _check_hard_break(owner, hard_break)
    return PresetDef(
        roles=_parse_section(data, _ROLES_SECTION),
        layers=_validate_string_list(data, "layers"),
        syntax=syntax,
        hard_break=hard_break,
    )


def _check_syntax(owner: str, syntax: Iterable[str]) -> None:
    """Reject a ``syntax`` name that no escaping rule handles, naming ``owner``."""
    unknown = sorted(set(syntax) - SYNTAX_EXTENSIONS)
    if unknown:
        msg = (
            f"{owner} names unknown syntax {quoted_names(unknown)}; "
            f"valid values are {quoted_names(sorted(SYNTAX_EXTENSIONS))}"
        )
        raise ValueError(msg)


def _check_hard_break(owner: str, value: object) -> None:
    """Reject a ``hard_break`` that is not one of ``HARD_BREAKS``."""
    if value not in HARD_BREAKS:
        msg = (
            f"{owner} has hard_break {value!r}; "
            f"valid values are {quoted_names(HARD_BREAKS)}"
        )
        raise ValueError(msg)


def resolve_profile(
    profile_data: dict[str, Any],
    profile_dirs: list[Path],
) -> ResolvedProfile:
    """Resolve a parsed profile TOML dict into a ``ResolvedProfile``.

    Handle layer merging, inline tag overrides, and ``exclude_tags``
    removal. The profile's ``markdown_preset`` is recorded as its default
    preset; it contributes no tags. A flag such as ``reopen`` comes from the
    profile itself, or else from the last layer that sets it, and
    ``reopen = false`` goes on each tag whose own definition doesn't set
    ``reopen``.

    :param profile_data: Parsed TOML content of the profile file.
    :param profile_dirs: Directories to search for layers.
    :returns: The fully resolved profile.
    :raises TypeError: If ``markdown_preset`` or ``stored_form`` is not a
        string, or a flag is not a boolean. A ``stored_form`` that names no
        stored form raises ``ValueError``.
    """
    default_preset = profile_data.get("markdown_preset")
    if default_preset is not None and not isinstance(default_preset, str):
        msg = (
            "'markdown_preset' must be a string, "
            f"got {type(default_preset).__name__}: {default_preset!r}"
        )
        raise TypeError(msg)

    flags = _Flags()

    tags = _resolve_layers(
        profile_data, profile_dirs, builtin_profiles_path(), (), flags
    )
    tags.update(_parse_section(profile_data, _TAGS_SECTION))
    flags.read(profile_data)
    tags = flags.apply(tags)

    exclude = _validate_string_list(profile_data, _EXCLUDE_KEY)
    for tag_name in exclude:
        tags.pop(tag_name, None)

    unknown_tags = validate_unknown_tags(
        profile_data.get("unknown_tags", "passthrough")
    )
    return ResolvedProfile(
        tags=MappingProxyType(tags),
        unknown_tags=unknown_tags,
        default_preset=default_preset,
        html_entities=flags.get("html_entities"),
        raw_ends_at_parent=flags.get("raw_ends_at_parent"),
        stored_form=flags.stored_form,
    )


@functools.cache
def _load_builtin_profile(directory: Path, name: str) -> ResolvedProfile:
    """Load a built-in profile once per directory and name.

    The result is immutable, so every caller can share it. A failure is not
    cached.
    """
    path = _find_toml_file(name, [], directory, "profile")
    return resolve_profile(read_toml(path), [])


@functools.cache
def _load_builtin_preset(directory: Path, name: str) -> _Flavor:
    """Load a built-in preset's roles, syntax and hard break, once per name.

    The result is immutable, so every caller can share it. A failure is not
    cached.
    """
    return _resolve_preset(_read_preset(directory, name), directory, ())


def find_profile_file(name: str, profile_dirs: list[Path]) -> Path:
    """Find a profile TOML file by name across search directories.

    Search ``profile_dirs`` in order, then built-in profiles as fallback.

    :param name: Profile name (without ``.toml`` extension).
    :param profile_dirs: Directories to search.
    :returns: Path to the profile TOML file.
    """
    return _find_toml_file(name, profile_dirs, builtin_profiles_path(), "profile")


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
    builtin_fallback: Path,
    kind: str,
) -> Path:
    """Find ``name.toml`` in the directories, then in the built-in one.

    The name must be a plain name, checked before the file system is
    touched. A symbolic link inside a directory is followed. ``kind`` names
    what the file is, in the ``InvalidNameError`` message.
    """
    if not is_valid_name(name):
        raise InvalidNameError(name, kind)
    filename = f"{name}.toml"
    for directory in search_dirs:
        candidate = directory / filename
        if candidate.is_file():
            return candidate
    builtin = builtin_fallback / filename
    if builtin.is_file():
        return builtin
    raise ProfileNotFoundError(name)


def _resolve_layers(
    profile_data: dict[str, Any],
    search_dirs: list[Path],
    builtin_fallback: Path,
    path: tuple[Path, ...],
    flags: _Flags,
    accumulated: dict[str, TagDef] | None = None,
) -> dict[str, TagDef]:
    """Merge the definitions of the layers, a later layer over an earlier one.

    ``accumulated`` holds the definitions merged so far and is changed in
    place, and returned. A layer of a layer merges into it too, so an
    ``exclude_tags`` there removes what an earlier layer of the profile
    defined, as it does at the top.

    ``path`` holds the layer files already in the chain, to detect a cycle
    (files, not names: a user's ``common.toml`` and the built-in one are two
    layers), and ``flags`` reads each layer, in place. The layers of a
    built-in layer are looked up among the built-ins only.
    """
    layers = _validate_string_list(profile_data, "layers")
    if accumulated is None:
        accumulated = {}

    for layer_name in layers:
        layer_path = _find_toml_file(layer_name, search_dirs, builtin_fallback, "layer")
        if layer_path in path:
            raise CircularLayerError(layer_name, tuple(p.stem for p in path))

        layer_data = read_toml(layer_path)

        _validate_layer_keys(layer_name, layer_data, _TAGS_SECTION)

        new_path = (*path, layer_path)
        _resolve_layers(
            layer_data,
            [] if layer_path.parent == builtin_fallback else search_dirs,
            builtin_fallback,
            new_path,
            flags,
            accumulated,
        )

        accumulated.update(_parse_section(layer_data, _TAGS_SECTION))
        for tag_name in _validate_string_list(layer_data, _EXCLUDE_KEY):
            accumulated.pop(tag_name, None)
        flags.read(layer_data)

    return accumulated


def _validate_layer_keys(
    layer_name: str, layer_data: dict[str, Any], section: str
) -> None:
    """Reject a layer or preset file that has a top-level key other than its own."""
    allowed = {"description", "layers", section}
    if section == _ROLES_SECTION:
        allowed.update((_SYNTAX_KEY, _HARD_BREAK_KEY))
    else:
        allowed.add(_EXCLUDE_KEY)
        allowed |= _PROFILE_FLAGS.keys()
        allowed.add(_STORED_FORM_KEY)
    unsupported = layer_data.keys() - allowed
    if unsupported:
        kind = "Preset" if section == _ROLES_SECTION else "Layer"
        msg = (
            f"{kind} '{layer_name}' contains unsupported top-level keys: "
            f"{quoted_names(sorted(unsupported))}. "
            f"{kind}s only support {quoted_names(sorted(allowed))}."
        )
        raise ValueError(msg)


def _parse_section(data: dict[str, Any], section: str) -> dict[str, TagDef]:
    """Parse the ``tags`` or ``roles`` table of a TOML file into ``TagDef`` objects."""
    parse = _parse_role_def if section == _ROLES_SECTION else _parse_tag_def
    return {name: parse(name, config) for name, config in data.get(section, {}).items()}


def _parse_role_def(name: str, config: dict[str, Any]) -> TagDef:
    """Convert a preset's ``[roles.x]`` table, which holds templates only."""
    _check_role_fields(name, config.keys())
    return _parse_tag_def(name, config, label="Role")


def _check_role_fields(name: str, set_fields: AbstractSet[str]) -> None:
    """Give a ``[roles.x]`` table and a ``PresetDef`` role the same role checks."""
    forbidden = sorted(_ROLE_FORBIDDEN_FIELDS & set_fields)
    if forbidden:
        msg = (
            f"Role '{name}' sets {forbidden}; presets only render roles, "
            "so set these on the profile's tag instead"
        )
        raise ValueError(msg)
    if not set_fields & set(TEMPLATE_FIELDS):
        msg = f"Role '{name}' has no template fields"
        raise ValueError(msg)


def _parse_tag_def(name: str, config: dict[str, Any], *, label: str = "Tag") -> TagDef:
    """Convert a ``[tags.x]`` table to a ``TagDef`` in role, template or regex mode.

    ``label`` is what the error messages call the definition: ``Tag``, or
    ``Role`` for a preset's ``[roles.x]`` table.
    """
    if "role" in config:
        return _parse_role_tag(name, config)

    unknown = sorted(config.keys() - _TAG_DEF_FIELDS)
    if unknown:
        valid = (
            _TAG_DEF_FIELDS - _ROLE_FORBIDDEN_FIELDS
            if label == "Role"
            else _TAG_DEF_FIELDS
        )
        msg = (
            f"{label} '{name}' has unknown keys {quoted_names(unknown)}; "
            f"valid keys are {quoted_names(sorted(valid))}"
        )
        raise ValueError(msg)

    has_template = bool(config.keys() & TEMPLATE_FIELDS)
    has_regex = bool(config.keys() & REGEX_FIELDS)

    if has_regex and not has_template:
        for first, second in _REGEX_PAIRS:
            if (first in config) != (second in config):
                missing = second if first in config else first
                msg = f"{label} '{name}' has regex mode but is missing '{missing}'"
                raise ValueError(msg)

    if not has_template and not has_regex and not config.get("self_closing", False):
        msg = f"{label} '{name}' has no template or regex fields"
        raise ValueError(msg)

    config = _with_parsed_variants(name, config, label)
    try:
        return TagDef(**config)

    except (ValueError, TypeError) as exc:
        msg = f"{label} '{name}': {exc}"
        raise type(exc)(msg) from exc


def _with_parsed_variants(
    name: str, config: dict[str, Any], label: str
) -> dict[str, Any]:
    """Convert a definition's ``variants`` table, or raise ``TypeError``."""
    variants = config.get("variants")
    if variants is None:
        return config
    if not isinstance(variants, dict):
        msg = (
            f"{label} '{name}': 'variants' must hold one table per attribute "
            f"value, got {type(variants).__name__}: {variants!r}"
        )
        raise TypeError(msg)
    parsed: dict[str, TagDef] = {}
    for value, variant in cast("dict[str, Any]", variants).items():
        if not isinstance(variant, dict):
            msg = (
                f"{label} '{name}': variant {value!r} must be a table, "
                f"got {type(variant).__name__}: {variant!r}"
            )
            raise TypeError(msg)
        parsed[value] = _parse_variant(name, value, variant, label)
    return {**config, "variants": parsed}


def _parse_variant(name: str, value: str, config: dict[str, Any], label: str) -> TagDef:
    """Convert one table of a ``variants`` table, which sets only rendering fields."""
    extra = sorted(config.keys() - VARIANT_FIELDS)
    if extra:
        msg = (
            f"{label} '{name}': variant {value!r} sets {quoted_names(extra)}; "
            f"a variant sets only how the tag renders: "
            f"{quoted_names(sorted(VARIANT_FIELDS))}"
        )
        raise ValueError(msg)
    if not config.keys() & TEMPLATE_FIELDS:
        msg = f"{label} '{name}': variant {value!r} has no template fields"
        raise ValueError(msg)
    try:
        return TagDef(**config)
    except (ValueError, TypeError) as exc:
        msg = f"{label} '{name}': variant {value!r}: {exc}"
        raise type(exc)(msg) from exc


def _parse_role_tag(name: str, config: dict[str, Any]) -> TagDef:
    """Convert a ``[tags.x]`` table that has ``role`` to a ``TagDef``."""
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
    try:
        return TagDef(**config)
    except (ValueError, TypeError) as exc:
        msg = f"Tag '{name}': {exc}"
        raise type(exc)(msg) from exc


def _validate_string_list(data: dict[str, Any], key: str) -> list[str]:
    """Return the list of strings at ``key``, empty when the key is missing."""
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        msg = (
            f"'{key}' must be a list of strings, got {type(value).__name__}: {value!r}"
        )
        raise TypeError(msg)
    return cast("list[str]", value)


def validate_unknown_tags(value: object) -> UnknownTagStrategy:
    """Return ``value`` as an ``UnknownTagStrategy``, or reject it.

    :param value: The value of ``unknown_tags``, from a profile or a caller.
    :returns: ``value``, now known to be one of the three strategies.
    :raises TypeError: If ``value`` is not a string.
    :raises ValueError: If ``value`` is not ``passthrough``, ``strip`` or
        ``error``. The message names the value and the valid ones.
    """
    if not isinstance(value, str):
        msg = f"'unknown_tags' must be a string, got {type(value).__name__}: {value!r}"
        raise TypeError(msg)
    if value not in _VALID_UNKNOWN_TAGS:
        valid = quoted_names(sorted(_VALID_UNKNOWN_TAGS))
        msg = f"Invalid unknown_tags value: {value!r} (expected one of {valid})"
        raise ValueError(msg)
    return cast("UnknownTagStrategy", value)


def read_toml(path: Path) -> dict[str, Any]:
    """Read a TOML file, and name the file when its TOML is malformed.

    :param path: The TOML file.
    :returns: The parsed content.
    :raises ValueError: If the file is not valid TOML. The message starts with
        the path.
    """
    with path.open("rb") as f:
        try:
            return tomllib.load(f)
        except tomllib.TOMLDecodeError as exc:
            msg = f"{path}: {exc}"
            raise ValueError(msg) from exc


def builtin_profiles_path() -> Path:
    """Return the directory that holds the built-in profile TOML files."""
    return Path(str(importlib.resources.files("bbcodex.builtins.profiles")))


def builtin_presets_path() -> Path:
    """Return the directory that holds the built-in preset TOML files."""
    return Path(str(importlib.resources.files("bbcodex.builtins.presets")))
