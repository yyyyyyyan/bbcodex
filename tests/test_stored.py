"""Test the decoders that turn a platform's stored form back into typed BBCode."""

from __future__ import annotations

import pytest

from bbcodex.stored import decode_phpbb, STORED_FORMS
from tests.conftest import assert_scales_linearly

_UID = "1abcd2ef"
_SMILE = (
    '<!-- s:) --><img src="{SMILIES_PATH}/icon_e_smile.gif" alt=":)" '
    'title="Smile" /><!-- s:) -->'
)


def test_phpbb_is_a_stored_form() -> None:
    """Name the phpBB decoder ``phpbb``, the value of the profile's ``stored_form``."""
    assert STORED_FORMS["phpbb"] is decode_phpbb


class TestPhpbbTags:
    """Take the post's id off the tags that phpBB 3.0 and 3.1 store."""

    @pytest.mark.parametrize(
        ("stored", "typed"),
        [
            pytest.param(f"[b:{_UID}]bold[/b:{_UID}]", "[b]bold[/b]", id="tag"),
            pytest.param(
                f"[quote=&quot;bob&quot;:{_UID}]hi[/quote:{_UID}]",
                '[quote="bob"]hi[/quote]',
                id="quoted-attribute",
            ),
            pytest.param(
                f"[url=http&#58;//example&#46;com/:{_UID}]x[/url:{_UID}]",
                "[url=http://example.com/]x[/url]",
                id="url-attribute",
            ),
            pytest.param(
                f"[list:{_UID}][*:{_UID}]a[/*:m:{_UID}][*:{_UID}]b[/*:m:{_UID}]"
                f"[/list:u:{_UID}]",
                "[list][*]a[*]b[/list]",
                id="unordered-list",
            ),
            pytest.param(
                f"[list=1:{_UID}][*:{_UID}]a[/*:m:{_UID}][/list:o:{_UID}]",
                "[list=1][*]a[/list]",
                id="ordered-list",
            ),
            pytest.param(
                f"[list:{_UID}][*:{_UID}]a[/*:{_UID}][/list:u:{_UID}]",
                "[list][*]a[/*][/list]",
                id="typed-item-closer-stays",
            ),
            pytest.param(
                f"[code:{_UID}]&#91;b&#93;x&#58;y&#46; &lt;p&gt;[/code:{_UID}]",
                "[code][b]x:y. <p>[/code]",
                id="code",
            ),
            pytest.param(
                f"[attachment=0:{_UID}]<!-- ia0 -->a.png<!-- ia0 -->"
                f"[/attachment:{_UID}]",
                "[attachment=0]a.png[/attachment]",
                id="attachment",
            ),
        ],
    )
    def test_tag(self, stored: str, typed: str) -> None:
        """Return each tag as typed, with its id and the added item closers gone."""
        assert decode_phpbb(stored) == typed

    @pytest.mark.parametrize(
        ("stored", "typed"),
        [
            pytest.param(
                f"[b:{_UID}]x[/b:{_UID}] [i:{_UID}]y[/i:{_UID}] [/b:zzzzzzzz]",
                "[b]x[/b] [i]y[/i] [/b:zzzzzzzz]",
                id="typed-closer-with-another-id",
            ),
            pytest.param(
                f"[code:{_UID}]&#91;/b&#58;zzzzzzzz&#93;[/code:{_UID}]",
                "[code][/b:zzzzzzzz][/code]",
                id="closer-in-code",
            ),
            pytest.param(
                f"Type [/b:zzzzz] to close. [b:{_UID}]x[/b:{_UID}]",
                "Type [/b:zzzzz] to close. [b]x[/b]",
                id="tie-goes-to-the-id-on-more-tags",
            ),
        ],
    )
    def test_id_is_the_one_most_tags_carry(self, stored: str, typed: str) -> None:
        """Keep typed text that looks like a tag with another id."""
        assert decode_phpbb(stored) == typed

    @pytest.mark.parametrize(
        ("stored", "typed"),
        [
            pytest.param(f"time:{_UID}", f"time:{_UID}", id="no-tags"),
            pytest.param(
                f"[b:{_UID}]time:{_UID}[/b:{_UID}]",
                f"[b]time:{_UID}[/b]",
                id="in-a-tag",
            ),
        ],
    )
    def test_typed_id_stays(self, stored: str, typed: str) -> None:
        """Take the id off the end of each tag only, not out of typed text."""
        assert decode_phpbb(stored) == typed


class TestPhpbbHtml:
    """Turn the HTML and the entities that phpBB stores back into typed text."""

    @pytest.mark.parametrize(
        ("stored", "typed"),
        [
            pytest.param("a &amp;lt; b &quot;c&quot;", 'a &lt; b "c"', id="entities"),
            pytest.param("&#128512;", "\U0001f600", id="numeric-entity"),
            pytest.param("a<br />b", "a\nb", id="line-break"),
            pytest.param(f"Hi {_SMILE}!", "Hi :)!", id="smiley"),
            pytest.param(
                '<!-- s:&gt; --><img src="{SMILIES_PATH}/x.gif" alt=":&gt;" />'
                "<!-- s:&gt; -->",
                ":>",
                id="smiley-with-entity",
            ),
            pytest.param(
                '<!-- m --><a class="postlink" href="http://e.com/?a=1&amp;b=2">'
                "http://e.com/?a=1&amp;b=2</a><!-- m -->",
                "http://e.com/?a=1&b=2",
                id="url",
            ),
            pytest.param(
                '<!-- m --><a class="postlink" href="http://e.com/aaaaaaaaaa">'
                "http://e.com/a ... a</a><!-- m -->",
                "http://e.com/aaaaaaaaaa",
                id="shortened-url",
            ),
            pytest.param(
                '<!-- w --><a class="postlink" href="http://www.e.com">www.e.com</a>'
                "<!-- w -->",
                "www.e.com",
                id="www-address",
            ),
            pytest.param(
                '<!-- w --><a class="postlink" href="http://www.e.com/aaaaaaaaaa">'
                "www.e.com/a ... a</a><!-- w -->",
                "www.e.com/aaaaaaaaaa",
                id="shortened-www-address",
            ),
            pytest.param(
                '<!-- e --><a href="mailto:a@e.com">a@e.com</a><!-- e -->',
                "a@e.com",
                id="email",
            ),
            pytest.param(
                '<!-- l --><a class="postlink-local" href="http://f.example/t.php?t=1'
                '&amp;sid=0123456789abcdef0123456789abcdef">t.php?t=1</a><!-- l -->',
                "http://f.example/t.php?t=1",
                id="local-link-without-session",
            ),
            pytest.param("<!-- m -->text<!-- m -->", "text", id="unknown-shape"),
            pytest.param("a <!-- x > b", "a  b", id="unended-comment-is-a-tag"),
            pytest.param("a < b", "a < b", id="unended-tag"),
            pytest.param("a\xa0b", "a\xa0b", id="nbsp-outside-code"),
        ],
    )
    def test_html(self, stored: str, typed: str) -> None:
        """Return the text that phpBB's edit box shows, decoded once."""
        assert decode_phpbb(stored) == typed

    def test_highlighted_code_gets_its_spaces_back(self) -> None:
        """Strip the highlighting of ``[code=php]``, with each ``&nbsp;`` a space."""
        stored = (
            f'[code=php:{_UID}]<span class="syntaxdefault">$a&nbsp;=&nbsp;1;<br />'
            f"echo&nbsp;$a;</span>[/code:{_UID}] a&nbsp;b"
        )
        assert decode_phpbb(stored) == "[code=php]$a = 1;\necho $a;[/code] a\xa0b"

    def test_unclosed_code_keeps_its_nbsp(self) -> None:
        """Leave ``&nbsp;`` a no-break space after a code block with no end."""
        stored = f"[b:{_UID}]x[/b:{_UID}][code=php:{_UID}]a&nbsp;b"
        assert decode_phpbb(stored) == "[b]x[/b][code=php]a\xa0b"


class TestPhpbbXml:
    """Turn the XML that phpBB 3.2 and later store back into typed text."""

    @pytest.mark.parametrize(
        ("stored", "typed"),
        [
            pytest.param("<t>plain text</t>", "plain text", id="plain"),
            pytest.param("<t>a<br/>\nb</t>", "a\nb", id="line-break"),
            pytest.param(
                "<r><B><s>[b]</s>bold<e>[/b]</e></B></r>", "[b]bold[/b]", id="tag"
            ),
            pytest.param(
                '<r><QUOTE author="bob"><s>[quote="bob"]</s>hi<e>[/quote]</e>'
                "</QUOTE></r>",
                '[quote="bob"]hi[/quote]',
                id="quote",
            ),
            pytest.param(
                "<r><LIST><s>[list]</s><i>\n</i><LI><s>[*]</s>a</LI><i>\n</i>"
                "<e>[/list]</e></LIST></r>",
                "[list]\n[*]a\n[/list]",
                id="list",
            ),
            pytest.param(
                '<r>Hi <E>:)</E> <URL url="http://e.com/">http://e.com/</URL></r>',
                "Hi :) http://e.com/",
                id="smiley-and-link",
            ),
            pytest.param(
                "<t>a &lt;b&gt; &amp;amp; &quot;c&quot; &#128512;</t>",
                'a <b> &amp; "c" \U0001f600',
                id="entities-once",
            ),
            pytest.param(
                '<r xmlns:html="urn:x"><B><s>[b]</s>x<e>[/b]</e></B></r>',
                "[b]x[/b]",
                id="namespaced-root",
            ),
            pytest.param("<r>a < b</r>", "a < b", id="lt-before-space"),
            pytest.param(
                '<r><URL url="http://a/?a>b">t</URL></r>', "t", id="gt-in-quotes"
            ),
            pytest.param("<r>a <b c", "a ", id="unended-tag"),
            pytest.param("<r>a <b c='x>", "a ", id="unended-quote"),
        ],
    )
    def test_xml(self, stored: str, typed: str) -> None:
        """Remove the tags and decode the entities once."""
        assert decode_phpbb(stored) == typed

    @pytest.mark.parametrize(
        ("stored", "typed"),
        [
            pytest.param(
                f"{_SMILE}[b:{_UID}]x[/b:{_UID}]", ":)[b]x[/b]", id="legacy-smiley"
            ),
            pytest.param("<rx>[b]x[/b]", "[b]x[/b]", id="other-tag"),
            pytest.param(" <t>x</t>", " x", id="space-first"),
        ],
    )
    def test_other_starts_are_legacy(self, stored: str, typed: str) -> None:
        """Read a post that doesn't start with ``<r>`` or ``<t>`` as the older form."""
        assert decode_phpbb(stored) == typed

    def test_xml_keeps_typed_text_like_a_tag_id(self) -> None:
        """Take no id off typed text in XML, which never carries one."""
        stored = "<t>[b:1abcd2ef]x[/b:1abcd2ef]</t>"
        assert decode_phpbb(stored) == "[b:1abcd2ef]x[/b:1abcd2ef]"


@pytest.mark.parametrize(
    ("start", "unit"),
    [
        pytest.param("", "<!-- >", id="unended-comments"),
        pytest.param("", "<!-- m -->", id="comments"),
        pytest.param("", _SMILE[:-11], id="unended-smilies"),
        pytest.param("", "<", id="unended-tags"),
        pytest.param("", "[/b:", id="unended-closers"),
        pytest.param("", f"[code=php:{_UID}]&nbsp;[/b:{_UID}]", id="unended-code"),
        pytest.param("", f"[b:{_UID}]x[/b:{_UID}]{_SMILE}", id="tags-and-smilies"),
        pytest.param("<r>", "<", id="xml-unended-tags"),
        pytest.param("<r>", "< ", id="xml-lt-before-space"),
        pytest.param("<r>", '<a b="', id="xml-unended-quotes"),
        pytest.param("<r>", "<B><s>[b]</s>x", id="xml-tags"),
        pytest.param("<r>", "&amp;&#", id="xml-entities"),
    ],
)
def test_time_is_linear(start: str, unit: str) -> None:
    """Decode adversarial input of either form in time linear in its length."""
    assert_scales_linearly(
        lambda n: start + unit * n, decode_phpbb, small=2_000, large=8_000
    )
