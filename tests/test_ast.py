"""Test AST node types."""

import dataclasses

import pytest

from bbcodex.ast import Node, TagNode, TextNode


class TestTextNodeConstruction:
    """Test TextNode construction and field access."""

    def test_basic_construction(self) -> None:
        """Store text and position in TextNode."""
        node = TextNode("hello", 0)
        assert node.text == "hello"
        assert node.position == 0

    def test_different_position(self) -> None:
        """Accept non-zero position in TextNode."""
        pos = 42
        node = TextNode("world", pos)
        assert node.text == "world"
        assert node.position == pos


class TestTagNodeConstruction:
    """Test TagNode construction and field access."""

    def test_basic_tag(self) -> None:
        """Create TagNode with children and no attribute."""
        child = TextNode("hello", 3)
        node = TagNode("b", None, (child,), position=0)
        assert node.name == "b"
        assert node.attr is None
        assert node.children == (child,)
        assert node.self_closing is False
        assert node.position == 0

    def test_tag_with_attribute(self) -> None:
        """Create TagNode with attribute value."""
        child = TextNode("link", 27)
        node = TagNode("url", "https://example.com", (child,), position=0)
        assert node.attr == "https://example.com"

    def test_self_closing_tag(self) -> None:
        """Create self-closing tag like [hr]."""
        node = TagNode("hr", None, (), self_closing=True, position=0)
        assert node.self_closing is True
        assert node.children == ()

    def test_empty_children(self) -> None:
        """Create tag with no children."""
        node = TagNode("b", None, (), position=0)
        assert node.children == ()


class TestEquality:
    """Verify structural equality via frozen dataclass."""

    def test_identical_text_nodes_equal(self) -> None:
        """Compare two TextNodes with same values as equal."""
        assert TextNode("a", 0) == TextNode("a", 0)

    def test_different_text_nodes_not_equal(self) -> None:
        """Distinguish TextNodes with different text."""
        assert TextNode("a", 0) != TextNode("b", 0)

    def test_identical_tag_nodes_equal(self) -> None:
        """Compare two TagNodes with same values as equal."""
        a = TagNode("b", None, (TextNode("x", 3),), position=0)
        b = TagNode("b", None, (TextNode("x", 3),), position=0)
        assert a == b

    def test_different_children_not_equal(self) -> None:
        """Distinguish TagNodes with different children."""
        a = TagNode("b", None, (TextNode("x", 3),), position=0)
        b = TagNode("b", None, (TextNode("y", 3),), position=0)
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


class TestNesting:
    """Test nested tag structures."""

    def test_nested_tags(self) -> None:
        """Nest TagNode inside another TagNode."""
        inner = TagNode("i", None, (TextNode("hello", 6),), position=3)
        outer = TagNode("b", None, (inner,), position=0)
        assert outer.children == (inner,)
        assert outer.children[0] == inner

    def test_mixed_children(self) -> None:
        """Mix TextNode and TagNode children in a TagNode."""
        text = TextNode("before ", 3)
        tag = TagNode("i", None, (TextNode("italic", 13),), position=10)
        outer = TagNode("b", None, (text, tag), position=0)
        expected_children = 2
        assert len(outer.children) == expected_children
        assert isinstance(outer.children[0], TextNode)
        assert isinstance(outer.children[1], TagNode)


class TestTypeAlias:
    """Verify Node type alias accepts both node types."""

    def test_text_node_is_node(self) -> None:
        """Accept TextNode as a valid Node."""
        node: Node = TextNode("hello", 0)
        assert isinstance(node, TextNode)

    def test_tag_node_is_node(self) -> None:
        """Accept TagNode as a valid Node."""
        node: Node = TagNode("b", None, (), position=0)
        assert isinstance(node, TagNode)
