"""Resource-bounded helpers for parsing untrusted JSON/YAML documents."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import yaml
from yaml.events import AliasEvent, MappingStartEvent, SequenceStartEvent
from yaml.nodes import MappingNode, SequenceNode


class ParseLimitError(ValueError):
    """Raised when untrusted structured input exceeds a configured parse budget."""


def check_text_size(text: str, *, max_bytes: int, source_name: str) -> None:
    """Reject text larger than the byte budget before handing it to a parser."""
    if len(text) > max_bytes:
        raise ParseLimitError(
            f"{source_name} exceeds maximum input size of {max_bytes} bytes."
        )
    try:
        text_size = len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ParseLimitError(f"{source_name} is not valid UTF-8 text.") from exc
    if text_size > max_bytes:
        raise ParseLimitError(
            f"{source_name} exceeds maximum input size of {max_bytes} bytes."
        )


def _children(value: Any) -> Iterator[Any]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield item
    elif isinstance(value, (list, tuple, set, frozenset)):
        yield from value


def check_value_tree(
    root: Any,
    *,
    max_nodes: int,
    max_depth: int,
    max_expanded_bytes: int | None = None,
    string_expansion: int = 1,
    source_name: str,
) -> None:
    """Bound expanded tree work and reject recursive object graphs without copying."""
    count = 0
    expanded_bytes = 0
    active: set[int] = set()

    def count_node(value: Any, depth: int) -> None:
        nonlocal count, expanded_bytes
        count += 1
        if count > max_nodes:
            raise ParseLimitError(
                f"{source_name} exceeds maximum expanded node count of {max_nodes}."
            )
        if depth > max_depth:
            raise ParseLimitError(
                f"{source_name} exceeds maximum nesting depth of {max_depth}."
            )
        if max_expanded_bytes is not None:
            expanded_bytes += 4
            if isinstance(value, str):
                expanded_bytes += len(value) * string_expansion
            elif isinstance(value, bytes):
                expanded_bytes += len(value) * string_expansion
            elif isinstance(value, int) and not isinstance(value, bool):
                try:
                    expanded_bytes += len(str(value))
                except ValueError as exc:
                    raise ParseLimitError(
                        f"{source_name} contains a number too large to process safely."
                    ) from exc
            elif isinstance(value, float):
                expanded_bytes += 32
            if expanded_bytes > max_expanded_bytes:
                raise ParseLimitError(
                    f"{source_name} exceeds maximum expanded parse work of "
                    f"{max_expanded_bytes} bytes."
                )

    # Use an explicit stack of iterators so a wide alias-expanded mapping cannot allocate a
    # second, potentially much larger, list of pending nodes.
    def walk() -> None:
        count_node(root, 0)
        if not isinstance(root, (dict, list, tuple, set, frozenset)):
            return

        active.add(id(root))
        stack: list[tuple[Iterator[Any], int, int]] = [(_children(root), id(root), 0)]
        while stack:
            child_iter, parent_id, parent_depth = stack[-1]
            try:
                child = next(child_iter)
            except StopIteration:
                active.remove(parent_id)
                stack.pop()
                continue

            child_depth = parent_depth + 1
            count_node(child, child_depth)
            if isinstance(child, (dict, list, tuple, set, frozenset)):
                child_id = id(child)
                if child_id in active:
                    raise ParseLimitError(
                        f"{source_name} contains a recursive alias or object cycle."
                    )
                active.add(child_id)
                stack.append((_children(child), child_id, child_depth))

    # Kept as a local helper to make the traversal iterative even for direct Python callers.
    walk()


def safe_load_yaml(
    text: str,
    *,
    source_name: str,
    max_bytes: int,
    max_nodes: int,
    max_aliases: int,
    max_merge_pairs: int,
    max_depth: int,
) -> Any:
    """Load YAML with limits on bytes, parser nodes, aliases, and collection nesting."""
    check_text_size(text, max_bytes=max_bytes, source_name=source_name)

    class BoundedSafeLoader(yaml.SafeLoader):
        def __init__(self, stream: str) -> None:
            super().__init__(stream)
            self._bounded_node_count = 0
            self._bounded_alias_count = 0
            self._bounded_merge_pairs = 0
            self._bounded_collection_depth = 0

        def compose_node(self, parent: Any, index: Any) -> Any:
            if self.check_event(AliasEvent):
                self._bounded_alias_count += 1
                if self._bounded_alias_count > max_aliases:
                    raise ParseLimitError(
                        f"{source_name} exceeds maximum YAML alias count of {max_aliases}."
                    )
                return super().compose_node(parent, index)

            self._bounded_node_count += 1
            if self._bounded_node_count > max_nodes:
                raise ParseLimitError(
                    f"{source_name} exceeds maximum YAML node count of {max_nodes}."
                )

            event = self.peek_event()
            is_collection = isinstance(event, (MappingStartEvent, SequenceStartEvent))
            if is_collection:
                self._bounded_collection_depth += 1
                if self._bounded_collection_depth > max_depth:
                    raise ParseLimitError(
                        f"{source_name} exceeds maximum nesting depth of {max_depth}."
                    )
            try:
                return super().compose_node(parent, index)
            finally:
                if is_collection:
                    self._bounded_collection_depth -= 1

        def flatten_mapping(self, node: MappingNode) -> None:
            for key_node, value_node in node.value:
                if key_node.tag != "tag:yaml.org,2002:merge":
                    continue
                if isinstance(value_node, MappingNode):
                    self._bounded_merge_pairs += len(value_node.value)
                elif isinstance(value_node, SequenceNode):
                    self._bounded_merge_pairs += sum(
                        len(item.value) for item in value_node.value if isinstance(item, MappingNode)
                    )
                if self._bounded_merge_pairs > max_merge_pairs:
                    raise ParseLimitError(
                        f"{source_name} exceeds maximum YAML merge expansion of "
                        f"{max_merge_pairs} mapping entries."
                    )
            super().flatten_mapping(node)

    return yaml.load(text, Loader=BoundedSafeLoader)
