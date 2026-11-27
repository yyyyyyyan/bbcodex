"""Transform BBCode AST nodes into Markdown text."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from typing import Literal, TYPE_CHECKING

from bbcodex.ast import Node, TagNode, TextNode
from bbcodex.exceptions import UnknownTagError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

UnknownTagStrategy = Literal["passthrough", "strip", "error"]

_NAMED_PAIR_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_]*)=(.*)", re.DOTALL)
_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_TEMPLATE_PLACEHOLDER_RE = re.compile(r"\{(content|attr(?:\.([^}]+))?)\}")
_GROUP_PLACEHOLDER_RE = re.compile(r"\{([1-9][0-9]*)\}")
_LIST_ITEM_RE = re.compile(r"^(?:- |\d+\. )", re.MULTILINE)
_FRAMING_NEWLINE_RE = re.compile(r"\A\r?\n|\r?\n\Z")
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
_FENCE_START_RE = re.compile(rf"`{{{MIN_FENCE_LENGTH},}}|~{{{MIN_FENCE_LENGTH},}}")
_TEMPLATE_FENCE_RE = re.compile(
    rf"^(?P<indent>(?:[ ]*(?:>[ ]?|{_LIST_MARKER}))*[ ]*)"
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
    Template mode uses ``{content}`` and ``{attr}`` placeholders.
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
    Regex mode uses ``{1}``, ``{2}``, etc. for capture groups.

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
    :param raw: When ``True``, the tag's content is not parsed as BBCode.
        When the template puts ``{content}`` on its own lines, as a fence
        does, one newline after the opening tag and one before the
        closing tag are dropped.
        The tokenizer treats everything between the open and close tag as
        literal text. Useful for code blocks (``[code]``, ``[php]``).
    :param role: Semantic construct this tag renders as (e.g.
        ``strikethrough``). The active preset supplies the rendering.
    :raises ValueError: If ``role`` is set together with a rendering field.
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
    raw: bool = False
    role: str | None = None

    def __post_init__(self) -> None:
        """Reject rendering fields on a role-mode definition.

        :raises ValueError: If ``role`` is set together with a rendering field.
        """
        if self.role is None:
            return
        conflicting = _role_conflicts(self)
        if conflicting:
            msg = (
                f"TagDef with role {self.role!r} also sets {conflicting}; "
                f"the preset renders the role, so remove {conflicting} "
                "or remove 'role'"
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
    """Fill numbered placeholders in one pass, so group text stays as captured."""

    def fill(m: re.Match[str]) -> str:
        index = int(m.group(1))
        return texts[index - 1] if 1 <= index <= len(texts) else m.group()

    return _GROUP_PLACEHOLDER_RE.sub(fill, tmpl)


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

        compiled = re.compile(tag_def.pattern, re.DOTALL)

        if tag_def.sub_pattern is not None and tag_def.sub_replace is not None:
            sub_compiled = re.compile(tag_def.sub_pattern, re.DOTALL)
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
) -> str:
    """Transform an AST into Markdown text.

    Walk the AST and apply template-mode tag definitions. Regex-mode
    tags are ignored (they should be applied before parsing via
    ``apply_regex_tags``).

    :param nodes: The AST nodes to transform.
    :param tags: Tag definitions (only template-mode tags are applied).
    :param unknown_tags: How to handle unknown tags:
        ``passthrough``, ``strip``, or ``error``.
    :returns: The rendered Markdown text.
    """
    stack = [_Frame(iter(nodes), [], None, is_inline=False)]
    while True:
        frame = stack[-1]
        node = next(frame.children, None)
        if node is None:
            stack.pop()
            content = "".join(frame.parts)
            if frame.tag is None:
                return content
            rendered = _render_tag(
                frame.tag, content, tags, unknown_tags, is_inline=frame.is_inline
            )
            if rendered:
                if "\n" in rendered:
                    rendered = _place_block(stack[-1].parts, rendered)
                stack[-1].parts.append(rendered)
        elif isinstance(node, TextNode):
            if node.text:
                frame.parts.append(node.text)
        else:
            is_inline = _last_char(frame.parts) not in ("", "\n")
            stack.append(_Frame(iter(node.children), [], node, is_inline=is_inline))


@dataclass(frozen=True, slots=True)
class _Frame:
    """Hold one level of the explicit stack that ``transform`` walks.

    The stack replaces recursion, so input nested thousands of levels
    deep does not exhaust Python's recursion limit.

    :param children: Iterator over the nodes still to render at this level.
    :param parts: Non-empty rendered output of the nodes already visited.
    :param tag: The tag whose children this level renders, or ``None``
        for the top level.
    :param is_inline: Whether ``tag`` appears in inline context.
    """

    children: Iterator[Node]
    parts: list[str]
    tag: TagNode | None
    is_inline: bool


def _current_line(parts: list[str]) -> str:
    """Return the text rendered since the last line break, in linear time."""
    tails: list[str] = []
    for part in reversed(parts):
        _, newline, tail = part.rpartition("\n")
        tails.append(tail)
        if newline:
            break
    return "".join(reversed(tails))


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
        indent = " " * len(line.expandtabs(4))
        first, *rest = rendered.split("\n")
        return "\n".join([first, *(indent + text if text else text for text in rest)])
    if not _FENCE_START_RE.match(rendered):
        return rendered
    lead = item.group(1) if item else line[: len(line) - len(line.lstrip(" "))]
    indent = " " * len(lead.expandtabs(4))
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
    tags: dict[str, TagDef],
    unknown_tags: UnknownTagStrategy,
    *,
    is_inline: bool = False,
) -> str:
    """Render a single tag node into Markdown from its rendered content.

    :param node: The tag node to render.
    :param content: The rendered Markdown of the node's children.
    :param tags: Tag definitions.
    :param unknown_tags: How to handle unknown tags.
    :param is_inline: Whether the tag appears in inline context.
    :returns: The rendered Markdown text for this tag.
    """
    tag_def = tags.get(node.name)

    if tag_def is not None:
        if is_inline and "\n" not in content and tag_def.template_inline is not None:
            return _substitute(tag_def.template_inline, content, node.attr)

        selected = _select_template(tag_def, node.attr, content)

        if selected is None:
            return _handle_unknown(node, content, unknown_tags)

        if tag_def.distribute and "\n" in content:
            base = (
                tag_def.template_with_attr or tag_def.template
                if node.attr is not None
                else tag_def.template_no_attr or tag_def.template
            )
            if base is not None:
                if _LIST_ITEM_RE.search(content):
                    return _distribute_across_lines(base, content, node.attr)
                return _distribute_across_paragraphs(base, content, node.attr)

        if tag_def.raw and "\n{content}\n" in selected:
            content = _FRAMING_NEWLINE_RE.sub("", content)

        if tag_def.content_prefix is not None:
            content = _apply_prefix(content.strip("\n"), tag_def.content_prefix)

        rendered = _substitute(selected, content, node.attr)
        if tag_def.content_prefix is not None and not is_inline:
            rendered += "\n\n"
        return rendered

    return _handle_unknown(node, content, unknown_tags)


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
            rest = line[m.end() :]
            result.append(marker + _substitute(template, rest, attr))
        else:
            result.append(_substitute(template, line, attr))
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
        "\n".join(
            _substitute(template, line, attr) for line in block.split("\n") if line
        )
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


def _substitute(template: str, content: str, attr: str | None) -> str:
    """Substitute placeholders in a template string in one pass.

    A single pass keeps ``{content}`` or ``{attr}`` that appear inside the
    content or the attribute from being substituted again.

    :param template: The template with ``{content}``, ``{attr}``,
        and ``{attr.KEY}`` placeholders.
    :param content: The transformed content string.
    :param attr: The raw attribute string (or ``None``).
    :returns: The template with placeholders replaced.
    """
    template = _lengthen_code_spans(_lengthen_fences(template, content, attr), content)
    parsed: dict[str, str] | None = None

    def fill(m: re.Match[str], fence: str | None = None) -> str:
        nonlocal parsed
        if m.group(1) == "content":
            return content
        if m.group(2) is None:
            value = attr if attr is not None else ""
        else:
            if parsed is None:
                parsed = parse_attrs(attr) if attr is not None else {}
            value = parsed.get(m.group(2), "")
        value = _single_line(value)
        return value if fence is None else _info_string(value, fence)

    if "{attr" not in template or not _TEMPLATE_FENCE_RE.search(template):
        return _TEMPLATE_PLACEHOLDER_RE.sub(fill, template)

    lines: list[str] = []
    for line in template.split("\n"):
        opener = _TEMPLATE_FENCE_RE.match(line)
        fence = opener.group("fence")[0] if opener else None
        lines.append(_TEMPLATE_PLACEHOLDER_RE.sub(lambda m, f=fence: fill(m, f), line))
    return "\n".join(lines)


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
