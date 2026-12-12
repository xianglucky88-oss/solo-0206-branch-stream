import json

from .node import Node


def _check_path(root, path):
    node = root
    for index in path:
        if not isinstance(index, int) or isinstance(index, bool) or index < 0 \
                or index >= len(node.children):
            raise KeyError(f'no node at path {path!r}')
        node = node.children[index]


def set_annotation(root, path, fields):
    """Return a tree with ``fields`` attached as the node annotation at ``path``.

    ``fields`` must be a JSON object; its value types are preserved. The
    original tree is never mutated. An empty dict stores an explicit empty
    annotation, which round-trips as ``[&{}]``.
    """
    _check_path(root, path)
    if not isinstance(fields, dict):
        raise TypeError('annotation fields must be a dict')
    json.dumps(fields, ensure_ascii=False)  # fail early on non-JSON values

    def rebuild(node, remaining):
        if not remaining:
            return Node(node.label, node.length, node.children, dict(fields))
        head, *rest = remaining
        children = tuple(
            rebuild(child, rest) if i == head else child
            for i, child in enumerate(node.children)
        )
        return Node(node.label, node.length, children, node.note)

    return rebuild(root, tuple(path))


def delete_annotation(root, path):
    """Return a tree with the annotation at ``path`` removed.

    Removing an absent annotation is a no-op. Deletion is distinct from an
    empty annotation: the node then serializes without any ``[& ... ]`` span.
    """
    _check_path(root, path)

    def rebuild(node, remaining):
        if not remaining:
            return Node(node.label, node.length, node.children, None)
        head, *rest = remaining
        children = tuple(
            rebuild(child, rest) if i == head else child
            for i, child in enumerate(node.children)
        )
        return Node(node.label, node.length, children, node.note)

    return rebuild(root, tuple(path))
