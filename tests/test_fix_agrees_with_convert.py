"""Verify that ``fix()`` changes what ``convert()`` shows by nothing at all."""

from __future__ import annotations

import functools
import re
from typing import TYPE_CHECKING

import pytest

from bbcodex import BBCode, TagDef
from tests.conftest import ALL_PROFILES, REGEX_HEADINGS

if TYPE_CHECKING:
    from collections.abc import Callable

    from bbcodex.transform import UnknownTagStrategy

_OPENERS = (
    "[b]",
    "[i]",
    "[quote]",
    "[code]",
    "[url=http://x]",
    "[Foo=1]",
    "[foo]",
    "[img width=1]",
    "[img=/a]",
    "==",
    "===",
    "[[",
)
_DELIMITED_CLOSERS = {"==": "==", "===": "===", "[[": "]]"}
"""The closing string of each opener that Gazelle reads as a delimited tag."""
_DELIMITED_OPENERS = ("[b]", "[u]", "[code]", "==", "===", "[[")
"""The openers of the longer sweep of Gazelle's delimited tags."""
_TEXT_PATTERN_OPENERS = {
    "vbulletin": ("[b]", "[url]", "[mention=1]"),
    "xenforo": ("[b]", "[url]", "[media=youtube]"),
    "godot_classref": ("[b]", "[code]", "[method a.b]", "[Node]", "[kbd]"),
}
"""The openers of the longer sweep of the tags that read their text.

``godot_classref`` reads its references from a value after a space and from
a name alone in brackets.
"""
_AFTER_SPACE_TAGS = (
    (
        "method",
        TagDef(
            template="`{content}()`", attr_as_text=r"[\w.]++", attr_after_space=True
        ),
    ),
)
"""A Godot-style tag whose text follows a space, for ``extra_tags``."""
_AFTER_SPACE_OPENERS = ("[b]", "[url]", "[method a.b]", "[method a b]", "[method=c]")
"""The openers of the sweep of a tag whose text follows a space."""
_LINE_TAGS = (("ul", TagDef(role="list", line_items=True)),)
"""A Godot-style list whose lines are its items, for ``extra_tags``."""
_LINE_OPENERS = ("[b]", "[code]", "[ul]")
"""The openers of the sweep of a tag whose lines are its items."""
_WORD_TAGS = (("code", TagDef(role="code", raw=True, attr_words=("skip-lint",))),)
"""Godot's ``[code skip-lint]``, for ``extra_tags``."""
_WORD_OPENERS = ("[b]", "[url]", "[code skip-lint]", "[code other]")
"""The openers of the sweep of a tag that reads words after a space."""
_NAME_TAGS = (
    ("class", TagDef(template="`{content}`", name_as_text=r"(?-i:[A-Z]\w*+)")),
)
"""A Godot-style class name alone in brackets, for ``extra_tags``."""
_NAME_OPENERS = ("[b]", "[url]", "[code]", "[Node]", "[N", "[class]")
"""The openers of the sweep of a tag written as its text alone in brackets."""
_FILLERS = ("x", "\n", " ")
_RAW_IN_DELIMITED_OPENERS = ("==", "[code]", "[pre]", "[plain]", "[tex]", "[[")
"""Gazelle's raw tags and delimited tags, for the sweep with a stray closing tag."""
_STRAY_FILLERS = ("Q", "[/b]")
"""Fillers of plain text and of a closing tag of no open tag, which ends no raw tag.

``Q`` is in no tag name, so the text of a document holds each ``Q`` once.
"""
_SHORT_PIECES = 3
_LONG_PIECES = 4
_ORPHAN = "Orphan closing tag"
_REGEX_PATTERN_REASON = (
    "a tag that is only a regex pattern is parsed as unknown, "
    "and closing it completes the pattern"
)


def _closer(opener: str) -> str:
    """Return the closing tag of an opening tag.

    :param opener: An opening tag such as ``[url=http://x]``, or the
        opening string of a delimited tag, such as ``==``.
    :returns: Its closing tag, such as ``[/url]``, or closing string.
    """
    if opener in _DELIMITED_CLOSERS:
        return _DELIMITED_CLOSERS[opener]
    name = re.split("[= ]", opener.removeprefix("[").removesuffix("]"))[0]
    return f"[/{name}]"


def _documents(
    max_pieces: int,
    openers: tuple[str, ...] = _OPENERS,
    fillers: tuple[str, ...] = _FILLERS,
) -> tuple[str, ...]:
    """Yield every document of up to ``max_pieces`` pieces, in a fixed order.

    A piece is an opening tag, a closing tag of a tag that is open at that
    point (the innermost one or an outer one, so tags misnest), or a
    filler. The documents cover unclosed tags, misnested tags, text and
    newlines, in every order up to that length. A closing tag inside a raw
    tag matches nothing, which makes it an orphan.

    :param max_pieces: The most pieces in a document.
    :param openers: The opening tags and strings to build from.
    :param fillers: The pieces that open and close nothing.
    :returns: The documents, shortest first.
    """
    level: list[tuple[str, tuple[str, ...]]] = [("", ())]
    documents: list[str] = []
    for _ in range(max_pieces):
        following: list[tuple[str, tuple[str, ...]]] = []
        for text, stack in level:
            following.extend((text + piece, stack) for piece in fillers)
            following.extend((text + opener, (*stack, opener)) for opener in openers)
            for opener in dict.fromkeys(stack):
                index = stack.index(opener)
                following.append(
                    (text + _closer(opener), (*stack[:index], *stack[index + 1 :]))
                )
        level = following
        documents.extend(text for text, _ in level)
    return tuple(sorted(documents, key=len))


def _orphans(bb: BBCode, text: str) -> int:
    """Count the orphan closing tags that ``validate()`` reports.

    :param bb: The converter to use.
    :param text: The BBCode source text.
    :returns: The number of orphan closing tag issues.
    """
    return sum(issue.message == _ORPHAN for issue in bb.validate(text))


_RULES: dict[str, Callable[[BBCode, str, str], bool]] = {
    "convert": lambda bb, text, fixed: bb.convert(text) == bb.convert(fixed),
    "validate": lambda bb, text, fixed: (
        len(bb.validate(fixed)) == _orphans(bb, text) == _orphans(bb, fixed)
    ),
    "idempotent": lambda bb, text, fixed: bb.fix(bb.fix(text)) == fixed,
}


@functools.cache
def _broken(
    profile: str,
    unknown_tags: UnknownTagStrategy,
    pieces: int,
    openers: tuple[str, ...] = _OPENERS,
    extra_tags: tuple[tuple[str, TagDef], ...] = (),
    fillers: tuple[str, ...] = _FILLERS,
) -> dict[str, tuple[str, ...]]:
    """Find the documents that break each rule, once for all the tests.

    :param profile: The profile to convert with.
    :param unknown_tags: How unknown tags are handled.
    :param pieces: The most pieces in a document.
    :param openers: The opening tags and strings to build from.
    :param extra_tags: Tags to add to the profile, as name and definition.
    :param fillers: The pieces that open and close nothing.
    :returns: For each rule, up to five of the shortest documents that break it.
    """
    bb = BBCode(profile=profile, unknown_tags=unknown_tags, extra_tags=dict(extra_tags))
    broken: dict[str, list[str]] = {rule: [] for rule in _RULES}
    for text in _documents(pieces, openers, fillers):
        fixed = bb.fix(text)
        for rule, holds in _RULES.items():
            if len(broken[rule]) < 5 and not holds(bb, text, fixed):
                broken[rule].append(text)
    return {rule: tuple(texts) for rule, texts in broken.items()}


class TestFixAgreesWithConvert:
    """Verify fixing a document leaves its rendering, and its validity, settled.

    The ``convert`` rule is ``convert(x) == convert(fix(x))``. The
    ``validate`` rule is that ``validate(fix(x))`` reports nothing but the
    orphan closing tags of ``x``, which ``fix`` keeps as written. The
    ``idempotent`` rule is ``fix(fix(x)) == fix(x)``. They hold below the
    nesting cap, for a profile without regex tags: past the cap ``fix()``
    adds text closing tags, which ``convert()`` shows and ``validate()``
    reports.
    """

    @pytest.mark.parametrize("rule", _RULES)
    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_every_short_document(self, profile: str, rule: str) -> None:
        """Hold one rule for every document of up to three pieces."""
        assert _broken(profile, "passthrough", _SHORT_PIECES)[rule] == ()

    @pytest.mark.parametrize("rule", _RULES)
    def test_every_longer_document(self, rule: str) -> None:
        """Hold one rule for every document of up to four pieces."""
        assert _broken("common", "passthrough", _LONG_PIECES)[rule] == ()

    @pytest.mark.parametrize("rule", _RULES)
    def test_every_longer_delimited_document(self, rule: str) -> None:
        """Hold one rule for Gazelle's headings and wiki links, in up to four pieces."""
        broken = _broken("gazelle", "passthrough", _LONG_PIECES, _DELIMITED_OPENERS)
        assert broken[rule] == ()

    @pytest.mark.parametrize("rule", _RULES)
    def test_every_longer_raw_in_delimited_document(self, rule: str) -> None:
        """Hold one rule for a raw tag in a heading or wiki link, with a stray close."""
        broken = _broken(
            "gazelle",
            "passthrough",
            _LONG_PIECES,
            _RAW_IN_DELIMITED_OPENERS,
            fillers=_STRAY_FILLERS,
        )
        assert broken[rule] == ()

    def test_every_longer_raw_in_delimited_document_shows_its_text_once(self) -> None:
        """Render each ``Q`` once, with one more ``Q`` after each document."""
        bb = BBCode(profile="gazelle")
        texts = [
            document + "Q"
            for document in _documents(
                _LONG_PIECES, _RAW_IN_DELIMITED_OPENERS, _STRAY_FILLERS
            )
        ]
        twice = [
            text for text in texts if bb.convert(text).count("Q") > text.count("Q")
        ]
        assert twice[:5] == []

    @pytest.mark.parametrize("rule", _RULES)
    @pytest.mark.parametrize("profile", sorted(_TEXT_PATTERN_OPENERS))
    def test_every_longer_text_pattern_document(self, profile: str, rule: str) -> None:
        """Hold one rule for a mention or an embed in links and bold, in four pieces."""
        openers = _TEXT_PATTERN_OPENERS[profile]
        broken = _broken(profile, "passthrough", _LONG_PIECES, openers)
        assert broken[rule] == ()

    @pytest.mark.parametrize("rule", _RULES)
    def test_every_longer_after_space_document(self, rule: str) -> None:
        """Hold one rule for a tag whose text follows a space, in four pieces."""
        broken = _broken(
            "common",
            "passthrough",
            _LONG_PIECES,
            _AFTER_SPACE_OPENERS,
            _AFTER_SPACE_TAGS,
        )
        assert broken[rule] == ()

    @pytest.mark.parametrize("rule", _RULES)
    def test_every_longer_line_items_document(self, rule: str) -> None:
        """Hold one rule for a list whose lines are its items, in four pieces."""
        broken = _broken(
            "common", "passthrough", _LONG_PIECES, _LINE_OPENERS, _LINE_TAGS
        )
        assert broken[rule] == ()

    @pytest.mark.parametrize("rule", _RULES)
    def test_every_longer_attr_words_document(self, rule: str) -> None:
        """Hold one rule for a tag that reads words after a space, in four pieces."""
        broken = _broken(
            "common", "passthrough", _LONG_PIECES, _WORD_OPENERS, _WORD_TAGS
        )
        assert broken[rule] == ()

    @pytest.mark.parametrize("rule", _RULES)
    def test_every_longer_name_as_text_document(self, rule: str) -> None:
        """Hold one rule for a class name alone in brackets, in four pieces."""
        broken = _broken(
            "common", "passthrough", _LONG_PIECES, _NAME_OPENERS, _NAME_TAGS
        )
        assert broken[rule] == ()

    @pytest.mark.parametrize("rule", _RULES)
    def test_unknown_tags_that_are_stripped(self, rule: str) -> None:
        """Hold one rule when unknown tags are parsed and stripped."""
        assert _broken("common", "strip", _SHORT_PIECES)[rule] == ()

    @pytest.mark.parametrize(
        "source",
        [
            "[b][i]one[/b]two[/i]\n",
            "[quote][code]x[/quote]\n\n",
            "[b]x[/i][/b] [u]y\n",
            "[b][i][u]a[/i]b[/b]c[/u]",
            "[foo][code]a[/foo] after [b]bold[/b]",
            "[quote][code]x\n",
        ],
    )
    @pytest.mark.parametrize("rule", _RULES)
    def test_longer_misnested_documents(self, source: str, rule: str) -> None:
        """Hold one rule for documents that are too long to enumerate."""
        bb = BBCode(profile="common")
        assert _RULES[rule](bb, source, bb.fix(source))


class TestRegexTagsKeepTheRules:
    """Check the rules for a profile's regex tags, which ``fix()`` hides."""

    def test_convert_of_the_fixed_text_matches(self) -> None:
        """Render the fixed text as the original, with a regex tag in it."""
        bb = BBCode(profile="gazelle")
        assert bb.convert("[*]") == bb.convert(bb.fix("[*]"))

    @pytest.mark.parametrize("source", ["[list]", "[list][*]a"])
    def test_strip_mode_fix_is_idempotent_for_a_regex_tag(self, source: str) -> None:
        """Fix a regex tag's name once, and fix the result to itself."""
        bb = BBCode(profile="common", unknown_tags="strip")
        fixed = bb.fix(source)
        assert bb.fix(fixed) == fixed


class TestRegexTagsBreakTheRules:
    """Record where a profile's regex tags make ``fix()`` change the rendering."""

    @pytest.mark.xfail(
        strict=True,
        reason=(
            "a tag that opens inside a regex tag's match and closes after it "
            "is not paired, so fix() closes it again"
        ),
    )
    def test_convert_of_the_fixed_text_matches(self) -> None:
        """Render the fixed text as the original, with a tag across a headline."""
        bb = BBCode(profile="gazelle", extra_tags=REGEX_HEADINGS)
        source = "[b][headline=1]a[/b][/headline]"

        assert bb.convert(source) == bb.convert(bb.fix(source))

    @pytest.mark.xfail(strict=True, reason=_REGEX_PATTERN_REASON)
    def test_strip_mode_convert_of_the_fixed_text_matches(self) -> None:
        """Render the fixed text as the original, in strip mode."""
        bb = BBCode(profile="common", unknown_tags="strip", extra_tags=REGEX_HEADINGS)
        source = "[headline=1]Title"
        assert bb.convert(source) == bb.convert(bb.fix(source))


class TestClosingTagsGoBeforeTrailingWhitespace:
    """Close the tags in front of the whitespace that ends the text."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("[b]x\n", "[b]x[/b]\n"),
            ("[quote]a\n\n", "[quote]a[/quote]\n\n"),
            ("[b][i]x \n", "[b][i]x[/i][/b] \n"),
            ("[b]\n", "[b][/b]\n"),
            ("[b]x \r\n", "[b]x[/b] \r\n"),
            ("\n\n", "\n\n"),
        ],
    )
    def test_fix_closes_before_the_whitespace(self, source: str, expected: str) -> None:
        """Put the closing tags in front of the whitespace, carriage return too."""
        assert BBCode(profile="common").fix(source) == expected

    def test_fix_keeps_a_no_break_space_inside_the_tag(self) -> None:
        """Treat a no-break space as content, as the author typed it."""
        assert BBCode(profile="common").fix("[b]x\xa0") == "[b]x\xa0[/b]"

    def test_convert_renders_the_no_break_space_as_in_the_closed_tag(self) -> None:
        """Render a no-break space at the end of the text as the closed tag does."""
        bbcode = BBCode(profile="common")
        assert bbcode.convert("[b]x\xa0") == bbcode.convert("[b]x\xa0[/b]")

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("[code]a\n", "[code]a\n[/code]"),
            ("[pre]x\n  ", "[pre]x\n  [/pre]"),
            ("[quote][code]x\n\n", "[quote][code]x\n\n[/code][/quote]"),
        ],
    )
    def test_an_unclosed_raw_tag_keeps_the_whitespace(
        self, source: str, expected: str
    ) -> None:
        """Leave the whitespace in the content of a raw tag that is not closed."""
        assert BBCode(profile="common").fix(source) == expected

    def test_an_unclosed_raw_tag_stays_a_block(self) -> None:
        """Render a raw tag that ends with a newline as a block, not inline code."""
        assert BBCode(profile="common").convert("[code]x\n") == "```\nx\n```"


class TestBracketsInProse:
    """Leave square brackets in ordinary prose as they are."""

    @pytest.mark.parametrize(
        "source",
        ["He said [sic] it was fine.", "Footnote [1] here.", "Choose [A] or [C]."],
    )
    def test_fix_changes_nothing(self, source: str) -> None:
        """Add no closing tag, and keep the case of a name."""
        assert BBCode(profile="common").fix(source) == source


class TestValidateSeesTheTreeConvertSees:
    """Report the structure that ``convert()`` renders, reopened tags included."""

    def test_a_reopened_tag_is_not_an_orphan(self) -> None:
        """Report only the auto-closed tag, since its late close finds its tag."""
        issues = BBCode(profile="common").validate("[b][i]x[/b]y[/i]")
        assert [(issue.tag, issue.message) for issue in issues] == [
            ("i", "Misnested tag: closed by [/b]")
        ]

    def test_a_reopened_tag_left_open_is_reported_once(self) -> None:
        """Report the auto-closed tag, and not again that it is unclosed."""
        issues = BBCode(profile="common").validate("[b][i]x[/b]y")
        assert [(issue.tag, issue.message) for issue in issues] == [
            ("i", "Misnested tag: closed by [/b]")
        ]
