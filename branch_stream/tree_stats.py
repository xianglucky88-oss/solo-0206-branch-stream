from dataclasses import dataclass
from .branch_totals import branch_totals
from .depth import depth
from .leaves import leaves

@dataclass(frozen=True, slots=True)
class TreeStats:
    leaves: int
    depth: int
    length: float
    missing_lengths: int

def summarize(root):
    return TreeStats(len(leaves(root)), depth(root), *branch_totals(root))
