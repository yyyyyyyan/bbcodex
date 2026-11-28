"""Test AST node types."""

import dataclasses

import pytest

from bbcodex.ast import Node, TagNode, TextNode


class TestTagNodeDefaults:
    """Test the fields a TagNode may leave out."""

    def test_open_tag_at_the_start(self) -> None:
        """Make a TagNode an opening tag at offset 0 unless told otherwise."""
        assert TagNode("b", None, ()) == TagNode(
            "b", None, (), self_closing=False, position=0
        )


class TestEquality:
    """Verify structural equality via frozen dataclass."""

    def test_same_fields_are_equal(self) -> None:
        """Compare nodes built from the same values as equal, children included."""
        assert TagNode("b", None, (TextNode("x", 3),), position=0) == TagNode(
            "b", None, (TextNode("x", 3),), position=0
        )

    @pytest.mark.parametrize(
        ("a", "b"),
        [
            pytest.param(TextNode("a", 0), TextNode("b", 0), id="text"),
            pytest.param(TextNode("a", 0), TextNode("a", 1), id="position"),
            pytest.param(
                TagNode("b", None, (TextNode("x", 3),), position=0),
                TagNode("b", None, (TextNode("y", 3),), position=0),
                id="children",
            ),
        ],
    )
    def test_different_fields_are_not_equal(self, a: Node, b: Node) -> None:
        """Tell apart nodes that differ in one field."""
        assert a != b


class TestFrozen:
    """Verify frozen enforcement prevents mutation."""

    def test_text_node_frozen(self) -> None:
        """Reject assignment to TextNode fields."""
        node = TextNode("hello", 0)
        with pytest.raises(dataclasses.FrozenInstanceError):
            node.text = "bye"  # ty: ignore[invalid-assignment]

    def test_tag_node_name_frozen(self) -> None:
        """Reject assignment to TagNode.name."""
        node = TagNode("b", None, (), position=0)
        with pytest.raises(dataclasses.FrozenInstanceError):
            node.name = "i"  # ty: ignore[invalid-assignment]

    def test_tag_node_children_frozen(self) -> None:
        """Reject assignment to TagNode.children."""
        node = TagNode("b", None, (), position=0)
        with pytest.raises(dataclasses.FrozenInstanceError):
            node.children = (TextNode("x", 0),)  # ty: ignore[invalid-assignment]
