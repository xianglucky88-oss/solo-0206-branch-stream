from dataclasses import dataclass
from .branch_totals import branch_totals
from .depth import depth
from .exact import BudgetComparison, BudgetRelation, ExactNumber
from .leaves import leaves


@dataclass(frozen=True, slots=True)
class TreeStats:
    """Shape and length statistics for one tree.

    ``length`` is a binary float for ordinary trees and an
    :class:`~branch_stream.exact.ExactNumber` for archive trees (or whenever
    a budget is supplied).  ``comparison`` is populated when a budget was
    given.  ``missing_lengths`` counts non-root branches with no length and
    is never folded into the total.
    """

    leaves: int
    depth: int
    length: float | ExactNumber
    missing_lengths: int
    comparison: BudgetComparison | None = None
    known_lengths: int | None = None

    @property
    def total(self):
        if isinstance(self.length, ExactNumber):
            return self.length
        return ExactNumber.parse(repr(float(self.length)))

    @property
    def known(self):
        return self.known_lengths

    @property
    def missing(self):
        return self.missing_lengths

    @property
    def budget(self):
        return None if self.comparison is None else self.comparison.budget

    @property
    def relation(self):
        return None if self.comparison is None else self.comparison.relation

    @property
    def status(self):
        relation = self.relation
        return None if relation is None else relation.value

    @property
    def total_less_than_budget(self):
        return self.relation is BudgetRelation.LESS

    @property
    def exactly_on_budget(self):
        return self.relation is BudgetRelation.EQUAL

    @property
    def total_greater_than_budget(self):
        return self.relation is BudgetRelation.GREATER

    @property
    def within_budget(self):
        return self.comparison is not None and self.comparison.within_budget

    @property
    def over_budget(self):
        return self.comparison is not None and self.comparison.over_budget


def summarize(root, *, budget=None):
    """Summarise a tree; exact when archive data is present.

    Ordinary trees keep the historical float result.  A stream parsed with
    ``exact=True``, or any call that supplies ``budget``, yields exact
    decimal totals.  ``root`` may be a root node or a delivered tree record.
    """
    from .archive import archive_summary
    from .node import Node
    from .record import TreeRecord

    if isinstance(root, TreeRecord):
        node = root.root
    elif isinstance(root, Node):
        node = root
    else:
        raise TypeError('expected a TreeRecord or a Node')
    exact = budget is not None
    if not exact:
        for _, branch in _branches(node):
            if branch.exact_length is not None:
                exact = True
                break
    if exact:
        summary = archive_summary(root, budget=budget)
        return TreeStats(len(leaves(node)), depth(node), summary.total,
                         summary.missing, summary.comparison,
                         summary.known)
    total, missing = branch_totals(node)
    return TreeStats(len(leaves(node)), depth(node), total, missing)


def _branches(node):
    from .walk import walk
    return ((path, branch) for path, branch in walk(node) if path)
