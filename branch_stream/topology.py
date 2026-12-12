from dataclasses import dataclass

from .clade_masks import clade_masks


@dataclass(frozen=True, slots=True)
class SplitDifference:
    side: tuple[str, ...]
    conflicts_with: tuple[str, ...] | None


@dataclass(frozen=True, slots=True)
class TopologyComparison:
    leaves: tuple[str, ...]
    shared: int
    left_only: tuple[SplitDifference, ...]
    right_only: tuple[SplitDifference, ...]

    @property
    def distance(self):
        return len(self.left_only) + len(self.right_only)

    @property
    def compatible(self):
        return all(delta.conflicts_with is None for delta in (*self.left_only, *self.right_only))


def _splits(universe, clades, root_anchor):
    result = set()
    for clade in clades:
        side = universe ^ clade if clade & root_anchor else clade
        if side.bit_count() < 2 or side == universe:
            continue
        if root_anchor and (universe ^ side).bit_count() < 2:
            continue
        result.add(side)
    return result


def _display(mask, labels):
    return tuple(label for label, bit in labels if mask & bit)


def _disagreements(differences, others, labels):
    ordered = sorted((_display(mask, labels), mask) for mask in differences)
    witnesses = sorted((_display(mask, labels), mask) for mask in others)
    for side, mask in ordered:
        conflict = next((other for other, b in witnesses if mask & b and mask & ~b and b & ~mask), None)
        yield SplitDifference(side, conflict)


def compare_topologies(left, right, *, rooted=True):
    """Compare exact nontrivial splits of trees with the same named leaves."""
    bits = {}
    left_leaves, left_clades = clade_masks(left, bits)
    right_leaves, right_clades = clade_masks(right, bits)
    labels = tuple(sorted(bits.items()))
    if left_leaves != right_leaves:
        raise ValueError(f'leaf sets differ: {_display(left_leaves ^ right_leaves, labels)!r}')
    anchor = 0 if rooted else labels[0][1]
    first = _splits(left_leaves, left_clades, anchor)
    second = _splits(right_leaves, right_clades, anchor)
    left_only, right_only = first - second, second - first
    # A split common to both trees is compatible with both sides, so only
    # unmatched splits can serve as conflict witnesses.
    return TopologyComparison(
        tuple(label for label, _ in labels), len(first & second),
        tuple(_disagreements(left_only, right_only, labels)),
        tuple(_disagreements(right_only, left_only, labels)),
    )
