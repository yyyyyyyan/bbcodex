"""Convert BBCode to Markdown.

``BBCode`` is the entry point: create an instance, then call its
``convert``, ``validate`` or ``fix`` method. ``bbcodex.__version__`` is
the installed version, as a string.
"""

from __future__ import annotations

import dataclasses
import importlib
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TYPE_CHECKING

from bbcodex.ast import Node, TagNode
from bbcodex.escape import strip_markers
from bbcodex.exceptions import (
    BBCodexError,
    CircularLayerError,
    InvalidNameError,
    OutputTooLargeError,
    PresetNotFoundError,
    ProfileNotFoundError,
    UnknownTagError,
)
from bbcodex.parser import ItemRule, parse, Repair, TagEnds
from bbcodex.postprocess import normalize_block_spacing
from bbcodex.profiles import (
    check_tag_mapping,
    checked_tags,
    load_profile,
    Preset,
    PresetDef,
    Profile,
    ProfileDef,
    resolve_preset,
    validate_unknown_tags,
)
from bbcodex.stored import STORED_FORMS
from bbcodex.transform import (
    apply_regex_tags,
    attr_text_patterns,
    delimited_tags,
    item_rules,
    mask_regex_tags,
    name_text_tag,
    pick_variant,
    regex_role_replacement,
    restore_regex_tags,
    TagDef,
    transform,
    UnknownTagStrategy,
)
from bbcodex.validator import fix as _validator_fix
from bbcodex.validator import validate as _validator_validate
from bbcodex.validator import ValidationIssue

if TYPE_CHECKING:
    from collections.abc import Sequence

_LINE_ENDING_RE = re.compile(r"\r\n?")


def __getattr__(name: str) -> str:
    """Read ``__version__`` from the installed metadata on first access.

    :param name: The attribute being looked up.
    :returns: The installed version of bbcodex.
    :raises AttributeError: When ``name`` is not ``__version__``.
    """
    if name != "__version__":
        msg = f"module {__name__!r} has no attribute {name!r}"
        raise AttributeError(msg)
    # Keeps importlib.metadata off the import path; a plain import here needs a noqa.
    return importlib.import_module("importlib.metadata").version("bbcodex")


__all__ = [
    "BBCode",
    "BBCodexError",
    "CircularLayerError",
    "InvalidNameError",
    "OutputTooLargeError",
    "Preset",
    "PresetDef",
    "PresetNotFoundError",
    "Profile",
    "ProfileDef",
    "ProfileNotFoundError",
    "TagDef",
    "UnknownTagError",
    "ValidationIssue",
]


DEFAULT_MAX_OUTPUT_RATIO = 250
"""Default ``max_output_ratio``: output characters allowed per input character.

The golden files stay below 3x. Only deep nesting raises the ratio: the
built-in presets add at most 11 characters per nesting level to a line
(``<del>…</del>``, ``<ins>…</ins>``). Around 20,000 short lines, 100
levels give about 98x for quotes, 200x for ``[b]`` and 540x for ``[s]``
or ``[u]``. 250 converts every built-in tag nested up to about 45 levels.
"""

MIN_OUTPUT_LIMIT = 1_000_000
"""Output characters that ``convert`` always allows, whatever the input length.

The floor keeps a short post whose templates add fixed text, such as a
``<details>`` block for a one-word spoiler, from passing a limit that is
only a ratio of its few characters. A million characters is a few
megabytes at most.
"""


@dataclass(frozen=True, slots=True)
class _ResolvedConfig:
    """Store the resolved configuration of a ``BBCode`` instance.

    The tag sets derive from ``tags``, so build them with ``with_tags``.

    :param unknown_tags: How to handle unknown tags.
    :param preset: How an error message names the active preset:
        ``preset 'gfm'``, or ``the PresetDef``.
    :param roles: Role definitions of the active preset, used to bind
        tags added later through ``BBCode.with_tags()``.
    :param max_output_ratio: Output characters allowed per input character.
    :param syntax: The flavor extensions of the active preset.
    :param hard_break: What the active preset writes between two lines of
        one paragraph, or ``""`` for a paragraph break.
    :param escape: Whether ``convert`` escapes plain text.
    :param html_entities: Whether ``convert`` decodes the HTML entities of
        the text, after it is parsed.
    :param stored_form: The stored form that every method decodes the
        text from first, or ``None`` when the text is as typed.
    :param tags: Tag definitions, with every role bound.
    :param self_closing_tags: Names of the self-closing tags.
    :param raw_tags: Names of the tags whose content is not parsed as BBCode.
    :param ends: Where a tag that its own closing tag doesn't end stops:
        the ``single_line`` tags at a blank line, the tags that set
        ``reopen = False`` at the misnest that ends them, a raw tag at the
        closing tag of a tag around it when the profile sets
        ``raw_ends_at_parent``, and a tag that sets ``attr_as_text`` at its
        opening tag when its attribute is its text.
    :param known_tags: The names of the tags that structure the text, or
        ``None`` if every tag does. Set only when ``unknown_tags`` is
        ``passthrough``, where any other tag is text, written as it is. A
        tag defined only by a regex pattern is rewritten before the text is
        parsed, so it is not one of them.
    :param items: The tags that need no closing tag, and how each one ends.
    """

    unknown_tags: UnknownTagStrategy
    preset: str
    roles: dict[str, TagDef]
    max_output_ratio: float
    syntax: frozenset[str]
    hard_break: str
    escape: bool
    html_entities: bool = False
    stored_form: str | None = None
    tags: dict[str, TagDef] = dataclasses.field(default_factory=dict)
    self_closing_tags: set[str] = dataclasses.field(default_factory=set)
    raw_tags: set[str] = dataclasses.field(default_factory=set)
    ends: TagEnds = dataclasses.field(default_factory=TagEnds)
    known_tags: set[str] | None = None
    items: dict[str, ItemRule] = dataclasses.field(default_factory=dict)

    def with_tags(self, tags: dict[str, TagDef]) -> _ResolvedConfig:
        """Return a copy that uses ``tags``, with the tag sets derived from them."""
        defs = tags.items()
        return dataclasses.replace(
            self,
            tags=tags,
            self_closing_tags={name for name, tag in defs if tag.self_closing},
            raw_tags={name for name, tag in defs if tag.raw},
            ends=dataclasses.replace(
                self.ends,
                paragraph=frozenset(name for name, tag in defs if tag.single_line),
                no_reopen=frozenset(name for name, tag in defs if not tag.reopen),
                attr_texts=attr_text_patterns(tags),
                after_space=frozenset(
                    name for name, tag in defs if tag.attr_after_space
                ),
                delimited=delimited_tags(tags),
                regex_names=frozenset(
                    name for name, tag in defs if tag.pattern is not None
                ),
                name_text=name_text_tag(tags),
            ),
            known_tags=(
                {name for name, tag in defs if tag.pattern is None}
                if self.unknown_tags == "passthrough"
                else None
            ),
            items=item_rules(tags),
        )


def _check_output_ratio(ratio: object) -> None:
    """Reject a ``max_output_ratio`` that would remove or invert the limit."""
    if isinstance(ratio, bool) or not isinstance(ratio, int | float):
        msg = f"max_output_ratio must be a number, not {type(ratio).__name__}"
        raise TypeError(msg)
    if (isinstance(ratio, float) and not math.isfinite(ratio)) or ratio <= 0:
        msg = f"max_output_ratio must be a positive, finite number, not {ratio!r}"
        raise ValueError(msg)


def _check_stored(
    profile: str, stored_form: str | None, *, html_entities: bool
) -> None:
    """Reject ``stored=True`` without a decoder, or with a second entity decode.

    ``profile`` names the profile in the message: ``Profile 'common'``, or
    ``The ProfileDef``.
    """
    if stored_form is None:
        msg = f"{profile} has no stored_form to decode"
        raise ValueError(msg)
    if html_entities:
        msg = (
            f"Stored form '{stored_form}' decodes HTML entities; turn html_entities off"
        )
        raise ValueError(msg)


def _ends_in_raw_tag(nodes: tuple[Node, ...], raw_tags: set[str]) -> bool:
    """Tell whether the last node's last descendants include an open raw tag.

    Past the nesting cap a raw tag's opening tag is plain text, so only a
    raw tag in the tree counts.
    """
    node = nodes[-1]
    while isinstance(node, TagNode):
        if node.name in raw_tags:
            return True
        if not node.children:
            return False
        node = node.children[-1]
    return False


def _output_limit(ratio: float, input_size: int) -> int:
    """Cap the limit at ``sys.maxsize``, so a huge ratio never overflows."""
    allowed = ratio * input_size
    if allowed >= sys.maxsize:
        return sys.maxsize
    return max(MIN_OUTPUT_LIMIT, math.ceil(allowed))


def _check_role_fits(name: str, tag_def: TagDef, role_def: TagDef, preset: str) -> None:
    """Reject a tag whose own fields the preset's definition of its role can't serve.

    :param name: The tag's name.
    :param tag_def: The tag's definition, which names a role.
    :param role_def: The preset's definition of the role.
    :param preset: How the error message names the preset.
    :raises ValueError: If the role is self-closing and the tag holds text,
        or the tag sets ``line_items`` and the role has no
        ``template_item``.
    """
    if role_def.self_closing:
        _check_role_holds_text(name, tag_def, preset)
    if tag_def.line_items and role_def.template_item is None:
        msg = (
            f"Tag '{name}' sets line_items, but role '{tag_def.role}' has no "
            f"template_item in {preset}, so its lines have no template; use a "
            "list role or remove line_items"
        )
        raise ValueError(msg)


def _check_role_holds_text(name: str, tag_def: TagDef, preset: str) -> None:
    """Reject a tag that holds text when the preset makes its role self-closing.

    :param name: The tag's name.
    :param tag_def: The tag's definition, which names a self-closing role.
    :param preset: How the error message names the preset.
    :raises ValueError: If the tag sets ``attr_as_text``, ``name_as_text``,
        or ``open`` and ``close``.
    """
    for field_name, value, why in (
        ("attr_as_text", tag_def.attr_as_text, "it has no text to show"),
        ("name_as_text", tag_def.name_as_text, "it has no text to show"),
        ("open and close", tag_def.open, "it holds nothing between them"),
    ):
        if value is not None:
            msg = (
                f"Tag '{name}' sets {field_name}, but role '{tag_def.role}' is "
                f"self-closing in {preset}, so {why}; remove {field_name} or use "
                "another role"
            )
            raise ValueError(msg)


def _bind_roles(
    tags: dict[str, TagDef], roles: dict[str, TagDef], preset: str
) -> dict[str, TagDef]:
    """Replace each role-mode tag with the preset's definition of its role.

    The bound definition keeps the tag's own ``raw``, ``item_of``,
    ``line_item``, ``reopen``, ``attr_pattern``, ``attr_as_text``,
    ``attr_after_space``, ``name_as_text``, ``line_items``, ``open`` and
    ``close``, and is self-closing if either the tag or the role is. A tag that names a
    ``variant`` gets that variant of the role, or the role's own definition
    if the preset has no such variant, and never another variant. A role tag
    that has a ``pattern`` is a regex tag that writes what the role writes,
    with the first group of the match as its text.

    :param tags: Tag definitions, some of which may name a ``role``.
    :param roles: Role definitions of the active preset.
    :param preset: How the error message names the preset, such as
        ``preset 'gfm'``.
    :returns: Tag definitions with every role resolved.
    :raises ValueError: If a tag names a role the preset does not define,
        sets ``attr_as_text`` or ``name_as_text`` with a role that the preset
        makes self-closing, or sets ``line_items`` with a role that has no
        ``template_item``.
    """
    bound: dict[str, TagDef] = {}
    for name, tag_def in tags.items():
        if tag_def.role is None:
            bound[name] = tag_def
            continue
        role_def = roles.get(tag_def.role)
        if role_def is None:
            msg = (
                f"Tag '{name}' uses role '{tag_def.role}', "
                f"which {preset} does not define"
            )
            raise ValueError(msg)
        _check_role_fits(name, tag_def, role_def, preset)
        if tag_def.variant is not None:
            picked = pick_variant(role_def, tag_def.variant)
            if picked is not role_def and (
                isinstance(picked, tuple) or picked.text_pattern is not None
            ):
                msg = (
                    f"Tag '{name}' names variant '{tag_def.variant}' of role "
                    f"'{tag_def.role}', which {preset} applies only when the "
                    "tag's text matches its text_pattern; use the attribute "
                    "to pick it"
                )
                raise ValueError(msg)
            role_def = dataclasses.replace(
                picked, self_closing=role_def.self_closing, variants=None
            )
        if tag_def.item_of is not None and role_def.text_pattern is not None:
            msg = (
                f"Tag '{name}' is an item, but role '{tag_def.role}' sets "
                f"text_pattern in {preset}, which an item can't read; remove "
                "item_of or use another role"
            )
            raise ValueError(msg)
        if tag_def.pattern is not None:
            bound[name] = TagDef(
                pattern=tag_def.pattern,
                replace=regex_role_replacement(tag_def.role, role_def),
            )
            continue
        bound[name] = dataclasses.replace(
            role_def,
            raw=tag_def.raw,
            self_closing=tag_def.self_closing or role_def.self_closing,
            item_of=tag_def.item_of,
            line_item=tag_def.line_item,
            reopen=tag_def.reopen,
            attr_pattern=tag_def.attr_pattern,
            attr_as_text=tag_def.attr_as_text,
            attr_after_space=tag_def.attr_after_space,
            name_as_text=tag_def.name_as_text,
            line_items=tag_def.line_items,
            open=tag_def.open,
            close=tag_def.close,
        )
    return bound


class BBCode:
    """A BBCode converter, which also validates and fixes BBCode.

    An instance takes all its options when it is created and never changes:
    ``with_tags()`` returns a new one. Every parameter after ``preset`` is
    keyword-only. The [limits][] page gives the limits that apply to
    ``convert``, ``validate`` and ``fix``.

    A profile, preset or layer name that bbcodex can't find or doesn't
    accept raises a subclass of ``BBCodexError``, such as
    ``ProfileNotFoundError``, and so do layers that form a cycle. A profile
    file that can't be read raises ``OSError``, and one that is not valid
    raises ``ValueError`` or ``TypeError``.

    :param profile: The profile that lists the tags: a name, such as
        ``"phpbb"`` or ``Profile.PHPBB``, or a ``ProfileDef`` (default
        ``"common"``).
    :param preset: The preset that renders the roles: a name, such as
        ``"reddit"`` or ``Preset.REDDIT``, or a ``PresetDef`` (default: the
        profile's ``markdown_preset``, else ``"gfm"``).
    :param profile_dirs: Directories to search for a profile before the
        built-in profiles.
    :param unknown_tags: What to do with a tag that the profile doesn't
        define: ``"passthrough"``, ``"strip"`` or ``"error"`` (default: the
        profile's ``unknown_tags``).
        [Unknown tag handling][unknown-tag-handling] describes each one.
        Any other value raises ``ValueError``, and one that is not a string
        raises ``TypeError``.
    :param extra_tags: Tag definitions to add to the profile's. A
        definition replaces the profile's tag of the same name. One that a
        profile file would reject raises the error that the file gets.
        ``ValueError`` is for a definition with no template, regex or
        ``role`` field that is not ``self_closing``, one that sets half of a
        regex pair, and one that names a role that the preset doesn't
        define. ``TypeError`` is for a ``role`` that is not a string, a
        value that is not a ``TagDef``, and ``extra_tags`` that is not a
        mapping.
    :param max_output_ratio: Output characters that ``convert`` allows per
        input character, 250 by default. The limit is this ratio times the
        length of the input, or 1,000,000 characters when that is more.
        Output past it raises ``OutputTooLargeError``, and so does the
        text that the profile's regex tags leave, which ``convert`` checks
        before it parses. The limit is on what ``convert`` writes, not on
        the size of the input or the time that ``convert`` takes:
        [Output size][output-size] has examples. The ratio can be
        raised but the limit can't be removed: a value that is not a
        positive, finite number raises ``ValueError``, and one that is not
        a number raises ``TypeError``.
    :param escape: Whether to escape the plain text that Markdown would
        read as syntax. Pass ``False`` when the text is Markdown already.
        Attribute values and URLs are encoded either way.
    :param html_entities: Whether to decode the HTML entities of the text,
        for a platform that stores it HTML-escaped once (default: the
        profile's ``html_entities``).
        [What bbcodex reads][what-bbcodex-reads] says when to set it.
    :param stored: Whether the text is in the form in which the platform
        stores its posts, which the profile's ``stored_form`` names, such
        as a post from a phpBB database. Every method then decodes the text
        to what its author typed first, with ``decode_stored()``. A profile
        with no ``stored_form`` raises ``ValueError``, and so does
        ``html_entities``, as the stored form's decoder decodes the
        entities already.
    """

    _config: _ResolvedConfig

    def __init__(
        self,
        profile: str | ProfileDef | None = None,
        preset: str | PresetDef | None = None,
        *,
        profile_dirs: Sequence[str | Path] | None = None,
        unknown_tags: UnknownTagStrategy | None = None,
        extra_tags: dict[str, TagDef] | None = None,
        max_output_ratio: float = DEFAULT_MAX_OUTPUT_RATIO,
        escape: bool = True,
        html_entities: bool | None = None,
        stored: bool = False,
    ) -> None:
        _check_output_ratio(max_output_ratio)
        if unknown_tags is not None:
            validate_unknown_tags(unknown_tags)
        added = checked_tags({} if extra_tags is None else extra_tags, "extra_tags")
        resolved_dirs = (
            [Path(d) for d in profile_dirs] if profile_dirs is not None else []
        )

        if profile is None:
            profile = "common"
        resolved_profile = load_profile(profile, resolved_dirs)
        if html_entities is None:
            html_entities = resolved_profile.html_entities
        if stored:
            _check_stored(
                (
                    f"Profile '{profile}'"
                    if isinstance(profile, str)
                    else "The ProfileDef"
                ),
                resolved_profile.stored_form,
                html_entities=html_entities,
            )

        if preset is None:
            preset = resolved_profile.default_preset
        if preset is None:
            preset = "gfm"
        flavor = resolve_preset(preset)
        config = _ResolvedConfig(
            unknown_tags=(
                resolved_profile.unknown_tags if unknown_tags is None else unknown_tags
            ),
            preset=(
                f"preset '{preset}'" if isinstance(preset, str) else "the PresetDef"
            ),
            roles=flavor.roles,
            max_output_ratio=max_output_ratio,
            syntax=flavor.syntax,
            hard_break=flavor.hard_break,
            escape=escape,
            html_entities=html_entities,
            stored_form=resolved_profile.stored_form if stored else None,
            ends=TagEnds(raw_ends_at_parent=resolved_profile.raw_ends_at_parent),
        )
        self._config = config.with_tags(
            _bind_roles(
                {**resolved_profile.tags, **added},
                flavor.roles,
                config.preset,
            )
        )

    def with_tags(
        self, tags: dict[str, TagDef] | None = None, /, **kw_tags: TagDef
    ) -> BBCode:
        r"""Return a new instance with tags added or replaced.

        A definition replaces the tag of the same name, and this instance
        stays as it was. Pass a name that is not a Python identifier, such
        as ``*``, in ``tags``. A keyword argument wins over ``tags`` for the
        same name, and only the definition that wins is checked. A
        definition that a profile file would reject raises ``ValueError`` or
        ``TypeError``, as in ``extra_tags``, and so does ``tags`` when it is
        not a mapping.

        ```python
        >>> bb = BBCode().with_tags(kbd=TagDef(template="<kbd>{content}</kbd>"))
        >>> bb.convert("Press [kbd]C[/kbd].")
        'Press <kbd>C</kbd>.'

        ```

        :param tags: Tag definitions by tag name.
        :param **kw_tags: Tag definitions, each under its tag name.
        :returns: The new instance.
        """
        config = self._config
        if tags is not None:
            check_tag_mapping(tags, "with_tags tags")
        given = checked_tags({**(tags or {}), **kw_tags}, "with_tags")
        added = _bind_roles(dict(given), config.roles, config.preset)
        new: BBCode = object.__new__(BBCode)
        new._config = config.with_tags({**config.tags, **added})
        return new

    def convert(self, text: str) -> str:
        """Convert BBCode to Markdown.

        ``convert`` recovers from an unclosed or misnested tag as ``fix()``
        does, so it raises for neither. With ``unknown_tags="error"``, a tag
        that the profile doesn't define raises ``UnknownTagError``.

        ```python
        >>> BBCode().convert("[b]Hello[/b] [i]world[/i]")
        '**Hello** *world*'

        ```

        :param text: The BBCode to convert.
        :returns: The Markdown.
        :raises OutputTooLargeError: If the output would pass the limit
            that ``max_output_ratio`` sets.
        """
        escape = self._config.escape
        html_entities = self._config.html_entities
        protect_output = escape or html_entities
        text = _LINE_ENDING_RE.sub("\n", self.decode_stored(text))
        if protect_output:
            text = strip_markers(text)
        limit = _output_limit(self._config.max_output_ratio, len(text))
        had_trailing_newline = text.endswith("\n")
        written: list[tuple[int, int]] = []
        text = apply_regex_tags(
            text,
            self._config.tags,
            protect_output=protect_output,
            written=written,
            html_entities=html_entities,
            ends=self._config.ends,
            known_tags=self._config.known_tags,
        )
        if len(text) > limit:
            raise OutputTooLargeError(limit)
        nodes = parse(
            text,
            self._config.self_closing_tags,
            raw_tags=self._config.raw_tags,
            repair=Repair.REOPEN,
            known_tags=self._config.known_tags,
            ends=dataclasses.replace(self._config.ends, regex_spans=tuple(written)),
            items=self._config.items,
        )
        if text.endswith("\n") and _ends_in_raw_tag(nodes, self._config.raw_tags):
            had_trailing_newline = False
        result = transform(
            nodes,
            self._config.tags,
            self._config.unknown_tags,
            max_output=limit,
            syntax=self._config.syntax,
            escape=escape,
            html_entities=html_entities,
        )
        markdown = normalize_block_spacing(
            result,
            trailing_newline=had_trailing_newline,
            tables="tables" in self._config.syntax,
            autolinks="autolinks" in self._config.syntax,
            escaped=escape,
            hard_break=self._config.hard_break,
        )
        if len(markdown) > limit:
            raise OutputTooLargeError(limit)
        return markdown

    def validate(self, text: str) -> list[ValidationIssue]:
        """Return the structural issues in BBCode.

        An issue is an unclosed or misnested tag, for example. An unknown
        tag is one too when ``unknown_tags`` is ``"error"``. Every position
        is an offset into ``text``, or with ``stored=True`` into the text
        that ``decode_stored(text)`` returns.

        ```python
        >>> BBCode().validate("[b]bold")
        [ValidationIssue(tag='b', message='Unclosed tag', position=0)]

        ```

        :param text: The BBCode to check.
        :returns: The issues, sorted by position.
        """
        text, _, _ = self._mask_regex_tags(self.decode_stored(text))
        validator_strategy: Literal["passthrough", "error"] = (
            "passthrough"
            if self._config.unknown_tags in ("passthrough", "strip")
            else "error"
        )

        return _validator_validate(
            text,
            self._config.tags,
            self._config.self_closing_tags,
            validator_strategy,
            raw_tags=self._config.raw_tags,
            known_tags=self._config.known_tags,
            ends=self._config.ends,
            items=self._config.items,
        )

    def fix(self, text: str) -> str:
        """Return the BBCode with its structural issues fixed.

        The result is still BBCode, and fixing changes nothing that
        ``convert()`` renders, within the [limits][].

        - An unclosed tag is closed where the tag around it ends, or at the
          end of the text, before the whitespace that ends it. A link or
          another ``single_line`` tag is closed at the first blank line in
          its content.
        - A misnested tag is closed where the tag around it ends and opened
          again after it, so ``[b][i]x[/b][/i]`` becomes
          ``[b][i]x[/i][/b]``. A link, a list or another tag that sets
          ``reopen = False`` is not opened again, and its late closing tag
          is dropped.
        - A closing tag that matches no opening tag stays, as text.

        With ``stored=True``, ``fix`` fixes the text that
        ``decode_stored()`` returns, and the result is BBCode as typed, not
        the stored form. Check or fix the result again with a converter
        without ``stored``, because this one would decode it a second time.

        ```python
        >>> BBCode().fix("[b][i]x[/b][/i]")
        '[b][i]x[/i][/b]'

        ```

        :param text: The BBCode to fix.
        :returns: The fixed BBCode.
        """
        text, saved, fillers = self._mask_regex_tags(self.decode_stored(text))
        fixed = _validator_fix(
            text,
            self._config.self_closing_tags,
            raw_tags=self._config.raw_tags,
            known_tags=self._config.known_tags,
            ends=self._config.ends,
            items=self._config.items,
        )
        return restore_regex_tags(fixed, saved, fillers)

    def decode_stored(self, text: str) -> str:
        """Return the text as its author typed it.

        With ``stored=True``, this decodes the text from the profile's
        ``stored_form``, as ``convert``, ``validate`` and ``fix`` do first.
        The positions that ``validate`` gives are offsets into the result.
        Without it, the text comes back as it is.

        ```python
        >>> stored = "[b:1abcd2ef]&quot;Hi&quot;[/b:1abcd2ef]"
        >>> BBCode(profile="phpbb", stored=True).decode_stored(stored)
        '[b]"Hi"[/b]'

        ```

        :param text: The text, as the platform stores it.
        :returns: The text as typed.
        """
        form = self._config.stored_form
        return text if form is None else STORED_FORMS[form](text)

    def _mask_regex_tags(self, text: str) -> tuple[str, list[str], tuple[str, str]]:
        """Hide the text that regex tags match, for ``validate`` and ``fix``."""
        return mask_regex_tags(
            text,
            self._config.tags,
            self._config.raw_tags,
            self._config.self_closing_tags,
            ends=self._config.ends,
            known_tags=self._config.known_tags,
        )

    @property
    def tags(self) -> MappingProxyType[str, TagDef]:
        """Return a read-only mapping of tag names to definitions.

        A role-mode tag holds the template that the active preset gives its
        role. Regex-mode definitions are left out, because their names,
        such as ``headline_1``, are not tags that a post can contain.

        ```python
        >>> BBCode().tags["b"].template
        '**{content}**'

        ```
        """
        return MappingProxyType(
            {
                name: tag
                for name, tag in self._config.tags.items()
                if tag.pattern is None
            }
        )
