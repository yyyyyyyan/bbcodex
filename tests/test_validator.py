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

    def test_mismatched_close(self) -> None:
        """Fix ``[b][i]text[/b][/i]`` to properly nested form.

        The trailing ``[/i]`` becomes an orphan (TextNode) after the parser
        auto-closes ``[i]`` inside ``[b]``.
        """
        result = fix("[b][i]text[/b][/i]")
        assert result == "[b][i]text[/i][/b][/i]"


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

    def test_mismatched_fix_then_validate_reduces_issues(self) -> None:
        """Reduce structural issues after fixing mismatched nesting.

        The trailing orphan ``[/i]`` becomes a ``TextNode`` and persists,
        but the original nesting mismatch is resolved.
        """
        original_issues = validate("[b][i]text[/b][/i]", tags=_TAGS)
        fixed = fix("[b][i]text[/b][/i]")
        fixed_issues = validate(fixed, tags=_TAGS)
        assert len(fixed_issues) < len(original_issues)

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
