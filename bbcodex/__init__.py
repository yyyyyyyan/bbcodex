"""Convert BBCode to Markdown.

Provide the ``BBCode`` class as the single public entry point for
converting, validating, and fixing BBCode text.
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

from bbcodex.ast import Node, TagNode, TextNode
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
from bbcodex.parser import parse, Repair
from bbcodex.postprocess import normalize_block_spacing
from bbcodex.profiles import load_profile, resolve_preset
from bbcodex.transform import (
    apply_regex_tags,
    mask_regex_tags,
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


DEFAULT_MAX_OUTPUT_RATIO = 250
"""Default ``max_output_ratio``: output characters allowed per input character.

The golden files stay below 3x. Only deep nesting raises the ratio: the
built-in presets add at most 11 characters per nesting level to a line
(``<del>…</del>``, ``<ins>…</ins>``). Around 20,000 short lines, 100
levels give about 100x for quotes, 200x for ``[b]`` and 540x for ``[s]``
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
    """Store fully resolved, immutable configuration for a BBCode instance.

    :param tags: Immutable mapping of tag name to tag definition.
    :param self_closing_tags: Set of tag names that are self-closing.
    :param raw_tags: Set of tag names whose content is not parsed as BBCode.
    :param unknown_tags: How to handle unknown tags.
    :param tags_dict: Cached plain dict view of tags for internal use.
    :param self_closing_set: Cached plain set view of self-closing tags
        for internal use.
    :param raw_set: Cached plain set view of raw tags for internal use.
    :param known_set: The names of the tags that structure the text, or
        ``None`` if every tag does. Set only when ``unknown_tags`` is
        ``passthrough``, where any other tag is text, written as it is.
    :param preset: Name of the active preset.
    :param roles: Role definitions of the active preset, used to bind
        tags added later through ``with_tags()``.
    :param max_output_ratio: Output characters allowed per input character.
    :param syntax: The flavor extensions of the active preset.
    :param escape: Whether ``convert`` escapes plain text.
    """

    tags: MappingProxyType[str, TagDef]
    self_closing_tags: frozenset[str]
    raw_tags: frozenset[str]
    unknown_tags: UnknownTagStrategy
    tags_dict: dict[str, TagDef]
    self_closing_set: set[str]
    raw_set: set[str]
    known_set: set[str] | None
    preset: str
    roles: MappingProxyType[str, TagDef]
    max_output_ratio: float
    syntax: frozenset[str]
    escape: bool


def _check_output_ratio(ratio: object) -> None:
    """Reject a ``max_output_ratio`` that would remove or invert the limit.

    :param ratio: The value passed as ``max_output_ratio``.
    :raises TypeError: If ``ratio`` is not an ``int`` or ``float``.
    :raises ValueError: If ``ratio`` is not positive and finite.
    """
    if isinstance(ratio, bool) or not isinstance(ratio, int | float):
        msg = f"max_output_ratio must be a number, not {type(ratio).__name__}"
        raise TypeError(msg)
    if (isinstance(ratio, float) and not math.isfinite(ratio)) or ratio <= 0:
        msg = f"max_output_ratio must be a positive, finite number, not {ratio!r}"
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


def _merge_tags(*layers: dict[str, TagDef]) -> dict[str, TagDef]:
    r"""Merge multiple tag dictionaries with last-writer-wins semantics.

    :param \*layers: Tag dictionaries in priority order (last wins).
    :returns: Merged tag dictionary.
    """
    merged: dict[str, TagDef] = {}
    for layer in layers:
        merged.update(layer)
    return merged


def _bind_roles(
    tags: dict[str, TagDef], roles: MappingProxyType[str, TagDef], preset: str
) -> dict[str, TagDef]:
    """Replace each role-mode tag with the preset's definition of its role.

    The bound definition keeps the tag's own ``raw`` flag and is
    self-closing if either the tag or the role is.

    :param tags: Tag definitions, some of which may name a ``role``.
    :param roles: Role definitions of the active preset.
    :param preset: Preset name (for error messages).
    :returns: Tag definitions with every role resolved.
    :raises ValueError: If a tag names a role the preset does not define.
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
                f"which preset '{preset}' does not define"
            )
            raise ValueError(msg)
        bound[name] = dataclasses.replace(
            role_def,
            raw=tag_def.raw,
            self_closing=tag_def.self_closing or role_def.self_closing,
        )
    return bound


def _compute_self_closing(tags: dict[str, TagDef]) -> frozenset[str]:
    """Compute the set of self-closing tag names from tag definitions.

    :param tags: Tag definitions to scan.
    :returns: Frozen set of self-closing tag names.
    """
    return frozenset(name for name, tag_def in tags.items() if tag_def.self_closing)


def _compute_raw_tags(tags: dict[str, TagDef]) -> frozenset[str]:
    """Compute the set of raw tag names from tag definitions.

    :param tags: Tag definitions to scan.
    :returns: Frozen set of raw tag names.
    """
    return frozenset(name for name, tag_def in tags.items() if tag_def.raw)


def _compute_known_tags(
    tags: dict[str, TagDef], unknown_tags: UnknownTagStrategy
) -> set[str] | None:
    """Compute the names of the tags that structure the text, if only they do.

    A tag defined only by a regex pattern is rewritten before the text is
    parsed, so it is not a tag of the parser.

    :param tags: Tag definitions to scan.
    :param unknown_tags: How unknown tags are handled.
    :returns: The names of the tags with a template or a role, or ``None``
        when an unknown tag has to be parsed because it is stripped or
        reported.
    """
    if unknown_tags != "passthrough":
        return None
    return {name for name, tag_def in tags.items() if tag_def.pattern is None}


class BBCode:
    """Convert BBCode to Markdown.

    Single entry point for converting BBCode to Markdown, validating
    BBCode, and fixing malformed BBCode. Supports profile-based
    configuration and programmatic tag definitions.

    All configuration is provided at construction time. Use ``with_tags()``
    to derive a new instance with additional or overridden tags --- the
    original instance is never mutated.

    :param profile: Profile name to load (default: ``"common"``, used only
        when this is ``None``). A name that is not a plain name, such as an
        empty one or one with a path separator, raises ``InvalidNameError``,
        and so does a bad layer name in the profile.
    :param preset: Markdown preset that renders role-mode tags (default:
        the profile's ``markdown_preset``, else ``"gfm"``, used only when
        this is ``None``). A bad name raises ``InvalidNameError`` here and in
        ``markdown_preset``.
    :param profile_dirs: Additional directories to search for profiles.
    :param unknown_tags: Override unknown tag handling
        (``"passthrough"``, ``"strip"``, or ``"error"``).
    :param extra_tags: Additional tag definitions to merge on top of the
        profile (overrides profile tags with the same name). A role-mode
        definition whose role the preset does not define raises
        ``ValueError``.
    :param max_output_ratio: Most output characters ``convert`` produces
        per input character, never fewer than ``MIN_OUTPUT_LIMIT`` in
        total. Past the limit, ``convert`` raises ``OutputTooLargeError``.
        The limit can be raised but not removed: a value that is not a
        positive, finite number raises ``ValueError``, and a value that is
        not a number raises ``TypeError``.
    :param escape: Escape plain text, so that ``convert`` gives Markdown
        that shows it as the forum did (default ``True``). A character gets
        a backslash, or an entity, only where the preset's Markdown would
        read it as syntax. Pass ``False`` when the text is Markdown already.
        Attribute values and URLs are encoded either way.
    """

    _config: _ResolvedConfig

    def __init__(
        self,
        profile: str | None = None,
        preset: str | None = None,
        profile_dirs: Sequence[str | Path] | None = None,
        unknown_tags: UnknownTagStrategy | None = None,
        extra_tags: dict[str, TagDef] | None = None,
        max_output_ratio: float = DEFAULT_MAX_OUTPUT_RATIO,
        *,
        escape: bool = True,
    ) -> None:
        _check_output_ratio(max_output_ratio)
        resolved_dirs = (
            [Path(d) for d in profile_dirs] if profile_dirs is not None else []
        )

        resolved_profile = load_profile(
            "common" if profile is None else profile, resolved_dirs
        )

        preset_name = preset
        if preset_name is None:
            preset_name = resolved_profile.default_preset
        if preset_name is None:
            preset_name = "gfm"
        flavor = resolve_preset(preset_name)
        roles = MappingProxyType(flavor.roles)

        merged = _bind_roles(
            _merge_tags(dict(resolved_profile.tags), extra_tags or {}),
            roles,
            preset_name,
        )

        effective_unknown = (
            unknown_tags if unknown_tags is not None else resolved_profile.unknown_tags
        )

        self_closing = _compute_self_closing(merged)
        raw = _compute_raw_tags(merged)
        config = _ResolvedConfig(
            tags=MappingProxyType(merged),
            self_closing_tags=self_closing,
            raw_tags=raw,
            unknown_tags=effective_unknown,
            tags_dict=merged,
            self_closing_set=set(self_closing),
            raw_set=set(raw),
            known_set=_compute_known_tags(merged, effective_unknown),
            preset=preset_name,
            roles=roles,
            max_output_ratio=max_output_ratio,
            syntax=flavor.syntax,
            escape=escape,
        )
        object.__setattr__(self, "_config", config)

    def with_tags(
        self, tags: dict[str, TagDef] | None = None, /, **kw_tags: TagDef
    ) -> BBCode:
        r"""Derive a new instance with additional or overridden tags.

        Return a new ``BBCode`` instance whose tag set is the union of
        this instance's tags and the provided tag definitions. Where
        names overlap, the new definitions win. The original instance
        is never mutated.

        Tag names that are not valid Python identifiers (e.g. ``*``,
        ``#``) can be passed via the ``tags`` dict. When both ``tags``
        and keyword arguments are provided, keyword arguments take
        precedence on name collisions. Role-mode definitions are bound
        to this instance's preset; an undefined role raises ``ValueError``.

        :param tags: Tag definitions to add or override (accepts any
            tag name, including non-identifier names like ``*``).
        :param **kw_tags: Tag definitions to add or override (tag
            names must be valid Python identifiers).
        :returns: A new ``BBCode`` instance with the merged tags.
        """
        all_tags = dict(tags) if tags is not None else {}
        all_tags.update(kw_tags)
        merged = _merge_tags(
            dict(self._config.tags),
            _bind_roles(all_tags, self._config.roles, self._config.preset),
        )
        self_closing = _compute_self_closing(merged)
        raw = _compute_raw_tags(merged)

        config = _ResolvedConfig(
            tags=MappingProxyType(merged),
            self_closing_tags=self_closing,
            raw_tags=raw,
            unknown_tags=self._config.unknown_tags,
            tags_dict=merged,
            self_closing_set=set(self_closing),
            raw_set=set(raw),
            known_set=_compute_known_tags(merged, self._config.unknown_tags),
            preset=self._config.preset,
            roles=self._config.roles,
            max_output_ratio=self._config.max_output_ratio,
            syntax=self._config.syntax,
            escape=self._config.escape,
        )
        new_instance = object.__new__(BBCode)
        object.__setattr__(new_instance, "_config", config)
        return new_instance

    def convert(self, text: str) -> str:
        """Convert BBCode text to Markdown.

        Apply regex pre-processing passes, parse the text into an AST,
        and transform the AST into Markdown using the configured tag
        definitions.

        With ``escape``, plain text is escaped where the preset's Markdown
        would read it as syntax, and the Unicode noncharacters U+FDD0 to
        U+FDD5, which mark text during the conversion, are removed from
        the input.

        Nesting is capped at 100 levels (``MAX_NESTING_DEPTH`` in
        ``bbcodex.parser``). An opening tag nested deeper, and the closing
        tag that matches it, appear in the output as written; they are
        text, so ``unknown_tags`` does not apply to them. The cap bounds
        how much work and output deep nesting can cause.

        The final newline of the text is kept, unless it is the content of a
        raw tag that is never closed: there it is part of the content.

        A closing tag that ends the tags opened inside it opens them again
        after it, as ``fix()`` does, so ``[b][i]x[/b]y[/i]`` renders ``y``
        in italics too. With ``unknown_tags="passthrough"``, a tag that the
        profile does not define is text, written as it is.

        The output is limited to ``max_output_ratio`` characters per input
        character, and never to fewer than ``MIN_OUTPUT_LIMIT``. The limit
        is checked while the tags render, before each tag builds its
        output, so input that would pass it fails early.

        :param text: The BBCode source text.
        :returns: The converted Markdown text.
        :raises OutputTooLargeError: If the output would pass the limit.
        """
        escape = self._config.escape
        text = _LINE_ENDING_RE.sub("\n", text)
        if escape:
            text = strip_markers(text)
        limit = _output_limit(self._config.max_output_ratio, len(text))
        had_trailing_newline = text.endswith("\n")
        text = apply_regex_tags(text, self._config.tags_dict, protect_output=escape)
        if len(text) > limit:
            raise OutputTooLargeError(limit)
        nodes = parse(
            text,
            self._config.self_closing_set,
            raw_tags=self._config.raw_set,
            repair=Repair.REOPEN,
            known_tags=self._config.known_set,
        )
        if text.endswith("\n") and _ends_in_raw_tag(nodes, self._config.raw_set):
            had_trailing_newline = False
        result = transform(
            nodes,
            self._config.tags_dict,
            self._config.unknown_tags,
            max_output=limit,
            syntax=self._config.syntax,
            escape=escape,
        )
        markdown = normalize_block_spacing(
            result, trailing_newline=had_trailing_newline
        )
        if len(markdown) > limit:
            raise OutputTooLargeError(limit)
        return markdown

    def validate(self, text: str) -> list[ValidationIssue]:
        """Validate BBCode text and return a list of issues.

        Check for structural issues (unclosed tags, mismatched nesting)
        and optionally unknown tags. Nesting past 100 levels is reported
        at the first tag past the cap, and again only after the nesting
        has dropped below it; see ``convert()``.

        The text that a regex-mode tag matches, such as ``[list]...[/list]``,
        is not checked, since ``convert()`` rewrites it into Markdown. A tag
        that opens inside such a stretch and closes outside it, or the
        reverse, is not paired, so ``[list][b][/list][/b]`` has an orphan
        closing tag here although ``convert()`` renders it as bold. Every
        position is an offset into ``text``.

        A text that holds every character from U+E000 up, which takes over a
        million distinct characters, leaves none to hide a regex tag's match,
        and raises ``BBCodexError``.

        :param text: The BBCode source text.
        :returns: A list of validation issues sorted by position.
        """
        text, _, _ = self._mask_regex_tags(text)
        validator_strategy: Literal["passthrough", "error"] = (
            "passthrough"
            if self._config.unknown_tags in ("passthrough", "strip")
            else "error"
        )

        return _validator_validate(
            text,
            self._config.tags_dict,
            self._config.self_closing_set,
            validator_strategy,
            raw_tags=self._config.raw_set,
            known_tags=self._config.known_set,
        )

    def fix(self, text: str) -> str:
        """Fix structural issues in BBCode text.

        Parse the text with error recovery and re-emit a corrected
        version. Unclosed tags are closed. A misnested tag is closed where
        its enclosing tag ends and opened again after it, so
        ``[b][i]x[/b][/i]`` becomes ``[b][i]x[/i][/b]``. A closing tag that
        matches no opening tag is kept as text. Closing tags go before the
        whitespace that ends the text. Tags nested past 100 levels are kept
        as written, and any of them left unclosed get a closing tag; see
        ``convert()``.

        Below that nesting depth, and for a profile without regex tags,
        fixing changes nothing that ``convert()`` renders:
        ``convert(text) == convert(fix(text))``. ``fix()`` applies the regex
        tags first, which can leave a newline that ``convert()`` would not
        keep, and with ``unknown_tags="strip"`` it closes a tag that exists
        only as a regex pattern, which completes the pattern.

        The result is BBCode. The text that a regex-mode tag matches, such
        as ``[list]...[/list]`` or ``[[Page]]``, is kept as written, and its
        tags are not closed or reopened, since ``convert()`` rewrites it
        into Markdown.

        Like ``validate()``, it raises ``BBCodexError`` for a text that holds
        every character from U+E000 up.

        :param text: The BBCode source text.
        :returns: The fixed BBCode text.
        """
        text, saved, fillers = self._mask_regex_tags(text)
        fixed = _validator_fix(
            text,
            self._config.self_closing_set,
            raw_tags=self._config.raw_set,
            known_tags=self._config.known_set,
        )
        return restore_regex_tags(fixed, saved, fillers)

    def _mask_regex_tags(self, text: str) -> tuple[str, list[str], tuple[str, str]]:
        """Hide the text that regex tags match, for ``validate`` and ``fix``."""
        return mask_regex_tags(
            text,
            self._config.tags_dict,
            self._config.raw_set,
            self._config.self_closing_set,
        )

    @property
    def tags(self) -> MappingProxyType[str, TagDef]:
        """Return the immutable mapping of tag names to definitions.

        Role-mode tags appear already bound: each carries the active
        preset's rendering for its role.
        """
        return self._config.tags
