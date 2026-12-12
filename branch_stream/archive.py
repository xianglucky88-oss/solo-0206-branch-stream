"""Archive-mode summaries over exact branch lengths.

Archive parsing keeps every branch length twice:

* ``Node.exact_length`` -- an :class:`~branch_stream.exact.ExactNumber`, and
* ``Node.length_text`` -- the number's original spelling, byte for byte.

The summary below uses only those exact values.  It reports the total of all
*known* non-root branch lengths, the number of non-root branches whose length
is missing, and -- when a budget is supplied -- the exact relation between
that total and the budget.  Re-running :func:`archive_summary` on an already
delivered tree with a different ``budget`` is the supported way to re-check
it; the tree is never mutated.
"""

from __future__ import annotations

from dataclasses import dataclass

from .exact import (
    BudgetComparison,
    BudgetRelation,
    ExactNumber,
    coerce_exact,
    compare_budget,
)
from .node import Node
from .record import TreeRecord
from .walk import walk

__all__ = [
    'ArchiveSummary',
    'archive_summary',
    'exact_summary',
    'summarize_exact',
    'original_lengths',
    'original_length_spellings',
    'original_newick',
]


@dataclass(frozen=True, slots=True)
class ArchiveSummary:
    """Exact totals for the non-root branches of one tree.

    ``total`` covers only branches that have a known length.  Missing
    branches are counted separately in ``missing`` and are never treated as
    zero, so an incomplete tree cannot masquerade as a complete one.
    ``comparison`` is ``None`` when no budget was supplied.
    """

    total: ExactNumber
    known: int
    missing: int
    comparison: BudgetComparison | None = None

    @property
    def exact_total(self):
        return self.total

    @property
    def missing_lengths(self):
        return self.missing

    @property
    def complete(self):
        return self.missing == 0

    @property
    def incomplete(self):
        return self.missing != 0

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
    def compared(self):
        return self.comparison is not None

    @property
    def total_less_than_budget(self):
        return self.relation is BudgetRelation.LESS

    @property
    def budget_is_greater(self):
        return self.relation is BudgetRelation.LESS

    @property
    def exactly_on_budget(self):
        return self.relation is BudgetRelation.EQUAL

    @property
    def budget_is_equal(self):
        return self.relation is BudgetRelation.EQUAL

    @property
    def total_greater_than_budget(self):
        return self.relation is BudgetRelation.GREATER

    @property
    def budget_is_less(self):
        return self.relation is BudgetRelation.GREATER

    @property
    def within_budget(self):
        return self.comparison is not None and self.comparison.within_budget

    @property
    def over_budget(self):
        return self.comparison is not None and self.comparison.over_budget

    @property
    def missing_only(self):
        """``True`` when every non-root branch lacks a length."""
        return self.known == 0 and self.missing > 0

    @property
    def no_branches(self):
        """``True`` for a tree with no non-root branch at all."""
        return self.known == 0 and self.missing == 0

    def check(self, budget):
        """Re-check this tree's exact total against a different budget.

        Returns a new :class:`ArchiveSummary` sharing the same immutable
        totals; the original tree and summary are untouched.
        """
        comparison = compare_budget(self.total, coerce_exact(budget))
        return ArchiveSummary(self.total, self.known, self.missing,
                              comparison)

    def to_dict(self):
        relation = self.relation
        return {
            'total': str(self.total),
            'known': self.known,
            'missing': self.missing,
            'budget': None if self.comparison is None else str(self.budget),
            'relation': None if relation is None else relation.value,
            'within_budget': self.within_budget,
        }


def _root(tree):
    if isinstance(tree, TreeRecord):
        return tree.root
    if isinstance(tree, Node):
        return tree
    raise TypeError('expected a TreeRecord or a Node')


def _branch_exact(node):
    exact = node.exact_length
    if exact is not None:
        return exact
    if node.length is not None:
        # A normal-mode tree may be re-used for an advisory comparison.  The
        # nearest decimal spelling of the stored binary float is the best
        # information available; archive trees never take this branch.
        return ExactNumber.parse(repr(float(node.length)))
    return None


def archive_summary(tree, *, budget=None):
    """Summarise a delivered tree's non-root branch lengths exactly.

    ``tree`` may be a :class:`TreeRecord` or a :class:`Node` (the root).
    ``budget`` is optional; when given it is compared exactly with the total
    of known lengths.  The root's own length is excluded.  Calling this again
    on the same delivered tree with another budget is the supported re-check;
    the tree is only read.
    """
    root = _root(tree)
    values = []
    missing = 0
    for path, node in walk(root):
        if not path:
            continue
        value = _branch_exact(node)
        if value is None:
            missing += 1
        else:
            values.append(value)
    total = ExactNumber.sum(values)
    known = len(values)
    comparison = None
    if budget is not None:
        comparison = compare_budget(total, coerce_exact(budget))
    return ArchiveSummary(total, known, missing, comparison)


#: Descriptive aliases.
exact_summary = archive_summary
summarize_exact = archive_summary


def original_lengths(root):
    """Original spellings of known non-root lengths, in walk order.

    Returns ``None`` for a missing length.  For an archive tree the text is
    exactly what the archive contained; this lets a caller recover every
    number without re-reading the original input.
    """
    if isinstance(root, TreeRecord):
        root = root.root
    if not isinstance(root, Node):
        raise TypeError('expected a TreeRecord or a Node')
    result = []
    for path, node in walk(root):
        if not path:
            continue
        text = node.length_text
        if text is None and node.exact_length is not None:
            text = str(node.exact_length)
        if text is None and node.length is not None:
            text = format_length(node.length).lstrip(':')
        result.append(text)
    return tuple(result)


#: Descriptive alias.
original_length_spellings = original_lengths


def original_newick(tree):
    """Re-emit a tree with the archive's original length spellings."""
    from .emit import newick
    if isinstance(tree, TreeRecord):
        tree = tree.root
    return ''.join(newick(tree))


# Imported late: emit imports ExactNumber helpers and would otherwise cycle.
from .annotation import format_length  # noqa: E402
