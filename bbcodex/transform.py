"""Transform BBCode AST nodes into Markdown text."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from typing import cast, Literal, TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode
from bbcodex.escape import (
    encode,
    encode_regex_url,
    encoded_length,
    escape_markdown,
    GROUP_FILTERS,
    is_unsafe_url,
    PLACEHOLDER_FILTERS,
    URL_FILTERS,
)
from bbcodex.exceptions import OutputTooLargeError, UnknownTagError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

UnknownTagStrategy = Literal["passthrough", "strip", "error"]

CONTENT_PLACEHOLDER = "{content}"
TEXT_PLACEHOLDER = "{text}"
DISTRIBUTE_FIELDS = ("template", "template_no_attr", "template_with_attr")

_REGEX_FLAGS = re.DOTALL | re.IGNORECASE
_NAMED_PAIR_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_]*)=(.*)", re.DOTALL)
_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_TEMPLATE_PLACEHOLDER_RE = re.compile(
    r"\{(content|text|attr(?:\.([^}|]+))?)(?:\|([^}]*))?\}"
)
_GROUP_PLACEHOLDER_RE = re.compile(r"\{([1-9][0-9]*)(?:\|([^}]*))?\}")
_GROUP_FILL_RE = re.compile(r"(?:\{[1-9][0-9]*\|url\})+|\{([1-9][0-9]*)\}")
_CONTAINER_MARKERS_RE = re.compile(
    r"\A(?:[ \t]*(?:>|[-+*](?=[ \t])|\d{1,9}[.)](?=[ \t])))*"
)
_LIST_ITEM_RE = re.compile(r"^(?:- |\d+\. )", re.MULTILINE)
_FRAMING_NEWLINE_RE = re.compile(r"\A\r?\n|\r?\n\Z")
_BLOCK_SEPARATOR = "\n\n"
_EDGE_WHITESPACE = " \t\u00a0"
_URL_OPENERS = frozenset("(<\"'=\n\t ")
_TAB_WIDTH = 4
MIN_FENCE_LENGTH = 3
"""Shortest run of backticks or tildes that makes a Markdown code fence."""

_LINE_BREAKS_RE = re.compile(r"[\r\n]+")
_BACKTICK_RUN_RE = re.compile(r"`+")
_CODE_SPAN_RE = re.compile(r"(?<!`)(`+)\{content\}\1(?!`)")
_LIST_MARKER = r"(?:[-*+]|\d{1,9}[.)])(?:[ ]{1,4}|\t)"
LIST_MARKER_PATTERN = rf"[ ]*{_LIST_MARKER}"
"""Regex for the indentation and marker that open a Markdown list item."""

_LIST_ITEM_START_RE = re.compile(rf"({LIST_MARKER_PATTERN})")
_FENCE_RUN_RE = re.compile(rf"`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}}")
_BLOCK_LINE_RE = re.compile(
    rf"^(?:{LIST_MARKER_PATTERN}|[ ]*(?:>|{_FENCE_RUN_RE.pattern}))", re.MULTILINE
)
_FENCE_START_RE = re.compile(rf"`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}}")
_TEMPLATE_FENCE_RE = re.compile(
    rf"^(?P<indent>(?:(?>[ ]*(?:>[ ]?|{_LIST_MARKER})))*+[ ]*+)"
    rf"(?P<fence>`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}})(?P<rest>[^\n]*)$",
    re.MULTILINE,
)


@dataclass(frozen=True, slots=True)
class TagDef:
    r"""Define how a BBCode tag maps to Markdown.

    A tag uses exactly one of three modes: role, template, or regex.
    Role mode names a semantic construct (``role``) that the active
    preset renders; only ``raw`` and ``self_closing`` may be set
    alongside it.
    Template mode uses ``{content}``, ``{text}`` and ``{attr}`` placeholders.
    ``{content}`` is the rendered Markdown of the tag's children and may
    appear at most once in a template, because a template that repeats it
    doubles the output at every level of nesting. ``{text}`` is the
    children's text without markup; put it in a link target as
    ``{text|url}``.
    A ``{text}`` or ``{attr}`` value is Markdown-escaped, unless a filter
    names another place: ``{attr|url}`` percent-encodes a URL,
    ``{text|image}`` does the same for an image source, ``{attr|html}``
    escapes for an HTML block, and ``{attr|raw}`` inserts the value as it
    is. A tag whose ``url`` or ``image`` value is a ``javascript:``,
    ``vbscript:`` or ``data:`` URL renders its text without the link.
    A template line that holds only a code fence is lengthened past any run
    of the same character in the content, and in the attribute when the
    attribute sits on another line. An attribute on a fence line becomes
    that fence's info string, with backticks removed for a backtick fence.
    An inline code span around ``{content}`` is lengthened past the
    backtick runs in the content and padded when the content starts or ends
    with a backtick, or with a space at both ends. An attribute is joined
    onto one line wherever a template uses it.
    Templates can also use ``{attr.0}`` (positional value) or ``{attr.KEY}``
    (named pair value) to access structured parts of the attribute string.
    Regex mode uses ``{1}``, ``{2}``, etc. for capture groups, and
    ``{1|url}`` percent-encodes one.

    :param template: Default template string.
    :param template_no_attr: Template used when no attribute is present.
    :param template_with_attr: Template used when an attribute is present.
    :param template_block: Template used when content contains newlines.
    :param template_inline: Template used when the tag appears in inline
        context (not at start of output or preceded by ``\n``) and the
        content contains no newlines. When set, ``content_prefix`` is
        skipped for inline occurrences.
    :param pattern: Regex pattern for regex-mode tags.
    :param replace: Replacement string for regex-mode tags.
    :param sub_pattern: Secondary regex applied within each outer match.
        Must be paired with ``sub_replace``. Runs on the captured content
        before the outer ``replace`` substitution.
    :param sub_replace: Replacement string for the secondary regex.
        Must be paired with ``sub_pattern``.
    :param self_closing: Whether this tag is self-closing.
    :param content_prefix: Prefix applied to each line of ``{content}``
        (e.g. ``"> "`` for blockquotes).
    :param distribute: When ``True``, apply the template to each line of
        multi-line content independently, since every line becomes its own
        paragraph in the output. Takes priority over ``template_block``.
        The template also hugs its content: leading and trailing whitespace
        moves outside it, as one space, because delimiters such as ``**``
        do not open or close next to whitespace.
    :param single_line: When ``True``, join the lines of ``{content}`` with
        single spaces, for markup such as a link's text that cannot span
        paragraphs. Content that holds a block (a fence, a quote or a list
        item) keeps its lines. The lines are joined before ``template_block``
        and ``distribute`` look for a line break, so those do not apply.
    :param raw: When ``True``, the tag's content is not parsed as BBCode.
        When the template puts ``{content}`` on its own lines, as a fence
        does, one newline after the opening tag and one before the
        closing tag are dropped.
        The tokenizer treats everything between the open and close tag as
        literal text. Useful for code blocks (``[code]``, ``[php]``).
    :param role: Semantic construct this tag renders as (e.g.
        ``strikethrough``). The active preset supplies the rendering.
    :raises ValueError: If ``role`` is set together with a rendering field,
        if a template field is set together with a regex field, if a
        template uses ``{content}`` more than once, if a ``distribute``
        definition uses ``{text}`` or a line break in a template, if
        ``content_prefix`` contains a line break, or if a placeholder names
        an unknown filter or filters ``{content}``.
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
    single_line: bool = False
    raw: bool = False
    role: str | None = None

    def __post_init__(self) -> None:
        """Reject a definition that mixes modes, and unbounded templates.

        A definition is in one mode, role, template or regex. The rules
        that stop the output from multiplying at every level of nesting
        are that a second ``{content}`` doubles it, and that a line break
        in a prefix or a per-line template doubles the lines.

        :raises ValueError: If ``role`` is set together with a rendering field,
            if a template field is set together with a regex field, if a
            template uses ``{content}`` more than once, if a ``distribute``
            definition uses ``{text}`` or a line break in a template, if
            ``content_prefix`` contains a line break, or if a placeholder
            names an unknown filter or filters ``{content}``.
        """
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
        if self.content_prefix is not None and "\n" in self.content_prefix:
            msg = (
                f"TagDef content_prefix {self.content_prefix!r} contains a "
                "line break; a prefix must fit on one line"
            )
            raise ValueError(msg)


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
    for line in _template_lines(template):
        if line.fence is not None and any(
            m.group(3) for m in _TEMPLATE_PLACEHOLDER_RE.finditer(line.text)
        ):
            msg = (
                f"TagDef {field} {template!r} filters a placeholder on the "
                f"fence line {line.text!r}, where it becomes the info string; "
                "remove the filter"
            )
            raise ValueError(msg)
    uses = _placeholder_uses(template, "content")
    if uses > 1:
        msg = (
            f"TagDef {field} {template!r} uses {CONTENT_PLACEHOLDER} "
            f"{uses} times; use it once, and {TEXT_PLACEHOLDER} for "
            "the other places"
        )
        raise ValueError(msg)
    if distribute and _placeholder_uses(template, "text"):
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


def _placeholder_uses(template: str, name: str) -> int:
    """Count a template's placeholders for one value, filtered or not."""
    return sum(m.group(1) == name for m in _TEMPLATE_PLACEHOLDER_RE.finditer(template))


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
                f"valid filters are {sorted(valid)}"
            )
            raise ValueError(msg)


ROLE_COMPATIBLE_FIELDS = frozenset({"role", "raw", "self_closing"})


def _role_conflicts(tag_def: TagDef) -> list[str]:
    """List the rendering fields a tag definition sets besides parsing flags.

    :param tag_def: The tag definition to inspect.
    :returns: Sorted names of fields outside ``ROLE_COMPATIBLE_FIELDS``
        whose value differs from the field default.
    """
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
    - Quoted values ("...") are preserved as single tokens, quotes stripped.
    - A token matching ``identifier=value`` (where identifier is
      ``[a-zA-Z0-9_]+``) is a named pair.
    - All other tokens are concatenated (space-joined) as the positional value,
      stored under key ``"0"``.

    Precedence: if a named pair has key ``"0"``, it takes precedence over the
    positional value.

    :param raw: Raw attribute string from ``TagNode.attr``.
    :returns: Dict mapping ``"0"`` to positional value and key names to their values.
    """
    result: dict[str, str] = {}
    positional_parts: list[str] = []

    for token in _tokenize_attrs(raw):
        match = _NAMED_PAIR_RE.match(token)
        if match:
            key = match.group(1)
            value = match.group(2)
            result[key] = value
        else:
            positional_parts.append(token)

    if positional_parts and "0" not in result:
        result["0"] = " ".join(positional_parts)

    return result


def _tokenize_attrs(raw: str) -> list[str]:
    """Split a raw attribute string into tokens respecting quoted values.

    :param raw: Raw attribute string.
    :returns: List of token strings with quotes stripped from quoted values.
    """
    tokens: list[str] = []
    i = 0
    length = len(raw)

    while i < length:
        if raw[i].isspace():
            i += 1
            continue

        if raw[i] == '"':
            end = raw.find('"', i + 1)
            if end == -1:
                tokens.append(raw[i + 1 :])
                break
            tokens.append(raw[i + 1 : end])
            i = end + 1
            continue

        eq_before_quote = _find_eq_in_token(raw, i)
        if eq_before_quote is not None:
            eq_pos = eq_before_quote
            key_part = raw[i:eq_pos]
            is_identifier = _IDENTIFIER_RE.match(key_part)
            has_quote = eq_pos + 1 < length and raw[eq_pos + 1] == '"'
            if is_identifier and has_quote:
                quote_end = raw.find('"', eq_pos + 2)
                if quote_end == -1:
                    tokens.append(key_part + "=" + raw[eq_pos + 2 :])
                    break
                tokens.append(key_part + "=" + raw[eq_pos + 2 : quote_end])
                i = quote_end + 1
                continue

        end = i
        while end < length and not raw[end].isspace():
            end += 1
        tokens.append(raw[i:end])
        i = end

    return tokens


def _find_eq_in_token(raw: str, start: int) -> int | None:
    """Find the position of ``=`` within a non-whitespace token span.

    Scan forward from ``start`` through non-whitespace characters and return
    the index of the first ``=`` found, or ``None`` if the span contains no
    ``=``.

    :param raw: Raw attribute string.
    :param start: Starting index to search from.
    :returns: Position of the ``=`` sign, or ``None`` if not found.
    """
    i = start
    length = len(raw)
    while i < length and not raw[i].isspace():
        if raw[i] == "=":
            return i
        i += 1
    return None


def _fill_groups(tmpl: str, texts: Sequence[str]) -> str:
    """Fill numbered placeholders in one pass, so group text stays as captured.

    Adjacent ``{N|url}`` placeholders make one URL, so their groups are
    encoded together and a scheme split across them is still found.
    """

    def group(m: re.Match[str]) -> str:
        index = int(m.group(1))
        return texts[index - 1] if 1 <= index <= len(texts) else m.group()

    def fill(m: re.Match[str]) -> str:
        if m.group(1) is not None:
            return group(m)
        run = _GROUP_PLACEHOLDER_RE.finditer(m.group())
        return encode_regex_url("".join(group(p) for p in run))

    return _GROUP_FILL_RE.sub(fill, tmpl)


def _build_replacer(tmpl: str) -> Callable[[re.Match[str]], str]:
    """Build a replacement function for regex substitution.

    :param tmpl: Template string with ``{1}``, ``{2}``, etc. placeholders.
    :returns: A function suitable for ``re.sub``.
    """

    def replacer(m: re.Match[str]) -> str:
        return _fill_groups(tmpl, [m.group(i) or "" for i in range(1, m.re.groups + 1)])

    return replacer


def _build_sub_replacer(
    outer_tmpl: str,
    sub_compiled: re.Pattern[str],
    sub_replacer: Callable[[re.Match[str]], str],
) -> Callable[[re.Match[str]], str]:
    """Build a replacement function that applies a secondary regex within each match.

    For each outer match, the secondary regex is applied to each captured
    group before substitution into the outer template.

    :param outer_tmpl: Outer template string with ``{1}``, ``{2}``, etc.
    :param sub_compiled: Compiled secondary regex pattern.
    :param sub_replacer: Replacement function for the secondary regex.
    :returns: A function suitable for ``re.sub``.
    """

    def replacer(m: re.Match[str]) -> str:
        transformed = [
            "" if m.group(i) is None else sub_compiled.sub(sub_replacer, m.group(i))
            for i in range(1, m.re.groups + 1)
        ]
        return _fill_groups(outer_tmpl, transformed)

    return replacer


def apply_regex_tags(text: str, tags: dict[str, TagDef]) -> str:
    """Apply all regex-mode tag substitutions to raw text.

    Regex tags are pre-processing passes that run on the raw BBCode text
    before AST parsing. Only tags with ``pattern`` and ``replace`` set
    are processed. Tags without regex fields are skipped.

    :param text: The raw BBCode source text.
    :param tags: Tag definitions (only regex-mode tags are applied).
    :returns: The text after all regex substitutions.
    """
    for tag_def in tags.values():
        if tag_def.pattern is None or tag_def.replace is None:
            continue

        compiled = re.compile(tag_def.pattern, _REGEX_FLAGS)

        if tag_def.sub_pattern is not None and tag_def.sub_replace is not None:
            sub_compiled = re.compile(tag_def.sub_pattern, _REGEX_FLAGS)
            sub_replacer = _build_replacer(tag_def.sub_replace)
            text = compiled.sub(
                _build_sub_replacer(tag_def.replace, sub_compiled, sub_replacer),
                text,
            )
        else:
            text = compiled.sub(_build_replacer(tag_def.replace), text)

    return text


def transform(
    nodes: tuple[Node, ...],
    tags: dict[str, TagDef],
    unknown_tags: UnknownTagStrategy = "passthrough",
    *,
    max_output: int | None = None,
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
    :returns: The rendered Markdown text.
    """
    budget = _OutputBudget(max_output)
    stack = [_Frame(iter(nodes), [], [], None, previous="")]
    while True:
        frame = stack[-1]
        node = next(frame.children, None)
        if node is None:
            stack.pop()
            content = "".join(frame.parts)
            if frame.tag is None:
                return content
            text = "".join(frame.text_parts)
            budget.used -= len(content)
            result = _render_tag(
                frame.tag,
                content,
                text,
                tags,
                budget,
                previous=frame.previous,
            )
            if result is None:
                rendered = _handle_unknown(frame.tag, content, unknown_tags)
                text = _handle_unknown(frame.tag, text, unknown_tags)
            else:
                rendered, text = result
            parent = stack[-1]
            if "\n" in rendered:
                budget.check(_placed_size_bound(parent.parts, rendered))
                rendered = _place_block(parent.parts, rendered)
            budget.add(len(rendered))
            if rendered:
                parent.parts.append(rendered)
            if text:
                parent.text_parts.append(text)
        elif isinstance(node, TextNode):
            if node.text:
                budget.add(len(node.text))
                frame.parts.append(node.text)
                frame.text_parts.append(node.text)
        else:
            previous = _last_char(frame.parts)
            stack.append(_Frame(iter(node.children), [], [], node, previous=previous))


class _OutputBudget:
    """Count the Markdown characters on ``transform``'s stack, and stop at a limit.

    Text parts are not counted: the finished subtrees on the stack are
    disjoint, so their text is at most the input's, and a hidden child's
    text is its Markdown, which is counted. ``limit`` is ``None`` for no
    limit.
    """

    __slots__ = ("limit", "used")

    def __init__(self, limit: int | None) -> None:
        self.limit = limit
        self.used = 0

    def check(self, extra: int) -> None:
        """Raise before a string of ``extra`` characters would pass the limit.

        :param extra: Length bound of the string about to be built.
        :raises OutputTooLargeError: If ``used`` plus ``extra`` passes the
            limit.
        """
        if self.limit is not None and self.used + extra > self.limit:
            raise OutputTooLargeError(self.limit)

    def add(self, size: int) -> None:
        """Count ``size`` more characters, after ``check`` accepts them."""
        self.check(size)
        self.used += size


@dataclass(frozen=True, slots=True)
class _Frame:
    """Hold one level of the explicit stack that ``transform`` walks.

    The stack replaces recursion, so input nested thousands of levels
    deep does not exhaust Python's recursion limit.

    :param children: Iterator over the nodes still to render at this level.
    :param parts: Non-empty rendered output of the nodes already visited.
    :param text_parts: Non-empty text of the nodes already visited, without
        markup.
    :param tag: The tag whose children this level renders, or ``None``
        for the top level.
    :param previous: The last character rendered before ``tag``, or ``""``
        when ``tag`` comes first.
    """

    children: Iterator[Node]
    parts: list[str]
    text_parts: list[str]
    tag: TagNode | None
    previous: str


def _current_line(parts: list[str]) -> str:
    """Return the text rendered since the last line break, in linear time."""
    tails: list[str] = []
    for part in reversed(parts):
        _, newline, tail = part.rpartition("\n")
        tails.append(tail)
        if newline:
            break
    return "".join(reversed(tails))


def _placed_size_bound(parts: list[str], rendered: str) -> int:
    """Bound ``_place_block``'s result: each line gains the current line's width."""
    width = _TAB_WIDTH * len(_current_line(parts))
    return len(rendered) + (rendered.count("\n") + 1) * (width + 1)


def _place_block(parts: list[str], rendered: str) -> str:
    """Keep a block's lines inside the list item that holds it.

    A block that opens a list item, or an indented continuation line, has
    its later lines indented to match. A code fence that follows text on
    its line starts a new line, indented the same way.
    """
    if "\n" not in rendered:
        return rendered
    line = _current_line(parts)
    if not line:
        return rendered
    item = _LIST_ITEM_START_RE.match(line)
    after_marker = line[item.end() :] if item else line
    if not after_marker.strip():
        indent = " " * len(line.expandtabs(_TAB_WIDTH))
        first, *rest = rendered.split("\n")
        return "\n".join([first, *(indent + text if text else text for text in rest)])
    if not _FENCE_START_RE.match(rendered):
        return rendered
    lead = item.group(1) if item else line[: len(line) - len(line.lstrip(" "))]
    indent = " " * len(lead.expandtabs(_TAB_WIDTH))
    lines = (indent + text if text else text for text in rendered.split("\n"))
    return "\n" + "\n".join(lines)


def _last_char(parts: list[str]) -> str:
    """Return the last character of the rendered parts, or ``""``.

    :param parts: Non-empty rendered output so far.
    :returns: The last character of the last part.
    """
    return parts[-1][-1] if parts else ""


def _render_tag(
    node: TagNode,
    content: str,
    text: str,
    tags: dict[str, TagDef],
    budget: _OutputBudget,
    *,
    previous: str = "",
) -> tuple[str, str] | None:
    """Render a tag, keeping a distributed template's edge whitespace outside it.

    :param node: The tag node to render.
    :param content: The rendered Markdown of the node's children.
    :param text: The text of the node's children, without markup.
    :param tags: Tag definitions.
    :param budget: Checked against an upper bound of each string before it
        is built.
    :param previous: The last character rendered before the tag, or ``""``.
        The tag is inline unless this is empty or a line break, and a space
        moved out of the content is dropped after whitespace.
    :returns: The rendered Markdown and the text that the tag adds to its
        parent's ``{text}``, or ``None`` when the tag is unknown.
    """
    tag_def = tags.get(node.name)
    is_inline = previous not in ("", "\n")
    if (
        tag_def is None
        or not tag_def.distribute
        or tag_def.raw
        or tag_def.content_prefix is not None
        or not content.strip()
    ):
        return _render_template(node, content, text, tags, budget, is_inline=is_inline)
    lead, stripped, trail = _split_edges(content)
    if not previous.strip():
        lead = ""
    rendered = _render_template(node, stripped, text, tags, budget, is_inline=is_inline)
    if rendered is None:
        return None
    markdown, parent_text = rendered
    budget.check(len(markdown) + len(lead) + len(trail))
    return lead + markdown + trail, parent_text


def _render_template(
    node: TagNode,
    content: str,
    text: str,
    tags: dict[str, TagDef],
    budget: _OutputBudget,
    *,
    is_inline: bool,
) -> tuple[str, str] | None:
    """Render a single tag node into Markdown and into its parent's text.

    :param node: The tag node to render.
    :param content: The rendered Markdown of the node's children.
    :param text: The text of the node's children, without markup.
    :param tags: Tag definitions.
    :param budget: Checked against an upper bound of each string before it
        is built.
    :param is_inline: Whether the tag appears in inline context.
    :returns: The rendered Markdown and the text that the tag adds to its
        parent's ``{text}``, or ``None`` when no template applies and the
        tag is unknown.
    """
    tag_def = tags.get(node.name)
    if tag_def is None:
        return None
    content = _join_lines(tag_def, content)
    chosen = _choose_template(tag_def, node.attr, content, is_inline=is_inline)
    if chosen is None:
        return None
    template, mode = chosen
    if _links_unsafely(template, text, node.attr):
        return _without_link(template, content, text, budget, is_inline=is_inline)
    if mode == "distribute":
        return _render_distributed(template, content, text, node.attr, budget)
    if mode == "inline":
        lengthened = _lengthen_delimiters(template, content, node.attr, text)
        budget.check(_size_bound(lengthened, len(content), text, node.attr))
        return _with_text(
            template, _substitute(lengthened, content, text, node.attr), text
        )

    if tag_def.raw and "\n{content}\n" in template:
        content = _FRAMING_NEWLINE_RE.sub("", content)

    if tag_def.content_prefix is not None:
        lines = content.count("\n") + 1
        budget.check(len(content) + lines * len(tag_def.content_prefix))
        content = _apply_prefix(content.strip("\n"), tag_def.content_prefix)

    lengthened = _lengthen_delimiters(template, content, node.attr, text)
    separator = (
        _BLOCK_SEPARATOR if tag_def.content_prefix is not None and not is_inline else ""
    )
    budget.check(
        _size_bound(lengthened, len(content), text, node.attr) + len(separator)
    )
    rendered = _substitute(lengthened, content, text, node.attr) + separator
    return _with_text(template, rendered, text)


_RenderMode = Literal["inline", "distribute", "block"]


def _choose_template(
    tag_def: TagDef, attr: str | None, content: str, *, is_inline: bool
) -> tuple[str, _RenderMode] | None:
    """Pick the template that renders a tag, and how, or ``None`` if none applies."""
    if is_inline and "\n" not in content and tag_def.template_inline is not None:
        return tag_def.template_inline, "inline"
    selected = _select_template(tag_def, attr, content)
    if selected is None:
        return None
    if tag_def.distribute and "\n" in content:
        base = (
            tag_def.template_with_attr or tag_def.template
            if attr is not None
            else tag_def.template_no_attr or tag_def.template
        )
        if base is not None:
            return base, "distribute"
    return selected, "block"


def _render_distributed(
    base: str, content: str, text: str, attr: str | None, budget: _OutputBudget
) -> tuple[str, str]:
    """Apply a ``distribute`` template to each line, after checking the bound."""
    lines = content.count("\n") + 1
    delimiters = base.count("`") + base.count("~")
    budget.check(
        len(content)
        + lines * _size_bound(base, 0, "", attr)
        + delimiters * (len(content) + lines)
    )
    if _LIST_ITEM_RE.search(content):
        rendered = _distribute_across_lines(base, content, attr)
    else:
        rendered = _distribute_across_paragraphs(base, content, attr)
    return _with_text(base, rendered, text)


def _join_lines(tag_def: TagDef, content: str) -> str:
    """Join the lines of a ``single_line`` tag's content, unless it holds a block."""
    if not tag_def.single_line or _BLOCK_LINE_RE.search(content):
        return content
    return _single_line(content)


def _lengthen_fences(template: str, content: str, attr: str | None) -> str:
    """Lengthen the template's code fences past any run of their character."""
    scanned = content
    if attr is not None and any(
        "{attr" in line and not _TEMPLATE_FENCE_RE.match(line)
        for line in template.split("\n")
    ):
        scanned = f"{content}\n{attr}"
    longest = {"`": 0, "~": 0}
    for run in _FENCE_RUN_RE.findall(scanned):
        longest[run[0]] = max(longest[run[0]], len(run))

    def lengthen(m: re.Match[str]) -> str:
        fence = m.group("fence")
        rest = m.group("rest")
        if "{content}" in rest or (fence[0] == "`" and "`" in rest):
            return m.group()
        if not longest[fence[0]]:
            return m.group()
        length = max(len(fence), longest[fence[0]] + 1)
        return f"{m.group('indent')}{fence[0] * length}{rest}"

    return _TEMPLATE_FENCE_RE.sub(lengthen, template)


def _lengthen_code_spans(template: str, content: str) -> str:
    """Lengthen the template's code spans past any backtick run in the content."""
    runs = _BACKTICK_RUN_RE.findall(content)
    spaced = content.startswith(" ") and content.endswith(" ") and content.strip(" ")
    padded = content.startswith("`") or content.endswith("`") or bool(spaced)
    if not runs and not padded:
        return template
    longest = max((len(run) for run in runs), default=0)
    pad = " " if padded else ""

    def lengthen(m: re.Match[str]) -> str:
        delimiter = "`" * max(len(m.group(1)), longest + 1 if runs else 0)
        return f"{delimiter}{pad}{{content}}{pad}{delimiter}"

    return _CODE_SPAN_RE.sub(lengthen, template)


def _size_bound(template: str, content_size: int, text: str, attr: str | None) -> int:
    """Bound a substitution's length, so the limit is checked before it is built."""
    values = _PlaceholderValues.read(template, text, attr)

    def size(m: re.Match[str], line: _TemplateLine) -> int:
        if m.group(1) == "content":
            return content_size
        value = values.of(m)
        if line.fence is not None:
            return len(value) + 1
        return encoded_length(value, line.filter_of(m))

    return len(template) + sum(
        size(m, line)
        for line in _template_lines(template)
        for m in _TEMPLATE_PLACEHOLDER_RE.finditer(line.text)
    )


def _with_text(template: str, rendered: str, text: str) -> tuple[str, str]:
    """Pass up the children's text, or the Markdown when the template hides them."""
    if _placeholder_uses(template, "content") or _placeholder_uses(template, "text"):
        return rendered, text
    return rendered, rendered


def _split_edges(content: str) -> tuple[str, str, str]:
    """Split content that has text into its edge spaces and the text.

    CommonMark does not open emphasis before whitespace or close it after
    whitespace, so ``** x **`` is not bold. Each edge comes back as one
    space, since a run of four could make an indented code block. Spaces
    after an odd run of backslashes stay in the text, because a backslash
    would otherwise escape the closing delimiter. An edge that borders a
    line break is left as it is.
    """
    body = content.lstrip(_EDGE_WHITESPACE)
    lead = " " if body != content else ""
    if body.startswith("\n"):
        body, lead = content, ""
    text = body.rstrip(_EDGE_WHITESPACE)
    trail = " " if text != body else ""
    if text.endswith("\n"):
        text, trail = body, ""
    if (len(text) - len(text.rstrip("\\"))) % 2:
        return lead, body, ""
    return lead, text, trail


def _hug_line(template: str, line: str, attr: str | None) -> str:
    """Apply a template to one line without the line's edge spaces.

    The spaces would sit at the start or end of a line, where they change
    nothing, so only the text is marked up. A line with no text is kept.
    """
    text = _split_edges(line)[1] if line.strip() else line
    lengthened = _lengthen_delimiters(template, text, attr)
    return _substitute(lengthened, text, "", attr)


def _distribute_across_lines(
    template: str,
    content: str,
    attr: str | None,
) -> str:
    """Distribute a template across individual lines, respecting list markers.

    For lines that start with a list marker (``- `` or ``1. ``), the template
    wraps only the text after the marker so the marker remains at the start of
    the line and Markdown recognises the list item.

    :param template: The template string with ``{content}`` placeholder.
    :param content: The raw content potentially containing list items.
    :param attr: The tag attribute value (may be ``None``).
    :returns: Content with the template distributed across each line.
    """
    lines = content.split("\n")
    result: list[str] = []
    list_marker_re = re.compile(r"^(- |\d+\. )")
    for line in lines:
        if not line:
            result.append("")
            continue
        m = list_marker_re.match(line)
        if m:
            marker = m.group(1)
            result.append(marker + _hug_line(template, line[m.end() :], attr))
        else:
            result.append(_hug_line(template, line, attr))
    return "\n".join(result)


def _distribute_across_paragraphs(
    template: str,
    content: str,
    attr: str | None,
) -> str:
    """Apply a template to every line of content, keeping block boundaries.

    ``normalize_block_spacing`` turns every line break into a paragraph
    break, and inline markup such as ``**…**`` or ``>!…!<`` cannot span
    paragraphs, so each line is wrapped on its own. Runs of blank lines
    become a single blank line, and leading or trailing ones are dropped.

    :param template: The template string with ``{content}`` placeholder.
    :param content: The rendered content of the tag.
    :param attr: The tag attribute value (may be ``None``).
    :returns: Content with the template applied to each line.
    """
    blocks = [block for block in re.split(r"\n\n+", content) if block]
    return "\n\n".join(
        "\n".join(_hug_line(template, line, attr) for line in block.split("\n") if line)
        for block in blocks
    )


def _select_template(
    tag_def: TagDef,
    attr: str | None,
    content: str,
) -> str | None:
    """Select the appropriate template for a tag.

    Selection priority:

    1. If attr is present: ``template_with_attr``, falling back to ``template``.
    2. If attr is absent: ``template_no_attr``, falling back to ``template``.
    3. If content contains newlines and ``template_block`` is set, it overrides
       the result of steps 1--2.

    Returns ``None`` when no template applies (the tag is treated as unknown).

    :param tag_def: The tag definition.
    :param attr: The attribute value (or ``None``).
    :param content: The transformed content string.
    :returns: The selected template string, or ``None`` if no template applies.
    """
    if attr is not None:
        selected = tag_def.template_with_attr or tag_def.template
    else:
        selected = tag_def.template_no_attr or tag_def.template

    if "\n" in content and tag_def.template_block is not None:
        selected = tag_def.template_block

    return selected


def _apply_prefix(content: str, prefix: str) -> str:
    """Apply a prefix to each line of content.

    :param content: The content string.
    :param prefix: The prefix to apply to each line.
    :returns: The prefixed content.
    """
    lines = content.split("\n")
    if lines and lines[-1] == "":
        return "\n".join(prefix + line for line in lines[:-1]) + "\n"
    return "\n".join(prefix + line for line in lines)


def _lengthen_delimiters(
    template: str, content: str, attr: str | None, text: str = ""
) -> str:
    """Lengthen fences and code spans past every value, before filling and bounding.

    A template with no backtick or tilde has none, and its content is not
    scanned: each level of nesting would otherwise scan all of it again.
    """
    if "`" not in template and "~" not in template:
        return template
    has_text = _placeholder_uses(template, "text")
    scanned = f"{content}\n{_single_line(text)}" if has_text else content
    return _lengthen_code_spans(_lengthen_fences(template, scanned, attr), content)


def _substitute(template: str, content: str, text: str, attr: str | None) -> str:
    """Substitute placeholders in a template string in one pass.

    A single pass keeps a placeholder that appears inside the content,
    the text or the attribute from being substituted again.

    :param template: The template with ``{content}``, ``{text}``,
        ``{attr}`` and ``{attr.KEY}`` placeholders, each but ``{content}``
        with an optional filter.
    :param content: The transformed content string.
    :param text: The content's text without markup.
    :param attr: The raw attribute string (or ``None``).
    :returns: The template with placeholders replaced.
    """
    values = _PlaceholderValues.read(template, text, attr)

    def fill(m: re.Match[str], line: _TemplateLine) -> str:
        if m.group(1) == "content":
            return content
        value = values.of(m)
        if line.fence is not None:
            return _info_string(value, line.fence)
        line_start = _starts_line(line.text, m.start())
        return encode(value, line.filter_of(m), line_start=line_start)

    return "\n".join(
        _TEMPLATE_PLACEHOLDER_RE.sub(lambda m, line=line: fill(m, line), line.text)
        for line in _template_lines(template)
    )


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
        if opener is None and m and (fence[0] == "~" or "`" not in rest):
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
class _PlaceholderValues:
    """Hold a tag's placeholder values, with its attribute parsed once.

    :param text: The children's text.
    :param attr: The raw attribute, or ``""`` when there is none.
    :param parsed: The attribute's key-value pairs.
    """

    text: str
    attr: str
    parsed: dict[str, str]

    @classmethod
    def read(cls, template: str, text: str, attr: str | None) -> _PlaceholderValues:
        """Read the values, parsing the attribute only if the template has keys."""
        keyed = any(m.group(2) for m in _TEMPLATE_PLACEHOLDER_RE.finditer(template))
        parsed = parse_attrs(attr) if keyed and attr is not None else {}
        return cls(text, attr if attr is not None else "", parsed)

    def of(self, m: re.Match[str]) -> str:
        """Return the one-line value of a ``{text}`` or ``{attr…}`` placeholder."""
        if m.group(1) == "text":
            return _single_line(self.text)
        if m.group(2) is None:
            return _single_line(self.attr)
        return _single_line(self.parsed.get(m.group(2), ""))


def _without_link(
    template: str, content: str, text: str, budget: _OutputBudget, *, is_inline: bool
) -> tuple[str, str]:
    """Render a tag whose link is unsafe as what the link showed, without the link.

    A template that shows ``{content}`` gives it unchanged. One that shows
    ``{text}``, such as an image, gives the text, Markdown-escaped. One that
    shows neither hid the children, so it gives nothing.
    """
    if _placeholder_uses(template, "content"):
        return content, text
    if not _placeholder_uses(template, "text"):
        return "", ""
    value = _single_line(text)
    budget.check(encoded_length(value, None))
    return escape_markdown(value, line_start=not is_inline), text


def _starts_line(line: str, position: int) -> bool:
    """Tell whether only whitespace, placeholders or container markers precede a value.

    A block quote or list marker starts a new block, so block syntax after
    one is live, as at the start of a line.
    """
    prefix = _TEMPLATE_PLACEHOLDER_RE.sub("", line[:position])
    return not _CONTAINER_MARKERS_RE.sub("", prefix).strip()


def _links_unsafely(template: str, text: str, attr: str | None) -> bool:
    """Tell whether a URL that starts with ``url`` or ``image`` values is unsafe.

    Adjacent filtered placeholders make one URL, so their values are
    checked together. A run after other template text, as in
    ``mailto:{attr|url}``, has a fixed scheme and is not checked.
    """
    values = _PlaceholderValues.read(template, text, attr)
    runs: list[list[re.Match[str]]] = []
    for m in _TEMPLATE_PLACEHOLDER_RE.finditer(template):
        if m.group(3) not in URL_FILTERS:
            continue
        if runs and runs[-1][-1].end() == m.start():
            runs[-1].append(m)
        elif m.start() == 0 or template[m.start() - 1] in _URL_OPENERS:
            runs.append([m])
    return any(
        is_unsafe_url(
            "".join(values.of(m) for m in run),
            image=all(m.group(3) == "image" for m in run),
        )
        for run in runs
    )


def _single_line(value: str) -> str:
    """Join the lines of a value with single spaces, in time linear in its length."""
    if "\n" not in value and "\r" not in value:
        return value
    parts = (part.strip() for part in _LINE_BREAKS_RE.split(value))
    return " ".join(part for part in parts if part)


def _info_string(value: str, fence: str) -> str:
    """Return a one-line value as the info string of a fence made of ``fence``."""
    info = (value.replace("`", "") if fence == "`" else value).strip()
    return f" {info}" if info.startswith(fence) else info


def _handle_unknown(
    node: TagNode, content: str, unknown_tags: UnknownTagStrategy
) -> str:
    """Handle a tag that has no matching definition.

    :param node: The unknown tag node.
    :param content: The transformed content of the tag's children.
    :param unknown_tags: Strategy: ``passthrough``, ``strip``, or ``error``.
    :returns: The rendered string for the unknown tag.
    :raises UnknownTagError: If ``unknown_tags`` is ``error``.
    """
    if unknown_tags == "strip":
        return content

    if unknown_tags == "error":
        raise UnknownTagError(node.name, node.position)

    if node.self_closing:
        if node.attr is not None:
            return f"[{node.name}={node.attr}]"
        return f"[{node.name}]"

    if node.attr is not None:
        return f"[{node.name}={node.attr}]{content}[/{node.name}]"

    return f"[{node.name}]{content}[/{node.name}]"
