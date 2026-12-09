"""Test validator, fixer, and BBCode emitter."""

from __future__ import annotations

from typing import Literal, TYPE_CHECKING

import pytest

from bbcodex import BBCode
from bbcodex.ast import Node, TagNode, TextNode
from bbcodex.emit import emit_bbcode
from bbcodex.parser import ItemRule, parse, RecoveryInfo, Repair, TagEnds
from bbcodex.transform import TagDef
from bbcodex.validator import fix, validate, ValidationIssue
from tests.conftest import ALL_PROFILES, assert_scales_linearly

if TYPE_CHECKING:
    from collections.abc import Callable


_B = TagDef(template="**{content}**")
_I = TagDef(template="*{content}*")
_TAGS = {"b": _B, "i": _I}
_CODE = TagDef(template="`{content}`", template_block="```\n{content}\n```", raw=True)
_ITEMS = {
    "*": ItemRule("list"),
    "#": ItemRule("list", line=True),
    "li": ItemRule("ul"),
}


class TestValidate:
    """Validate structure and report each issue with its tag and position."""

    @pytest.mark.parametrize(
        ("text", "tags", "self_closing_tags", "raw_tags"),
        [
            pytest.param("[b]hello[/b]", {"b": _B}, None, None, id="simple-tag"),
            pytest.param("hello world", {}, None, None, id="plain-text"),
            pytest.param("[b][i]text[/i][/b]", _TAGS, None, None, id="nested"),
            pytest.param(
                "[foo]text[/foo]", {"b": _B}, None, None, id="unknown-passthrough"
            ),
            pytest.param("[*]item1[*]item2", {}, {"*"}, None, id="star-items"),
            pytest.param("[#]item1[#]item2", {}, {"#"}, None, id="hash-items"),
            pytest.param(
                "[code][MP3 / 320][/code]",
                {"code": _CODE},
                None,
                {"code"},
                id="brackets-in-raw-tag",
            ),
            pytest.param(
                "[code][b]bold[/b][/code]",
                {"code": _CODE, "b": _B},
                None,
                {"code"},
                id="bbcode-in-raw-tag",
            ),
        ],
    )
    def test_well_formed_input_has_no_issues(
        self,
        text: str,
        tags: dict[str, TagDef],
        self_closing_tags: set[str] | None,
        raw_tags: set[str] | None,
    ) -> None:
        """Return no issues for well-formed input."""
        issues = validate(
            text, tags=tags, self_closing_tags=self_closing_tags, raw_tags=raw_tags
        )
        assert issues == []

    @pytest.mark.parametrize(
        ("text", "unknown_tags", "expected"),
        [
            pytest.param(
                "[b]text",
                "passthrough",
                [ValidationIssue("b", "Unclosed tag", 0)],
                id="unclosed",
            ),
            pytest.param(
                "[b][i]text",
                "passthrough",
                [
                    ValidationIssue("b", "Unclosed tag", 0),
                    ValidationIssue("i", "Unclosed tag", 3),
                ],
                id="unclosed-nested",
            ),
            pytest.param(
                "[b][i]text[/b][/i]",
                "passthrough",
                [ValidationIssue("i", "Misnested tag: closed by [/b]", 3)],
                id="mismatched",
            ),
            pytest.param(
                "[i][b]text[/i][/b]",
                "passthrough",
                [ValidationIssue("b", "Misnested tag: closed by [/i]", 3)],
                id="mismatched-names-its-closing-tag",
            ),
            pytest.param(
                "[/b]text",
                "passthrough",
                [ValidationIssue("b", "Orphan closing tag", 0)],
                id="orphan",
            ),
            pytest.param(
                "[/b][i]text",
                "passthrough",
                [
                    ValidationIssue("b", "Orphan closing tag", 0),
                    ValidationIssue("i", "Unclosed tag", 4),
                ],
                id="sorted-by-position",
            ),
            pytest.param(
                "[foo]text[/foo]",
                "error",
                [ValidationIssue("foo", "Unknown tag", 0)],
                id="unknown-error",
            ),
        ],
    )
    def test_reports_issues(
        self,
        text: str,
        unknown_tags: Literal["passthrough", "error"],
        expected: list[ValidationIssue],
    ) -> None:
        """Report every issue, sorted by position."""
        assert validate(text, tags=_TAGS, unknown_tags=unknown_tags) == expected

    def test_cut_link_reports_each_unknown_tag_once(self) -> None:
        """Report an unknown tag inside a cut link once, at its opening tag."""
        issues = validate(
            "[url=x][foo]a\n\nb",
            tags={"url": _B},
            unknown_tags="error",
            ends=TagEnds(frozenset({"url"})),
        )
        assert issues == [
            ValidationIssue("url", "Unclosed tag", 0),
            ValidationIssue("foo", "Unclosed tag", 7),
            ValidationIssue("foo", "Unknown tag", 7),
        ]

    @pytest.mark.parametrize(
        ("profile", "text"),
        [
            ("gazelle", "[*]item1[*]item2"),
            ("phpbb", "[list][*]item1[*]item2[/list]"),
        ],
    )
    def test_profile_list_items_have_no_issues(self, profile: str, text: str) -> None:
        """Treat a profile's ``[*]`` items as self-closing when validating."""
        assert BBCode(profile=profile).validate(text) == []

    @pytest.mark.parametrize("profile", ["gazelle", "common"])
    def test_bracketed_label_is_not_an_unclosed_tag(self, profile: str) -> None:
        """Report nothing for a label such as ``[MP3 / 320]``, which is text."""
        text = "Album [MP3 / 320] done\nnext [b]line[/b]"
        assert BBCode(profile=profile).validate(text) == []


class TestFix:
    """Fix unclosed tags and keep everything else as written."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("[b]text", "[b]text[/b]", id="unclosed"),
            pytest.param("[b][i]text", "[b][i]text[/i][/b]", id="unclosed-nested"),
            pytest.param("[url=x]link", "[url=x]link[/url]", id="unclosed-with-attr"),
            pytest.param("[url=x]link[/url]", "[url=x]link[/url]", id="attr-kept"),
            pytest.param("[/b]text", "[/b]text", id="orphan-kept"),
            pytest.param("[b][/b]", "[b][/b]", id="empty-kept"),
            pytest.param("[i][/i]", "[i][/i]", id="empty-never-reopened-kept"),
            pytest.param("hello", "hello", id="plain-text"),
            pytest.param(
                "[b]x[/b][/b]", "[b]x[/b][/b]", id="close-of-a-closed-tag-kept"
            ),
            pytest.param(
                "[b]x[/i][/b]", "[b]x[/i][/b]", id="orphan-among-misnested-kept"
            ),
        ],
    )
    def test_fixes(self, text: str, expected: str) -> None:
        """Close what is open, and keep closing tags that match nothing open."""
        assert fix(text) == expected

    def test_self_closing_tag_is_kept(self) -> None:
        """Leave a self-closing ``[hr]`` without a closing tag."""
        assert fix("[hr]", self_closing_tags={"hr"}) == "[hr]"

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("[url=x]a\n\nb", "[url=x]a[/url]\n\nb", id="lf"),
            pytest.param("[url=x]a\r\n\r\nb", "[url=x]a[/url]\r\n\r\nb", id="crlf"),
            pytest.param("[url=x]a\r\rb", "[url=x]a[/url]\r\rb", id="cr"),
        ],
    )
    def test_unclosed_paragraph_tag_closes_at_blank_line(
        self, text: str, expected: str
    ) -> None:
        """Close an unclosed link before the first blank line, keeping its breaks."""
        assert fix(text, ends=TagEnds(frozenset({"url"}))) == expected

    def test_raw_link_keeps_its_literal_content(self) -> None:
        """Close a raw link tag at the end, keeping its content literal."""
        bb = BBCode(extra_tags={"x": TagDef(role="link", raw=True)})
        assert bb.fix("[x=y]a\n\n[b]b[/b]") == "[x=y]a\n\n[b]b[/b][/x]"

    def test_blank_line_inside_an_unknown_tag_is_left_alone(self) -> None:
        """Close the link after an unknown tag that holds a blank line, stably."""
        text = "[url=x]a [foo=p\n\nq] z"
        fixed = fix(text, known_tags={"url"}, ends=TagEnds(frozenset({"url"})))
        assert (
            fixed,
            fix(fixed, known_tags={"url"}, ends=TagEnds(frozenset({"url"}))),
        ) == (
            f"{text}[/url]",
            f"{text}[/url]",
        )

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param("[url=x]a\n\nb", id="lf"),
            pytest.param("[url=x]a\r\n\r\nb", id="crlf"),
            pytest.param("[url=x]a\r\rb", id="cr"),
            pytest.param(
                "[url=x]see [list][*]a\n\n[*]b[/list] more",
                id="blank-line-in-a-regex-tag",
            ),
            pytest.param(
                "[b][url=x]a[/b] rest\n\n[list][*]one[/list]", id="reopened-link"
            ),
            pytest.param(
                "[url=x]" + "[b]" * 99 + "[code]a\n\nb[/code] z\n\nw",
                id="raw-content-past-the-cap",
            ),
        ],
    )
    def test_converting_the_fixed_link_renders_the_same(self, text: str) -> None:
        """Render a fixed unclosed link as ``convert`` renders the original."""
        bb = BBCode()
        assert bb.convert(bb.fix(text)) == bb.convert(text)

    def test_blank_line_in_a_regex_tag_does_not_end_the_link(self) -> None:
        """Close the link at the end when its only blank line is a list's."""
        text = "[url=x]see [list][*]a\n\n[*]b[/list] more"
        assert BBCode().fix(text) == f"{text}[/url]"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param(
                "[url=x]" + "[b]" * 99 + "[code]a\n\nb[/code] z\n\nw",
                id="raw-content-past-the-cap",
            ),
            pytest.param(
                "[url=x]" + "[b]" * 99 + "a" + "[i]" * 3 + "\n\nrest",
                id="tags-kept-as-text-past-the-cap",
            ),
        ],
    )
    def test_fixing_past_the_nesting_cap_is_stable(self, text: str) -> None:
        """Fix again without change when the link holds tags past the cap."""
        bb = BBCode()
        fixed = bb.fix(text)
        assert bb.fix(fixed) == fixed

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


_NAMED_ATTR_POSTS = (
    pytest.param('[img width="100"]http://x/a.png[/img]', id="quoted"),
    pytest.param("[img width=100]http://x/a.png[/img]", id="unquoted"),
    pytest.param("[url href='http://x']t[/url]", id="single-quoted"),
    pytest.param('[img width="100" height=50 alt="a b"]u[/img]', id="several"),
    pytest.param('[quote="bob" post=1]text[/quote]', id="value-and-named"),
    pytest.param('[quote name="bob" post=1]text[/quote]', id="named-only-quote"),
    pytest.param("[img=width=100]u[/img]", id="value-that-looks-named"),
    pytest.param('[b][i width="1"]x[/i][/b]', id="nested"),
)


class TestFixKeepsNamedAttributes:
    """Write a tag with named attributes back as the post had it."""

    @pytest.mark.parametrize("text", _NAMED_ATTR_POSTS)
    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_valid_post_is_returned_unchanged(self, profile: str, text: str) -> None:
        """Return a post whose tags are all closed exactly as it came."""
        assert BBCode(profile=profile).fix(text) == text

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                '[img width="100"]u',
                '[img width="100"]u[/img]',
                id="unclosed",
            ),
            pytest.param(
                '[quote="bob" post=1]x',
                '[quote="bob" post=1]x[/quote]',
                id="unclosed-value-and-named",
            ),
            pytest.param(
                '[b][url href="http://x"]t[/b][/url]',
                '[b][url href="http://x"]t[/url][/b]',
                id="reopened-after-misnesting",
            ),
            pytest.param(
                '[b][i width="1"]t[/b] more',
                '[b][i width="1"]t[/i][/b][i width="1"] more[/i]',
                id="reopened-tag-keeps-its-form",
            ),
        ],
    )
    def test_repair_keeps_the_form(self, text: str, expected: str) -> None:
        """Close and reopen a tag with the attribute written as it was."""
        assert BBCode(profile="common").fix(text) == expected

    @pytest.mark.parametrize("text", _NAMED_ATTR_POSTS)
    def test_validate_reports_nothing(self, text: str) -> None:
        """Report no issue for a valid post, as ``fix`` leaves it as it is."""
        bb = BBCode(profile="common")
        assert bb.validate(text) == []

    @pytest.mark.parametrize("text", _NAMED_ATTR_POSTS)
    @pytest.mark.parametrize("profile", ALL_PROFILES)
    def test_fixed_text_converts_the_same(self, profile: str, text: str) -> None:
        """Convert the fixed text as the original."""
        bb = BBCode(profile=profile)
        assert bb.convert(bb.fix(text)) == bb.convert(text)

    @pytest.mark.parametrize(
        ("text", "separator"),
        [
            pytest.param('[img width="100"]u[/img]', " ", id="space"),
            pytest.param('[img=width="100"]u[/img]', "=", id="equals-sign"),
            pytest.param('[quote="bob" post=1]x[/quote]', "=", id="value-and-named"),
        ],
    )
    def test_the_separator_is_kept_in_the_tree(self, text: str, separator: str) -> None:
        """Tell ``[img x]`` from ``[img=x]`` in the tree."""
        node = parse(text)[0]
        assert isinstance(node, TagNode)
        assert node.spaced == (separator == " ")

    def test_the_separator_is_kept_in_a_nested_tag(self) -> None:
        """Keep it on a tag inside another one, which has no attribute."""
        outer = parse('[b][i width="1"]x[/i][/b]')[0]
        assert isinstance(outer, TagNode)
        inner = outer.children[0]
        assert isinstance(inner, TagNode)
        assert (outer.spaced, inner.spaced) == (False, True)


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
            "[b][i]text[/b][/i]",
        ],
    )
    def test_fix_then_validate(self, broken: str) -> None:
        """Produce no issues after fixing broken input."""
        assert validate(fix(broken), tags=_TAGS) == []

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


class TestEmit:
    """Emit nodes back as BBCode."""

    @pytest.mark.parametrize(
        ("nodes", "expected"),
        [
            pytest.param((), "", id="no-nodes"),
            pytest.param((TextNode("hello", 0),), "hello", id="text"),
            pytest.param((TextNode("", 0),), "", id="empty-text"),
            pytest.param(
                (TagNode("b", None, (TextNode("content", 3),), position=0),),
                "[b]content[/b]",
                id="tag",
            ),
            pytest.param(
                (TagNode("url", "x", (TextNode("link", 6),), position=0),),
                "[url=x]link[/url]",
                id="tag-with-attr",
            ),
            pytest.param(
                (TagNode("hr", None, (), self_closing=True, position=0),),
                "[hr]",
                id="self-closing",
            ),
            pytest.param(
                (
                    TagNode(
                        "img",
                        'width="100"',
                        (TextNode("a.png", 18),),
                        position=0,
                        spaced=True,
                    ),
                ),
                '[img width="100"]a.png[/img]',
                id="tag-with-named-attr",
            ),
            pytest.param(
                (
                    TagNode(
                        "img", "alt=x", (), self_closing=True, position=0, spaced=True
                    ),
                ),
                "[img alt=x]",
                id="self-closing-with-named-attr",
            ),
            pytest.param(
                (TagNode("img", "alt=x", (), self_closing=True, position=0),),
                "[img=alt=x]",
                id="value-that-looks-like-a-named-attr",
            ),
            pytest.param(
                (TagNode("img", "photo.jpg", (), self_closing=True, position=0),),
                "[img=photo.jpg]",
                id="self-closing-with-attr",
            ),
            pytest.param(
                (
                    TagNode(
                        "b",
                        None,
                        (TagNode("i", None, (TextNode("text", 6),), position=3),),
                        position=0,
                    ),
                ),
                "[b][i]text[/i][/b]",
                id="nested",
            ),
            pytest.param(
                (
                    TextNode("before ", 0),
                    TagNode("b", None, (TextNode("bold", 10),), position=7),
                    TextNode(" after", 18),
                ),
                "before [b]bold[/b] after",
                id="text-and-tags",
            ),
        ],
    )
    def test_emits(self, nodes: tuple[Node, ...], expected: str) -> None:
        """Write each node as the BBCode it was parsed from."""
        assert emit_bbcode(nodes) == expected


def _shape(nodes: tuple[Node, ...]) -> list[object]:
    """Return a tree without positions, so trees parsed from two texts compare."""
    return [
        node.text
        if isinstance(node, TextNode)
        else (node.name, node.attr, _shape(node.children))
        for node in nodes
    ]


class TestFixItemsInSeveralContainers:
    """Write an item that belongs to several containers as it does one."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("[ol][li]a[li]b", "[ol][li]a[li]b[/ol]", id="unclosed-ol"),
            pytest.param(
                "[ul][li]a[ol][li]b[/ol][li]c[/ul]",
                "[ul][li]a[ol][li]b[/ol][li]c[/ul]",
                id="nested",
            ),
        ],
    )
    def test_fixes(self, text: str, expected: str) -> None:
        """Close the container and keep the items' implicit ends implicit."""
        items = {"li": ItemRule("ul", also=("ol",))}
        assert fix(text, items=items) == expected
        assert validate(expected, tags=_TAGS, items=items) == []


class TestFixItems:
    """Write items back with a closing tag only where they need one."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("[list][*]a[*]b[/list]", "[list][*]a[*]b[/list]", id="list"),
            pytest.param("[list][*]a[*]b", "[list][*]a[*]b[/list]", id="unclosed-list"),
            pytest.param(
                "[list][*]a[/*][*]b[/*][/list]",
                "[list][*]a[*]b[/list]",
                id="closing-tags-not-needed",
            ),
            pytest.param(
                "[list][*]a[/*] x[*]b[/list]",
                "[list][*]a[/*] x[*]b[/list]",
                id="closing-tag-before-content-outside-items",
            ),
            pytest.param("[#]a\n[#]b", "[#]a\n[#]b", id="line-items"),
            pytest.param("[#]a[/#] b", "[#]a[/#] b", id="line-item-before-text"),
            pytest.param("[*]a\nb", "[*]a\nb", id="item-outside-list"),
            pytest.param(
                "[list][*]a[/*]\nb[*]c[/list]",
                "[list][*]a[/*]\nb[*]c[/list]",
                id="closing-tag-before-a-line-break-in-a-list",
            ),
            pytest.param(
                "[list][*][b]a[*]b[/list]",
                "[list][*][b]a[/b][*]b[/list]",
                id="tag-left-open-in-an-item",
            ),
            pytest.param(
                "[list][*]a[list][*]b[*]c[/list][*]d[/list]",
                "[list][*]a[list][*]b[*]c[/list][*]d[/list]",
                id="nested",
            ),
        ],
    )
    def test_fixes(self, text: str, expected: str) -> None:
        """Close the containers, and keep the items' implicit ends implicit."""
        assert fix(text, items=_ITEMS) == expected

    @pytest.mark.parametrize(
        "build",
        [
            pytest.param(lambda n: "[list]" + "[*]x" * n + "[/list]", id="items"),
            pytest.param(lambda n: "[list]" + "[*]x[/*]" * n, id="closed-items"),
            pytest.param(lambda n: "[#]x\n" * n, id="line-items"),
        ],
    )
    def test_time_is_linear(self, build: Callable[[int], str]) -> None:
        """Fix many items in time that grows linearly with their number."""
        assert_scales_linearly(
            build, lambda text: fix(text, items=_ITEMS), small=2_000, large=16_000
        )

    @pytest.mark.parametrize(
        "text",
        [
            "[list][*]a[li]b[/li][*]c[/list]",
            "[#]a[li]b[/li]\nc",
            "[list][*]a[ul][li]b[*]c[/list]",
            "[list][*]a[/*] x[*]b",
            "[b][*]a[/*]x[/b]",
        ],
    )
    def test_fixed_text_parses_into_the_same_tree(self, text: str) -> None:
        """Write items back so that parsing the result gives the tree that was fixed."""
        fixed = fix(text, items=_ITEMS)
        before = parse(text, items=_ITEMS, repair=Repair.REOPEN | Repair.CLOSE_TEXT)
        after = parse(fixed, items=_ITEMS, repair=Repair.REOPEN | Repair.CLOSE_TEXT)
        assert _shape(after) == _shape(before)

    @pytest.mark.parametrize(
        "text",
        [
            "[list][*]a[/*] x[*]b",
            "[*][b]a[*]b[/b]",
            "[list]x[*]a[list][*]b",
            "[b][*]a[/b]c[#]d\ne",
        ],
    )
    def test_fixing_twice_changes_nothing(self, text: str) -> None:
        """Give text that fixing again leaves as it is."""
        once = fix(text, items=_ITEMS)
        assert fix(once, items=_ITEMS) == once


class TestRecoveryInfo:
    """Test RecoveryInfo callback from parser."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "[b]text", [RecoveryInfo("b", "Unclosed tag", 0)], id="unclosed"
            ),
            pytest.param(
                "[/b]", [RecoveryInfo("b", "Orphan closing tag", 0)], id="orphan"
            ),
            pytest.param(
                "[b][i]text[/b]",
                [RecoveryInfo("i", "Misnested tag: closed by [/b]", 3)],
                id="mismatched",
            ),
        ],
    )
    def test_callback_receives_each_recovery(
        self, text: str, expected: list[RecoveryInfo]
    ) -> None:
        """Call ``on_recovery`` once for each repair, with its tag and position."""
        recoveries: list[RecoveryInfo] = []
        parse(text, on_recovery=recoveries.append)
        assert recoveries == expected
