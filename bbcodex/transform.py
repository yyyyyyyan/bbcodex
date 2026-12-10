"""Transform BBCode AST nodes into Markdown text."""

from __future__ import annotations

import bisect
import functools
import re
import sys
from dataclasses import dataclass, field, fields, replace
from functools import partial
from types import MappingProxyType
from typing import cast, get_args, Literal, TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode
from bbcodex.emit import close_tag, open_tag
from bbcodex.escape import (
    decode_html_entities,
    decode_url_entities,
    EDGE_WHITESPACE,
    encode,
    encode_query,
    encode_regex_url,
    encode_url,
    encoded_length,
    escape_entity_ampersands,
    escape_markdown,
    escape_marked_html,
    escape_marked_line,
    escape_math,
    escape_verbatim_html,
    GROUP_FILTERS,
    guard_raw_content,
    HTML_BLOCK_RE,
    html_length_bound,
    is_blank_line,
    is_line_start,
    is_unsafe_url,
    mark_text,
    MARKERS,
    math_length_bound,
    needs_escape,
    opens_html_block,
    PLACEHOLDER_FILTERS,
    protect,
    protected_after,
    SPAN_MARKS,
    strip_markers,
    TEXT_CLOSE,
    TEXT_OPEN,
    to_verbatim,
    URL_FILTERS,
    VERBATIM_CLOSE,
    VERBATIM_OPEN,
)
from bbcodex.exceptions import BBCodexError, OutputTooLargeError, UnknownTagError
from bbcodex.parser import (
    ATTR_NAME_PATTERN,
    AttrReader,
    Delimiters,
    ItemRule,
    QUOTES,
    raw_contents,
    RawContent,
    split_words,
    TAG_NAME_PATTERN,
    TagEnds,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence


UnknownTagStrategy = Literal["passthrough", "strip", "error"]
PipeTablePart = Literal["table", "row", "cell"]
PIPE_TABLE_PARTS = frozenset(get_args(PipeTablePart))

CONTENT_PLACEHOLDER = "{content}"
TEXT_PLACEHOLDER = "{text}"
ITEM_NUMBER_PLACEHOLDER = "{n}"
"""The placeholder an item's template fills with the item's number."""
DISTRIBUTE_FIELDS = ("template", "template_no_attr", "template_with_attr")

_REGEX_FLAGS = re.DOTALL | re.IGNORECASE
_POSITIONAL_KEY = "0"
_NAMED_PAIR_RE = re.compile(rf"^({ATTR_NAME_PATTERN})=(.*)", re.DOTALL)
_TEMPLATE_PLACEHOLDER_RE = re.compile(
    r"\{(content|text(?:\.[1-9][0-9]*)?|attr(?:\.([^}|]+))?)(?:\|([^}]*))?\}"
)
_GROUP_PLACEHOLDER_RE = re.compile(r"\{([1-9][0-9]*)(?:\|([^}]*))?\}")
_GROUP_FILL_RE = re.compile(
    r"(?:\{[1-9][0-9]*\|url\})+|\{([1-9][0-9]*)\}|\{([1-9][0-9]*)\|query\}"
)
_LIST_ITEM_RE = re.compile(r"^(?:- |\d+\. )", re.MULTILINE)
_LINE_MARKERS_RE = re.compile(r"(?:[ ]*(?:>(?!!)[ ]?|[-+*] |\d+[.)] ))+")
_RULE_RE = re.compile(r"[-*_]{3,}$")
_EDGE = f"[{EDGE_WHITESPACE}]"
_STRUCTURE = (
    rf"{_EDGE}*(?:[>\d]|[-+*](?:{_EDGE}|(?=\n|\Z))|[-*_]+{_EDGE}*(?=\n|\Z)"
    r"|#{1,6} |</?(?:details|summary|table|tr|td|th|ol|ul|li)\b|\[!)"
)
_FIRST_STRUCTURE_RE = re.compile(_STRUCTURE)
_NEXT_STRUCTURE_RE = re.compile("\n" + _STRUCTURE)
_HEADING_MARKER_RE = re.compile(r"#{1,6} ")
"""A heading's marker, which a distributed tag such as bold keeps outside it."""
_BLOCK_ONLY_RE = re.compile(
    r"(?:</?(?:details|summary|table|tr|td|th|ol|ul|li)\b|\[![A-Za-z]+\]|[-*_]{3,}$"
    r"|#{1,6}[ ])"
)
_NON_MARKER_RE = re.compile(r"[^>+*\-0-9.) \t]")
_MARKER_SCAN_LIMIT = 256
_FRAMING_NEWLINE_RE = re.compile(r"\A\r?\n|\r?\n\Z")
_BLOCK_SEPARATOR = "\n\n"
_PIPE_DELIMITER_CELL = " --- |"
_PIPE_EMPTY_CELL = "  |"
_PIPE_ROW_EDGES = "|\n"
_ESCAPED_CELL_PIPE_GROWTH = len(TEXT_CLOSE + "\\|" + TEXT_OPEN) - len("|")
"""How much one ``|`` of a cell grows by when it is escaped inside a text span."""
_CELL_PIPE_RE = re.compile(
    f"([{TEXT_OPEN}{VERBATIM_OPEN}])([^{SPAN_MARKS}]*)([{TEXT_CLOSE}{VERBATIM_CLOSE}])"
    r"|\|"
)
_BLOCK_NEXT = 1
_BREAK_NEXT = 2
_CONTENT_MARK = "\x00content\x00"
_ATTR_OVERHEAD = len("[=")
_TRAILING_BLANK = " \t" + SPAN_MARKS
"""What a paragraph break drops from the end of a line, marks aside."""
_EDGE_OR_MARK = EDGE_WHITESPACE + SPAN_MARKS
_BLANK_OR_MARK = " \t\n\r\x0b\x0c\u00a0" + SPAN_MARKS
"""What content that holds no text is made of."""
_URL_STOPS = " \t\n\"'<>()"
"""Characters that end a URL that a regex template writes before a group."""
_URL_OPENERS = frozenset("(<\"'=\n\t ")
_DESTINATION_OPENERS = frozenset("(<\n")
_WWW_PREFIX = "www."
_URL_SCHEME = "https://"
_AUTOLINK_RE = re.compile(
    r"[A-Za-z][A-Za-z0-9+.-]{1,31}:[^\x00-\x20<>]*"
    r"|[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*"
)
"""What CommonMark reads as an autolink in ``<…>``: a URL with a scheme, or an email."""
_WRAPPED_URL_RE = re.compile(r"<([^\s<>]+)>")
"""A URL that is already written as an autolink, which a link must not wrap again."""
TAB_WIDTH = 4
"""Columns from one tab stop to the next, as CommonMark counts them."""
MIN_FENCE_LENGTH = 3
"""Shortest run of backticks or tildes that makes a Markdown code fence."""
BACKTICK_FENCE_PATTERN = rf"`{{{MIN_FENCE_LENGTH},}}+(?![^\n]*`)"
"""Regex for the backticks that open a code fence, with none after them on the line.

A backtick fence's info string holds no backtick, so a run with another
backtick after it opens a code span. ``opens_code_span`` says the same of a
run that a regex has already matched.
"""
_BLOCK_TEMPLATE_RE = re.compile(
    rf"(?:{BACKTICK_FENCE_PATTERN}|~{{{MIN_FENCE_LENGTH},}}|[-*_]{{3,}}$|#{{1,6}}[ ]"
    r"|</?(?:table|details)\b)",
    re.IGNORECASE,
)
"""A template that starts a block: a fence, a rule, a heading, a table or details."""

_BACKTICK_RUN_RE = re.compile(r"`+")
_CODE_SPAN_RE = re.compile(r"(?<!`)(`+)\{content\}\1(?!`)")
_ONE_CODE_SPAN_RE = re.compile(
    r"(`+)(?P<before>[^`{}\r\n]*)\{content\}(?P<after>[^`{}\r\n]*)\1"
)
"""A whole template that is one code span, with fixed text beside ``{content}``.

The fixed text holds no backtick, brace, line feed or carriage return, so
the first and last backtick runs pair, and nothing before the span can
escape it.
"""
_MATH_BLOCK_RE = re.compile(r"\$\$\n?\{content\}\n?\$\$")
_BLANK_LINE_RE = re.compile(r"\n[ \t]*\n")
_LINE_START_RE = re.compile(r"\n(?=[^\n])")
"""A line break before a line that is not empty, which an item's indent follows."""
_LIST_MARKER = r"(?:[-*+]|\d{1,9}[.)])(?:[ ]{1,4}|\t)"
LIST_MARKER_PATTERN = rf"[ ]*{_LIST_MARKER}"
"""Regex for the indentation and marker that open a Markdown list item."""

_LIST_ITEM_START_RE = re.compile(rf"({LIST_MARKER_PATTERN})")
_FENCE_RUN_RE = re.compile(rf"`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}}")
_BLOCK_LINE = (
    rf"(?:{LIST_MARKER_PATTERN}|[ ]*(?:>|{BACKTICK_FENCE_PATTERN}"
    rf"|~{{{MIN_FENCE_LENGTH},}}|</?(?:ol|ul|li)\b))"
)
_BLOCK_LINE_START_RE = re.compile(_BLOCK_LINE)
_BLOCK_LINE_AFTER_BREAK_RE = re.compile(f"\n{_BLOCK_LINE}")
"""A block line, found at the start of a text and after a ``\\n``.

Two patterns, not one that starts with ``^`` and ``re.MULTILINE``, because
that one tries every position, where this one finds each line break first.
"""
_CONTAINER_PREFIX_RE = re.compile(rf"(?:(?>[ ]*(?:>[ ]?|{_LIST_MARKER})))*+[ ]*+")
"""Quote and list markers, which a code fence may follow on its line."""
_ZERO_WIDTH_SPACE = "\u200b"
_MAX_FENCE_INDENT = 3
"""The most spaces a block, such as a code fence, may have before it."""
_BODY_PREFIX_RE = re.compile(r"[ \t>]*")
_MARKED_SPACES_RE = re.compile(f"{TEXT_OPEN}([ \t]*){TEXT_CLOSE}")
_FENCE_END_RE = re.compile(rf"(?:^|\n)[ \t>]*(?:{_FENCE_RUN_RE.pattern})[ \t]*\Z")
_RAW_LINE_RE = re.compile(f"^[ \t>]*{VERBATIM_OPEN}", re.MULTILINE)
"""A line that starts with raw content, as each line of a code block does."""
_TEMPLATE_FENCE_RE = re.compile(
    rf"^(?P<indent>(?:(?>[ ]*(?:>[ ]?|{_LIST_MARKER})))*+[ ]*+)"
    rf"(?P<fence>`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}})(?P<rest>[^\n]*)$",
    re.MULTILINE,
)


@dataclass(frozen=True, slots=True)
class TagDef:
    r"""The definition of one BBCode tag: what the tag becomes in Markdown.

    A definition uses one of three modes. In role mode it names a ``role``,
    and the active preset renders the tag. In template mode it holds the
    Markdown itself, with the placeholders ``{content}``, ``{text}`` and
    ``{attr}``. In regex mode a ``pattern`` rewrites the text before it is
    parsed.

    A profile's TOML uses the same field names.
    [Tag definition fields][tag-definition-fields] describes each field with
    examples, and [How a template renders][how-a-template-renders] says how
    a template's values are escaped.

    :param template: Template for the tag, when no other template applies.
    :param template_no_attr: Template for a tag with no attribute.
    :param template_with_attr: Template for a tag with an attribute.
    :param template_block: Template for a tag that renders as a block. A tag
        uses it when its content holds a line break, when it stands on a
        line of its own outside markup that holds no block, such as bold, or
        when it has an attribute that this template shows and the other
        template doesn't, such as the language of a code block.
        [Template mode][template-mode] gives the whole rule.
    :param template_inline: Template for a tag that follows text on its
        line, when its content holds no line break.
    :param pattern: Regular expression that a regex-mode tag matches in the
        text.
    :param replace: Text that replaces each match of ``pattern``. ``{1}``
        and ``{2}`` insert its groups.
    :param sub_pattern: Second regular expression, applied to each group of
        a match before ``replace``. Set it together with ``sub_replace``.
    :param sub_replace: Text that replaces each match of ``sub_pattern``.
    :param self_closing: Whether the tag has no closing tag, as ``[hr]``
        has none.
    :param content_prefix: Prefix for each line of the content, such as
        ``"> "`` for a quote.
    :param distribute: Whether to apply the template to each line of the
        content separately.
    :param skip_blank: Whether to render empty or blank content alone,
        without the template.
    :param single_line: Whether to join the lines of the content with
        spaces, as for the text of a link.
    :param pipe_table: The part of a pipe table that the tag is:
        ``"table"``, ``"row"`` or ``"cell"``.
    :param raw: Whether to leave the content unparsed, as for ``[code]``.
    :param role: Name of the role that the active preset renders, such as
        ``"bold"``.
    :param item_of: The tag that holds this one as an item, as ``list``
        holds ``*``, or a tuple of such tags. An item needs no closing tag.
    :param line_item: Whether the item is complete outside its ``item_of``
        tag, so that ``validate`` doesn't report it there.
    :param template_item: Template for each item directly inside this tag,
        such as ``"- {content}"``. ``{n}`` is the item's number.
    :param variants: Definitions that replace this one for an attribute
        value, such as ``"a"`` for ``[list=a]``. A value may be a list of
        definitions that each set ``text_pattern``: the first whose pattern
        matches the tag's text applies, and with none the tag's own
        definition does. The mapping is stored read-only, lists as tuples,
        and takes no part in the hash.
    :param own_template: Whether an item keeps its own template inside its
        ``item_of`` tag.
    :param attr_pattern: Regular expression whose group 1 replaces the
        attribute, for an attribute that packs several values, such as
        ``[quote=bob|123]``.
    :param reopen: Whether to open the tag again after a tag around it
        closes first. ``False`` suits a link.
    :param variant: The variant of the ``role`` that renders the tag, whatever
        its attribute, such as ``"1"`` for ``[h1]`` with the ``heading``
        role. A preset that has no such variant renders the role's own
        definition.
    :param attr_as_text: Regular expression that an attribute matches in
        full when it is the tag's text, as the URL is in Gazelle's
        ``[img=URL]``. It matches the attribute after ``=`` as written,
        quotes included, and one after a space only with
        ``attr_after_space``.
        Such a tag is whole at its opening tag: it has no content and no
        closing tag, and it renders as the same tag with the attribute as
        its text and no attribute, so ``attr_pattern`` applies only to the
        tag when it is not whole.
    :param open: The string that opens the tag in place of ``[name]``, such
        as ``==`` for Gazelle's ``==Heading==``. Set it with ``close``.
        ``Delimiters`` in ``bbcodex.parser`` says how such a tag is read.
    :param close: The string that closes the tag in place of ``[/name]``.
    :param text_pattern: Regular expression that the tag's whole text
        matches, whose groups the templates write as ``{text.1}``,
        ``{text.2}`` and so on. A variant whose pattern doesn't match the
        text doesn't apply. On the tag's own definition, ``{text.N}`` is
        the whole text when the pattern doesn't match.
    :param attr_after_space: Whether ``attr_as_text`` also matches a value
        after a space, as in Godot's ``[method Node3D.hide]``. The value
        must hold no ``[``, ``]`` or line break, and the pattern must match
        all of it. Any other value after a space is read as before.
    :param name_as_text: Regular expression that the text between ``[``
        and ``]`` matches in full when it is this tag, written as its text
        alone, as Godot's class reference writes ``[Sprite2D]``. The text
        holds no ``[``, ``]`` or line break, and is the tag's content. A
        profile can have one such tag.
    :param line_items: Whether each line of the content is an item, which
        renders through the tag's ``template_item``, as Godot's ``[ul]``
        writes one item on each line. A line that holds only a tag that
        sets ``line_items`` too, such as a nested list, joins the item
        before it. An inline tag that spans lines is split at its line
        breaks, and a line that starts with an item tag of this one, such
        as ``[*]``, is left as it is.
    :param attr_words: Words that may stand alone after a space in the
        tag's attribute, as Godot's ``[code skip-lint]``. The tag reads such
        a value and ignores it: it renders as it does with no attribute,
        and ``fix`` writes the value back.
    :raises ValueError: If the fields mix two modes, or break a rule for
        templates, items, variants, ``attr_pattern``, ``attr_as_text``,
        ``attr_after_space``, ``name_as_text``, ``line_items``,
        ``attr_words`` or delimiters.
    :raises TypeError: If ``item_of``, ``line_item``, ``reopen``,
        ``attr_pattern``, ``variant``, ``attr_as_text``,
        ``attr_after_space``, ``name_as_text``, ``line_items`` or
        ``attr_words`` has the wrong type.
    """

    template: str | None = None
    template_no_attr: str | None = None
    template_with_attr: str | None = None
    template_block: str | None = None
    template_inline: str | None = None
    pattern: str | None = None
    replace: str | None = None
    sub_pattern: str | None = None
    sub_replace: str | None = None
    self_closing: bool = False
    content_prefix: str | None = None
    distribute: bool = False
    skip_blank: bool = False

    single_line: bool = False
    raw: bool = False
    role: str | None = None
    pipe_table: PipeTablePart | None = None
    item_of: str | tuple[str, ...] | None = None
    line_item: bool = False
    template_item: str | None = None
    variants: Mapping[str, TagDef | tuple[TagDef, ...]] | None = field(
        default=None, hash=False
    )
    own_template: bool = False

    attr_pattern: str | None = None
    reopen: bool = True

    variant: str | None = None
    attr_as_text: str | None = None
    open: str | None = None
    close: str | None = None
    text_pattern: str | None = None
    attr_after_space: bool = False
    name_as_text: str | None = None
    line_items: bool = False

    attr_words: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        """Reject a definition that mixes modes, and unbounded templates.

        A definition is in one mode, role, template or regex. The rules
        that stop the output from multiplying at every level of nesting
        are that a second ``{content}`` doubles it, and that a line break
        in a prefix or a per-line template doubles the lines. An item holds
        content and is ended by the tags around it, so it can be neither
        self-closing nor raw.

        :raises ValueError: If ``role`` is set together with a rendering field,
            if a template field is set together with a regex field, if a
            template uses ``{content}`` more than once, if a ``distribute``
            definition uses ``{text}`` or a line break in a template, if
            ``content_prefix`` contains a line break, if a placeholder
            names an unknown filter or filters ``{content}``, if
            ``pipe_table`` is not one of its three parts, if ``item_of`` is
            set on a raw, self-closing or regex tag, if ``line_item`` is set
            without ``item_of``, if ``template_item`` has no ``{content}``
            or the tag has no template of its own beside it, if a variant
            sets a field that is not a rendering field, if ``variant`` is
            set without ``role``, or if ``attr_pattern`` is not a regular
            expression with a group, or is set on a regex tag or on a tag
            that never uses ``{attr}``, or if ``attr_as_text`` is not a
            regular expression, or is set on a raw, self-closing, item or
            regex tag, or if ``attr_after_space`` is set without
            ``attr_as_text``. ``_check_item``, ``_check_variant`` and
            ``_check_attr_as_text`` raise ``TypeError`` for a field of the
            wrong type.
        """
        _check_item(self)
        _check_variant(self)
        _freeze_variants(self)
        if self.role is not None:
            conflicting = _role_conflicts(self)
            if conflicting:
                msg = (
                    f"TagDef with role {self.role!r} also sets {conflicting}; "
                    f"the preset renders the role, so remove {conflicting} "
                    "or remove 'role'"
                )
                raise ValueError(msg)
        templated = [n for n in TEMPLATE_FIELDS if getattr(self, n) is not None]
        regex = [n for n in REGEX_FIELDS if getattr(self, n) is not None]
        if templated and regex:
            msg = (
                "a definition mixes template and regex fields: "
                f"{', '.join(map(repr, templated))} with "
                f"{', '.join(map(repr, regex))}; use one mode"
            )
            raise ValueError(msg)
        for name in REGEX_TEMPLATE_FIELDS:
            template = getattr(self, name)
            if template is not None:
                _check_filters(name, template)
        for name in TEMPLATE_FIELDS:
            template = getattr(self, name)
            if template is not None:
                _check_template(name, template, distribute=self.distribute)
        if self.pipe_table is not None and self.pipe_table not in PIPE_TABLE_PARTS:
            msg = (
                f"TagDef pipe_table {self.pipe_table!r} is not one of "
                f"{quoted_names(sorted(PIPE_TABLE_PARTS))}"
            )
            raise ValueError(msg)
        if self.content_prefix is not None and "\n" in self.content_prefix:
            msg = (
                f"TagDef content_prefix {self.content_prefix!r} contains a "
                "line break; a prefix must fit on one line"
            )
            raise ValueError(msg)
        _check_attr_pattern(self, regex)
        _check_attr_as_text(self, regex)
        _check_delimiters(self, regex)
        _check_name_as_text(self, regex)
        _check_line_items(self, regex)
        _check_attr_words(self, regex)
        _check_text_pattern(self, regex)


def opens_code_span(fence: str, rest: str) -> bool:
    """Tell whether a fence run with ``rest`` after it on its line opens a code span.

    It does when it is backticks and ``rest`` holds one, as
    ``BACKTICK_FENCE_PATTERN`` says.

    :param fence: The run of backticks or tildes that starts the line.
    :param rest: The rest of the line after it.
    :returns: Whether the line opens a code span, not a code fence.
    """
    return fence[0] == "`" and "`" in rest


def quoted_names(names: Iterable[str]) -> str:
    """Join names with commas, each in quotes, for an error message.

    :param names: The names, in the order to show them.
    :returns: ``"'a', 'b'"`` for ``["a", "b"]``.
    """
    return ", ".join(repr(name) for name in names)


@functools.cache
def _compile_attr_pattern(pattern: str) -> re.Pattern[str]:
    """Compile an ``attr_pattern`` with the flags of a regex tag, once."""
    return re.compile(pattern, _REGEX_FLAGS)


def _check_attr_pattern(tag_def: TagDef, regex: list[str]) -> None:
    """Reject an ``attr_pattern`` that is unusable or sits on a tag that ignores it.

    :param tag_def: The definition to check.
    :param regex: The regex fields that the definition sets.
    :raises TypeError: If the pattern is not a string.
    :raises ValueError: If the pattern is not a regular expression, has no
        group for the part of the attribute to keep, or is set on a regex tag
        or on a template tag that never uses ``{attr}``.
    """
    pattern = tag_def.attr_pattern
    if pattern is None:
        return
    if not isinstance(pattern, str):
        msg = f"TagDef attr_pattern must be a string, got {type(pattern).__name__}"
        raise TypeError(msg)
    try:
        compiled = _compile_attr_pattern(pattern)
    except re.error as exc:
        msg = f"TagDef attr_pattern {pattern!r} is not a regular expression: {exc}"
        raise ValueError(msg) from exc
    if compiled.groups < 1:
        msg = (
            f"TagDef attr_pattern {pattern!r} has no group; put the part of "
            "the attribute to keep in parentheses"
        )
        raise ValueError(msg)
    if regex:
        msg = (
            "TagDef attr_pattern does nothing in regex mode, which sets "
            f"{', '.join(map(repr, regex))}; remove it"
        )
        raise ValueError(msg)
    templates = [getattr(tag_def, name) for name in TEMPLATE_FIELDS]
    if tag_def.role is None and not any("{attr" in t for t in templates if t):
        msg = (
            "TagDef attr_pattern has no effect: no template uses {attr}; "
            "remove it or use the attribute in a template"
        )
        raise ValueError(msg)


def _check_attr_as_text(tag_def: TagDef, regex: list[str]) -> None:
    """Reject an ``attr_as_text`` that is unusable or contradicts how the tag parses.

    :param tag_def: The definition to check.
    :param regex: The regex fields that the definition sets.
    :raises TypeError: If the pattern is not a string, or
        ``attr_after_space`` is not a boolean.
    :raises ValueError: If the pattern is not a regular expression, the
        tag is raw, self-closing, an item or a regex tag, or
        ``attr_after_space`` is set without the pattern.
    """
    if not isinstance(tag_def.attr_after_space, bool):
        msg = (
            "TagDef attr_after_space must be a boolean, got "
            f"{type(tag_def.attr_after_space).__name__}"
        )
        raise TypeError(msg)
    pattern = tag_def.attr_as_text
    if pattern is None:
        if tag_def.attr_after_space:
            msg = (
                "TagDef sets attr_after_space without attr_as_text; set "
                "attr_as_text to the pattern that the value after the space "
                "must match"
            )
            raise ValueError(msg)
        return
    if not isinstance(pattern, str):
        msg = f"TagDef attr_as_text must be a string, got {type(pattern).__name__}"
        raise TypeError(msg)
    try:
        _compile_attr_pattern(pattern)
    except re.error as exc:
        msg = f"TagDef attr_as_text {pattern!r} is not a regular expression: {exc}"
        raise ValueError(msg) from exc
    conflicts = [
        name
        for name, value in (
            ("raw", tag_def.raw),
            ("self_closing", tag_def.self_closing),
            ("item_of", tag_def.item_of is not None),
        )
        if value
    ] + regex
    if conflicts:
        msg = (
            f"TagDef sets attr_as_text with {quoted_names(conflicts)}; a tag whose "
            "attribute is its text is whole at its opening tag, so remove "
            f"{quoted_names(conflicts)} or remove attr_as_text"
        )
        raise ValueError(msg)


def _check_name_as_text(tag_def: TagDef, regex: list[str]) -> None:
    """Reject a ``name_as_text`` that is unusable or contradicts how the tag parses.

    :param tag_def: The definition to check.
    :param regex: The regex fields that the definition sets.
    :raises TypeError: If the pattern is not a string.
    :raises ValueError: If the pattern is not a regular expression, the
        tag is raw, self-closing, an item, a regex tag, or one that sets
        ``attr_as_text``, ``attr_pattern`` or ``open`` and ``close``, or a
        template of the tag uses ``{attr}``, which such a tag never has.
    """
    pattern = tag_def.name_as_text
    if pattern is None:
        return
    if not isinstance(pattern, str):
        msg = f"TagDef name_as_text must be a string, got {type(pattern).__name__}"
        raise TypeError(msg)
    try:
        _compile_attr_pattern(pattern)
    except re.error as exc:
        msg = f"TagDef name_as_text {pattern!r} is not a regular expression: {exc}"
        raise ValueError(msg) from exc
    conflicts = [
        name
        for name, value in (
            ("raw", tag_def.raw),
            ("self_closing", tag_def.self_closing),
            ("item_of", tag_def.item_of is not None),
            ("attr_as_text", tag_def.attr_as_text is not None),
            ("attr_pattern", tag_def.attr_pattern is not None),
            ("open", tag_def.open is not None),
        )
        if value
    ] + regex
    with_attr = [
        name for name in TEMPLATE_FIELDS if "{attr" in (getattr(tag_def, name) or "")
    ]
    if with_attr:
        msg = (
            f"TagDef sets name_as_text, but {quoted_names(with_attr)} uses "
            "{attr}; a tag written as its text alone in brackets has no "
            "attribute, so use {content} or {text}"
        )
        raise ValueError(msg)
    if conflicts:
        msg = (
            f"TagDef sets name_as_text with {quoted_names(conflicts)}; a tag "
            "written as its text alone in brackets holds that text and nothing "
            f"else, so remove {quoted_names(conflicts)} or remove name_as_text"
        )
        raise ValueError(msg)


def _check_line_items(tag_def: TagDef, regex: list[str]) -> None:
    """Reject ``line_items`` on a tag that can't hold its lines as items.

    A role's ``template_item`` is checked when ``BBCode`` binds the role.
    """
    if not isinstance(tag_def.line_items, bool):
        msg = (
            "TagDef line_items must be a boolean, got "
            f"{type(tag_def.line_items).__name__}"
        )
        raise TypeError(msg)
    if not tag_def.line_items:
        return
    conflicts = [
        name
        for name, value in (
            ("raw", tag_def.raw),
            ("self_closing", tag_def.self_closing),
            ("item_of", tag_def.item_of is not None),
            ("distribute", tag_def.distribute),
        )
        if value
    ] + regex
    if conflicts:
        msg = (
            f"TagDef sets line_items with {quoted_names(conflicts)}; a tag whose "
            "lines are its items holds them as a list does, so remove "
            f"{quoted_names(conflicts)} or remove line_items"
        )
        raise ValueError(msg)
    if tag_def.role is None and tag_def.template_item is None:
        msg = (
            "TagDef sets line_items without template_item; set template_item to "
            "the template of each line, such as '- {content}'"
        )
        raise ValueError(msg)


LINE_ITEM = "\x00line"
"""The name of the item that holds one line of a ``line_items`` tag.

No tag in brackets can have it, so it never stands for a tag of the text.
"""


def with_line_items(tags: dict[str, TagDef]) -> dict[str, TagDef]:
    """Add the definition of a line's item when a tag sets ``line_items``.

    :param tags: Tag definitions.
    :returns: ``tags``, with ``LINE_ITEM`` as an item of each such tag.
    """
    containers = tuple(name for name, tag in tags.items() if tag.line_items)
    if not containers:
        return tags
    return {**tags, LINE_ITEM: TagDef(template="{content}", item_of=containers)}


_SPLIT_DEPTH = 8
"""How many inline tags deep a line item splits a tag at its line breaks.

Each level copies a tag once for each line, so the cap keeps the copies to
a small multiple of the lines. A tag nested deeper stays whole.
"""


def _split_lines(
    node: Node, tags: dict[str, TagDef], depth: int = 0
) -> list[list[Node]]:
    """Split a node at its line breaks, with an inline tag around each of its lines.

    A tag that holds blocks, such as a code block or a list, a tag that no
    definition renders, and a tag nested deeper than ``_SPLIT_DEPTH`` stay
    whole on the line where they start.
    """
    if isinstance(node, TextNode):
        lines: list[list[Node]] = []
        offset = node.position
        for part in node.text.split("\n"):
            lines.append([TextNode(part, offset)] if part else [])
            offset += len(part) + 1
        return lines
    tag_def = tags.get(node.name)
    if (
        tag_def is None
        or node.self_closing
        or _holds_blocks(tag_def)
        or depth >= _SPLIT_DEPTH
    ):
        return [[node]]
    split: list[list[Node]] = [[]]
    for child in node.children:
        first, *rest = _split_lines(child, tags, depth + 1)
        split[-1].extend(first)
        split.extend(rest)
    if len(split) == 1:
        return [[node]]
    return [[replace(node, children=tuple(line))] if line else [] for line in split]


def _line_items(
    container: str, nodes: tuple[Node, ...], tags: dict[str, TagDef]
) -> tuple[Node, ...]:
    """Group a ``line_items`` tag's children into one item per line, in linear time."""
    items: list[list[Node]] = []
    kept: list[Node] = []
    line: list[Node] = []

    def end_line() -> None:
        held = [
            node
            for node in line
            if not isinstance(node, TextNode) or node.text.strip(_BLANK_OR_MARK)
        ]
        if held and _is_item_of(held[0], container, tags):
            flush()
            kept.extend(line)
        elif len(held) == 1 and items and _is_line_items(held[0], tags):
            items[-1].extend((TextNode("\n", held[0].position), held[0]))
        elif held:
            items.append(list(line))
        line.clear()

    def flush() -> None:
        kept.extend(
            TagNode(LINE_ITEM, None, tuple(item), position=item[0].position)
            for item in items
        )
        items.clear()

    for node in nodes:
        first, *rest = _split_lines(node, tags)
        line.extend(first)
        for following in rest:
            end_line()
            line.extend(following)
    end_line()
    flush()
    return tuple(kept)


def _is_item_of(node: Node, container: str, tags: dict[str, TagDef]) -> bool:
    """Tell whether a node is an item tag of ``container``, such as ``[*]``."""
    if not isinstance(node, TagNode):
        return False
    tag_def = tags.get(node.name)
    if tag_def is None or tag_def.item_of is None:
        return False
    holders = (
        (tag_def.item_of,) if isinstance(tag_def.item_of, str) else tag_def.item_of
    )
    return container in (holder.lower() for holder in holders)


def _is_line_items(node: Node, tags: dict[str, TagDef]) -> bool:
    """Tell whether a node is a tag that sets ``line_items``, such as a nested list."""
    if not isinstance(node, TagNode):
        return False
    tag_def = tags.get(node.name)
    return tag_def is not None and tag_def.line_items


_ATTR_WORD_RE = re.compile(r"[^\s\[\]=\"']+")


def _check_attr_words(tag_def: TagDef, regex: list[str]) -> None:
    """Store a list ``attr_words`` as a tuple, and reject words that can't be read.

    :param tag_def: The definition to check.
    :param regex: The regex fields that the definition sets.
    :raises TypeError: If ``attr_words`` is not a tuple or a list of strings.
    :raises ValueError: If it is empty, a word is empty or holds whitespace,
        a bracket, ``=`` or a quote, or the tag is a regex tag or sets
        ``attr_after_space``.
    """
    words = tag_def.attr_words
    if words is None:
        return
    if isinstance(words, list):
        words = tuple(words)
        object.__setattr__(tag_def, "attr_words", words)
    if not isinstance(words, tuple) or not all(isinstance(w, str) for w in words):
        msg = f"TagDef attr_words must be a list of strings, not {words!r}"
        raise TypeError(msg)
    if not words:
        msg = "TagDef attr_words is empty; name the words, or remove attr_words"
        raise ValueError(msg)
    bad = [word for word in words if _ATTR_WORD_RE.fullmatch(word) is None]
    if bad:
        msg = (
            f"TagDef attr_words {quoted_names(bad)} can't stand alone after the "
            "tag's name; a word holds no whitespace, bracket, '=' or quote"
        )
        raise ValueError(msg)
    if tag_def.attr_after_space:
        msg = (
            "TagDef sets attr_words with attr_after_space; the value after a "
            "space is either the tag's text or words that it ignores, so remove "
            "one of them"
        )
        raise ValueError(msg)
    if regex:
        msg = (
            f"TagDef sets attr_words with {quoted_names(regex)}; a regex tag is "
            "rewritten before parsing, so remove attr_words"
        )
        raise ValueError(msg)


def attr_word_sets(tags: Mapping[str, TagDef]) -> dict[str, frozenset[str]]:
    """Return each tag's ``attr_words`` in lowercase, for the parser.

    :param tags: Tag definitions.
    :returns: The words of each tag that reads words alone after a space.
    """
    return {
        name.lower(): frozenset(word.lower() for word in tag_def.attr_words)
        for name, tag_def in tags.items()
        if tag_def.attr_words is not None
    }


def name_text_tag(tags: Mapping[str, TagDef]) -> tuple[str, re.Pattern[str]] | None:
    """Return the tag that sets ``name_as_text``, with its compiled pattern, if any.

    :param tags: Tag definitions.
    :returns: The tag's name and pattern, or ``None``.
    :raises ValueError: If two tags set ``name_as_text``.
    """
    found = sorted(
        (name, tag_def.name_as_text)
        for name, tag_def in tags.items()
        if tag_def.name_as_text is not None
    )
    if len(found) > 1:
        msg = (
            f"Tags {quoted_names(name for name, _ in found)} all set "
            "name_as_text; a profile can have one, because two patterns could "
            "both match the same text"
        )
        raise ValueError(msg)
    if not found:
        return None
    name, pattern = found[0]
    return name, _compile_attr_pattern(pattern)


def attr_text_patterns(tags: Mapping[str, TagDef]) -> dict[str, re.Pattern[str]]:
    """Return the compiled ``attr_as_text`` of each tag that sets one, for the parser.

    :param tags: Tag definitions.
    :returns: The pattern of each tag whose attribute can be its text.
    """
    return {
        name: _compile_attr_pattern(tag_def.attr_as_text)
        for name, tag_def in tags.items()
        if tag_def.attr_as_text is not None
    }


_TEXT_INDEX_RE = re.compile(r"\{text\.([1-9][0-9]*)(?:\|[^}]*)?\}")


def _check_text_pattern(tag_def: TagDef, regex: list[str]) -> None:
    """Reject a ``text_pattern`` that is unusable, or ``{text.N}`` that it can't fill.

    :param tag_def: The definition to check.
    :param regex: The regex fields that the definition sets.
    :raises TypeError: If the pattern is not a string.
    :raises ValueError: If the pattern is not a regular expression, the tag
        is an item, holds items or is a regex tag, or a template uses
        ``{text.N}`` with no pattern or past the pattern's groups.
    """
    pattern = tag_def.text_pattern
    templates = [getattr(tag_def, name) or "" for name in TEMPLATE_FIELDS]
    used = [int(m.group(1)) for t in templates for m in _TEXT_INDEX_RE.finditer(t)]
    if pattern is None:
        if used:
            msg = (
                f"TagDef uses {{text.{used[0]}}} without text_pattern; set the "
                "pattern whose group it writes"
            )
            raise ValueError(msg)
        return
    if not isinstance(pattern, str):
        msg = f"TagDef text_pattern must be a string, got {type(pattern).__name__}"
        raise TypeError(msg)
    try:
        groups = _compile_attr_pattern(pattern).groups
    except re.error as exc:
        msg = f"TagDef text_pattern {pattern!r} is not a regular expression: {exc}"
        raise ValueError(msg) from exc
    if used and max(used) > groups:
        msg = (
            f"TagDef uses {{text.{max(used)}}}, but text_pattern {pattern!r} has "
            f"{groups} group{'' if groups == 1 else 's'}"
        )
        raise ValueError(msg)
    conflicts = [
        name
        for name, value in (
            ("item_of", tag_def.item_of is not None),
            ("template_item", tag_def.template_item is not None),
        )
        if value
    ] + regex
    if conflicts:
        msg = (
            f"TagDef sets text_pattern with {quoted_names(conflicts)}; a pattern "
            "reads the text of a tag that renders with its own template, so "
            f"remove {quoted_names(conflicts)} or remove text_pattern"
        )
        raise ValueError(msg)


def _text_match(tag_def: TagDef, text: str) -> re.Match[str] | None:
    """Match a definition's ``text_pattern`` against a tag's whole text."""
    if tag_def.text_pattern is None:
        return None
    return _compile_attr_pattern(tag_def.text_pattern).fullmatch(text)


_TAG_START_RE = re.compile(rf"\[(?:/|{TAG_NAME_PATTERN}|\Z)")
"""Matches a string that starts as a ``[name]`` or ``[/name]`` tag does."""


def _check_delimiters(tag_def: TagDef, regex: list[str]) -> None:
    """Reject ``open`` and ``close`` that can't delimit a tag, or a tag they don't suit.

    :param tag_def: The definition to check.
    :param regex: The regex fields that the definition sets.
    :raises TypeError: If ``open`` or ``close`` is not a string.
    :raises ValueError: If only one of them is set, either is empty or holds
        a letter, a digit or whitespace, ``open`` starts as a tag does, or
        the tag is self-closing, an item, a regex tag or one that sets
        ``attr_as_text``.
    """
    opening, closing = tag_def.open, tag_def.close
    if opening is None and closing is None:
        return
    for field_name, value in (("open", opening), ("close", closing)):
        if value is not None and not isinstance(value, str):
            msg = f"TagDef {field_name} must be a string, got {type(value).__name__}"
            raise TypeError(msg)
    if opening is None or closing is None:
        missing = "open" if opening is None else "close"
        msg = f"TagDef sets one of 'open' and 'close' without {missing!r}; set both"
        raise ValueError(msg)
    for field_name, value in (("open", opening), ("close", closing)):
        if not value or any(char.isalnum() or char.isspace() for char in value):
            msg = (
                f"TagDef {field_name} {value!r} must hold punctuation only: no "
                "letter, digit or whitespace"
            )
            raise ValueError(msg)
    if _TAG_START_RE.match(opening):
        msg = (
            f"TagDef open {tag_def.open!r} starts as a [name] tag does, so it "
            "would take the tags of the text"
        )
        raise ValueError(msg)
    conflicts = [
        name
        for name, value in (
            ("self_closing", tag_def.self_closing),
            ("item_of", tag_def.item_of is not None),
            ("attr_as_text", tag_def.attr_as_text is not None),
        )
        if value
    ] + regex
    if conflicts:
        msg = (
            f"TagDef sets open and close with {quoted_names(conflicts)}; a "
            "delimited tag holds what is between its strings, so remove "
            f"{quoted_names(conflicts)} or remove open and close"
        )
        raise ValueError(msg)


def delimited_tags(tags: Mapping[str, TagDef]) -> dict[str, Delimiters]:
    """Return the strings of each tag that sets ``open`` and ``close``, for the parser.

    :param tags: Tag definitions.
    :returns: The delimiters of each delimited tag.
    :raises ValueError: If two tags open with the same string.
    """
    found: dict[str, Delimiters] = {}
    by_open: dict[str, str] = {}
    for name, tag_def in tags.items():
        if tag_def.open is None or tag_def.close is None:
            continue
        other = by_open.setdefault(tag_def.open, name)
        if other != name:
            first, second = sorted((other, name))
            msg = f"Tags {first!r} and {second!r} both open with {tag_def.open!r}"
            raise ValueError(msg)
        found[name] = Delimiters(tag_def.open, tag_def.close)
    return found


def _pick_attr(attr: str | None, tag_def: TagDef) -> str | None:
    """Return the part of an attribute that ``attr_pattern`` picks.

    The pattern is matched against the first value of the attribute, the one
    that ``{attr.0}`` writes, so the quotes around it and a named pair after
    it, as in ``"bob|1" title=t``, are not part of the text. An attribute
    with only named pairs is matched without the quotes that wrap it whole.
    The attribute stays as written when the tag has no pattern, the pattern
    does not match at its start, or group 1 is empty.
    """
    if tag_def.attr_pattern is None or attr is None:
        return attr
    pattern = _compile_attr_pattern(tag_def.attr_pattern)
    first = parse_attrs(attr).get(_POSITIONAL_KEY)
    match = pattern.match(_unquote_attr(attr) if first is None else first)
    picked = str(match.group(1)) if match else ""
    return picked or attr


TEMPLATE_FIELDS = tuple(f.name for f in fields(TagDef) if f.name.startswith("template"))
REGEX_FIELDS = ("pattern", "replace", "sub_pattern", "sub_replace")
REGEX_TEMPLATE_FIELDS = ("replace", "sub_replace")


def _check_template(field: str, template: str, *, distribute: bool) -> None:
    """Reject a template whose output could multiply at every level of nesting.

    :param field: The template field, for the error message.
    :param template: The template to check.
    :param distribute: Whether the definition applies its template per line.
    :raises ValueError: If the template repeats ``{content}``, has a bad
        filter or a filter on a fence line, or, with ``distribute``, uses
        ``{text}`` or a line break.
    """
    _check_filters(field, template)
    parsed = _parse_template(template)
    for line in parsed.lines:
        if line.fence is not None and any(
            m.group(3) for m in _TEMPLATE_PLACEHOLDER_RE.finditer(line.text)
        ):
            msg = (
                f"TagDef {field} {template!r} filters a placeholder on the "
                f"fence line {line.text!r}, where it becomes the info string; "
                "remove the filter"
            )
            raise ValueError(msg)
    if parsed.content_uses > 1:
        msg = (
            f"TagDef {field} {template!r} uses {CONTENT_PLACEHOLDER} "
            f"{parsed.content_uses} times; use it once, and {TEXT_PLACEHOLDER} for "
            "the other places"
        )
        raise ValueError(msg)
    if distribute and parsed.text_uses:
        msg = (
            f"TagDef {field} {template!r} uses {TEXT_PLACEHOLDER} "
            f"with distribute; use {CONTENT_PLACEHOLDER}, or remove "
            "distribute"
        )
        raise ValueError(msg)
    if distribute and field in DISTRIBUTE_FIELDS and "\n" in template:
        msg = (
            f"TagDef {field} {template!r} contains a line break with "
            "distribute; remove the line break, or remove distribute"
        )
        raise ValueError(msg)


def _check_filters(field: str, template: str) -> None:
    """Reject a placeholder filter that is unknown or applied to ``{content}``.

    :param field: The template or replacement field, which sets the valid
        filters.
    :param template: The template or replacement to check.
    :raises ValueError: If a filter is not one the field accepts, or a
        template filters ``{content}``.
    """
    regex = field in REGEX_TEMPLATE_FIELDS
    pattern = _GROUP_PLACEHOLDER_RE if regex else _TEMPLATE_PLACEHOLDER_RE
    valid = GROUP_FILTERS if regex else PLACEHOLDER_FILTERS
    for m in pattern.finditer(template):
        how = m.group(2) if regex else m.group(3)
        if how is None:
            continue
        if not regex and m.group(1) == "content":
            msg = (
                f"TagDef {field} {template!r} filters {CONTENT_PLACEHOLDER}, "
                f"which is Markdown; filter {TEXT_PLACEHOLDER} instead"
            )
            raise ValueError(msg)
        if how not in valid:
            msg = (
                f"TagDef {field} {template!r} uses unknown filter {how!r}; "
                f"valid filters are {quoted_names(sorted(valid))}"
            )
            raise ValueError(msg)


ROLE_COMPATIBLE_FIELDS = frozenset(
    {
        "role",
        "variant",
        "raw",
        "self_closing",
        "item_of",
        "line_item",
        "reopen",
        "attr_pattern",
        "attr_as_text",
        "attr_after_space",
        "name_as_text",
        "line_items",
        "attr_words",
        "open",
        "close",
        "pattern",
    }
)


def regex_role_replacement(role: str, role_def: TagDef) -> str:
    """Turn a preset role's template into the replacement of a regex tag.

    A regex tag that names a role writes what the role writes, with the
    first group of the match as ``{text}``. A value filtered for a URL is
    encoded as a regex group is, and the role's attributes are empty.

    :param role: The role's name, for the error message.
    :param role_def: The preset's definition of the role.
    :returns: The replacement, with ``{1}`` and ``{1|url}`` placeholders.
    :raises ValueError: If the role sets a template field beside
        ``template``, or its template uses ``{content}`` or a filter that a
        regex group has no equivalent of.
    """
    others = [
        name
        for name in TEMPLATE_FIELDS
        if name != "template" and getattr(role_def, name) is not None
    ]
    if role_def.template is None or others:
        msg = (
            f"Role {role!r} can't render a regex tag: it needs a plain "
            f"'template' and sets {others or ['no template']}"
        )
        raise ValueError(msg)

    def replace(m: re.Match[str]) -> str:
        how = m.group(3)
        if m.group(1).startswith("attr"):
            return ""
        if m.group(1) == "text" and how is None:
            return "{1}"
        if m.group(1) == "text" and how in URL_FILTERS:
            return "{1|url}"
        msg = (
            f"Role {role!r} can't render a regex tag: its template uses "
            f"{m.group()}, which a regex group has no equivalent of"
        )
        raise ValueError(msg)

    return _TEMPLATE_PLACEHOLDER_RE.sub(replace, role_def.template)


def item_rules(tags: Mapping[str, TagDef]) -> dict[str, ItemRule]:
    """Return how each item tag ends, for the parser.

    Tag names are lowercase when parsed, so ``item_of`` is compared in
    lowercase too.

    :param tags: Tag definitions.
    :returns: An ``ItemRule`` for each tag that sets ``item_of``.
    """
    rules: dict[str, ItemRule] = {}
    for name, tag_def in tags.items():
        if tag_def.item_of is None:
            continue
        holders = (
            (tag_def.item_of,) if isinstance(tag_def.item_of, str) else tag_def.item_of
        )
        first, *others = (holder.lower() for holder in holders)
        rules[name] = ItemRule(first, line=tag_def.line_item, also=tuple(others))
    return rules


VARIANT_FIELDS = frozenset(
    {
        *TEMPLATE_FIELDS,
        "content_prefix",
        "distribute",
        "skip_blank",
        "single_line",
        "text_pattern",
    }
)
"""The fields a variant may set: those that say how a tag renders."""


def _check_variants(variants: Mapping[str, TagDef | tuple[TagDef, ...]]) -> None:
    """Reject a variant that sets a field that is not a rendering field.

    :param variants: The variants to check, by attribute value.
    :raises ValueError: If a variant sets a field other than a rendering
        field, or holds no template, or a list of variants is empty or holds
        one that sets no ``text_pattern``, which would hide the ones after it.
    """
    for value, listed in variants.items():
        entries = listed if isinstance(listed, tuple) else (listed,)
        if isinstance(listed, tuple) and (
            not listed or any(v.text_pattern is None for v in listed)
        ):
            msg = (
                f"TagDef variant {value!r} is a list, so each of its "
                "definitions must set text_pattern, which picks the first that "
                "matches the text"
            )
            raise ValueError(msg)
        for variant in entries:
            _check_one_variant(value, variant)


def _check_one_variant(value: str, variant: TagDef) -> None:
    """Reject one variant that sets a field that is not a rendering field."""
    extra = sorted(
        f.name
        for f in fields(variant)
        if f.name not in VARIANT_FIELDS and getattr(variant, f.name) != f.default
    )
    if extra:
        msg = (
            f"TagDef variant {value!r} sets {quoted_names(extra)}; a variant "
            f"sets only how the tag renders: {quoted_names(sorted(VARIANT_FIELDS))}"
        )
        raise ValueError(msg)
    if all(getattr(variant, name) is None for name in TEMPLATE_FIELDS):
        msg = f"TagDef variant {value!r} has no template fields"
        raise ValueError(msg)


def _check_variant(tag_def: TagDef) -> None:
    """Reject a ``variant`` that is not a string, or that is set without ``role``.

    :param tag_def: The definition to check.
    :raises TypeError: If ``variant`` is not a string.
    :raises ValueError: If ``variant`` is set without ``role``.
    """
    if tag_def.variant is None:
        return
    if not isinstance(tag_def.variant, str):
        msg = f"TagDef variant must be a string, not {type(tag_def.variant).__name__}"
        raise TypeError(msg)
    if tag_def.role is None:
        msg = (
            f"TagDef sets variant {tag_def.variant!r} without role; a variant "
            "picks how the preset renders the tag's role"
        )
        raise ValueError(msg)


def _freeze_variants(tag_def: TagDef) -> None:
    """Check a definition's variants, if it has any, and store them read-only.

    ``_check_variants`` raises ``ValueError`` for a variant that sets a
    field other than a rendering field, or holds no template.

    :param tag_def: The definition whose ``variants`` to check and store.
    """
    if tag_def.variants is None:
        return
    frozen = {
        value: tuple(listed) if isinstance(listed, list) else listed
        for value, listed in tag_def.variants.items()
    }
    _check_variants(frozen)
    _check_text_variants(tag_def, frozen)
    object.__setattr__(tag_def, "variants", MappingProxyType(frozen))


def _check_text_variants(
    tag_def: TagDef, variants: Mapping[str, TagDef | tuple[TagDef, ...]]
) -> None:
    """Reject a variant that reads the text but lays out its content otherwise.

    A tag's children are laid out before its text is known, so they follow
    the tag's own definition. A variant that sets ``text_pattern`` must
    then lay them out the same way: hold blocks, and render as a block,
    exactly when the tag's own definition does. An item, and a tag that
    holds items, lay out their content by item, so no such variant applies
    to them.

    :param tag_def: The definition whose variants to check.
    :param variants: Its variants, by attribute value.
    :raises ValueError: If a variant that sets ``text_pattern`` lays out its
        content otherwise than the tag's own definition.
    """
    for value, listed in variants.items():
        for variant in listed if isinstance(listed, tuple) else (listed,):
            if variant.text_pattern is None:
                continue
            if tag_def.item_of is not None or tag_def.template_item is not None:
                msg = (
                    f"TagDef variant {value!r} sets text_pattern, but the tag is "
                    "an item or holds items, whose text no pattern reads"
                )
                raise ValueError(msg)
            if _holds_blocks(variant) != _holds_blocks(tag_def) or (
                _renders_as_block(variant) != _renders_as_block(tag_def)
            ):
                msg = (
                    f"TagDef variant {value!r} sets text_pattern, so it renders "
                    "content that the tag's own definition laid out; make both "
                    "render as a block, or neither"
                )
                raise ValueError(msg)


_CONTAINER_FIELDS = ("template", "template_no_attr", "template_with_attr")
"""The fields of which a tag with ``template_item`` needs one, to render itself."""


def _check_item_of(tag_def: TagDef) -> None:
    """Store a list ``item_of`` as a tuple, and reject one of the wrong type.

    :param tag_def: The definition to check.
    :raises TypeError: If ``item_of`` is not a string or a tuple of strings.
    :raises ValueError: If ``item_of`` is an empty tuple.
    """
    item_of = tag_def.item_of
    if isinstance(item_of, list):
        item_of = tuple(item_of)
        object.__setattr__(tag_def, "item_of", item_of)
    if isinstance(item_of, tuple):
        if not all(isinstance(holder, str) for holder in item_of):
            msg = f"TagDef item_of must hold strings, not {item_of!r}"
            raise TypeError(msg)
        if not item_of:
            msg = "TagDef item_of is empty; name the tags that hold the item"
            raise ValueError(msg)
    elif item_of is not None and not isinstance(item_of, str):
        msg = f"TagDef item_of must be a string, not {type(item_of).__name__}"
        raise TypeError(msg)


def _check_item(tag_def: TagDef) -> None:
    """Reject item fields of the wrong type, or that contradict how the tag parses.

    :param tag_def: The definition to check.
    :raises TypeError: If ``item_of`` is not a string or a tuple of strings,
        or ``line_item`` or ``reopen`` is not a bool.
    :raises ValueError: If ``item_of`` is an empty tuple, is set on a raw,
        self-closing or regex tag, ``line_item`` without ``item_of``, or a
        ``template_item`` without ``{content}``. ``_check_item_of`` raises
        for the type of ``item_of``.
    """
    _check_item_of(tag_def)
    for flag in ("line_item", "reopen"):
        value = getattr(tag_def, flag)
        if not isinstance(value, bool):
            msg = f"TagDef {flag} must be a bool, not {type(value).__name__}"
            raise TypeError(msg)
    if tag_def.item_of is not None and tag_def.pattern is not None:
        msg = (
            f"TagDef sets item_of {tag_def.item_of!r} with pattern; a regex tag "
            "is rewritten before parsing, so it is never an item"
        )
        raise ValueError(msg)
    if (
        tag_def.template_item is not None
        and CONTENT_PLACEHOLDER not in tag_def.template_item
    ):
        msg = (
            f"TagDef template_item {tag_def.template_item!r} has no "
            f"{CONTENT_PLACEHOLDER}; an item's template holds its content"
        )
        raise ValueError(msg)
    if tag_def.template_item is not None and not any(
        getattr(tag_def, name) is not None for name in _CONTAINER_FIELDS
    ):
        msg = (
            "TagDef sets template_item without a template for the tag "
            f"itself; set one of {quoted_names(_CONTAINER_FIELDS)}, such as "
            f"template = {CONTENT_PLACEHOLDER!r}"
        )
        raise ValueError(msg)
    if tag_def.line_item and tag_def.item_of is None:
        msg = "TagDef sets line_item without item_of; set item_of too"
        raise ValueError(msg)
    if tag_def.item_of is not None and (tag_def.raw or tag_def.self_closing):
        flag = "raw" if tag_def.raw else "self_closing"
        msg = (
            f"TagDef sets item_of {tag_def.item_of!r} with {flag}; an item "
            f"holds parsed content up to where it ends, so remove {flag}"
        )
        raise ValueError(msg)


def _role_conflicts(tag_def: TagDef) -> list[str]:
    """List the sorted rendering fields that a definition sets besides parsing flags."""
    return sorted(
        f.name
        for f in fields(tag_def)
        if f.name not in ROLE_COMPATIBLE_FIELDS
        and getattr(tag_def, f.name) != f.default
    )


def parse_attrs(raw: str) -> dict[str, str]:
    """Parse key="value" pairs and positional values from a raw attr string.

    Splitting rules:

    - Tokens are split on unquoted whitespace.
    - Quoted values (``"..."`` or ``'...'``) are preserved as single tokens,
      quotes stripped. A double quote closes at the next double quote. A
      single quote closes only at a single quote that ends a token, so
      ``O'Brien's`` holds no quote, and never past the ``key='`` of a later
      named pair; a single quote that nothing closes is plain text.
    - A token matching ``identifier=value`` (where identifier is
      ``[a-zA-Z_][a-zA-Z0-9_]*``) is a named pair.
    - All other tokens make the positional value, stored under key ``"0"``,
      which no named pair can use. Tokens that follow each other keep the
      whitespace between them, and the others are joined by one space.

    :param raw: Raw attribute string from ``TagNode.attr``.
    :returns: Dict mapping ``"0"`` to positional value and key names to their values.
    """
    result: dict[str, str] = {}
    positional = ""
    follows_positional = False
    previous_end = 0

    for start, end, token in AttrReader(raw).tokens(0, len(raw)):
        match = _NAMED_PAIR_RE.match(token)
        if match:
            result[match.group(1)] = match.group(2)
            follows_positional = False
        else:
            if positional:
                positional += raw[previous_end:start] if follows_positional else " "
            positional += token
            follows_positional = True
        previous_end = end

    if positional:
        result[_POSITIONAL_KEY] = positional

    return result


def _unquote_attr(value: str) -> str:
    """Strip the one pair of quotes that wraps a whole attribute value.

    ``"John Doe"`` and ``'John Doe'`` give ``John Doe``, also with spaces
    around the quotes. The quotes are read as ``parse_attrs`` reads them, so
    ``'it's'`` is one value, while ``"a" "b"``, which is two, stays as written.
    """
    inner = value.strip()
    if inner[:1] in QUOTES and len(inner) > 1 and inner.endswith(inner[0]):
        quoted = AttrReader(inner).quoted(0, len(inner))
        if quoted is not None and quoted[1] == len(inner):
            return quoted[0]
    return value


_UrlPlace = Literal["destination", "autolink", "text"]


def _encode_group_url(run: str, place: _UrlPlace) -> str:
    """Encode a regex tag's URL for its place, as ``_fill_groups`` does by default."""
    encoded = encode_regex_url(run)
    return escape_entity_ampersands(encoded) if place == "destination" else encoded


def _fill_groups(
    tmpl: str,
    texts: Sequence[str],
    wrap: Callable[[str], str] = str,
    encode_url: Callable[[str, _UrlPlace], str] = _encode_group_url,
    encode_query: Callable[[str], str] = encode_query,
) -> str:
    """Fill numbered placeholders in one pass, so group text stays as captured.

    Adjacent ``{N|url}`` placeholders make one URL, so their groups are
    encoded together, by ``encode_url``, and a scheme split across them is
    still found. ``encode_url`` is told where the URL lands: in a link
    destination or an HTML attribute, in an autolink, or in text. A
    ``{N|query}`` placeholder is one component of a query string, encoded by
    ``encode_query`` on its own.
    ``wrap`` is applied to what the template writes: its literal text and
    the encoded URLs in a link target, but not a plain group. An encoded
    URL elsewhere is text, which Markdown reads, so it is not wrapped.
    """

    def group(m: re.Match[str], number: int = 1) -> str:
        index = int(m.group(number))
        return texts[index - 1] if 1 <= index <= len(texts) else m.group()

    out: list[str] = []
    pos = 0
    for m in _GROUP_FILL_RE.finditer(tmpl):
        out.append(wrap(tmpl[pos : m.start()]))
        if m.group(1) is not None:
            out.append(group(m))
        elif m.group(2) is not None:
            query = encode_query(group(m, 2))
            place = _url_place(tmpl[: m.start()])
            out.append(query if place == "text" else wrap(query))
        else:
            run = "".join(map(group, _GROUP_PLACEHOLDER_RE.finditer(m.group())))
            place = _url_place(tmpl[: m.start()])
            encoded = encode_url(run, place)
            out.append(encoded if place == "text" else wrap(encoded))
        pos = m.end()
    out.append(wrap(tmpl[pos:]))
    return "".join(out)


def _url_place(before: str) -> _UrlPlace:
    """Tell where a URL that follows ``before`` lands.

    It is a link target in a Markdown link's destination, in an autolink,
    and in the value of an HTML attribute. Anywhere else it is text.
    """
    start = len(before)
    while start and before[start - 1] not in _URL_STOPS:
        start -= 1
    opener = before[:start]
    if opener.endswith("<"):
        return "autolink"
    if opener.endswith("]("):
        return "destination"
    quoted = opener.endswith(('"', "'")) and opener[:-1].rstrip(" \t").endswith("=")
    in_tag = opener.rfind("<") > opener.rfind(">")
    return "destination" if in_tag and (quoted or "=" in before[start:]) else "text"


def _build_replacer(
    tmpl: str,
    wrap: Callable[[str], str],
    encode_url: Callable[[str, _UrlPlace], str],
    encode_query: Callable[[str], str],
    rewrite: Callable[[str], str] = str,
) -> Callable[[re.Match[str]], str]:
    """Build a replacement function for regex substitution.

    :param tmpl: Template string with ``{1}``, ``{2}``, etc. placeholders.
    :param wrap: Applied to the text the template writes, as in
        ``_fill_groups``.
    :param encode_url: Encodes the text of each ``{N|url}`` run for its
        place, as in ``_fill_groups``.
    :param encode_query: Encodes the text of each ``{N|query}`` placeholder.
    :param rewrite: Applied to each captured group that took part in the
        match, before it fills the template.
    :returns: A function suitable for ``re.sub``.
    """

    def replacer(m: re.Match[str]) -> str:
        groups = [
            "" if m.group(i) is None else rewrite(m.group(i))
            for i in range(1, m.re.groups + 1)
        ]
        return _fill_groups(tmpl, groups, wrap, encode_url, encode_query)

    return replacer


_SLOT = "\ue000"
_FILLER_START = ord(_SLOT)
_FILLER_END = sys.maxunicode + 1
_SLOT_RE = re.compile(f"{_SLOT}(\\d+){_SLOT}")
_ESCAPED_SLOT = f"{_SLOT}0{_SLOT}"
_CLOSING_TAG_RE = re.compile(rf"\[/{TAG_NAME_PATTERN}\]")


def apply_regex_tags(
    text: str,
    tags: dict[str, TagDef],
    *,
    protect_output: bool = False,
    written: list[tuple[int, int]] | None = None,
    html_entities: bool = False,
    ends: TagEnds | None = None,
    known_tags: set[str] | None = None,
) -> str:
    """Apply all regex-mode tag substitutions to raw text.

    Regex tags are pre-processing passes that run on the raw BBCode text
    before AST parsing. Only tags with ``pattern`` and ``replace`` set
    are processed. Tags without regex fields are skipped.

    The content of raw tags (``raw = true``) is hidden from the passes:
    it is swapped for placeholders first and restored afterwards, so it
    reaches the output as written. A ``{N|url}`` group that holds raw
    content is encoded with that content in place. A raw tag that the
    closing tag of a tag around it ends gets its own closing tag back, so
    that a replacement which removes that closing tag doesn't let the raw
    content run on. An ``&`` that starts an
    entity in a URL that lands in a link destination is written as ``&amp;``,
    so that Markdown links to the URL as written.

    :param text: The raw BBCode source text.
    :param tags: Tag definitions (only regex-mode tags are applied).
    :param protect_output: Mark the Markdown that each replacement writes
        with ``bbcodex.escape.protect``, so that ``transform`` does not
        escape it.
    :param written: When given, it is filled in place with the start and
        end of each stretch of the result that a replacement wrote, in
        order, so that the parser can tell that text from the post's own.
    :param html_entities: Whether the text holds HTML entities, which
        ``transform`` decodes in text and attribute values. The groups of a
        ``{N|url}`` run are decoded here instead, with
        ``bbcodex.escape.decode_url_entities``, before the URL is checked and
        encoded. A run in a link target is protected, so it is not decoded
        again. In text, each ``&`` of the URL is written as ``&amp;``, so the
        later decoding gives it back. Other groups stay as written, so an
        entity is never syntax here. Use it with ``protect_output``.
    :param ends: Where tags end, as ``parse`` is told, so that raw content
        is found where the parser finds it.
    :param known_tags: The tags that structure the text, as ``parse`` is
        told.
    :returns: The text after all regex substitutions.
    """
    regex_defs = _regex_defs(tags)
    if not regex_defs:
        return text

    raw_tags = {
        name
        for name, tag_def in tags.items()
        if tag_def.raw and not tag_def.self_closing
    }
    self_closing_tags = {name for name, tag_def in tags.items() if tag_def.self_closing}
    saved: list[str] = []
    boundaries: dict[int, tuple[str, str]] = {}
    if raw_tags:
        text, saved, boundaries = _mask_raw_content(
            text,
            raw_tags,
            self_closing_tags,
            item_rules(tags),
            ends,
            known_tags,
        )

    unmask = partial(_restored_content, saved, boundaries)
    encode_url = _group_url_encoder(saved, html_entities=html_entities)
    encode_query_run = _group_query_encoder(saved, html_entities=html_entities)
    wrap = protect if protect_output else str
    substitute = _substituter(written)
    present: dict[str, bool] = {}
    for pattern, template, tag_def in regex_defs:
        compiled = re.compile(pattern, _REGEX_FLAGS)
        if tag_def.sub_pattern is not None and tag_def.sub_replace is not None:
            sub_compiled = re.compile(tag_def.sub_pattern, _REGEX_FLAGS)
            sub_replacer = _build_replacer(
                tag_def.sub_replace, wrap, encode_url, encode_query_run
            )
            replacer = _build_replacer(
                template,
                wrap,
                encode_url,
                encode_query_run,
                rewrite=partial(sub_compiled.sub, sub_replacer),
            )
        else:
            replacer = _build_replacer(template, wrap, encode_url, encode_query_run)
        head = _literal_head(pattern)
        if head and not _holds(text, head, present):
            continue
        text, count = substitute(compiled, replacer, text)
        if count:
            present.clear()

    return substitute(_SLOT_RE, unmask, text)[0] if saved else text


def _group_url_encoder(
    saved: list[str], *, html_entities: bool
) -> Callable[[str, _UrlPlace], str]:
    """Return the encoder of ``apply_regex_tags`` for a ``{N|url}`` run.

    A run that holds raw content is encoded with the content in place, and
    saved as raw content too, so that no later pass reads it. With
    ``html_entities``, the URL is decoded after the content is put back, so
    an entity can't make a placeholder, and before it is checked.
    """

    def encode_url(run: str, place: _UrlPlace) -> str:
        holds_slot = bool(saved) and _SLOT in run
        url = _SLOT_RE.sub(partial(_saved_content, saved), run) if holds_slot else run
        if html_entities:
            url = decode_url_entities(url)
        encoded = _encode_group_url(url, place)
        if html_entities and place == "text":
            encoded = encoded.replace("&", "&amp;")
        if not holds_slot:
            return encoded
        saved.append(encoded)
        return f"{_SLOT}{len(saved) - 1}{_SLOT}"

    return encode_url


def _group_query_encoder(
    saved: list[str], *, html_entities: bool
) -> Callable[[str], str]:
    """Return the encoder of ``apply_regex_tags`` for a ``{N|query}`` group.

    A group that holds raw content is encoded with the content in place, and
    saved as raw content too, as for a ``{N|url}`` run. With ``html_entities``
    the entities are decoded first, so ``&amp;`` in a name is a ``&`` that the
    query encodes, and a decoded bracket is percent-encoded like any other
    character.
    """

    def encode_run(run: str) -> str:
        holds_slot = bool(saved) and _SLOT in run
        value = _SLOT_RE.sub(partial(_saved_content, saved), run) if holds_slot else run
        if html_entities:
            value = decode_html_entities(value)
        encoded = encode_query(value)
        if not holds_slot:
            return encoded
        saved.append(encoded)
        return f"{_SLOT}{len(saved) - 1}{_SLOT}"

    return encode_run


def _saved_content(saved: list[str], slot: re.Match[str]) -> str:
    """Return the raw content that a placeholder stands for."""
    return saved[int(slot.group(1))]


def _restored_content(
    saved: list[str], boundaries: dict[int, tuple[str, str]], slot: re.Match[str]
) -> str:
    """Return the raw content of a placeholder, closed if a rewrite removed its end.

    ``boundaries`` maps a placeholder whose raw content the closing tag of a
    tag around it ends to that closing tag and the raw tag's own. When the
    text no longer goes on with the parent's closing tag, a replacement
    took it, so the raw tag's closing tag follows the content instead.
    """
    index = int(slot.group(1))
    content = saved[index]
    boundary = boundaries.get(index)
    if boundary is None or slot.string.startswith(boundary[0], slot.end()):
        return content
    return content + boundary[1]


def _substituter(
    spans: list[tuple[int, int]] | None,
) -> Callable[[re.Pattern[str], Callable[[re.Match[str]], str], str], tuple[str, int]]:
    """Return a ``subn`` that also moves ``spans`` to its result, if given."""
    if spans is None:
        return lambda pattern, replacer, text: pattern.subn(replacer, text)
    return partial(_substitute_spans, spans=spans)


def _substitute_spans(
    pattern: re.Pattern[str],
    replacer: Callable[[re.Match[str]], str],
    text: str,
    spans: list[tuple[int, int]],
) -> tuple[str, int]:
    """Substitute as ``pattern.subn`` does, and move ``spans`` to the result.

    Each replacement adds a span for what it wrote, which takes in every
    older span that its match touched. Spans that meet are joined.

    :param pattern: The pattern to replace.
    :param replacer: Builds the replacement for each match.
    :param text: The text to substitute in.
    :param spans: Sorted, separate spans of ``text``, replaced in place by
        the spans of the result.
    :returns: The result and the number of replacements, as ``subn`` does.
    """
    pending = list(spans)
    pieces: list[str] = []
    moved: list[tuple[int, int]] = []
    last = size = i = count = 0
    for match in pattern.finditer(text):
        start, end = match.span()
        offset = size - last
        while i < len(pending) and pending[i][1] <= start:
            moved.append((pending[i][0] + offset, pending[i][1] + offset))
            i += 1
        head = start + offset
        while i < len(pending) and pending[i][0] < max(end, start + 1):
            span_start, span_end = pending[i]
            head = min(head, span_start + offset)
            if span_end > end:
                pending[i] = (end, span_end)
                break
            i += 1
        output = replacer(match)
        pieces += (text[last:start], output)
        size += start - last + len(output)
        moved.append((head, size))
        last = end
        count += 1
    offset = size - last
    moved.extend((s + offset, e + offset) for s, e in pending[i:])
    pieces.append(text[last:])
    spans.clear()
    for span_start, span_end in moved:
        if spans and span_start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], span_end))
        else:
            spans.append((span_start, span_end))
    return "".join(pieces), count


def _regex_defs(tags: dict[str, TagDef]) -> list[tuple[str, str, TagDef]]:
    """Return the pattern, replacement and definition of each regex tag, in order."""
    return [
        (tag_def.pattern, tag_def.replace, tag_def)
        for tag_def in tags.values()
        if tag_def.pattern is not None and tag_def.replace is not None
    ]


def _unused_fillers(text: str) -> tuple[str, str]:
    """Return two characters from U+E000 up that the text does not hold.

    :param text: The text that the fillers must not occur in.
    :returns: The two fillers.
    :raises BBCodexError: If the text holds every one of them.
    """
    used = set(text)
    unused = (
        char for char in map(chr, range(_FILLER_START, _FILLER_END)) if char not in used
    )
    try:
        return next(unused), next(unused)
    except StopIteration:
        raise BBCodexError(
            "The text holds every character from U+E000 up, so the text that "
            "regex tags match cannot be hidden from validate and fix"
        ) from None


def mask_regex_tags(
    text: str,
    tags: dict[str, TagDef],
    raw_tags: set[str],
    self_closing_tags: set[str],
    *,
    ends: TagEnds | None = None,
    known_tags: set[str] | None = None,
) -> tuple[str, list[str], tuple[str, str]]:
    """Hide every stretch that a regex tag matches, keeping its length.

    A regex tag stands for markup that ``convert`` rewrites into Markdown.
    Each stretch that one matches, such as ``[headline=1]...[/headline]`` or
    ``[[Page]]``, is replaced by one run of a filler character, so the parser
    sees plain text there, and a position in the masked text is a position
    in the source. The matches are found as ``apply_regex_tags`` finds them,
    in the order of the tags, outside the content of raw tags, and a stretch
    that a tag has matched is not matched again by a later one, except that
    its line breaks stay, since a later pattern may end at one.

    A stretch that holds the opening tag of a raw tag that runs to the end
    of the text runs to the end of the text too, since the rewrite leaves
    that raw content open past the stretch. A raw tag that a closing tag
    ends is closed by the rewrite, so it doesn't extend the stretch.

    Two fillers alternate from one run to the next, so each run in the
    masked text, and in a fixed text that holds it, is one stretch.

    :param text: The BBCode source text.
    :param tags: Tag definitions (only regex-mode tags are masked).
    :param raw_tags: Tag names whose content is not parsed.
    :param self_closing_tags: Tag names that have no closing tag.
    :param ends: Where tags end, as ``parse`` is told, so that raw content
        is found where the parser finds it.
    :param known_tags: The tags that structure the text, as ``parse`` is
        told.
    :returns: The masked text, the stretches in order, and the two fillers,
        for ``restore_regex_tags``.
    """
    regex_defs = _regex_defs(tags)
    if not regex_defs:
        return text, [], ("", "")
    fillers = _unused_fillers(text)
    working = text
    contents: list[RawContent] = []
    if raw_tags:
        contents = raw_contents(
            text, raw_tags, self_closing_tags, item_rules(tags), known_tags, ends
        )
        raw_spans = [(c.start, c.end) for c in contents if c.end > c.start]
        working = _fill_spans(text, raw_spans, [fillers[0]] * len(raw_spans))
    spans: list[tuple[int, int]] = []

    def hide(m: re.Match[str]) -> str:
        if m.end() > m.start():
            spans.append(m.span())
        return "\n".join(fillers[0] * len(line) for line in m.group().split("\n"))

    present: dict[str, bool] = {}
    for pattern, _, _ in regex_defs:
        head = _literal_head(pattern)
        if head and not _holds(working, head, present):
            continue
        matched = len(spans)
        working = re.compile(pattern, _REGEX_FLAGS).sub(hide, working)
        if len(spans) > matched:
            present.clear()
    stretches = _extend_over_unclosed_raw(len(text), _merge_spans(spans), contents)
    runs = [fillers[index % 2] for index in range(len(stretches))]
    masked = _fill_spans(text, stretches, runs)
    return masked, [text[start:end] for start, end in stretches], fillers


def _extend_over_unclosed_raw(
    length: int,
    stretches: list[tuple[int, int]],
    contents: list[RawContent],
) -> list[tuple[int, int]]:
    """Run the first stretch that opens a raw tag left open to the end of the text."""
    unclosed = [c.start for c in contents if c.end_kind == "text"]
    if not unclosed:
        return stretches
    for index, (start, end) in enumerate(stretches):
        after = bisect.bisect_right(unclosed, start)
        if after < len(unclosed) and unclosed[after] <= end:
            return [*stretches[:index], (start, length)]
    return stretches


def _fill_spans(text: str, spans: list[tuple[int, int]], chars: list[str]) -> str:
    """Replace each span of the text, in one pass, by a run of its character."""
    pieces: list[str] = []
    last = 0
    for (start, end), char in zip(spans, chars, strict=True):
        pieces.append(text[last:start])
        pieces.append(char * (end - start))
        last = end
    pieces.append(text[last:])
    return "".join(pieces)


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Sort the spans and join the ones that overlap."""
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def restore_regex_tags(text: str, saved: list[str], fillers: tuple[str, str]) -> str:
    """Put the stretches that ``mask_regex_tags`` hid back, in order.

    :param text: The masked text, or a text fixed from it.
    :param saved: The stretches, as ``mask_regex_tags`` returned them.
    :param fillers: The fillers, as ``mask_regex_tags`` returned them.
    :returns: The text with each run of a filler replaced by its stretch.
    """
    if not saved:
        return text
    runs = iter(saved)
    return re.sub(f"{fillers[0]}+|{fillers[1]}+", lambda _: next(runs), text)


def _holds(text: str, head: str, seen: dict[str, bool]) -> bool:
    """Tell whether ``text`` holds ``head`` as a pattern matches, cached in ``seen``."""
    if head not in seen:
        seen[head] = re.search(re.escape(head), text, _REGEX_FLAGS) is not None
    return seen[head]


_LITERAL_ESCAPES = frozenset("[]*?/.#=+(){}|^$-")
_LITERAL_CHARS = frozenset("=/_:<>!@&;, #-%~\"'`")
_ZERO_OR_MANY = frozenset("?*{")
_UNSCANNED_GROUP_RE = re.compile(r"\(\?(?:#|\(|[aiLmsux-]*x)")


@functools.lru_cache(maxsize=1024)
def _literal_head(pattern: str) -> str:
    """Return text that every match of ``pattern`` starts with, or ``""``.

    It is the pattern's leading run of plain and escaped characters, up to
    the first ``]``, so that patterns for one tag share it and it is
    searched for once. A character that a quantifier may drop or repeat is
    left out, and a pattern that starts with flags or has an alternative at
    its top level has none. Neither does one with a comment, a conditional
    or a verbose group, which the scan for alternatives does not model.
    """
    if (
        pattern.startswith("(?")
        or _UNSCANNED_GROUP_RE.search(pattern)
        or _has_top_level_alternative(pattern)
    ):
        return ""
    head: list[str] = []
    index = 0
    while index < len(pattern) and head[-1:] != ["]"]:
        char = pattern[index]
        if char == "\\" and pattern[index + 1 : index + 2] in _LITERAL_ESCAPES:
            head.append(pattern[index + 1])
            index += 2
        elif char.isalnum() or char in _LITERAL_CHARS:
            head.append(char)
            index += 1
        else:
            break
    if head and pattern[index : index + 1] in _ZERO_OR_MANY:
        head.pop()
    return "".join(head)


def _has_top_level_alternative(pattern: str) -> bool:
    """Tell whether ``pattern`` has a ``|`` outside every group and set."""
    depth = 0
    in_set = False
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "\\":
            index += 1
        elif in_set:
            in_set = char != "]"
        elif char == "[":
            in_set = True
            index += pattern.startswith("^", index + 1)
            index += pattern.startswith("]", index + 1)
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "|" and not depth:
            return True
        index += 1
    return False


def _mask_raw_content(
    text: str,
    raw_tags: set[str],
    self_closing_tags: set[str],
    items: dict[str, ItemRule],
    ends: TagEnds | None,
    known_tags: set[str] | None,
) -> tuple[str, list[str], dict[int, tuple[str, str]]]:
    """Swap raw content and every U+E000 for numbered placeholders, kept in the list.

    For each raw content that the closing tag of a tag around it ends, the
    third value maps its placeholder to that closing tag, as written, and
    to the raw tag's own closing tag, for ``_restored_content``.
    """
    contents = raw_contents(text, raw_tags, self_closing_tags, items, known_tags, ends)
    if not contents:
        return text, [], {}
    pieces: list[str] = []
    saved = [_SLOT]
    boundaries: dict[int, tuple[str, str]] = {}
    last = 0
    for start, end, name, end_kind in contents:
        pieces.append(text[last:start].replace(_SLOT, _ESCAPED_SLOT))
        pieces.append(f"{_SLOT}{len(saved)}{_SLOT}")
        parent = _CLOSING_TAG_RE.match(text, end) if end_kind == "parent" else None
        if parent is not None:
            boundaries[len(saved)] = (parent.group(), f"[/{name}]")
        saved.append(text[start:end])
        last = end
    pieces.append(text[last:].replace(_SLOT, _ESCAPED_SLOT))
    return "".join(pieces), saved, boundaries


def transform(
    nodes: tuple[Node, ...],
    tags: dict[str, TagDef],
    unknown_tags: UnknownTagStrategy = "passthrough",
    *,
    max_output: int | None = None,
    syntax: frozenset[str] = frozenset(),
    escape: bool = False,
    html_entities: bool = False,
) -> str:
    """Transform an AST into Markdown text.

    Walk the AST and apply template-mode tag definitions. Regex-mode
    tags are ignored (they should be applied before parsing via
    ``apply_regex_tags``).

    :param nodes: The AST nodes to transform.
    :param tags: Tag definitions (only template-mode tags are applied).
    :param unknown_tags: How to handle unknown tags:
        ``passthrough``, ``strip``, or ``error``.
    :param max_output: Most characters of rendered Markdown that the walk
        may hold at once, or ``None`` for no limit. Each tag checks an upper
        bound of its output before it builds it, and
        ``OutputTooLargeError`` is raised when the bound would pass the
        limit.
    :param syntax: The flavor extensions, from
        ``bbcodex.escape.SYNTAX_EXTENSIONS``, that escaped text and
        attribute values must not form.
    :param escape: Escape plain text so that Markdown shows it as written.
        Text that ``apply_regex_tags`` protected is left as it is.
    :param html_entities: Decode the HTML entities of plain text, raw
        content included, and of each attribute value once it is read from
        the attribute, with ``bbcodex.escape.decode_html_entities``. A
        decoded character is text: it never opens a tag or ends a value.
        Text that ``apply_regex_tags`` protected is not decoded.
    :returns: The rendered Markdown text.
    """
    walk = _Walk(
        with_line_items(tags),
        _OutputBudget(max_output),
        syntax,
        escape=escape,
        decode=html_entities,
    )
    budget = walk.budget
    stack = [_Frame(_Children(tuple(nodes)), [], [], None)]
    while True:
        frame = stack[-1]
        node = frame.children.next()
        if node is None:
            stack.pop()
            content = "".join(frame.parts)
            if frame.tag is None:
                return walk.finish(content)
            text = "".join(frame.text_parts)
            budget.used -= len(content)
            parent = stack[-1]
            result = (
                _render_pipe_part(frame, content, text, walk, parent=parent)
                if frame.pipe
                else _render_tag(frame.tag, content, text, walk, parent=parent)
            )
            if result is None:
                rendered = _handle_unknown(
                    frame.tag, content, unknown_tags, mark=walk.mark
                )
                text = _handle_unknown(frame.tag, text, unknown_tags)
            else:
                rendered, text = result
            if "\n" in rendered:
                budget.check(_placed_size_bound(parent.parts, rendered))
                _note_indent(parent, rendered)
                rendered = _place_block(parent.parts, rendered, budget)
            budget.add(len(rendered))
            budget.add(parent.add(rendered, text))
        elif isinstance(node, TextNode):
            if not node.text.strip() and (
                frame.table_part in ("table", "row") or frame.item_template is not None
            ):
                continue
            _add_text(frame, node.text, walk)
        else:
            frame.trailing_space.clear()
            stack.append(_child_frame(walk.enter(node), frame, tags))


@dataclass(slots=True)
class _Walk:
    """Hold what every tag of one ``transform`` call renders with.

    :param tags: Tag definitions.
    :param budget: The output limit, checked before each string is built.
    :param syntax: The flavor extensions that text and attribute values
        must not form.
    :param escape: Whether plain text is marked, then escaped where it lands.
    :param decode: Whether the HTML entities of plain text and attribute
        values are decoded.
    :param protected: Whether the walk is inside Markdown that a regex tag
        wrote. A BBCode tag in that Markdown splits it across text nodes,
        which the walk reads in order.
    """

    tags: dict[str, TagDef]
    budget: _OutputBudget
    syntax: frozenset[str]
    escape: bool
    decode: bool = False
    protected: bool = False

    def enter(self, node: TagNode) -> TagNode:
        """Ready a tag to render, without the markers a regex tag left in its attribute.

        A tag that is whole because its attribute is its text renders as
        ``_with_attr_text`` makes it, and one whose attribute is only words
        that it ignores renders with no attribute.
        """
        texted = _with_attr_text(node, self.tags)
        if texted is not node:
            return texted
        node = _without_attr_words(node, self.tags)
        if not (self.escape or self.decode) or node.attr is None:
            return node
        return replace(node, attr=strip_markers(node.attr))

    def mark(self, text: str) -> str:
        """Mark text that the input wrote, so that it is escaped, when escaping.

        Text is marked, and decoded, in the order of the input, so that a
        protected span goes on into the text after a BBCode tag that splits
        it, and stays as the regex tag wrote it.
        """
        if not (self.escape or self.decode):
            return text
        shown = self._decoded(text)
        protected, self.protected = (
            self.protected,
            protected_after(text, protected=self.protected),
        )
        if not self.escape:
            return strip_markers(shown)
        marked = mark_text(shown, protected=protected)
        self.budget.allow(len(marked) - len(strip_markers(shown)))
        return marked

    def plain(self, text: str) -> str:
        """Return a text node's text without the marks that a regex tag left.

        Call it before ``mark`` for the same text, which moves past it.
        """
        if not (self.escape or self.decode):
            return text
        return strip_markers(self._decoded(text))

    def value(self, value: str) -> str:
        """Decode an attribute value, read from its attribute, when decoding."""
        return decode_html_entities(value) if self.decode else value

    def _decoded(self, text: str) -> str:
        """Decode the text outside protected spans, from where the walk stands."""
        if not self.decode:
            return text
        return decode_html_entities(text, protected=self.protected)

    def resolve(self, template: str, content: str, *, is_inline: bool) -> str:
        """Escape content now if it lands in code, math or HTML, where Markdown isn't.

        An HTML block holds the content only on one line of a block tag. A
        tag mid-line is inline HTML, and a line break in the content ends
        the block once ``normalize_block_spacing`` spaces the lines out, so
        in both cases the content is escaped as Markdown. Its verbatim text is
        escaped for HTML first, since the block's first line reads it as HTML.
        Content in a code span is joined onto one line, since a blank line
        would end the span and leave the rest of the content as Markdown.

        :param template: The template that holds ``{content}``.
        :param content: The rendered content, with its plain text marked.
        :param is_inline: Whether the tag sits inside a line.
        :returns: The content, still marked when it lands in Markdown.
        """
        if not self.escape:
            return content
        context = _content_context(template, self.syntax)
        if context == "markdown":
            return content
        if context == "html" and (is_inline or "\n" in content):
            self.budget.check(html_length_bound(content))
            return escape_verbatim_html(content)
        if context == "code":
            verbatim = to_verbatim(content)
            in_span = _parse_template(template).content_in_span
            return _single_line(verbatim) if in_span else verbatim
        if context == "math":
            self.budget.check(math_length_bound(content))
            return escape_math(content)
        self.budget.check(html_length_bound(content))
        return escape_marked_html(content)

    def finish(self, content: str) -> str:
        """Escape the marked text that is left, once the whole tree is rendered.

        The marks are removed from the whole render at once, and only a line
        that ``needs_escape`` is escaped. A line that may be inside an HTML
        block, after a line that may open one once escaped, other than a line
        of a code block, and before a blank line, is read as raw HTML, where
        code spans are not read, so its raw content is escaped for HTML too.
        Its text is escaped as Markdown, which is safe in HTML as well, in
        case the line is Markdown after all. No mark holds a line break, so
        the lines of both stay aligned. Each escaped line is checked against
        the limit as soon as it is escaped, so the output never grows past it
        by more than one line's escapes.
        """
        if not self.escape:
            return content
        lines = guard_raw_content(content.split("\n"))
        grown = len(strip_markers("\n".join(lines))) - len(strip_markers(content))
        in_html = False
        for index, line in enumerate(lines):
            plain = strip_markers(line)
            in_html = in_html and not is_blank_line(plain)
            marked = escape_verbatim_html(line) if in_html else line
            if needs_escape(marked):
                escaped = escape_marked_line(marked, self.syntax)
            else:
                escaped = strip_markers(marked)
            in_html = in_html or (
                not _RAW_LINE_RE.match(line) and opens_html_block(escaped)
            )
            grown += len(escaped) - len(plain)
            self.budget.check(grown)
            lines[index] = escaped
        return "\n".join(lines)


_ContentContext = Literal["markdown", "code", "math", "html"]


def _content_context(template: str, syntax: frozenset[str]) -> _ContentContext:
    """Name where a template puts ``{content}``: code, math, html or markdown."""
    parsed = _parse_template(template)
    if parsed.content_in_code:
        return "code"
    if "math" in syntax and parsed.math_block:
        return "math"
    return "html" if parsed.content_in_html else "markdown"


class _OutputBudget:
    """Count the Markdown characters on ``transform``'s stack, and stop at a limit.

    Text parts are not counted: the finished subtrees on the stack are
    disjoint, so their text is at most the input's, and a hidden child's
    text is its Markdown, which is counted. ``limit`` is ``None`` for no
    limit. The marks around plain text are counted, and the limit grows by
    each mark that ``allow`` reports, since no mark reaches the output.
    """

    __slots__ = ("limit", "marks", "used")

    def __init__(self, limit: int | None) -> None:
        self.limit = limit
        self.marks = 0
        self.used = 0

    def allow(self, marks: int) -> None:
        """Let ``marks`` more marker characters sit in the Markdown, past the limit."""
        self.marks += marks

    def check(self, extra: int) -> None:
        """Raise before a string of ``extra`` characters would pass the limit.

        :param extra: Length bound of the string about to be built.
        :raises OutputTooLargeError: If ``used`` plus ``extra`` passes the
            limit.
        """
        if self.limit is not None and self.used + extra > self.limit + self.marks:
            raise OutputTooLargeError(self.limit)

    def add(self, size: int) -> None:
        """Count ``size`` more characters, after ``check`` accepts them."""
        self.check(size)
        self.used += size


class _Children:
    """The nodes of one level, read one at a time, with a look at the next one."""

    __slots__ = ("_index", "_nodes")

    def __init__(self, nodes: tuple[Node, ...]) -> None:
        self._nodes = nodes
        self._index = 0

    def next(self) -> Node | None:
        """Return the next node and move past it, or ``None`` after the last."""
        node = self.peek()
        self._index += 1
        return node

    def peek(self) -> Node | None:
        """Return the next node without moving past it, or ``None`` after the last."""
        return self._nodes[self._index] if self._index < len(self._nodes) else None

    def following(self) -> Iterator[Node]:
        """Yield the nodes still to read, in order, without moving past them."""
        for index in range(self._index, len(self._nodes)):
            yield self._nodes[index]


@dataclass(frozen=True, slots=True)
class _Frame:
    """Hold one level of the explicit stack that ``transform`` walks.

    The stack replaces recursion, so input nested thousands of levels
    deep does not exhaust Python's recursion limit.

    :param children: The nodes still to render at this level.
    :param parts: Non-empty rendered output of the nodes already visited.
    :param text_parts: Non-empty text of the nodes already visited, without
        markup.
    :param tag: The tag whose children this level renders, or ``None``
        for the top level.
    :param inline_only: Whether ``tag``, or a tag around it, renders as
        inline markup, such as bold or a link, that cannot hold a block.
    :param after_block: One item, or none: ``_BLOCK_NEXT`` when the next part
        added is a block, and ``_BREAK_NEXT`` when the part after that starts
        a paragraph of its own.
    :param block_indent: One item, or none: the indent of the block's lines,
        which the part after the block takes too.
    :param trailing_space: One item, or none: the last part ends with a
        space that a tag moved out of its content. Text that starts with a
        space or a tab drops it, so the two don't make a double space.
    :param table_part: The ``pipe_table`` part of ``tag``. The blank text
        between the rows of a table, and between the cells of a row, is
        dropped.
    :param pipe: Whether ``tag`` renders as part of a pipe table.
    :param columns: For a pipe table, the number of cells in each row.
    :param item_template: The ``template_item`` of ``tag``, which renders
        the items directly inside it, or ``None``.
    :param items: One item: how many items of ``tag`` have rendered.
    """

    children: _Children
    parts: list[str]
    text_parts: list[str]
    tag: TagNode | None
    inline_only: bool = False
    after_block: list[int] = field(default_factory=list)
    block_indent: list[str] = field(default_factory=list)
    trailing_space: list[bool] = field(default_factory=list)
    table_part: PipeTablePart | None = None
    pipe: bool = False
    columns: list[int] = field(default_factory=list)
    item_template: str | None = None
    items: list[int] = field(default_factory=lambda: [0])

    def break_before(self, piece: str) -> tuple[str, str]:
        """Split a part that follows a block into itself and the break before it.

        The break is a blank line and the block's indent, unless the part
        starts a line already, and the part loses the spaces that start it.
        """
        if self.after_block != [_BREAK_NEXT]:
            return piece, ""
        self.after_block.clear()
        stripped = piece.lstrip(" \t")
        if stripped.startswith("\n"):
            return piece, ""
        indent = self.block_indent[0] if self.block_indent else ""
        self.block_indent.clear()
        return stripped, _BLOCK_SEPARATOR + indent

    def add(self, markdown: str, text: str) -> int:
        """Append a node's Markdown and text, keeping both lists free of empty parts.

        A part that follows a block starts a paragraph of its own, unless it
        starts a line already. A part that would go on the line of a closing
        code fence, as one does after a block inside bold, starts the next
        line instead, or the fence would not close. A part that starts with
        a backtick, after one that ends with a backtick, gets a space before
        it, so the two runs don't make one, which would leave a code span
        open.

        :param markdown: The node's Markdown.
        :param text: The node's text, without markup.
        :returns: The characters added to the Markdown beyond ``markdown``.
        """
        added = 0
        if markdown:
            rest, lead = self.break_before(markdown)
            if not lead and not rest.startswith("\n") and _ends_in_fence(self.parts):
                lead = "\n"
            elif not lead and rest.startswith("`") and _ends_with(self.parts, "`"):
                lead = " "
            added = len(lead)
            if self.after_block == [_BLOCK_NEXT]:
                self.after_block[0] = _BREAK_NEXT
            self.parts.append(lead + rest)
        if text:
            self.text_parts.append(text)
        return added


def _unmark_spaces(text: str) -> str:
    """Drop the text marks around spaces, so a fence after spaces is found.

    Only spaces and tabs: other marked text is escaped, so a run of
    backticks that the input wrote never opens a fence.
    """
    return _MARKED_SPACES_RE.sub(r"\1", text) if TEXT_OPEN in text else text


def _ends_with(parts: list[str], char: str) -> bool:
    """Tell whether the output so far ends with ``char`` that a template wrote."""
    return bool(parts) and parts[-1].endswith(char)


def _ends_in_fence(parts: list[str]) -> bool:
    """Tell whether the output so far ends with a code fence line."""
    return bool(parts) and _FENCE_END_RE.search(parts[-1]) is not None


def _holds_blocks(tag_def: TagDef) -> bool:
    """Tell whether a tag renders as a block that can hold other blocks."""
    templates = (
        tag_def.template,
        tag_def.template_no_attr,
        tag_def.template_with_attr,
        tag_def.template_block,
        tag_def.template_inline,
    )
    return (
        tag_def.content_prefix is not None
        or tag_def.template_item is not None
        or tag_def.item_of is not None
        or any("\n" in template for template in templates if template is not None)
    )


def _variant_entries(tag_def: TagDef, attr: str | None) -> tuple[TagDef, ...]:
    """Return the variant of a definition for a tag's attribute, as a tuple.

    The key is the attribute's first value, as ``{attr.0}`` writes it,
    without its quotes and edge whitespace. When the attribute holds only
    named pairs, it is the whole attribute, without the quotes that wrap it,
    as ``attr_pattern`` reads it. ``pick_variant`` matches the key. A list
    of variants comes back as it is, and one variant, or the definition
    itself, as a tuple of one.
    """
    if tag_def.variants is None or attr is None:
        return (tag_def,)
    key = parse_attrs(attr).get(_POSITIONAL_KEY)
    if key is None:
        key = _unquote_attr(attr)
    chosen = pick_variant(tag_def, key.strip())
    return chosen if isinstance(chosen, tuple) else (chosen,)


def _definition(tags: dict[str, TagDef], node: TagNode, text: str) -> TagDef | None:
    """Return a tag's definition, or its variant for the tag's attribute and text.

    A variant that sets ``text_pattern`` applies when the pattern matches
    ``text``, the first of a list that does, and otherwise the tag's own
    definition applies.
    """
    tag_def = tags.get(node.name)
    if tag_def is None:
        return None
    for entry in _variant_entries(tag_def, node.attr):
        if entry.text_pattern is None or _text_match(entry, text) is not None:
            return entry
    return tag_def


def _candidates(tags: dict[str, TagDef], node: TagNode) -> tuple[TagDef, ...]:
    """Return each definition that can render a tag, before its text is known.

    A variant that sets ``text_pattern`` renders the tag only when its
    pattern matches the text, so the tag's own definition may render it
    too, and comes last. The children are laid out before the text is
    known, by the last definition, which ``_check_text_variants`` keeps in
    step with the variants before it.
    """
    tag_def = tags.get(node.name)
    if tag_def is None:
        return ()
    entries = _variant_entries(tag_def, node.attr)
    if entries[-1] is tag_def or all(e.text_pattern is None for e in entries):
        return entries
    return (*entries, tag_def)


def pick_variant(tag_def: TagDef, key: str) -> TagDef | tuple[TagDef, ...]:
    """Return the variant of a definition for a key, or the definition itself.

    A key that matches exactly wins, so ``a`` and ``A`` can be two variants.
    Otherwise the one key that differs from it only in case matches, as tag
    names do. With none, or with several, the definition itself applies.

    :param tag_def: The definition, whose ``variants`` may hold the key.
    :param key: The key to look up, such as ``"1"`` for ``[list=1]``.
    :returns: The variant, a list of variants that the text picks from, or
        ``tag_def``.
    """
    variants = tag_def.variants
    if variants is None:
        return tag_def
    variant = variants.get(key)
    if variant is not None:
        return variant
    lowered = key.lower()
    matches = [v for name, v in variants.items() if name.lower() == lowered]
    return matches[0] if len(matches) == 1 else tag_def


def _child_frame(node: TagNode, parent: _Frame, tags: dict[str, TagDef]) -> _Frame:
    """Open the frame of a tag's children, inside ``parent``.

    The rows of a pipe table, and the cells of its rows, are pipe table
    parts too. A table is one when markup that holds no block, such as
    bold, is not around it, and ``_is_pipe_table`` accepts it.
    """
    candidates = _candidates(tags, node)
    tag_def = candidates[-1] if candidates else None
    inline_only = parent.inline_only or (
        tag_def is not None and not _holds_blocks(tag_def)
    )
    table_part = None if tag_def is None else tag_def.pipe_table
    pipe = (parent.pipe and parent.table_part != "cell") or (
        table_part == "table" and not parent.inline_only and _is_pipe_table(node, tags)
    )
    children = node.children
    if _is_line_items(node, tags):
        children = _line_items(node.name, children, tags)
    return _Frame(
        _Children(children),
        [],
        [],
        node,
        inline_only,
        table_part=table_part,
        pipe=pipe,
        item_template=None if tag_def is None else tag_def.template_item,
    )


def _without_attr_words(node: TagNode, tags: dict[str, TagDef]) -> TagNode:
    """Return a tag whose attribute is only words it ignores without that attribute.

    Such a tag renders as it does with no attribute, so ``[code skip-lint]``
    renders as ``[code]`` does. Only a value after a space is read as words:
    ``[code=skip-lint]`` keeps its attribute. The tree keeps the attribute,
    so ``fix`` writes it back.
    """
    tag_def = tags.get(node.name)
    if (
        node.attr is None
        or not node.spaced
        or tag_def is None
        or tag_def.attr_words is None
    ):
        return node
    words = {word.lower() for word in tag_def.attr_words}
    found = split_words(node.attr)
    if not found or not all(word.lower() in words for word in found):
        return node
    return replace(node, attr=None)


def _with_attr_text(node: TagNode, tags: dict[str, TagDef]) -> TagNode:
    """Return a tag whose attribute is its text as the tag it stands for.

    That is the same tag with the attribute as its only text and no
    attribute, so ``[img=URL]`` renders as ``[img]URL[/img]`` does. The text
    keeps its markers, as any text does until it is marked. Any other tag
    comes back as it is.
    """
    tag_def = tags.get(node.name)
    if (
        not node.self_closing
        or node.attr is None
        or tag_def is None
        or tag_def.attr_as_text is None
    ):
        return node
    start = node.position + len(node.name) + _ATTR_OVERHEAD
    return TagNode(
        node.name, None, (TextNode(node.attr, start),), position=node.position
    )


def _is_pipe_table(table: TagNode, tags: dict[str, TagDef]) -> bool:
    """Tell whether a table is rows of cells that each hold one line of inline content.

    The search stops at the first line break, and at the first tag that
    can render as a block or is part of a table, so a table nested in a
    cell is not read. Each node is read for one table at most.
    """
    rows = _table_children(table, tags, "row")
    pending: list[Node] = []
    for row in rows:
        cells = _table_children(row, tags, "cell")
        if not cells:
            return False
        for cell in cells:
            pending.extend(cell.children)
    while pending:
        node = pending.pop()
        if isinstance(node, TextNode):
            if "\n" in node.text:
                return False
            continue
        node = _without_attr_words(_with_attr_text(node, tags), tags)
        if any(
            tag_def.pipe_table is not None or _renders_as_block(tag_def)
            for tag_def in _candidates(tags, node)
        ):
            return False
        pending.extend(node.children)
    return bool(rows)


def _renders_as_block(tag_def: TagDef) -> bool:
    """Tell whether a tag can render as a block, such as a quote, a fence or a rule.

    A template that starts with a code fence, a rule, a heading marker, or a
    ``<table>`` or ``<details>`` tag is a block on a line of its own, though
    it holds no line break.
    """
    templates = (
        tag_def.template,
        tag_def.template_no_attr,
        tag_def.template_with_attr,
        tag_def.template_block,
        tag_def.template_inline,
    )
    return _holds_blocks(tag_def) or any(
        _BLOCK_TEMPLATE_RE.match(template)
        for template in templates
        if template is not None
    )


def _table_children(
    node: TagNode, tags: dict[str, TagDef], part: PipeTablePart
) -> list[TagNode]:
    """Return the rows of a table or the cells of a row, or none if it holds more."""
    found: list[TagNode] = []
    for child in node.children:
        if isinstance(child, TextNode):
            if child.text.strip():
                return []
            continue
        tag_def = tags.get(child.name)
        if tag_def is None or tag_def.pipe_table != part:
            return []
        found.append(child)
    return found


def _add_text(frame: _Frame, text: str, walk: _Walk) -> None:
    """Add a text node to a level, trimmed in the output after a paragraph break."""
    if frame.trailing_space and text[:1] in (" ", "\t"):
        frame.parts[-1] = frame.parts[-1][:-1]
        walk.budget.used -= 1
    frame.trailing_space.clear()
    rest, lead = frame.break_before(text)
    plain = walk.plain(text)
    shown = lead + walk.mark(_trim_after_break(frame.parts, rest, walk.budget))
    walk.budget.add(len(shown))
    frame.add(shown, plain)


def _trim_after_break(parts: list[str], text: str, budget: _OutputBudget) -> str:
    """Drop the spaces that start text right after a paragraph break.

    They would put the text outside the list item that the break's indent
    keeps it in, and they mean nothing at the start of a paragraph. Line
    breaks that start the text are dropped as well, because the break
    already ended the paragraph, and the indent then leaves the end of
    ``parts``, and the budget is credited with what it held. The marks that
    a regex tag left among them are kept, since the text after them needs
    them.
    """
    if not parts:
        return text
    last = parts[-1]
    end = len(last)
    while end and last[end - 1] in " \t":
        end -= 1
    if not last.endswith(_BLOCK_SEPARATOR, 0, end):
        return text
    start = _skip(text, 0, " \t")
    if text.startswith("\n", start):
        parts[-1] = last[:end]
        budget.used -= len(last) - end
        start = _skip(text, start, "\n")
    return _marks_of(text[:start]) + text[start:]


def _skip(text: str, start: int, blanks: str) -> int:
    """Find the end of the run of ``blanks`` at ``start``, read through marks."""
    while start < len(text) and (text[start] in blanks or text[start] in MARKERS):
        start += 1
    return start


def _current_line(parts: list[str]) -> str:
    """Return the text rendered since the last line break, in linear time."""
    tails: list[str] = []
    for part in reversed(parts):
        _, newline, tail = part.rpartition("\n")
        tails.append(tail)
        if newline:
            break
    return "".join(reversed(tails))


def _placement(line: str, rendered: str) -> tuple[str, str] | None:
    """Tell how a block sits after the text on its line, or ``None`` if it is left.

    The first item is ``"item"`` when the line holds only a list marker or
    spaces, and ``"line"`` when the block starts a line of its own after
    text. The second is the indent of the block's lines. A block that
    starts with a code fence, a quote or a list marker starts a line of its
    own, since after text on its line the marker is text, and a fence
    inside it opens nothing.
    """
    if not line:
        return None
    item = _LIST_ITEM_START_RE.match(line)
    after_marker = line[item.end() :] if item else line
    if not after_marker.strip():
        return "item", " " * len(line.expandtabs(TAB_WIDTH))
    if not (
        rendered.startswith(_BLOCK_SEPARATOR)
        or _BLOCK_LINE_START_RE.match(_unmark_spaces(rendered))
    ):
        return None
    lead = item.group(1) if item else line[: len(line) - len(line.lstrip(" "))]
    return "line", " " * len(lead.expandtabs(TAB_WIDTH))


def _note_indent(parent: _Frame, rendered: str) -> None:
    """Keep the indent that a block gets, for the part that follows it."""
    if parent.after_block == [_BLOCK_NEXT]:
        placement = _placement(_placed_line(parent.parts), rendered)
        parent.block_indent[:] = [placement[1] if placement else ""]


def _placed_line(parts: list[str]) -> str:
    """Return the current line as it will render, after escaping."""
    return escape_marked_line(_current_line(parts), frozenset())


def _placed_size_bound(parts: list[str], rendered: str) -> int:
    """Bound ``_place_block``'s result: each line gains the indent it will get."""
    placement = _placement(_placed_line(parts), rendered)
    indent = len(placement[1]) if placement else 0
    return len(rendered) + len(_BLOCK_SEPARATOR) + (rendered.count("\n") + 1) * indent


def _place_block(parts: list[str], rendered: str, budget: _OutputBudget) -> str:
    """Keep a block's lines inside the list item that holds it.

    A block that opens a list item, or an indented continuation line, has
    its later lines indented to match. A code fence that follows text on
    its line starts a new line, indented the same way. A block that starts
    with a paragraph break is indented too, and ``parts`` loses the spaces
    that end it. The line is measured as it will render, after escaping
    shortens an indent that the input wrote.

    :param parts: The output before the block (mutated in place).
    :param rendered: The block's Markdown.
    :param budget: Credited with the characters that ``parts`` loses.
    :returns: The block, placed.
    """
    if "\n" not in rendered:
        return rendered
    placement = _placement(_placed_line(parts), rendered)
    if placement is None:
        return rendered
    kind, indent = placement
    if kind == "item":
        first, *rest = rendered.split("\n")
        return "\n".join([first, *(indent + text if text else text for text in rest)])
    breaks_line = rendered.startswith(_BLOCK_SEPARATOR)
    if breaks_line:
        _drop_trailing_spaces(parts, budget)
    lines = [indent + text if text else text for text in rendered.split("\n")]
    if breaks_line and not lines[-1]:
        lines[-1] = indent
    if breaks_line:
        return "\n".join(lines)
    return _line_break_before(rendered) + "\n".join(lines)


def _line_break_before(block: str) -> str:
    """Return the break that starts a block after text on its line.

    A code fence ends the paragraph of the text on its own. A quote or a
    list item may not, as an ordered item that starts at 2 does not, so
    it gets a blank line before it.
    """
    fence = _FENCE_RUN_RE.match(_unmark_spaces(block).lstrip(" "))
    return "\n" if fence else _BLOCK_SEPARATOR


def _last_char(parts: list[str]) -> str:
    """Return the last output character of the parts, or ``""``, marks aside."""
    for part in reversed(parts):
        index = len(part)
        while index and part[index - 1] in SPAN_MARKS:
            index -= 1
        if index:
            return part[index - 1]
    return ""


def _drop_trailing_spaces(parts: list[str], budget: _OutputBudget) -> None:
    """Remove the spaces and tabs that end the parts, so a paragraph break has none.

    The marks among them stay, so every text span keeps its closing mark.
    """
    while parts:
        last = parts[-1]
        end = len(last)
        while end and last[end - 1] in _TRAILING_BLANK:
            end -= 1
        kept = last[:end] + _marks_of(last[end:]) if end else ""
        budget.used -= len(last) - len(kept)
        if kept:
            parts[-1] = kept
            return
        parts.pop()


def _after_text_line(parts: list[str]) -> bool:
    """Tell whether the parts end with a line break after a line that is not blank.

    Only the last ``_MARKER_SCAN_LIMIT`` characters are read, so a long line
    of spaces is not read again for every block after it. Such a line counts
    as text.
    """
    seen = 0
    ended = False
    for part in reversed(parts):
        for char in reversed(part[-_MARKER_SCAN_LIMIT:]):
            if char in SPAN_MARKS:
                continue
            if not ended:
                if char != "\n":
                    return False
                ended = True
            elif char == "\n":
                return False
            elif not char.isspace():
                return True
            seen += 1
            if seen > _MARKER_SCAN_LIMIT:
                return True
    return False


def _follows_text(parts: list[str]) -> bool:
    """Tell whether text, and not only block markers, precedes a tag on its line.

    Only the end of the line is read, up to ``_MARKER_SCAN_LIMIT`` characters,
    so a line of many markers is not read again for every tag on it. A line
    that is that long and holds nothing but marker characters counts as
    markers only. The marks around plain text are not read.
    """
    tail = ""
    complete = False
    for part in reversed(parts):
        _, newline, rest = part[-_MARKER_SCAN_LIMIT:].rpartition("\n")
        tail = rest + tail
        if newline:
            complete = True
            break
        if len(tail) >= _MARKER_SCAN_LIMIT:
            break
    tail = strip_markers(tail)
    if _NON_MARKER_RE.search(tail):
        return True
    if not complete and len(tail) >= _MARKER_SCAN_LIMIT:
        return False
    return not is_line_start(tail)


def _block_breaks(
    tag_def: TagDef, template: str, parent: _Frame, *, is_inline: bool
) -> tuple[str, str]:
    """Return the blank lines a block needs before and after it.

    A block is a tag with a prefix, such as a quote, or one whose template
    starts with a code fence, a rule, a heading or a table. It starts a
    paragraph of its own after text on its line, so that its first line is
    not read as text, and the text that follows it starts another. One
    after only a list or quote marker belongs to that item and needs none,
    and one inside bold, a link or a heading cannot leave that markup, so
    it is not broken out.
    """
    if tag_def.content_prefix is None and not _BLOCK_TEMPLATE_RE.match(template):
        return "", ""
    return _breaks_around_block(parent, is_inline=is_inline)


def _breaks_around_block(parent: _Frame, *, is_inline: bool) -> tuple[str, str]:
    """Return the blank lines that a block in ``parent`` needs before and after it.

    A block at the start of a line that follows a line of text gets a blank
    line before it too, so that its first line, such as a quote's label,
    does not go on that text's paragraph.
    """
    if not is_inline:
        return ("\n" if _after_text_line(parent.parts) else ""), _BLOCK_SEPARATOR
    if parent.inline_only:
        return "", ""
    if _follows_text(parent.parts):
        return _BLOCK_SEPARATOR, _BLOCK_SEPARATOR
    return "", ""


def _render_pipe_part(
    frame: _Frame, content: str, text: str, walk: _Walk, *, parent: _Frame
) -> tuple[str, str]:
    """Render a cell, a row or a whole pipe table, from its rendered children.

    A cell is its content on one line, with each ``|`` escaped, since a
    pipe ends the cell even in a code span or a link. A row holds its
    cells, and the table adds the delimiter row after the first row. Every
    row gets empty cells up to the widest row, because a flavor drops the
    cells past the header's. The table ends with a line break, so a
    blank line always follows it, and a line after it can't join it.

    :param frame: The level of the part, with its rendered children.
    :param content: The rendered Markdown of the part's children.
    :param text: The text of the part's children, without markup.
    :param walk: The output limit, which each part is checked against.
    :param parent: The level that holds the part. A row adds its number of
        cells to the table's ``columns``, and a table marks the block that
        ends here.
    :returns: The rendered Markdown and the text that the part adds to its
        parent's ``{text}``.
    """
    budget = walk.budget
    if frame.table_part == "cell":
        cell = _split_edges(content)[1] if content.strip(_BLANK_OR_MARK) else ""
        budget.check(
            len(cell)
            + _ESCAPED_CELL_PIPE_GROWTH * cell.count("|")
            + len(_PIPE_EMPTY_CELL)
        )
        escaped = _CELL_PIPE_RE.sub(_escape_cell_pipe, cell)
        budget.allow(len(escaped) - len(cell) - cell.count("|"))
        return f" {escaped} |", text
    if frame.table_part == "row":
        parent.columns.append(len(frame.parts))
        budget.check(len(content) + len(_PIPE_ROW_EDGES))
        return f"|{content}\n", text
    width = max(frame.columns)
    budget.check(
        len(content)
        + (len(frame.columns) + 1) * (width * len(_PIPE_DELIMITER_CELL) + 1)
        + len(_BLOCK_SEPARATOR)
        + len("\n")
    )
    rows = [
        row[:-1] + _PIPE_EMPTY_CELL * (width - count)
        for row, count in zip(frame.parts, frame.columns, strict=True)
    ]
    delimiter = "|" + _PIPE_DELIMITER_CELL * width
    is_inline = _last_char(parent.parts) not in ("", "\n")
    lead, separator = _breaks_around_block(parent, is_inline=is_inline)
    if separator:
        parent.after_block[:] = [_BLOCK_NEXT]
    return lead + "\n".join([rows[0], delimiter, *rows[1:]]) + "\n", text


def _escape_cell_pipe(m: re.Match[str]) -> str:
    """Escape a ``|`` of a cell, outside the marks of its text span.

    Inside the marks, the final escape would double the backslash.
    """
    opener = m.group(1)
    if opener is None:
        return "\\|"
    opener, body, closer = str(opener), str(m.group(2)), str(m.group(3))
    return opener + body.replace("|", f"{closer}\\|{opener}") + closer


def _render_tag(
    node: TagNode,
    content: str,
    text: str,
    walk: _Walk,
    *,
    parent: _Frame,
) -> tuple[str, str] | None:
    """Render a tag, keeping a distributed template's edge whitespace outside it.

    :param node: The tag node to render.
    :param content: The rendered Markdown of the node's children.
    :param text: The text of the node's children, without markup.
    :param walk: The tag definitions, the output limit and the escaping
        settings.
    :param parent: The level that holds the tag. The tag is inline unless
        the output before it ends with a line break or is empty, and a space
        moved out of the content is dropped after whitespace.
    :returns: The rendered Markdown and the text that the tag adds to its
        parent's ``{text}``, or ``None`` when the tag is unknown. A
        distributed tag whose content starts with a heading's marker, as
        ``[b]==x==[/b]`` does, writes the marker before its own markup, so
        the line stays a heading: ``## **x**``.
    """
    tag_def = _definition(walk.tags, node, text)
    if tag_def is not None and tag_def.item_of is not None:
        attr = _pick_attr(node.attr, tag_def)
        return _render_item(tag_def, attr, content, text, walk, parent=parent)
    if tag_def is not None and tag_def.template_item is not None:
        attr = _pick_attr(node.attr, tag_def)
        return _render_container(tag_def, attr, content, text, walk, parent)
    if tag_def is not None and tag_def.skip_blank and not content.strip(_BLANK_OR_MARK):
        return content, text
    if (
        tag_def is None
        or not tag_def.distribute
        or tag_def.raw
        or tag_def.content_prefix is not None
        or not content.strip(_BLANK_OR_MARK)
    ):
        return _render_template(node, content, text, walk, parent=parent)
    lead, stripped, trail = _split_edges(content)
    if not _last_char(parent.parts).strip():
        lead = ""
    marker = _HEADING_MARKER_RE.match(stripped)
    heading = "" if marker is None else marker.group()
    rendered = _render_template(
        node, stripped[len(heading) :], text, walk, parent=parent
    )
    if rendered is None:
        return None
    markdown, parent_text = rendered
    walk.budget.check(len(markdown) + len(lead) + len(heading) + len(trail))
    parent.trailing_space[:] = [True] if trail else []
    return lead + heading + markdown + trail, parent_text


def _render_template(
    node: TagNode,
    content: str,
    text: str,
    walk: _Walk,
    *,
    parent: _Frame,
) -> tuple[str, str] | None:
    """Render a single tag node into Markdown and into its parent's text.

    :param node: The tag node to render.
    :param content: The rendered Markdown of the node's children.
    :param text: The text of the node's children, without markup.
    :param walk: The tag definitions, the output limit and the escaping
        settings.
    :param parent: The level that holds the tag. The tag is inline unless
        the output before it ends with a line break or is empty.
    :returns: The rendered Markdown and the text that the tag adds to its
        parent's ``{text}``, or ``None`` when no template applies and the
        tag is unknown.
    """
    tag_def = _definition(walk.tags, node, text)
    if tag_def is None:
        return None
    match = _text_match(tag_def, text)
    groups = None if match is None else tuple(g or "" for g in match.groups())
    is_inline = _last_char(parent.parts) not in ("", "\n")
    content = _join_lines(tag_def, content)
    chosen = _choose_with_attr(
        tag_def,
        node.attr,
        content,
        is_inline=is_inline,
        alone=not is_inline and _ends_line(parent),
    )
    if chosen is None:
        return None
    template, mode, attr = chosen
    attr = _pick_attr(attr, tag_def)
    parsed = _parse_template(template)
    values = (
        _PlaceholderValues.read(parsed, text, attr, walk.value, groups)
        if parsed.group_uses
        else None
    )
    budget, syntax = walk.budget, walk.syntax
    if mode != "distribute":
        content = _code_blocks_inline(template, content)
    content = walk.resolve(template, content, is_inline=is_inline)
    if _drops_link(template, text, attr, walk.value, groups):
        return _without_link(template, content, text, walk, is_inline=is_inline)
    if mode == "distribute":
        return _render_distributed(template, content, text, attr, walk)
    if mode == "inline":
        lengthened = _lengthen_delimiters(template, content, attr, text)
        budget.check(
            _size_bound(
                lengthened, len(content), text, attr, decode=walk.value, groups=groups
            )
        )
        return _with_text(
            template,
            _substitute(
                lengthened,
                content,
                text,
                attr,
                syntax,
                decode=walk.value,
                groups=groups,
            ),
            text,
            values,
        )

    if tag_def.raw and "\n{content}\n" in template:
        content = _FRAMING_NEWLINE_RE.sub("", content)

    if tag_def.content_prefix is not None:
        lines = content.count("\n") + 1
        budget.check(len(content) + lines * len(tag_def.content_prefix))
        content = _apply_prefix(content.strip("\n"), tag_def.content_prefix)

    lengthened = _lengthen_delimiters(template, content, attr, text)
    lead, separator = _block_breaks(tag_def, template, parent, is_inline=is_inline)
    if separator and tag_def.content_prefix is None:
        separator = ""
        parent.after_block[:] = [_BLOCK_NEXT]
    budget.check(
        _size_bound(
            lengthened, len(content), text, attr, decode=walk.value, groups=groups
        )
        + len(lead)
        + len(separator)
    )
    rendered = (
        lead
        + _substitute(
            lengthened, content, text, attr, syntax, decode=walk.value, groups=groups
        )
        + separator
    )
    return _with_text(template, rendered, text, values)


def _code_blocks_inline(template: str, content: str) -> str:
    """Turn a fenced code block that template text would break into a code span.

    A fence opens or closes a code block only on a line of its own, after
    any quote or list markers. Where a template writes other text before
    ``{content}`` on its line, as ``@{content}``, ``[{content}](…)`` and
    ``<sub>{content}</sub>`` do, a block that opens the content opens
    nothing, and so does one that the template's spaces push to four
    spaces of indent, as nested ``[indent]`` tags do. Where it writes text
    after it, a block that ends the content never closes. The code would
    then be read as Markdown, and the raw content of a code tag is not
    escaped. So such a block becomes a code span of its lines, joined by
    spaces, as a one-line code tag inside text renders. Its raw content
    stays marked as written, inside the span. A block between other lines
    of the content keeps its fences.
    """
    if "\n" not in content:
        return content
    before, after, indent = _text_around_content(template)
    lines = content.split("\n")
    if not (before or after or _too_indented(indent, lines[0])):
        return content
    blocks = list(_fenced_blocks(lines))
    if not blocks:
        return content
    opens_broken = before or _too_indented(indent, lines[0])
    chosen = [
        block
        for block in blocks
        if (opens_broken and block[0] == 0) or (after and block[1] == len(lines))
    ]
    for first, stop in reversed(chosen):
        opener = _TEMPLATE_FENCE_RE.match(_unmark_spaces(lines[first]))
        indent = opener["indent"] if opener else ""
        fence = str(opener["fence"]) if opener else ""
        closed = (
            bool(fence) and stop - first > 1 and _closes_fence(fence, lines[stop - 1])
        )
        body = lines[first + 1 : stop - 1 if closed else stop]
        span = _code_span(
            " ".join(_BODY_PREFIX_RE.sub("", line, count=1) for line in body)
        )
        lines[first:stop] = [f"{indent}{span}"]
    return "\n".join(lines)


def _fenced_blocks(lines: list[str]) -> Iterator[tuple[int, int]]:
    """Yield where each fenced code block starts and where it stops, as line indexes."""
    index = 0
    while index < len(lines):
        opener = _TEMPLATE_FENCE_RE.match(_unmark_spaces(lines[index]))
        if opener is None or opens_code_span(opener["fence"], opener["rest"]):
            index += 1
            continue
        first = index
        index += 1
        fence = str(opener["fence"])
        while index < len(lines) and not _closes_fence(fence, lines[index]):
            index += 1
        index = min(index + 1, len(lines))
        yield first, index


def _closes_fence(fence: str, line: str) -> bool:
    """Tell whether ``line`` closes a code block that ``fence`` opened."""
    closer = _TEMPLATE_FENCE_RE.match(_unmark_spaces(line))
    if closer is None:
        return False
    closing = str(closer["fence"])
    return (
        closing[0] == fence[0]
        and len(closing) >= len(fence)
        and not str(closer["rest"]).strip()
    )


def _text_around_content(template: str) -> tuple[bool, bool, int]:
    """Tell what a template writes around ``{content}`` on its line.

    The first item says whether it writes text before it, where quote and
    list markers don't count, since a block may follow them. The second
    says whether it writes text after it. The third is the width of the
    spaces that end what it writes before it, which indent the content's
    first line.
    """
    for line in template.split("\n"):
        before, found, after = line.partition(CONTENT_PLACEHOLDER)
        if found:
            spaces = before[len(before.rstrip(" \t")) :].expandtabs(TAB_WIDTH)
            return (
                not _CONTAINER_PREFIX_RE.fullmatch(before),
                bool(after.strip()),
                len(spaces),
            )
    return False, False, 0


def _too_indented(indent: int, line: str) -> bool:
    """Tell whether a fence on ``line``, after ``indent`` more spaces, encloses nothing.

    A block may have at most three spaces before it. With four, its first
    line, quote or list markers and fence included, is indented code, and
    the code after it is read as Markdown. A fence that opens a list item
    breaks with any indent: the template indents only the first line, and
    the item's other lines, now indented less than its marker, leave it.
    """
    unmarked = _unmark_spaces(line)
    if _TEMPLATE_FENCE_RE.match(unmarked) is None:
        return False
    leading = len(unmarked) - len(unmarked.lstrip(" "))
    in_item = _LIST_ITEM_START_RE.match(unmarked) is not None
    return indent + leading > _MAX_FENCE_INDENT or bool(indent and in_item)


def _code_span(text: str) -> str:
    """Wrap marked text in a code span longer than any backtick run in it."""
    plain = strip_markers(text)
    if not plain.strip():
        return ""
    longest = max((len(run) for run in _BACKTICK_RUN_RE.findall(plain)), default=0)
    spaced = plain.startswith(" ") and plain.endswith(" ")
    pad = " " if plain.startswith("`") or plain.endswith("`") or spaced else ""
    delimiter = "`" * (longest + 1)
    return f"{delimiter}{pad}{text}{pad}{delimiter}"


def _render_item(
    tag_def: TagDef,
    attr: str | None,
    content: str,
    text: str,
    walk: _Walk,
    *,
    parent: _Frame,
) -> tuple[str, str] | None:
    """Render an item on a line of its own, its later lines indented to its content.

    The item takes its container's ``template_item`` when its parent is the
    container, unless it sets ``own_template``, else its own template. The
    template is filled as any other, after ``{n}`` becomes the item's
    number. An item with no content renders nothing but the marks it
    holds, so it takes no number. ``None`` means that the item has no
    template of its own and no container's template.
    """
    template = None if tag_def.own_template else parent.item_template
    if template is None:
        chosen = _choose_template(tag_def, attr, content, is_inline=False)
        if chosen is None:
            return None
        template = chosen[0]
    lead, body, trail = _strip_blank_edges(content)
    if not body.strip(_BLANK_OR_MARK):
        return lead + body + trail, text
    parent.items[0] += 1
    template = template.replace(ITEM_NUMBER_PLACEHOLDER, str(parent.items[0]))
    content = walk.resolve(template, lead + body + trail, is_inline=False)
    lengthened = _lengthen_delimiters(template, content, attr, text)
    newline = "" if _last_char(parent.parts) in ("", "\n") else "\n"
    affixes = _item_affixes(lengthened, text, attr, walk.syntax, decode=walk.value)
    indent = " " * (len(affixes[0]) - affixes[0].rfind("\n") - 1) if affixes else ""
    walk.budget.check(
        _size_bound(lengthened, len(content), text, attr, decode=walk.value)
        + len(newline)
        + content.count("\n") * len(indent)
    )
    if affixes is None:
        rendered = _substitute(
            lengthened, content, text, attr, walk.syntax, decode=walk.value
        )
        return _with_text(template, newline + rendered, text)
    if indent:
        content = _LINE_START_RE.sub("\n" + indent, content)
    return _with_text(template, newline + affixes[0] + content + affixes[1], text)


def _item_affixes(
    template: _Template,
    text: str,
    attr: str | None,
    syntax: frozenset[str],
    *,
    decode: Callable[[str], str] = str,
) -> tuple[str, str] | None:
    """Fill an item's template on either side of its content, or return ``None``.

    A template without ``{content}``, or a value that holds the mark that
    stands for the content, can't be split around it.
    """
    if _CONTENT_MARK in text or _CONTENT_MARK in (attr or ""):
        return None
    filled = _substitute(template, _CONTENT_MARK, text, attr, syntax, decode=decode)
    before, found, after = filled.partition(_CONTENT_MARK)
    return (before, after) if found and _CONTENT_MARK not in after else None


def _strip_blank_edges(content: str) -> tuple[str, str, str]:
    """Split content into the marks before its text, the text, and the marks after it.

    The whitespace around the text is dropped, and its marks are kept.
    """
    start = len(content) - len(content.lstrip(_BLANK_OR_MARK))
    end = max(start, len(content.rstrip(_BLANK_OR_MARK)))
    return _marks_of(content[:start]), content[start:end], _marks_of(content[end:])


def _render_container(
    tag_def: TagDef,
    attr: str | None,
    content: str,
    text: str,
    walk: _Walk,
    parent: _Frame,
) -> tuple[str, str] | None:
    """Render a tag that holds items, such as a list, as a block of its own.

    It starts on a new line after text, and the text after it starts a
    paragraph of its own, inside markup that can't hold a block too, such
    as bold or a link.

    """
    chosen = _choose_template(tag_def, attr, content, is_inline=False)
    if chosen is None:
        return None
    template = chosen[0]
    lead, body, trail = _strip_blank_edges(content)
    content = walk.resolve(template, lead + body + trail, is_inline=False)
    newline = "\n" if _last_char(parent.parts) not in ("", "\n") else ""
    parent.after_block[:] = [_BLOCK_NEXT]
    lengthened = _lengthen_delimiters(template, content, attr, text)
    walk.budget.check(
        _size_bound(lengthened, len(content), text, attr, decode=walk.value)
        + len(newline)
    )
    rendered = _substitute(
        lengthened, content, text, attr, walk.syntax, decode=walk.value
    )
    return _with_text(template, newline + rendered, text)


_RenderMode = Literal["inline", "distribute", "block"]


def _choose_with_attr(
    tag_def: TagDef,
    attr: str | None,
    content: str,
    *,
    is_inline: bool,
    alone: bool,
) -> tuple[str, _RenderMode, str | None] | None:
    """Pick the template and the attribute that render a tag, if a template applies.

    A tag whose chosen template reads only ``{attr.0}``, and whose attribute
    holds no such value, renders as a tag with no attribute.
    """
    chosen = _choose_template(tag_def, attr, content, is_inline=is_inline, alone=alone)
    if (
        chosen is not None
        and attr is not None
        and _parse_template(chosen[0]).attr_keys == {_POSITIONAL_KEY}
        and not parse_attrs(attr).get(_POSITIONAL_KEY, "").strip()
    ):
        attr = None
        chosen = _choose_template(
            tag_def, attr, content, is_inline=is_inline, alone=alone
        )
    return None if chosen is None else (*chosen, attr)


def _choose_template(
    tag_def: TagDef,
    attr: str | None,
    content: str,
    *,
    is_inline: bool,
    alone: bool = False,
) -> tuple[str, _RenderMode] | None:
    """Pick the template that renders a tag, and how, or ``None`` if none applies.

    ``template_block`` applies when the content holds a line break, when the
    tag stands on a line of its own (``alone``), and when the tag has an
    attribute that only ``template_block`` shows, such as a code block's
    language.
    """
    if (
        is_inline
        and "\n" not in content
        and tag_def.template_inline is not None
        and not (attr is not None and tag_def.template_with_attr is not None)
    ):
        return tag_def.template_inline, "inline"
    if attr is not None:
        base = tag_def.template_with_attr or tag_def.template
    else:
        base = tag_def.template_no_attr or tag_def.template
    multiline = "\n" in content
    block = tag_def.template_block
    if block is not None and (
        multiline or alone or _only_block_shows(attr, block, base)
    ):
        selected = block
    else:
        selected = base
    if selected is None:
        return None
    if base is not None and tag_def.distribute and multiline:
        return base, "distribute"
    return selected, "block"


def _only_block_shows(attr: str | None, block: str, base: str | None) -> bool:
    """Tell whether a tag's attribute is shown by ``block`` and not by ``base``.

    An attribute that is empty, or holds only quotes around nothing but
    spaces, as ``[code=""]`` does, shows nothing.
    """
    if attr is None or not _unquote_attr(attr).strip():
        return False
    return (
        base is not None
        and bool(_parse_template(block).attr_keys)
        and not _parse_template(base).attr_keys
    )


def _ends_line(parent: _Frame) -> bool:
    """Tell whether the tag just rendered in ``parent`` ends its line.

    It does when a line break, after spaces or tabs, or the end of
    ``parent`` follows it, unless ``parent`` cannot hold a block, as bold
    can't: what follows the bold is not known yet. The spaces and tabs may
    span several text nodes; a tag after them is content on the line.
    """
    if parent.inline_only:
        return False
    for node in parent.children.following():
        if not isinstance(node, TextNode):
            return False
        rest = node.text.lstrip(" \t")
        if rest:
            return rest.startswith("\n")
    return True


def _distributed_size_bound(
    base: str, content: str, attr: str | None, *, decode: Callable[[str], str] = str
) -> int:
    """Bound ``_render_distributed``'s result, before it is built.

    Each line gets the template once. A fence or a code span in the template
    can grow by the longest run in a line, so only then is each delimiter
    charged for the content once more.
    """
    lines = content.count("\n") + 1
    parsed = _parse_template(base)
    bound = len(content) + lines * _size_bound(parsed, 0, "", attr, decode=decode)
    if parsed.lengthens:
        bound += (base.count("`") + base.count("~")) * (len(content) + lines)
    return bound


def _render_distributed(
    base: str, content: str, text: str, attr: str | None, walk: _Walk
) -> tuple[str, str]:
    """Apply a ``distribute`` template to each line, after checking the bound."""
    walk.budget.check(_distributed_size_bound(base, content, attr, decode=walk.value))
    if ("- " in content or ". " in content) and _LIST_ITEM_RE.search(content):
        rendered = _distribute_across_lines(
            base, content, attr, walk.syntax, decode=walk.value
        )
    else:
        rendered = _distribute_across_paragraphs(
            base, content, attr, walk.syntax, decode=walk.value
        )
    return _with_text(base, rendered, text)


def _join_lines(tag_def: TagDef, content: str) -> str:
    """Join the lines of a ``single_line`` tag's content, unless it holds a block.

    Content with no line break is returned at once, without a search for
    blocks: the content of a nested tag has been joined already, so each
    level pays for what it holds, not for what is nested inside it.
    """
    if (
        not tag_def.single_line
        or ("\n" not in content and "\r" not in content)
        or _BLOCK_LINE_START_RE.match(content)
        or _BLOCK_LINE_AFTER_BREAK_RE.search(content)
    ):
        return content
    return _single_line(content)


def _lengthen_fences(template: str, content: str, attr: str | None) -> str:
    """Lengthen the template's code fences past any run of their character."""
    scanned = content
    if attr is not None and _parse_template(template).attr_outside_fences:
        scanned = f"{content}\n{attr}"
    longest = {"`": 0, "~": 0}
    for run in _FENCE_RUN_RE.findall(scanned):
        longest[run[0]] = max(longest[run[0]], len(run))

    def lengthen(m: re.Match[str]) -> str:
        fence = m.group("fence")
        rest = m.group("rest")
        if "{content}" in rest or opens_code_span(fence, rest):
            return m.group()
        if not longest[fence[0]]:
            return m.group()
        length = max(len(fence), longest[fence[0]] + 1)
        return f"{m.group('indent')}{fence[0] * length}{rest}"

    return _TEMPLATE_FENCE_RE.sub(lengthen, template)


def _lengthen_code_spans(template: str, plain: str) -> str:
    """Lengthen the template's code spans past any backtick run in the content.

    ``plain`` is the content without its marks, which would split a run.
    """
    one_span = _one_code_span(template)
    if one_span is not None:
        return _lengthen_one_code_span(one_span, plain)
    runs = _BACKTICK_RUN_RE.findall(plain)
    spaced = plain.startswith(" ") and plain.endswith(" ") and plain.strip(" ")
    padded = plain.startswith("`") or plain.endswith("`") or bool(spaced)
    if not runs and not padded:
        return template
    longest = max((len(run) for run in runs), default=0)
    pad = " " if padded else ""

    def lengthen(m: re.Match[str]) -> str:
        delimiter = "`" * max(len(m.group(1)), longest + 1 if runs else 0)
        return f"{delimiter}{pad}{{content}}{pad}{delimiter}"

    return _CODE_SPAN_RE.sub(lengthen, template)


def _one_code_span(template: str) -> re.Match[str] | None:
    """Match a template that is one code span with fixed text beside ``{content}``."""
    m = _ONE_CODE_SPAN_RE.fullmatch(template)
    return m if m is not None and (m["before"] or m["after"]) else None


def _lengthen_one_code_span(m: re.Match[str], plain: str) -> str:
    """Write a one-span template with a delimiter and padding that fit the content."""
    runs = _BACKTICK_RUN_RE.findall(plain)
    longest = max((len(run) for run in runs), default=0)
    delimiter = "`" * max(len(m.group(1)), longest + 1 if runs else 0)
    before, after = m["before"], m["after"]
    if before.startswith(" ") and after.endswith(" "):
        pad = " "
        before, after = before[1:], after[:-1]
    else:
        text = f"{before}{plain}{after}"
        spaced = text.startswith(" ") and text.endswith(" ") and text.strip(" ")
        pad = " " if text.startswith("`") or text.endswith("`") or spaced else ""
    return f"{delimiter}{pad}{before}{{content}}{after}{pad}{delimiter}"


def _size_bound(
    template: _Template,
    content_size: int,
    text: str,
    attr: str | None,
    *,
    decode: Callable[[str], str] = str,
    groups: tuple[str, ...] | None = None,
) -> int:
    """Bound a substitution's length, so the limit is checked before it is built."""
    values = _PlaceholderValues.read(template, text, attr, decode, groups)

    def size(m: re.Match[str], line: _TemplateLine) -> int:
        if m.group(1) == "content":
            return content_size
        if line.fence is not None:
            return len(values.of(m)) + 1
        return encoded_length(values.placed(m, line.text), line.filter_of(m))

    return len(template.text) + sum(
        size(m, line)
        for line in template.lines
        for m in _TEMPLATE_PLACEHOLDER_RE.finditer(line.text)
    )


def _with_text(
    template: str,
    rendered: str,
    text: str,
    values: _PlaceholderValues | None = None,
) -> tuple[str, str]:
    """Pass up the children's text, or the Markdown when the template hides them.

    A template that shows only groups of the text, ``{text.N}``, writes a
    value made from it, as a mention's ``@{text.1}`` does. It passes up
    that value as text: the template with each placeholder's value from
    ``values``, unescaped. So a link around a mention reads ``@bob``, and
    one around an embedded video reads the video's URL.
    """
    parsed = _parse_template(template)
    if parsed.content_uses or parsed.text_uses > parsed.group_uses:
        return rendered, text
    if parsed.group_uses and values is not None:
        return rendered, _TEMPLATE_PLACEHOLDER_RE.sub(values.of, template)
    return rendered, rendered


def _split_edges(content: str) -> tuple[str, str, str]:
    """Split content that has text into its edge spaces and the text.

    CommonMark does not open emphasis before whitespace or close it after
    whitespace, so ``** x **`` is not bold. Each edge comes back as one
    space, since a run of four could make an indented code block. Spaces
    after an odd run of backslashes stay in the text, because a backslash
    would otherwise escape the closing delimiter, unless the backslash is
    marked text, whose escaping doubles it. An edge that borders a line
    break is left as it is. The edges are found through the marks around
    the text, and the marks stay in the text.
    """
    start = len(content) - len(content.lstrip(_EDGE_OR_MARK))
    end = max(start, len(content.rstrip(_EDGE_OR_MARK)))
    head, middle, tail = content[:start], content[start:end], content[end:]
    lead = " " if strip_markers(head) else ""
    trail = " " if strip_markers(tail) else ""
    if middle.startswith("\n") or not lead:
        lead = ""
    else:
        head = _marks_of(head)
    if middle.endswith("\n") or not trail:
        trail = ""
    else:
        tail = _marks_of(tail)
    if _escapes_next(content, end):
        return lead, head + middle + content[end:], ""
    return lead, head + middle + tail, trail


def _escapes_next(text: str, end: int) -> bool:
    """Tell whether ``text[:end]`` ends in a backslash that escapes what follows.

    A backslash in marked text escapes nothing, since escaping doubles it.
    """
    start = end
    while start and text[start - 1] == "\\":
        start -= 1
    if (end - start) % 2 == 0:
        return False
    return text.rfind(TEXT_OPEN, 0, end) <= text.rfind(TEXT_CLOSE, 0, end)


def _marks_of(text: str) -> str:
    """Keep only the marks of a piece of rendered text, in order."""
    return "".join(char for char in text if char in MARKERS)


def _hug_line(
    template: str,
    line: str,
    attr: str | None,
    syntax: frozenset[str],
    *,
    decode: Callable[[str], str] = str,
) -> str:
    """Apply a template to one line without the line's edge spaces.

    The spaces would sit at the start or end of a line, where they change
    nothing, so only the text is marked up. A line with no text is kept.
    """
    text = _line_text(line)
    lengthened = _lengthen_delimiters(template, text, attr)
    return _substitute(lengthened, text, "", attr, syntax, decode=decode)


def _line_text(line: str) -> str:
    """Return the text of a line to mark up: the line without its edge spaces."""
    if not line or (line[0] not in _EDGE_OR_MARK and line[-1] not in _EDGE_OR_MARK):
        return line
    return _split_edges(line)[1] if line.strip(_BLANK_OR_MARK) else line


def _line_hugger(
    template: str,
    attr: str | None,
    syntax: frozenset[str],
    *,
    decode: Callable[[str], str] = str,
) -> tuple[Callable[[str], str], bool]:
    """Return a function that applies a template to one line, and whether it shows it.

    Each line gets the same text before and after it when the template has
    no fence or code span to lengthen, and that text is found once instead
    of once per line. Such a template shows the line, so a rendered line is
    not a rule unless the line is one. Any other template keeps the old
    path for each line.
    """
    affixes = _line_affixes(template, attr, syntax, decode=decode)
    if affixes is None:
        return (
            lambda line: _hug_line(template, line, attr, syntax, decode=decode)
        ), False
    before, after = affixes
    return (
        lambda line: (
            before + _apart_from_bang(before, len(before), _line_text(line)) + after
        )
    ), True


def _line_affixes(
    template: str,
    attr: str | None,
    syntax: frozenset[str],
    *,
    decode: Callable[[str], str] = str,
) -> tuple[str, str] | None:
    """Return the text a template puts before and after a line, or ``None``.

    There is none when a delimiter can grow with the line, or when
    ``{content}`` is not used exactly once.
    """
    parsed = _parse_template(template)
    if parsed.lengthens or parsed.content_uses != 1:
        return None
    if _CONTENT_MARK in template or _CONTENT_MARK in (attr or ""):
        return None
    filled = _substitute(parsed, _CONTENT_MARK, "", attr, syntax, decode=decode)
    before, _, after = filled.partition(_CONTENT_MARK)
    return None if _CONTENT_MARK in after else (before, after)


def _split_code(content: str) -> list[tuple[bool, str]]:
    """Split content into runs of code-fence lines and runs of the other lines.

    A line of a code tag's raw content counts as code too, wherever the
    fences around it are, so a template distributed over the lines never
    wraps it, and it is never read as Markdown.
    """
    if (
        "`" * MIN_FENCE_LENGTH not in content
        and "~" * MIN_FENCE_LENGTH not in content
        and not _RAW_LINE_RE.search(content)
    ):
        return [(False, content)]
    runs: list[tuple[bool, list[str]]] = []
    texts = content.split("\n")
    for text, line in zip(texts, _template_lines(_unmark_spaces(content)), strict=True):
        in_code = (
            line.in_code
            or line.fence is not None
            or bool(_RAW_LINE_RE.match(line.text))
        )
        if runs and runs[-1][0] == in_code:
            runs[-1][1].append(text)
        else:
            runs.append((in_code, [text]))
    return [(in_code, "\n".join(lines)) for in_code, lines in runs]


def _hug_block_line(hug: Callable[[str], str], line: str) -> str:
    """Apply a template to the text of one line, after its list and quote markers.

    A line that holds a marker and no text, a block HTML tag, or a rule has
    nothing to mark up, and is kept.
    """
    marker = _LINE_MARKERS_RE.match(line)
    prefix = marker.group() if marker else ""
    rest = line[len(prefix) :]
    if (prefix and not rest.strip(_BLANK_OR_MARK)) or _BLOCK_ONLY_RE.match(rest):
        return line
    return prefix + hug(rest)


def _distribute_across_lines(
    template: str,
    content: str,
    attr: str | None,
    syntax: frozenset[str],
    *,
    decode: Callable[[str], str] = str,
) -> str:
    """Distribute a template across individual lines, respecting list markers.

    For lines that start with a list or quote marker, the template wraps
    only the text after the marker so the marker remains at the start of
    the line and Markdown recognises the block. Code fences and what they
    hold are left as they are.

    :param template: The template string with ``{content}`` placeholder.
    :param content: The raw content potentially containing list items.
    :param attr: The tag attribute value (may be ``None``).
    :param syntax: The flavor extensions that the attribute must not form.
    :param decode: Applied to each attribute value once it is read.
    :returns: Content with the template distributed across each line.
    """
    hug, shows_line = _line_hugger(template, attr, syntax, decode=decode)
    result: list[str] = []
    for is_code, run in _split_code(content):
        if is_code:
            result.append(run)
            continue
        line_hug = hug if shows_line and _plain(run) else partial(_hug_block_line, hug)
        result.extend(line_hug(line) if line else "" for line in run.split("\n"))
    return "\n".join(result)


def _distribute_across_paragraphs(
    template: str,
    content: str,
    attr: str | None,
    syntax: frozenset[str],
    *,
    decode: Callable[[str], str] = str,
) -> str:
    """Apply a template to every line of content, keeping block boundaries.

    ``normalize_block_spacing`` turns every line break into a paragraph
    break, and inline markup such as ``**…**`` or ``>!…!<`` cannot span
    paragraphs, so each line is wrapped on its own. Runs of blank lines
    become a single blank line, and leading or trailing ones are dropped.
    A code fence and what it holds is one block, kept as it is, and a fence
    next to text needs no blank line, as a fence in a quote has none.

    :param template: The template string with ``{content}`` placeholder.
    :param content: The rendered content of the tag.
    :param attr: The tag attribute value (may be ``None``).
    :param syntax: The flavor extensions that the attribute must not form.
    :param decode: Applied to each attribute value once it is read.
    :returns: Content with the template applied to each line.
    """
    hug, shows_line = _line_hugger(template, attr, syntax, decode=decode)
    blocks: list[tuple[bool, str]] = []
    for is_code, run in _split_code(content):
        if is_code:
            blocks.append((True, run))
            continue
        plain = shows_line and _plain(run)
        paragraphs = _hug_plain_paragraph if plain else _hug_paragraph
        for block in re.split(r"\n\n+", run):
            blocks.extend((False, text) for text in paragraphs(hug, block))
    joined = blocks[0][1] if blocks else ""
    for (was_code, _), (is_code, text) in zip(blocks, blocks[1:], strict=False):
        joined += ("\n" if was_code or is_code else "\n\n") + text
    return joined


def _plain(run: str) -> bool:
    """Tell whether no line of a run can start a marker, a rule or a block tag."""
    return not _FIRST_STRUCTURE_RE.match(run) and not _NEXT_STRUCTURE_RE.search(run)


def _hug_plain_paragraph(hug: Callable[[str], str], block: str) -> list[str]:
    """Apply a template to the lines of a block that holds only text."""
    lines = [hug(line) for line in block.split("\n") if line]
    return ["\n".join(lines)] if lines else []


def _hug_paragraph(hug: Callable[[str], str], block: str) -> list[str]:
    """Apply a template to the lines of one block, each rule line on its own.

    A rule next to a text line would make that line a heading, so a rule is
    a block of its own.
    """
    paragraphs: list[list[str]] = []
    for line in block.split("\n"):
        if not line:
            continue
        if _RULE_RE.match(line) or not paragraphs or _RULE_RE.match(paragraphs[-1][0]):
            paragraphs.append([])
        paragraphs[-1].append(_hug_block_line(hug, line))
    return ["\n".join(lines) for lines in paragraphs]


def _apply_prefix(content: str, prefix: str) -> str:
    """Put a prefix before each line of content, but not after a trailing newline."""
    lines = content.split("\n")
    if lines and lines[-1] == "":
        return "\n".join(prefix + line for line in lines[:-1]) + "\n"
    return "\n".join(prefix + line for line in lines)


def _lengthen_delimiters(
    template: str, content: str, attr: str | None, text: str = ""
) -> _Template:
    """Parse a template with fences and code spans lengthened past every value.

    A template with no backtick or tilde has none, and its content is not
    scanned: each level of nesting would otherwise scan all of it again.
    The runs are counted without the marks, which split a run between two
    text nodes.
    """
    parsed = _parse_template(template)
    if "`" not in template and "~" not in template:
        return parsed
    plain = strip_markers(content)
    scanned = f"{plain}\n{_single_line(text)}" if parsed.text_uses else plain
    lengthened = _lengthen_code_spans(_lengthen_fences(template, scanned, attr), plain)
    return parsed if lengthened == template else _build_template(lengthened)


def _substitute(
    template: _Template,
    content: str,
    text: str,
    attr: str | None,
    syntax: frozenset[str],
    *,
    decode: Callable[[str], str] = str,
    groups: tuple[str, ...] | None = None,
) -> str:
    """Substitute placeholders in a template string in one pass.

    A single pass keeps a placeholder that appears inside the content,
    the text or the attribute from being substituted again.

    :param template: The template with ``{content}``, ``{text}``,
        ``{attr}`` and ``{attr.KEY}`` placeholders, each but ``{content}``
        with an optional filter.
    :param content: The transformed content string.
    :param text: The content's text without markup.
    :param attr: The raw attribute string (or ``None``).
    :param syntax: The flavor extensions that unfiltered values must not
        form.
    :param decode: Applied to each attribute value once it is read.
    :param groups: The groups that ``{text.N}`` writes (see
        ``_PlaceholderValues``).
    :returns: The template with placeholders replaced.
    """
    values = _PlaceholderValues.read(template, text, attr, decode, groups)

    def fill(m: re.Match[str], line: _TemplateLine, offset: int) -> str:
        if m.group(1) == "content":
            return _apart_from_bang(line.text, m.start(), content)
        if line.fence is not None:
            return _info_string(values.of(m), line.fence)
        value = values.placed(m, line.text)
        line_start = _starts_line(line.text, m.start())
        how = line.filter_of(m)
        encoded = encode(value, how, line_start=line_start, syntax=syntax)
        if how in URL_FILTERS and _reads_entities(template, line, m, offset):
            return escape_entity_ampersands(encoded)
        return encoded

    filled: list[str] = []
    offset = 0
    for line in template.lines:
        filled.append(
            _TEMPLATE_PLACEHOLDER_RE.sub(
                lambda m, line=line, offset=offset: fill(m, line, offset), line.text
            )
        )
        offset += len(line.text) + 1
    return "\n".join(filled)


def _reads_entities(
    template: _Template, line: _TemplateLine, m: re.Match[str], offset: int
) -> bool:
    """Tell whether Markdown decodes entity references where a placeholder lands.

    It does in text, in a link destination and in an HTML attribute, but
    not in an autolink, a code span or a code block. ``offset`` is where
    the placeholder's line starts in the template.
    """
    if line.in_code or offset + m.start() in template.autolinked:
        return False
    return not _in_code_span(line.text, m.start())


def _apart_from_bang(line: str, start: int, content: str) -> str:
    """Keep content that starts with a link from making an image with a ``!``.

    A template such as Reddit's spoiler, ``>!{content}!<``, writes a ``!``
    right before the content, and ``!`` and a link's ``[`` make an image.
    A zero-width space between them shows nothing and keeps them apart.
    """
    if content.startswith("[") and line[:start].endswith("!"):
        return _ZERO_WIDTH_SPACE + content
    return content


@dataclass(frozen=True, slots=True)
class _TemplateLine:
    """Hold one template line and where it sits relative to code fences.

    :param text: The line.
    :param fence: The fence character when the line opens or closes a
        fenced block, else ``None``.
    :param in_code: Whether the line is inside a fenced block.
    """

    text: str
    fence: str | None
    in_code: bool

    def filter_of(self, m: re.Match[str]) -> str | None:
        """Return a placeholder's filter; inside code, an unfiltered value is raw."""
        how = cast("str | None", m.group(3))
        return "raw" if self.in_code and how is None else how


def _template_lines(template: str) -> list[_TemplateLine]:
    """Split a template into lines, marking real fences as CommonMark reads them.

    A backtick fence's info string can't hold a backtick, so a line of
    three backticks, ``{content}`` and three more backticks is a code span,
    not a fence. A closing fence uses the opening character, is at least
    as long, and has nothing after it.
    """
    lines: list[_TemplateLine] = []
    opener: tuple[str, int] | None = None
    for text in template.split("\n"):
        m = _TEMPLATE_FENCE_RE.match(text)
        fence = str(m.group("fence")) if m else ""
        rest = str(m.group("rest")) if m else ""
        if opener is None and m and not opens_code_span(fence, rest):
            opener = (fence[0], len(fence))
            lines.append(_TemplateLine(text, fence[0], in_code=False))
        elif opener is not None and m and _closes(opener, fence, rest):
            opener = None
            lines.append(_TemplateLine(text, fence[0], in_code=False))
        else:
            lines.append(_TemplateLine(text, None, in_code=opener is not None))
    return lines


def _closes(opener: tuple[str, int], fence: str, rest: str) -> bool:
    """Tell whether a fence line closes the block that ``opener`` began."""
    char, length = opener
    return fence[0] == char and len(fence) >= length and not rest.strip()


@dataclass(frozen=True, slots=True)
class _UrlRun:
    """Hold a run of adjacent URL-filtered placeholders, which make one URL.

    :param placeholders: The placeholders in the run.
    :param image: Whether every placeholder in the run has the ``image`` filter.
    :param autolink: Whether the run fills a ``<…>`` that Markdown reads as an
        autolink.
    """

    placeholders: tuple[re.Match[str], ...]
    image: bool
    autolink: bool


@dataclass(frozen=True, slots=True)
class _Template:
    """Hold what rendering asks of a template again and again, found once.

    :param text: The template.
    :param lines: The template's lines, marked for code fences.
    :param content_uses: How many ``{content}`` placeholders it has.
    :param text_uses: How many ``{text}`` placeholders it has, ``{text.N}``
        included.
    :param group_uses: How many of those are ``{text.N}``, a group of the
        tag's ``text_pattern``.
    :param keyed: Whether a placeholder reads an ``{attr.KEY}``.
    :param lengthens: Whether it holds a code fence or a code span that can
        grow.
    :param attr_outside_fences: Whether a line that is not a fence line has
        ``{attr``.
    :param attr_keys: The keys that its ``{attr…}`` placeholders read; ``None``
        stands for the whole attribute, as in ``{attr}``.
    :param url_runs: The runs of URL-filtered placeholders that start a URL.
    :param autolinked: Where each placeholder of a run that fills an autolink
        starts in the template.
    :param content_in_code: Whether ``{content}`` lands in code.
    :param content_in_span: Whether ``{content}`` lands in a code span,
        whose lines Markdown joins.
    :param math_block: Whether it holds a ``$$`` block around ``{content}``.
    :param content_in_html: Whether ``{content}`` follows an HTML block tag.
    """

    text: str
    lines: tuple[_TemplateLine, ...]
    content_uses: int
    text_uses: int
    group_uses: int
    keyed: bool
    lengthens: bool
    attr_outside_fences: bool
    attr_keys: frozenset[str | None]
    url_runs: tuple[_UrlRun, ...]
    autolinked: frozenset[int]
    content_in_code: bool
    content_in_span: bool
    math_block: bool
    content_in_html: bool


@functools.lru_cache(maxsize=1024)
def _parse_template(template: str) -> _Template:
    """Parse a template of a tag definition once, so each tag does not scan it again.

    Only these templates are cached. A template that holds a fence or code span
    lengthened to fit its content is parsed by ``_build_template`` alone, or its
    text would stay in memory as a cache key.
    """
    return _build_template(template)


def _build_template(template: str) -> _Template:
    """Parse a template, with no cache."""
    lines = tuple(_template_lines(template))
    placeholders = list(_TEMPLATE_PLACEHOLDER_RE.finditer(template))
    runs: list[list[re.Match[str]]] = []
    for m in placeholders:
        if m.group(3) not in URL_FILTERS:
            continue
        if runs and runs[-1][-1].end() == m.start():
            runs[-1].append(m)
        elif m.start() == 0 or template[m.start() - 1] in _URL_OPENERS:
            runs.append([m])
    before = template.split(CONTENT_PLACEHOLDER, 1)[0]
    code_span = bool(_CODE_SPAN_RE.search(template)) or (
        _one_code_span(template) is not None
    )
    url_runs = tuple(
        _UrlRun(
            tuple(run),
            image=all(m.group(3) == "image" for m in run),
            autolink=_forms_autolink(template, lines, run[0].start(), run[-1].end()),
        )
        for run in runs
    )
    return _Template(
        text=template,
        lines=lines,
        content_uses=sum(m.group(1) == "content" for m in placeholders),
        text_uses=sum(m.group(1).startswith("text") for m in placeholders),
        group_uses=sum(m.group(1).startswith("text.") for m in placeholders),
        keyed=any(m.group(2) for m in placeholders),
        lengthens=code_span or any(line.fence is not None for line in lines),
        attr_outside_fences=any(
            "{attr" in line and not _TEMPLATE_FENCE_RE.match(line)
            for line in template.split("\n")
        ),
        attr_keys=frozenset(
            m.group(2) for m in placeholders if m.group(1).startswith("attr")
        ),
        url_runs=url_runs,
        autolinked=frozenset(
            m.start() for run in url_runs if run.autolink for m in run.placeholders
        ),
        content_in_code=code_span
        or any(line.in_code and CONTENT_PLACEHOLDER in line.text for line in lines),
        content_in_span=code_span,
        math_block=bool(_MATH_BLOCK_RE.search(template)),
        content_in_html=bool(HTML_BLOCK_RE.match(_BLANK_LINE_RE.split(before)[-1])),
    )


@dataclass(frozen=True, slots=True)
class _PlaceholderValues:
    """Hold a tag's placeholder values, with its attribute parsed once.

    :param text: The children's text.
    :param attr: The attribute, without the quotes that wrap it whole, or
        ``""`` when there is none.
    :param parsed: The attribute's key-value pairs.
    :param decode: Applied to each attribute value once it is read, so that
        a decoded quote or ``|`` is part of the value, not its end.
    :param groups: The groups of the tag's ``text_pattern`` in its text, for
        ``{text.N}``, or ``None`` when the pattern didn't match or there is
        none: ``{text.N}`` is then the whole text.
    """

    text: str
    attr: str
    parsed: dict[str, str]
    decode: Callable[[str], str] = str
    groups: tuple[str, ...] | None = None

    @classmethod
    def read(
        cls,
        template: _Template,
        text: str,
        attr: str | None,
        decode: Callable[[str], str] = str,
        groups: tuple[str, ...] | None = None,
    ) -> _PlaceholderValues:
        """Read the values, parsing the attribute only if the template has keys."""
        parsed = parse_attrs(attr) if template.keyed and attr is not None else {}
        unquoted = _unquote_attr(attr) if attr is not None else ""
        return cls(text, unquoted, parsed, decode, groups)

    def of(self, m: re.Match[str]) -> str:
        """Return the one-line value of a ``{text}`` or ``{attr…}`` placeholder."""
        name = m.group(1)
        if name.startswith("text"):
            index = name.partition(".")[2]
            if index and self.groups is not None:
                return _single_line(self.groups[int(index) - 1])
            return _single_line(self.text)
        if m.group(2) is None:
            return _single_line(self.decode(self.attr))
        return _single_line(self.decode(self.parsed.get(m.group(2), "")))

    def placed(self, m: re.Match[str], line: str) -> str:
        """Return ``of(m)`` as the placeholder at ``m`` in ``line`` will use it.

        A URL value is trimmed, and a ``www.`` host that opens a link
        destination, as in ``](www.example.com)`` or ``<www.example.com>``,
        gets ``https://`` so that it is no relative link. A value that is
        already an autolink, ``<https://example.com>``, is the URL inside
        its brackets, so a link around an autolink writes one autolink, not
        an escaped or a nested one.
        """
        value = self.of(m)
        if m.group(3) not in URL_FILTERS:
            return value
        url = value.strip()
        wrapped = _WRAPPED_URL_RE.fullmatch(url)
        if wrapped is not None:
            url = str(wrapped.group(1))
        opens = m.start() == 0 or line[m.start() - 1] in _DESTINATION_OPENERS
        if opens and url[: len(_WWW_PREFIX)].lower() == _WWW_PREFIX:
            return f"{_URL_SCHEME}{url}"
        return url


def _without_link(
    template: str, content: str, text: str, walk: _Walk, *, is_inline: bool
) -> tuple[str, str]:
    """Render a tag whose link is unsafe as what the link showed, without the link.

    A template that shows ``{content}`` gives it unchanged. One that shows
    ``{text}``, such as an image, gives the text, Markdown-escaped. One that
    shows neither hid the children, so it gives nothing.
    """
    parsed = _parse_template(template)
    if parsed.content_uses:
        return content, text
    if not parsed.text_uses:
        return "", ""
    value = _single_line(text)
    walk.budget.check(encoded_length(value, None))
    return escape_markdown(value, line_start=not is_inline, syntax=walk.syntax), text


def _starts_line(line: str, position: int) -> bool:
    """Tell whether only whitespace, placeholders or container markers precede a value.

    A block quote or list marker starts a new block, so block syntax after
    one is live, as at the start of a line.
    """
    return is_line_start(_TEMPLATE_PLACEHOLDER_RE.sub("", line[:position]))


def _drops_link(
    template: str,
    text: str,
    attr: str | None,
    decode: Callable[[str], str] = str,
    groups: tuple[str, ...] | None = None,
) -> bool:
    """Tell whether a tag must render without its link.

    That is when a URL that starts with ``url`` or ``image`` values is
    unsafe, or when such a URL fills an autolink ``<…>`` but has no scheme
    and is not an email address. Without one, ``<…>`` is no link but an
    HTML tag, as ``<script>`` is, or literal text. Adjacent filtered
    placeholders make one URL, so their values are checked together. A run
    after other template text, as in ``mailto:{attr|url}``, has a fixed
    scheme and is not checked.
    """
    parsed = _parse_template(template)
    if not parsed.url_runs:
        return False
    values = _PlaceholderValues.read(parsed, text, attr, decode, groups)
    for run in parsed.url_runs:
        url = "".join(values.placed(m, parsed.text) for m in run.placeholders)
        if is_unsafe_url(url, image=run.image):
            return True
        if run.autolink and not _AUTOLINK_RE.fullmatch(encode_url(url)):
            return True
    return False


def _forms_autolink(
    template: str, lines: Sequence[_TemplateLine], start: int, end: int
) -> bool:
    """Tell whether ``<…>`` around a run of placeholders is one Markdown reads.

    It is not one inside a fenced block or a code span, nor when a
    backslash escapes the ``<``.
    """
    if template[start - 1 : start] != "<" or template[end : end + 1] != ">":
        return False
    line_start = template.rfind("\n", 0, start) + 1
    backslashes = len(template[line_start : start - 1]) - len(
        template[line_start : start - 1].rstrip("\\")
    )
    if backslashes % 2:
        return False
    line = lines[template.count("\n", 0, start)]
    if line.in_code or line.fence is not None:
        return False
    return not _in_code_span(line.text, start - 1 - line_start)


def _in_code_span(line: str, column: int) -> bool:
    """Tell whether a column of a template line sits inside a code span.

    A backtick run opens a span only when a run of the same length closes
    it later on the line; a run with no closer is literal.
    """
    runs = list(_BACKTICK_RUN_RE.finditer(line))
    index = 0
    while index < len(runs) and runs[index].start() < column:
        opener = runs[index]
        closer = next(
            (
                later
                for later in range(index + 1, len(runs))
                if len(runs[later].group()) == len(opener.group())
            ),
            None,
        )
        if closer is None:
            index += 1
        elif runs[closer].start() > column:
            return True
        else:
            index = closer + 1
    return False


def _single_line(value: str) -> str:
    """Join the lines of a value with single spaces, in time linear in its length."""
    if "\n" not in value and "\r" not in value:
        return value
    lines = value.replace("\r", "\n").split("\n")
    return " ".join(filter(None, map(str.strip, lines)))


def _info_string(value: str, fence: str) -> str:
    """Return a one-line value as the info string of a fence made of ``fence``."""
    info = (value.replace("`", "") if fence == "`" else value).strip()
    return f" {info}" if info.startswith(fence) else info


def _handle_unknown(
    node: TagNode,
    content: str,
    unknown_tags: UnknownTagStrategy,
    *,
    mark: Callable[[str], str] = str,
) -> str:
    """Handle a tag that has no matching definition.

    :param node: The unknown tag node.
    :param content: The transformed content of the tag's children.
    :param unknown_tags: Strategy: ``passthrough``, ``strip``, or ``error``.
    :param mark: Applied to the tags that pass through, which are text the
        input wrote, so that they are escaped like it.
    :returns: The rendered string for the unknown tag.
    :raises UnknownTagError: If ``unknown_tags`` is ``error``.
    """
    if unknown_tags == "strip":
        return content

    if unknown_tags == "error":
        raise UnknownTagError(node.name, node.position)

    opening = mark(open_tag(node))
    if node.self_closing:
        return opening
    return f"{opening}{content}{mark(close_tag(node))}"
