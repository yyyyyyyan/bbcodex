"""Validate and fix BBCode text."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TYPE_CHECKING

from bbcodex.ast import Node, TextNode
from bbcodex.emit import emit_bbcode
from bbcodex.parser import ParagraphEnds, parse, RecoveryInfo, Repair

if TYPE_CHECKING:
    from collections.abc import Mapping

    from bbcodex.parser import ItemRule
    from bbcodex.transform import TagDef


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """Describe a validation issue found in BBCode text.

    :param tag: The tag name involved in the issue.
    :param message: A human-readable description of the issue.
    :param position: Character offset in the source text.
    """

    tag: str
    message: str
    position: int


def validate(
    text: str,
    tags: dict[str, TagDef],
    self_closing_tags: set[str] | None = None,
    unknown_tags: Literal["passthrough", "error"] = "passthrough",
    raw_tags: set[str] | None = None,
    known_tags: set[str] | None = None,
    paragraph_tags: set[str] | None = None,
    items: Mapping[str, ItemRule] | None = None,
) -> list[ValidationIssue]:
    """Validate BBCode text and return a list of issues.

    Phase 1 parses the text with recovery to detect structural issues
    (unclosed tags, mismatched nesting, orphan closing tags). Phase 2
    optionally checks for unknown tags when ``unknown_tags`` is ``"error"``.

    :param text: The BBCode source text.
    :param tags: Known tag definitions (keys are tag names).
    :param self_closing_tags: Tag names that are self-closing.
    :param unknown_tags: How to handle unknown tags: ``"passthrough"`` or ``"error"``.
    :param raw_tags: Tag names whose content should not be parsed as BBCode.
    :param known_tags: Tag names that structure the text. Any other tag is
        text, as written, and is not reported. ``None`` means that every
        tag structures the text.
    :param paragraph_tags: Tag names that cannot span paragraphs. One
        left unclosed ends at the first blank line in its content.
    :param items: The tags that need no closing tag, and how each one ends.
    :returns: A list of validation issues sorted by position.
    """
    issues: list[ValidationIssue] = []

    def _collect(info: RecoveryInfo) -> None:
        issues.append(ValidationIssue(info.tag, info.message, info.position))

    ast = parse(
        text,
        self_closing_tags=self_closing_tags,
        on_recovery=_collect,
        repair=Repair.REOPEN,
        known_tags=known_tags,
        paragraphs=ParagraphEnds(frozenset(paragraph_tags or ())),
        raw_tags=raw_tags,
        items=items,
    )

    if unknown_tags == "error":
        _check_unknown_tags(ast, tags, issues)

    issues.sort(key=lambda issue: issue.position)
    return issues


def fix(
    text: str,
    self_closing_tags: set[str] | None = None,
    raw_tags: set[str] | None = None,
    known_tags: set[str] | None = None,
    paragraph_tags: set[str] | None = None,
    items: Mapping[str, ItemRule] | None = None,
) -> str:
    """Fix structural issues in BBCode text.

    Parse the text with error recovery and re-emit a corrected version.
    Unclosed tags are closed, a tag in ``paragraph_tags`` at the first
    blank line in its content. A misnested tag is closed where its
    enclosing tag ends and opened again after it, so ``[b][i]x[/b]y[/i]``
    becomes ``[b][i]x[/i][/b][i]y[/i]``, and an opened-again tag that gets
    no content is left out. The characters added this way are capped at
    the length of the text. An orphan closing tag, one that matches no
    tag that is open at that point, is preserved as literal text, so it
    round-trips faithfully: ``[b]x[/b][/b]`` keeps its second ``[/b]``.
    Closing tags go before the whitespace that ends the text.
    Unclosed tags past the nesting cap are closed too, so fixing the
    output again changes nothing.

    .. note::

        The emitter canonicalizes attribute syntax to ``=`` form, so
        space-separated attributes (e.g. ``[img width="100"]``) will be
        rewritten as ``[img=width="100"]``.

    :param text: The BBCode source text.
    :param self_closing_tags: Tag names that are self-closing.
    :param raw_tags: Tag names whose content should not be parsed as BBCode.
    :param known_tags: Tag names that structure the text. Any other tag is
        text, as written, and is left alone. ``None`` means that every tag
        structures the text.
    :param paragraph_tags: Tag names that cannot span paragraphs. One
        left unclosed ends at the first blank line in its content.
    :param items: The tags that need no closing tag, and how each one ends.
        An item gets a closing tag only where it would otherwise not end.
    :returns: The fixed BBCode text.
    """
    ast = parse(
        text,
        self_closing_tags=self_closing_tags,
        raw_tags=raw_tags,
        repair=Repair.REOPEN | Repair.CLOSE_TEXT,
        known_tags=known_tags,
        paragraphs=ParagraphEnds(frozenset(paragraph_tags or ())),
        items=items,
    )
    return emit_bbcode(ast, items)


def _check_unknown_tags(
    nodes: tuple[Node, ...],
    tags: dict[str, TagDef],
    issues: list[ValidationIssue],
) -> None:
    """Append an issue to ``issues`` for each tag that has no definition.

    The walk uses an explicit stack, so deeply nested input does not
    exhaust Python's recursion limit. Issues come in walk order; the caller
    sorts them by position.
    """
    stack = list(nodes)
    while stack:
        node = stack.pop()
        if isinstance(node, TextNode):
            continue
        if node.name not in tags:
            issues.append(ValidationIssue(node.name, "Unknown tag", node.position))
        stack.extend(node.children)
