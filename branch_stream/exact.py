"""Exact, sparse decimal branch lengths for archive mode.

The regular parser stores a branch length as a binary ``float``.  That is
convenient for topology work, but it is lossy in both directions: ``1e-400``
becomes ``0.0`` and a value such as ``1.20e-3`` is re-emitted as ``0.0012``.
Archive mode uses :class:`ExactNumber` instead.

An exact number is held as a *sparse* digit map: ``(decimal_exponent, digit)``
pairs for the non-zero digits only.  Consequently a number whose magnitude is
``1e1000000000`` occupies a few bytes rather than a billion bytes, and adding
numbers only walks the occupied positions (plus carries).  No operation in
this module expands exponent gaps implicitly: even ``str(number)`` falls back
to a compact sparse spelling when the plain spelling would be enormous.
"""

from __future__ import annotations

import heapq
import re
from decimal import Decimal
from enum import Enum

__all__ = [
    'ExactNumber',
    'ExactNumberError',
    'BudgetRelation',
    'BudgetComparison',
    'MAX_EXPONENT',
    'PLAIN_STRING_LIMIT',
    'coerce_exact',
    'compare_budget',
]

#: Largest absolute exponent accepted in the spelling of a number.
MAX_EXPONENT = 1_000_000_000

#: ``str(number)`` switches to a compact sparse spelling above this many
#: characters.  :meth:`ExactNumber.to_plain` lets a caller pick another limit.
PLAIN_STRING_LIMIT = 100_000

_NUMBER = re.compile(
    r'(?P<sign>[+-]?)(?:(?P<int>[0-9]+)(?:\.(?P<frac>[0-9]*))?'
    r'|\.(?P<frac2>[0-9]+))(?:[eE](?P<exp>[+-]?[0-9]+))?\Z'
)


class ExactNumberError(ValueError):
    """A decimal spelling that archive mode cannot represent."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def _parse_exponent(text, limit):
    negative = text.startswith('-')
    digits = text.lstrip('+-').lstrip('0') or '0'
    if len(digits) > len(str(limit)):
        raise ExactNumberError('exponent-limit')
    value = int(digits)
    if value > limit:
        raise ExactNumberError('exponent-limit')
    return -value if negative else value


#: How many carry steps one addition may take before a pathological input
#: (a chain of ``9`` digits long enough to overflow them all) is rejected.
_MAX_CARRIES = 1_000_000


class ExactNumber:
    """An exact non-negative decimal: ``sum(digit * 10**exponent)``.

    ``digits`` maps each decimal exponent to a non-zero digit ``1..9``.  The
    empty map is zero.  Leading and trailing zero digits never appear, so
    equal values have equal maps and no operation depends on the size of a
    zero gap between non-zero digits.
    """

    __slots__ = ('digits',)

    def __init__(self, digits=None):
        clean = {}
        if digits:
            for exponent, digit in digits.items():
                if not isinstance(exponent, int) or not isinstance(digit, int):
                    raise TypeError('digit map needs integers')
                if not 0 < digit <= 9:
                    raise ValueError('digit map values must be 1..9')
                clean[exponent] = digit
        self.digits = clean

    # -- construction -------------------------------------------------
    @classmethod
    def zero(cls):
        return cls()

    @classmethod
    def from_decimal(cls, value):
        """Make an exact copy of a :class:`decimal.Decimal` (no rounding)."""
        if not isinstance(value, Decimal):
            raise TypeError('expected Decimal')
        if not value.is_finite() or value.is_signed():
            raise ExactNumberError('invalid-length')
        parts = value.as_tuple()
        digits = {}
        top = parts.exponent + len(parts.digits) - 1
        for index, digit in enumerate(parts.digits):
            if digit:
                digits[top - index] = digit
        return cls(digits)

    @classmethod
    def parse(cls, text, *, max_exponent=MAX_EXPONENT):
        """Parse a non-negative decimal spelling exactly.

        The grammar matches the streaming parser (optional sign, optional
        decimal point, optional exponent), but the value never passes through
        binary floating point.  A minus sign is accepted only for a value that
        is exactly zero (``-0``, ``-0.0``, ``-0e5``); a negative value is
        rejected.
        """
        match = _NUMBER.match(text)
        if match is None:
            raise ExactNumberError('invalid-length')
        integer = match.group('int')
        fraction = match.group('frac')
        if fraction is None:
            fraction = match.group('frac2')
        if fraction is None:
            fraction = ''
        digits_text = (integer or '') + fraction
        exponent = 0
        raw_exponent = match.group('exp')
        if raw_exponent is not None:
            exponent = _parse_exponent(raw_exponent, max_exponent)
        # The point sits ``len(fraction)`` digits from the right of
        # ``digits_text`` -- leading and trailing zeros included -- so the
        # position of each digit is fixed before zeros are dropped.
        point = exponent - len(fraction)
        digits = {}
        for index, char in enumerate(digits_text):
            digit = ord(char) - 48
            if digit:
                digits[point + len(digits_text) - 1 - index] = digit
        if match.group('sign') == '-' and digits:
            raise ExactNumberError('invalid-length')
        return cls(digits)

    @classmethod
    def coerce(cls, value):
        return coerce_exact(value)

    # -- inspection ---------------------------------------------------
    def is_zero(self):
        return not self.digits

    @property
    def highest(self):
        return max(self.digits) if self.digits else None

    @property
    def lowest(self):
        return min(self.digits) if self.digits else None

    def span(self):
        """Number of decimal positions from the highest to lowest digit."""
        if not self.digits:
            return 0
        return self.highest - self.lowest + 1

    # -- arithmetic ---------------------------------------------------
    @staticmethod
    def _normalize(raw):
        """Carry a possibly multi-digit exponent map into canonical form."""
        merged = {exponent: value for exponent, value in raw.items() if value}
        heap = list(merged)
        heapq.heapify(heap)
        queued = set(heap)
        carries = 0
        while heap:
            exponent = heapq.heappop(heap)
            queued.discard(exponent)
            value = merged.get(exponent, 0)
            if value == 0:
                merged.pop(exponent, None)
            elif value >= 10:
                carries += 1
                if carries > _MAX_CARRIES:
                    raise ExactNumberError('sum-too-long')
                carry, value = divmod(value, 10)
                if value:
                    merged[exponent] = value
                else:
                    merged.pop(exponent, None)
                nxt = exponent + 1
                merged[nxt] = merged.get(nxt, 0) + carry
                if nxt not in queued:
                    heapq.heappush(heap, nxt)
                    queued.add(nxt)
        return ExactNumber(merged)

    def add(self, other):
        other = coerce_exact(other)
        if not self.digits:
            return other
        if not other.digits:
            return self
        merged = dict(self.digits)
        for exponent, digit in other.digits.items():
            merged[exponent] = merged.get(exponent, 0) + digit
        return self._normalize(merged)

    @classmethod
    def sum(cls, values):
        """Sum many exact numbers in one pass over occupied positions.

        The intermediate map uses only exponents that actually occur; no
        zero positions inside an exponent span are allocated.
        """
        merged = {}
        for value in values:
            number = coerce_exact(value)
            for exponent, digit in number.digits.items():
                merged[exponent] = merged.get(exponent, 0) + digit
        return cls._normalize(merged)

    def __add__(self, other):
        return self.add(other)

    def __radd__(self, other):
        if other == 0:
            return self
        return self.add(other)

    # -- ordering -----------------------------------------------------
    def compare(self, other):
        other = coerce_exact(other)
        if not self.digits or not other.digits:
            if self.digits:
                return 1
            if other.digits:
                return -1
            return 0
        if self.highest != other.highest:
            return 1 if self.highest > other.highest else -1
        for exponent in sorted(set(self.digits) | set(other.digits),
                               reverse=True):
            left = self.digits.get(exponent, 0)
            right = other.digits.get(exponent, 0)
            if left != right:
                return 1 if left > right else -1
        return 0

    def __eq__(self, other):
        if not isinstance(other, ExactNumber):
            return NotImplemented
        return self.digits == other.digits

    def __hash__(self):
        return hash(frozenset(self.digits.items()))

    def __lt__(self, other):
        other = coerce_exact(other)
        return self.compare(other) < 0

    def __le__(self, other):
        other = coerce_exact(other)
        return self.compare(other) <= 0

    def __gt__(self, other):
        other = coerce_exact(other)
        return self.compare(other) > 0

    def __ge__(self, other):
        other = coerce_exact(other)
        return self.compare(other) >= 0

    def __bool__(self):
        return bool(self.digits)

    # -- rendering ----------------------------------------------------
    def plain_length(self):
        """Length of the plain decimal spelling without building it."""
        if not self.digits:
            return 1
        high, low = self.highest, self.lowest
        integer = high + 1 if high >= 0 else 1
        fraction = -low if low < 0 else 0
        return integer + (1 + fraction if fraction else 0)

    def to_plain(self, max_chars=PLAIN_STRING_LIMIT):
        """Plain decimal spelling, or raise if it would exceed ``max_chars``.

        This is the only operation that materialises an exponent gap, and it
        refuses to do so beyond the caller's explicit limit.
        """
        if not isinstance(max_chars, int) or max_chars < 0:
            raise ValueError('max_chars must be a non-negative integer')
        if not self.digits:
            return '0'
        if self.plain_length() > max_chars:
            raise ExactNumberError('output-limit')
        high, low = self.highest, self.lowest
        if high >= 0:
            integer = ''.join(
                str(self.digits.get(exponent, 0))
                for exponent in range(high, -1, -1)
            )
        else:
            integer = '0'
        if low < 0:
            fraction = ''.join(
                str(self.digits.get(exponent, 0))
                for exponent in range(-1, low - 1, -1)
            )
            return integer + '.' + fraction
        return integer

    def to_sparse(self):
        """Compact exact spelling that never expands zero gaps.

        Each maximal run of consecutive non-zero positions becomes one
        mantissa/exponent term; terms are joined with ``+``.  Examples:
        ``1002000`` -> ``1e6+2e3``, ``0.0012`` -> ``12e-4``,
        ``1e1000000000 + 1`` -> ``1e1000000000+1``.
        """
        if not self.digits:
            return '0'
        exponents = sorted(self.digits, reverse=True)
        terms = []
        run = [exponents[0]]
        for exponent in exponents[1:]:
            if exponent == run[-1] - 1:
                run.append(exponent)
            else:
                terms.append(self._term(run))
                run = [exponent]
        terms.append(self._term(run))
        return '+'.join(terms)

    def _term(self, run):
        mantissa = ''.join(str(self.digits[exponent]) for exponent in run)
        exponent = run[-1]
        if exponent == 0:
            return mantissa
        return f'{mantissa}e{exponent}'

    def to_decimal(self, max_digits=100_000):
        """Exact :class:`decimal.Decimal`, refusing huge zero gaps."""
        if not self.digits:
            return Decimal(0)
        if self.span() > max_digits:
            raise ExactNumberError('output-limit')
        if self.highest > 999_999_999 or -self.lowest > 999_999_999:
            raise ExactNumberError('output-limit')
        digits = tuple(
            self.digits.get(exponent, 0)
            for exponent in range(self.highest, self.lowest - 1, -1)
        )
        return Decimal((0, digits, self.lowest))

    def __str__(self):
        if self.plain_length() <= PLAIN_STRING_LIMIT:
            return self.to_plain(PLAIN_STRING_LIMIT)
        return self.to_sparse()

    def __repr__(self):
        return f'ExactNumber({self.digits!r})'


def coerce_exact(value):
    """Coerce an exact-friendly value to :class:`ExactNumber`.

    ``int``, ``str``, :class:`decimal.Decimal` and ``ExactNumber`` are
    accepted directly.  A ``float`` is accepted for caller convenience (for
    example a budget written as ``0.5``): it is converted through its shortest
    decimal spelling, which is the decimal the caller most likely meant.  An
    archive branch length never takes this route -- the parser keeps the
    original spelling.
    """
    if isinstance(value, ExactNumber):
        return value
    if isinstance(value, bool):
        raise TypeError('a boolean is not an exact number')
    if isinstance(value, int):
        if value < 0:
            raise ValueError('exact numbers are non-negative')
        return ExactNumber.parse(str(value))
    if isinstance(value, float):
        if value != value or value in (float('inf'), float('-inf')):
            raise ValueError('exact numbers must be finite')
        if value < 0:
            raise ValueError('exact numbers are non-negative')
        return ExactNumber.parse(repr(value))
    if isinstance(value, Decimal):
        return ExactNumber.from_decimal(value)
    if isinstance(value, str):
        return ExactNumber.parse(value)
    raise TypeError(f'cannot use {type(value).__name__} as an exact number')


class BudgetRelation(str, Enum):
    """Relation of the exact total ``T`` to the budget ``B``.

    Members compare equal to their plain strings, so ``status == 'less'``
    works as well as ``status is BudgetRelation.LESS``.

    ``LESS`` means ``T < B`` (the budget is greater than the total),
    ``EQUAL`` means ``T == B``, and ``GREATER`` means ``T > B`` (the budget
    is smaller than the total).  The aliases name the same outcomes from the
    budget's point of view, and :class:`BudgetComparison` offers boolean
    properties for both directions so callers need not remember which side
    the enum describes.
    """

    LESS = 'less'
    EQUAL = 'equal'
    GREATER = 'greater'

    UNDER = 'less'
    WITHIN_BUDGET = 'less'
    BUDGET_GREATER = 'less'
    TOTAL_BELOW_BUDGET = 'less'

    ON_BUDGET = 'equal'
    BUDGET_EQUAL = 'equal'

    OVER = 'greater'
    EXCEEDS_BUDGET = 'greater'
    BUDGET_LESS = 'greater'
    TOTAL_ABOVE_BUDGET = 'greater'

    def __str__(self):
        return self.value


class BudgetComparison:
    """Exact comparison of a total against a budget."""

    __slots__ = ('total', 'budget', 'relation')

    def __init__(self, total, budget, relation):
        self.total = coerce_exact(total)
        self.budget = coerce_exact(budget)
        self.relation = relation

    @property
    def within_budget(self):
        return self.relation is not BudgetRelation.GREATER

    @property
    def over_budget(self):
        return self.relation is BudgetRelation.GREATER

    @property
    def exactly_on_budget(self):
        return self.relation is BudgetRelation.EQUAL

    @property
    def total_less_than_budget(self):
        return self.relation is BudgetRelation.LESS

    @property
    def budget_less_than_total(self):
        return self.relation is BudgetRelation.GREATER

    @property
    def status(self):
        return self.relation.value

    def as_relation(self):
        """``(total, budget, relation)`` as plain strings."""
        return str(self.total), str(self.budget), self.relation.value

    def __eq__(self, other):
        if not isinstance(other, BudgetComparison):
            return NotImplemented
        return (self.total.digits, self.budget.digits, self.relation) == (
            other.total.digits, other.budget.digits, other.relation)

    def __repr__(self):
        return (f'BudgetComparison(total={self.total!r}, '
                f'budget={self.budget!r}, relation={self.relation})')


def compare_budget(total, budget):
    """Compare an exact total with a budget (both non-negative decimals)."""
    total = coerce_exact(total)
    budget = coerce_exact(budget)
    order = total.compare(budget)
    if order < 0:
        relation = BudgetRelation.LESS
    elif order > 0:
        relation = BudgetRelation.GREATER
    else:
        relation = BudgetRelation.EQUAL
    return BudgetComparison(total, budget, relation)
