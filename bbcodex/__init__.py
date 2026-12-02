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
from bbcodex.profiles import load_profile, resolve_preset
from bbcodex.transform import (
    apply_regex_tags,
    item_rules,
    mask_regex_tags,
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
    "PresetNotFoundError",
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
    :param preset: Name of the active preset.
    :param roles: Role definitions of the active preset, used to bind
        tags added later through ``BBCode.with_tags()``.
    :param max_output_ratio: Output characters allowed per input character.
    :param syntax: The flavor extensions of the active preset.
    :param hard_break: What the active preset writes between two lines of
        one paragraph, or ``""`` for a paragraph break.
    :param escape: Whether ``convert`` escapes plain text.
    :param html_entities: Whether ``convert`` decodes the HTML entities of
        the text, after it is parsed.
    :param tags: Tag definitions, with every role bound.
    :param self_closing_tags: Names of the self-closing tags.
    :param raw_tags: Names of the tags whose content is not parsed as BBCode.
    :param ends: Where a tag that its own closing tag doesn't end stops:
        the ``single_line`` tags at a blank line, the tags that set
        ``reopen = False`` at the misnest that ends them, and a raw tag at
        the closing tag of a tag around it when the profile sets
        ``raw_ends_at_parent``.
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


def _bind_roles(
    tags: dict[str, TagDef], roles: dict[str, TagDef], preset: str
) -> dict[str, TagDef]:
    """Replace each role-mode tag with the preset's definition of its role.

    The bound definition keeps the tag's own ``raw``, ``item_of``,
    ``line_item``, ``reopen`` and ``attr_pattern``, and is self-closing if
    either the tag or the role is. A role tag that has a ``pattern`` is a
    regex tag that writes what the role writes, with the first group of the
    match as its text.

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
        )
    return bound


class BBCode:
    """Convert BBCode to Markdown.

    Single entry point for converting BBCode to Markdown, validating
    BBCode, and fixing malformed BBCode. Supports profile-based
    configuration and programmatic tag definitions.

    All configuration is provided at construction time. ``with_tags()``
    derives a new instance with additional or overridden tags, and leaves
    the original instance unchanged. Every parameter after ``preset`` is
    keyword-only. The [limits][] page lists what ``convert``, ``validate``
    and ``fix`` can't do.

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
    :param html_entities: Decode the HTML entities of the text, for a
        platform that stores it HTML-escaped once, as RED does
        (default: the profile's ``html_entities``, used only when this is
        ``None``). ``convert`` decodes after parsing, so ``&#91;b&#93;`` is
        the text ``[b]``. It decodes a named entity of 2 to 7 characters and
        a decimal one of 2 to 5 digits, each with its semicolon, as Gazelle
        does, and leaves any other ``&`` as written. ``validate`` and
        ``fix`` keep the entities.
    """

    _config: _ResolvedConfig

    def __init__(
        self,
        profile: str | None = None,
        preset: str | None = None,
        *,
        profile_dirs: Sequence[str | Path] | None = None,
        unknown_tags: UnknownTagStrategy | None = None,
        extra_tags: dict[str, TagDef] | None = None,
        max_output_ratio: float = DEFAULT_MAX_OUTPUT_RATIO,
        escape: bool = True,
        html_entities: bool | None = None,
    ) -> None:
        _check_output_ratio(max_output_ratio)
        resolved_dirs = (
            [Path(d) for d in profile_dirs] if profile_dirs is not None else []
        )

        resolved_profile = load_profile(
            "common" if profile is None else profile, resolved_dirs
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
            preset=preset,
            roles=flavor.roles,
            max_output_ratio=max_output_ratio,
            syntax=flavor.syntax,
            hard_break=flavor.hard_break,
            escape=escape,
            html_entities=(
                resolved_profile.html_entities
                if html_entities is None
                else html_entities
            ),
            ends=TagEnds(raw_ends_at_parent=resolved_profile.raw_ends_at_parent),
        )
        self._config = config.with_tags(
            _bind_roles(
                {**resolved_profile.tags, **(extra_tags or {})}, flavor.roles, preset
            )
        )

    def with_tags(
        self, tags: dict[str, TagDef] | None = None, /, **kw_tags: TagDef
    ) -> BBCode:
        r"""Derive a new instance with additional or overridden tags.

        Return a new ``BBCode`` instance whose tag set is the union of
        this instance's tags and the provided tag definitions. Where
        names overlap, the new definitions win. The original instance
        is never mutated.

        Tag names that are not valid Python identifiers, such as ``*``
        and ``#``, can be passed via the ``tags`` dict. When both ``tags``
        and keyword arguments are provided, keyword arguments take
        precedence on name collisions. Role-mode definitions are bound
        to this instance's preset; an undefined role raises ``ValueError``.

        ```python
        >>> bb = BBCode().with_tags(kbd=TagDef(template="<kbd>{content}</kbd>"))
        >>> bb.convert("Press [kbd]C[/kbd].")
        'Press <kbd>C</kbd>.'

        ```

        :param tags: Tag definitions to add or override (accepts any
            tag name, including non-identifier names like ``*``).
        :param **kw_tags: Tag definitions to add or override (tag
            names must be valid Python identifiers).
        :returns: A new ``BBCode`` instance with the merged tags.
        """
        config = self._config
        added = _bind_roles({**(tags or {}), **kw_tags}, config.roles, config.preset)
        new: BBCode = object.__new__(BBCode)
        new._config = config.with_tags({**config.tags, **added})
        return new

    def convert(self, text: str) -> str:
        """Convert BBCode text to Markdown.

        Apply regex pre-processing passes, parse the text into an AST,
        and transform the AST into Markdown using the configured tag
        definitions. With ``escape``, plain text is escaped where the
        preset's Markdown would read it as syntax.

        A closing tag that ends the tags opened inside it opens them again
        after it, as ``fix()`` does, so ``[b][i]x[/b]y[/i]`` renders ``y``
        in italics too. With ``unknown_tags="passthrough"``, a tag that the
        profile does not define is text, written as it is.

        ```python
        >>> BBCode().convert("[b]Hello[/b] [i]world[/i]")
        '**Hello** *world*'

        ```

        :param text: The BBCode source text.
        :returns: The converted Markdown text.
        :raises OutputTooLargeError: If the output would pass
            ``max_output_ratio`` characters per input character, or
            ``MIN_OUTPUT_LIMIT`` characters when that is more.
        """
        escape = self._config.escape
        html_entities = self._config.html_entities
        protect_output = escape or html_entities
        text = _LINE_ENDING_RE.sub("\n", text)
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
        """Validate BBCode text and return a list of issues.

        Check for structural issues, such as unclosed and misnested tags,
        and for unknown tags when ``unknown_tags`` is ``"error"``. Every
        position is an offset into ``text``.

        ```python
        >>> BBCode().validate("[b]bold")
        [ValidationIssue(tag='b', message='Unclosed tag', position=0)]

        ```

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
            self._config.tags,
            self._config.self_closing_tags,
            validator_strategy,
            raw_tags=self._config.raw_tags,
            known_tags=self._config.known_tags,
            ends=self._config.ends,
            items=self._config.items,
        )

    def fix(self, text: str) -> str:
        """Fix structural issues in BBCode text.

        Parse the text with error recovery and re-emit a corrected
        version. Unclosed tags are closed, a link or other ``single_line``
        tag at the first blank line in its content. A misnested tag is
        closed where its enclosing tag ends and opened again after it, so
        ``[b][i]x[/b][/i]`` becomes ``[b][i]x[/i][/b]``. A link, a list or
        another tag that sets ``reopen = False`` is not opened again, and its
        late closing tag is dropped. A closing tag that matches no opening
        tag is kept as text. Closing tags go before the
        whitespace that ends the text. The result is BBCode, and fixing
        changes nothing that ``convert()`` renders, within the [limits][].

        ```python
        >>> BBCode().fix("[b][i]x[/b][/i]")
        '[b][i]x[/i][/b]'

        ```

        :param text: The BBCode source text.
        :returns: The fixed BBCode text.
        """
        text, saved, fillers = self._mask_regex_tags(text)
        fixed = _validator_fix(
            text,
            self._config.self_closing_tags,
            raw_tags=self._config.raw_tags,
            known_tags=self._config.known_tags,
            ends=self._config.ends,
            items=self._config.items,
        )
        return restore_regex_tags(fixed, saved, fillers)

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
        """Return the immutable mapping of tag names to definitions.

        Role-mode tags appear already bound: each carries the active
        preset's rendering for its role. Regex-mode definitions are left
        out: they match text by their pattern, and their names, such as
        ``headline_1``, are not tags a post can contain.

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
