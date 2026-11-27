"""Test validator, fixer, and BBCode emitter."""

from __future__ import annotations

import pytest

from bbcodex import BBCode
from bbcodex.ast import TagNode, TextNode
from bbcodex.emit import emit_bbcode
from bbcodex.parser import parse, RecoveryInfo
from bbcodex.transform import TagDef
from bbcodex.validator import fix, validate

_B = TagDef(template="**{content}**")
_I = TagDef(template="*{content}*")
_TAGS = {"b": _B, "i": _I}


class TestValidateCleanInput:
    """Validate well-formed BBCode returns no issues."""

    def test_valid_simple_tag(self) -> None:
        """Return empty list for well-formed ``[b]hello[/b]``."""
        issues = validate("[b]hello[/b]", tags={"b": _B})
        assert issues == []

    def test_plain_text(self) -> None:
        """Return empty list for plain text."""
        issues = validate("hello world", tags={})
        assert issues == []

    def test_valid_nested(self) -> None:
        """Return empty list for properly nested tags."""
        issues = validate("[b][i]text[/i][/b]", tags=_TAGS)
        assert issues == []


class TestValidateUnclosedTag:
    """Validate unclosed tags are reported."""

    def test_unclosed_tag(self) -> None:
        """Report unclosed ``[b]`` tag."""
        issues = validate("[b]text", tags={"b": _B})
        assert len(issues) == 1
        assert issues[0].tag == "b"
        assert issues[0].message == "Unclosed tag"
        assert issues[0].position == 0

    def test_unclosed_nested(self) -> None:
        """Report multiple unclosed tags."""
        issues = validate("[b][i]text", tags=_TAGS)
        assert len(issues) == 2
        tags_reported = {issue.tag for issue in issues}
        assert tags_reported == {"b", "i"}


class TestValidateMismatchedNesting:
    """Validate mismatched nesting is reported."""

    def test_mismatched_close(self) -> None:
        """Report mismatched nesting ``[b][i]text[/b][/i]``."""
        issues = validate("[b][i]text[/b][/i]", tags=_TAGS)
        assert any(issue.tag == "i" for issue in issues)
        assert any(
            issue.message == "Auto-closed due to nesting mismatch" for issue in issues
        )


class TestValidateOrphanClose:
    """Validate orphan closing tags are reported."""

    def test_orphan_close(self) -> None:
        """Report orphan ``[/b]``."""
        issues = validate("[/b]text", tags={"b": _B})
        assert len(issues) == 1
        assert issues[0].tag == "b"
        assert issues[0].message == "Orphan closing tag"
        assert issues[0].position == 0


class TestValidateMultipleIssues:
    """Validate multiple issues are sorted by position."""

    def test_sorted_by_position(self) -> None:
        """Return issues sorted by position."""
        issues = validate("[/b][i]text", tags=_TAGS)
        assert len(issues) == 2
        assert issues[0].position <= issues[1].position


class TestValidateUnknownTags:
    """Validate unknown tag detection."""

    def test_unknown_tag_error(self) -> None:
        """Report unknown tag when ``unknown_tags="error"``."""
        issues = validate("[foo]text[/foo]", tags={"b": _B}, unknown_tags="error")
        assert any(issue.tag == "foo" for issue in issues)
        assert any(issue.message == "Unknown tag" for issue in issues)

    def test_unknown_tag_passthrough(self) -> None:
        """Ignore unknown tag when ``unknown_tags="passthrough"``."""
        issues = validate("[foo]text[/foo]", tags={"b": _B}, unknown_tags="passthrough")
        assert issues == []


class TestFixUnclosed:
    """Fix unclosed tags."""

    def test_unclosed_tag(self) -> None:
        """Close unclosed ``[b]`` tag."""
        assert fix("[b]text") == "[b]text[/b]"

    def test_unclosed_nested(self) -> None:
        """Close nested unclosed tags."""
        result = fix("[b][i]text")
        assert "[/i]" in result
        assert "[/b]" in result


class TestFixMismatched:
    """Fix mismatched nesting."""

    @pytest.mark.parametrize(
        ("broken", "expected"),
        [
            ("[b][i]text[/b][/i]", "[b][i]text[/i][/b]"),
            ("[i][b]text[/i][/b]", "[i][b]text[/b][/i]"),
            ("[b][i]one[/b]two[/i]", "[b][i]one[/i][/b][i]two[/i]"),
            (
                "[a][b][c]x[/a]y[/b]z[/c]",
                "[a][b][c]x[/c][/b][/a][b][c]y[/c][/b][c]z[/c]",
            ),
            ("[b][i][/b][/i]", "[b][i][/i][/b]"),
            (
                "[b][url=http://x]a[/b]b[/url]",
                "[b][url=http://x]a[/url][/b][url=http://x]b[/url]",
            ),
            ("[b][i]text[/b]", "[b][i]text[/i][/b]"),
        ],
        ids=[
            "crossed",
            "crossed-reversed",
            "late-close-has-content",
            "three-levels",
            "empty-reopened-is-dropped",
            "attribute-is-kept",
            "never-closed",
        ],
    )
    def test_misnested_tags_are_reordered(self, broken: str, expected: str) -> None:
        """Close a misnested tag inside its parent and open it again after."""
        assert fix(broken) == expected

    def test_empty_tag_the_author_wrote_is_kept(self) -> None:
        """Keep an empty tag that was never reopened."""
        assert fix("[i][/i]") == "[i][/i]"

    def test_closing_tag_of_a_tag_that_was_already_closed_is_kept(self) -> None:
        """Keep a second closing tag, as no tag is open for it."""
        assert fix("[b]x[/b][/b]") == "[b]x[/b][/b]"

    def test_orphan_among_misnested_tags_is_kept(self) -> None:
        """Keep a closing tag that matches no tag ever opened."""
        assert fix("[b]x[/i][/b]") == "[b]x[/i][/b]"


class TestFixOrphan:
    """Fix orphan closing tags."""

    def test_orphan_close(self) -> None:
        """Preserve orphan ``[/b]`` as literal text in output."""
        assert fix("[/b]text") == "[/b]text"

    def test_empty_tags_preserved(self) -> None:
        """Preserve empty ``[b][/b]``."""
        assert fix("[b][/b]") == "[b][/b]"


class TestFixPlainText:
    """Fix plain text passes through unchanged."""

    def test_plain_text(self) -> None:
        """Return plain text unchanged."""
        assert fix("hello") == "hello"


class TestFixSelfClosing:
    """Fix self-closing tags."""

    def test_self_closing_preserved(self) -> None:
        """Preserve ``[hr]`` as self-closing."""
        assert fix("[hr]", self_closing_tags={"hr"}) == "[hr]"


class TestFixAttributes:
    """Fix tags with attributes."""

    def test_attributes_preserved(self) -> None:
        """Preserve ``[url=x]link[/url]``."""
        assert fix("[url=x]link[/url]") == "[url=x]link[/url]"

    def test_unclosed_with_attr(self) -> None:
        """Close unclosed tag preserving attribute."""
        assert fix("[url=x]link") == "[url=x]link[/url]"


def _closes_more_than_opened(pieces: list[str]) -> bool:
    """Report whether any tag is closed more often than it was opened so far.

    :param pieces: The tokens of a BBCode sequence.
    :returns: ``True`` if the sequence has a closing tag with no opening tag.
    """
    balance = {"a": 0, "b": 0}
    for piece in pieces:
        if piece.startswith("[/"):
            balance[piece[2]] -= 1
            if balance[piece[2]] < 0:
                return True
        elif piece.startswith("["):
            balance[piece[1]] += 1
    return False


class TestFixDeepMisnesting:
    """Fix ordinary deep misnesting completely, and stay stable at the nesting cap."""

    @staticmethod
    def _crossing(depth: int, close_order: list[int]) -> str:
        """Open ``depth`` tags, some with an attribute, then close them in an order.

        :param depth: How many tags to open.
        :param close_order: The index of the tag that each closing tag closes.
        :returns: The BBCode text.
        """
        names = [f"t{i}" for i in range(depth)]
        attrs = [f"={'v' * 30}" if i % 2 else "" for i in range(depth)]
        opening = "".join(f"[{n}{a}]" for n, a in zip(names, attrs, strict=True))
        closing = "x".join(f"[/{names[i]}]" for i in close_order)
        return f"{opening}x{closing}x"

    def test_misnesting_four_to_twelve_levels_deep_is_fully_fixed(self) -> None:
        """Leave no issue and no change on a second pass, for every crossing found."""
        failures: list[str] = []
        for depth in range(4, 13):
            identity = list(range(depth))
            orders = [identity[r:] + identity[:r] for r in range(depth)]
            for p in range(depth - 1):
                swapped = identity.copy()
                swapped[p], swapped[p + 1] = swapped[p + 1], swapped[p]
                orders.append(swapped)
            for order in orders:
                text = self._crossing(depth, order)
                fixed = fix(text)
                if validate(fixed, tags=_TAGS) or fix(fixed) != fixed:
                    failures.append(text)
        assert failures == []

    @pytest.mark.parametrize(
        "text",
        [
            "[b][i][u][s]x[/b][/i][/u][/s]",
            "[b][color=red][size=3][url=http://x]x[/b]x[/url]x[/color]x[/size]x",
        ],
    )
    def test_four_level_crossing_leaves_no_orphan(self, text: str) -> None:
        """Fix a short four-level crossing without leaving a closing tag behind."""
        assert validate(fix(text), tags=_TAGS) == []

    @pytest.mark.parametrize("depth", [97, 98, 99, 100, 101, 102])
    def test_unclosed_text_openings_past_the_cap_are_closed(self, depth: int) -> None:
        """Fix again without change when openings past the cap follow a reopening."""
        text = "[b]" + "[a]" * depth + "x[/b]y[c][c]z[/a]w" + " " * 1000
        fixed = fix(text)
        assert fix(fixed) == fixed
        assert fixed.count("[c]") == fixed.count("[/c]")

    @pytest.mark.parametrize("depth", [98, 99, 100, 101, 102])
    def test_crossing_at_the_cap_is_stable(self, depth: int) -> None:
        """Fix again without change when the crossing tags sit at the cap."""
        text = "[b]" + "[i]" * depth + "x[/b]" + "y[/i]" * depth
        fixed = fix(text)
        assert fix(fixed) == fixed


class TestFixMisnestingCost:
    """Keep the work of reopening misnested tags proportional to the input."""

    @staticmethod
    def _crossing_input(size: int) -> str:
        """Build input where every closing tag ends the 98 tags opened after it.

        :param size: The length to cut the text to.
        :returns: The BBCode text.
        """
        names = [f"n{i}" for i in range(99)]
        prefix = "".join(f"[{name}]" for name in names)
        cycle = "".join(f"[/{name}][{name}]" for name in names)
        return (prefix + cycle * (size // len(cycle) + 1))[:size]

    def test_output_stays_proportional_to_the_input(self) -> None:
        """Keep the fixed text within a constant factor of the input."""
        text = self._crossing_input(80_000)
        assert len(fix(text)) <= 4 * len(text)

    def test_long_attributes_do_not_multiply_the_output(self) -> None:
        """Count the attribute of a reopened tag in the cost of reopening it."""
        attr = "a" * 400
        names = [f"n{i}" for i in range(99)]
        prefix = "".join(f"[{name}={attr}]" for name in names)
        cycle = "".join(f"[/{name}][{name}]" for name in names[:20])
        text = prefix + cycle * 40
        assert len(fix(text)) <= 4 * len(text)

    def test_fix_is_still_stable_past_the_budget(self) -> None:
        """Fix the output of crossing tags again without changing it."""
        fixed = fix(self._crossing_input(8_000))
        assert fix(fixed) == fixed


class TestFixRoundTrip:
    """Verify fix produces valid BBCode."""

    @pytest.mark.parametrize(
        "broken",
        [
            "[b]text",
            "[b][i][u]text",
        ],
    )
    def test_fix_then_validate(self, broken: str) -> None:
        """Produce no issues after fixing broken input."""
        fixed = fix(broken)
        issues = validate(fixed, tags=_TAGS)
        assert issues == []

    def test_mismatched_fix_then_validate_is_clean(self) -> None:
        """Leave no issue after fixing mismatched nesting."""
        assert validate("[b][i]text[/b][/i]", tags=_TAGS) != []
        assert validate(fix("[b][i]text[/b][/i]"), tags=_TAGS) == []

    def test_every_misnesting_of_two_tags_comes_out_valid(self) -> None:
        """Fix every short sequence that has no orphan into valid, stable BBCode."""
        pieces = ["[a]", "[b]", "[/a]", "[/b]", "x"]
        failures: list[str] = []
        sequences: list[list[str]] = [[]]
        for _ in range(6):
            sequences = [
                [*seq, piece]
                for seq in sequences
                for piece in pieces
                if not _closes_more_than_opened([*seq, piece])
            ]
            for seq in sequences:
                text = "".join(seq)
                fixed = fix(text)
                if validate(fixed, tags=_TAGS) or fix(fixed) != fixed:
                    failures.append(text)
        assert failures == []

    def test_fix_is_idempotent(self) -> None:
        """Verify fix output is stable when applied again."""
        first = fix("[b][i]text[/b][/i]")
        second = fix(first)
        assert first == second

    def test_orphan_preserved_as_text(self) -> None:
        """Verify orphan close tags remain as text after fix."""
        fixed = fix("[/b]text")
        assert fixed == "[/b]text"


class TestEmitTextNode:
    """Emit TextNode as plain text."""

    def test_text_node(self) -> None:
        """Emit text content unchanged."""
        nodes = (TextNode("hello", 0),)
        assert emit_bbcode(nodes) == "hello"

    def test_empty_text(self) -> None:
        """Emit empty text as empty string."""
        nodes = (TextNode("", 0),)
        assert emit_bbcode(nodes) == ""


class TestEmitTagNode:
    """Emit TagNode as BBCode."""

    def test_simple_tag(self) -> None:
        """Emit ``[b]content[/b]``."""
        nodes = (TagNode("b", None, (TextNode("content", 3),), position=0),)
        assert emit_bbcode(nodes) == "[b]content[/b]"

    def test_tag_with_attr(self) -> None:
        """Emit ``[url=x]link[/url]``."""
        nodes = (TagNode("url", "x", (TextNode("link", 6),), position=0),)
        assert emit_bbcode(nodes) == "[url=x]link[/url]"

    def test_self_closing(self) -> None:
        """Emit ``[hr]`` for self-closing tag."""
        nodes = (TagNode("hr", None, (), self_closing=True, position=0),)
        assert emit_bbcode(nodes) == "[hr]"

    def test_self_closing_with_attr(self) -> None:
        """Emit ``[img=photo.jpg]`` for self-closing tag with attribute."""
        nodes = (TagNode("img", "photo.jpg", (), self_closing=True, position=0),)
        assert emit_bbcode(nodes) == "[img=photo.jpg]"

    def test_nested_tags(self) -> None:
        """Emit nested ``[b][i]text[/i][/b]``."""
        inner = TagNode("i", None, (TextNode("text", 6),), position=3)
        outer = TagNode("b", None, (inner,), position=0)
        assert emit_bbcode((outer,)) == "[b][i]text[/i][/b]"

    def test_mixed_text_and_tags(self) -> None:
        """Emit mixed text and tags."""
        nodes = (
            TextNode("before ", 0),
            TagNode("b", None, (TextNode("bold", 10),), position=7),
            TextNode(" after", 18),
        )
        assert emit_bbcode(nodes) == "before [b]bold[/b] after"


class TestEmitEmpty:
    """Emit empty node tuple."""

    def test_empty_nodes(self) -> None:
        """Emit empty string from empty tuple."""
        assert emit_bbcode(()) == ""


class TestRecoveryInfo:
    """Test RecoveryInfo callback from parser."""

    def test_on_recovery_unclosed(self) -> None:
        """Fire callback for unclosed tag."""
        recoveries: list[RecoveryInfo] = []
        parse("[b]text", on_recovery=recoveries.append)
        assert len(recoveries) == 1
        assert recoveries[0].tag == "b"
        assert recoveries[0].message == "Unclosed tag"

    def test_on_recovery_orphan(self) -> None:
        """Fire callback for orphan closing tag."""
        recoveries: list[RecoveryInfo] = []
        parse("[/b]", on_recovery=recoveries.append)
        assert len(recoveries) == 1
        assert recoveries[0].tag == "b"
        assert recoveries[0].message == "Orphan closing tag"

    def test_on_recovery_mismatched(self) -> None:
        """Fire callback for mismatched nesting."""
        recoveries: list[RecoveryInfo] = []
        parse("[b][i]text[/b]", on_recovery=recoveries.append)
        assert any(
            r.message == "Auto-closed due to nesting mismatch" for r in recoveries
        )

    def test_no_callback(self) -> None:
        """Parse without callback does not raise."""
        result = parse("[b]text")
        assert len(result) == 1


class TestValidateSelfClosingListItems:
    """Validate self-closing list item tags produce no false positives."""

    def test_star_items_with_self_closing(self) -> None:
        """Report no issues for ``[*]`` items when marked self-closing."""
        issues = validate("[*]item1[*]item2", tags={}, self_closing_tags={"*"})
        assert issues == []

    def test_hash_items_with_self_closing(self) -> None:
        """Report no issues for ``[#]`` items when marked self-closing."""
        issues = validate("[#]item1[#]item2", tags={}, self_closing_tags={"#"})
        assert issues == []

    def test_red_profile_star_items(self) -> None:
        """Report no issues for ``[*]`` items using red profile."""
        bb = BBCode(profile="red")
        issues = bb.validate("[*]item1[*]item2")
        assert issues == []

    def test_phpbb_profile_star_items_in_list(self) -> None:
        """Report no issues for ``[*]`` items inside ``[list]`` using phpbb profile."""
        bb = BBCode(profile="phpbb")
        issues = bb.validate("[list][*]item1[*]item2[/list]")
        assert issues == []


class TestValidateRawTags:
    """Validate that content inside raw tags does not trigger false positives."""

    _CODE = TagDef(
        template="`{content}`", template_block="```\n{content}\n```", raw=True
    )

    def test_brackets_inside_raw_tag_no_issues(self) -> None:
        """Report no issues for bracket text inside raw tag."""
        issues = validate(
            "[code][MP3 / 320][/code]",
            tags={"code": self._CODE},
            raw_tags={"code"},
        )
        assert issues == []

    def test_nested_bbcode_inside_raw_tag_no_issues(self) -> None:
        """Report no issues for BBCode-like text inside raw tag."""
        issues = validate(
            "[code][b]bold[/b][/code]",
            tags={"code": self._CODE, "b": _B},
            raw_tags={"code"},
        )
        assert issues == []
