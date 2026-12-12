from collections.abc import Iterator
from dataclasses import dataclass

from .node import Node


@dataclass(slots=True)
class _Frame:
    remaining: Iterator[Node]
    mask: int = 0


def _leaf_bit(node, labels, seen):
    if node.label is None:
        raise ValueError('topology comparison requires named leaves')
    bit = labels.get(node.label)
    if bit is None:
        labels[node.label] = bit = 1 << len(labels)
    if seen & bit:
        raise ValueError(f'duplicate leaf label: {node.label!r}')
    return bit


def clade_masks(root, labels):
    """Accumulate subtree masks with an explicit postorder stack."""
    masks = set()
    seen = 0
    stack = [_Frame(iter((root,)))]
    while stack:
        frame = stack[-1]
        node = next(frame.remaining, None)
        if node is None:
            stack.pop()
            if stack:
                masks.add(frame.mask)
                stack[-1].mask |= frame.mask
        elif node.children:
            stack.append(_Frame(iter(node.children)))
        else:
            bit = _leaf_bit(node, labels, seen)
            seen |= bit
            frame.mask |= bit
    return seen, masks
