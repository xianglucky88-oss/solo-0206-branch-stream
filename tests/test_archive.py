"""End-to-end tests for exact archive mode."""

import decimal
import random
import unittest

from branch_stream import (
    ExactNumber,
    Limits,
    ParseError,
    Stream,
    archive_summary,
    newick,
    parse_one,
    summarize,
)


def read(chunks, limits=None, exact=True):
    stream = Stream(limits, exact=exact)
    out = []
    try:
        for chunk in chunks:
            stream.feed(chunk)
            out.extend(stream.drain())
        stream.finish()
        error = None
    except ParseError as exc:
        error = (exc.code, exc.position)
    return tuple(out) + stream.drain(), error


class ExactNumberTests(unittest.TestCase):
    def test_parse_matches_decimal(self):
        rng = random.Random(7)
        for _ in range(2000):
            integer = ''.join(rng.choice('0123456789')
                              for _ in range(rng.randrange(1, 8)))
            fraction = ''.join(rng.choice('0123456789')
                               for _ in range(rng.randrange(0, 6)))
            text = (integer + '.' + fraction
                    + 'e%+d' % rng.randrange(-45, 45))
            self.assertEqual(
                ExactNumber.parse(text).compare(
                    ExactNumber.from_decimal(decimal.Decimal(text))), 0, text)

    def test_tiny_values_are_not_zero(self):
        tiny = ExactNumber.parse('1e-400')
        self.assertFalse(tiny.is_zero())
        self.assertEqual(tiny.lowest, -400)
        self.assertEqual(ExactNumber.parse('1.20e-3').to_plain(), '0.0012')
        self.assertEqual(ExactNumber.parse('1.20e-3').to_sparse(), '12e-4')

    def test_sparse_totals_do_not_expand_gaps(self):
        total = ExactNumber.sum([
            ExactNumber.parse('1e1000000000'),
            ExactNumber.parse('1e-1000000000'),
            ExactNumber.parse('1'),
        ])
        self.assertEqual(len(total.digits), 3)
        self.assertEqual(total.span(), 2000000001)
        self.assertEqual(total.plain_length(), 2000000002)
        self.assertLess(len(str(total)), 40)
        with self.assertRaises(Exception):
            total.to_plain()

    def test_sums_match_decimal(self):
        rng = random.Random(8)
        values, decimals = [], []
        for _ in range(300):
            text = ('%d.%de%+d' % (rng.randrange(10**6),
                                   rng.randrange(10**4),
                                   rng.randrange(-30, 30)))
            values.append(ExactNumber.parse(text))
            decimals.append(decimal.Decimal(text))
        with decimal.localcontext() as ctx:
            ctx.prec = 2000
            reference = sum(decimals, decimal.Decimal(0))
        self.assertEqual(
            ExactNumber.sum(values).compare(
                ExactNumber.from_decimal(reference)), 0)

    def test_exponent_bound(self):
        ExactNumber.parse('1e1000000000')
        ExactNumber.parse('1e-1000000000')
        with self.assertRaises(ValueError):
            ExactNumber.parse('1e1000000001')
        with self.assertRaises(ValueError):
            ExactNumber.parse('-1')


class ArchiveStreamTests(unittest.TestCase):
    sample = ("[c] (α:1e-400,'b':1.20e-3,c:0.0)root; "
              "(x:2e+1000000000,y)r2;").encode()

    def test_chunk_invariance(self):
        expected = read((self.sample,))
        self.assertIsNone(expected[1])
        for size in (1, 2, 3, 5, 7, 11):
            chunks = [self.sample[i:i + size]
                      for i in range(0, len(self.sample), size)]
            self.assertEqual(read(chunks), expected, size)

    def test_lengths_and_spelling_survive(self):
        record = read((self.sample,))[0][0]
        leaf = record.root.children[0]
        self.assertEqual(leaf.length, None)
        self.assertEqual(leaf.length_text, '1e-400')
        self.assertFalse(leaf.exact_length.is_zero())
        emitted = ''.join(newick(record.root))
        self.assertTrue(emitted.startswith(
            "(α:1e-400,b:1.20e-3,c:0.0)root;"))
        self.assertEqual(
            archive_summary(record).total,
            ExactNumber.parse('0.0012') + ExactNumber.parse('1e-400'))

    def test_budget_directions(self):
        tree = parse_one(b'(a:0.1,b:0.2,c);', exact=True)
        summary = archive_summary(tree, budget='0.3')
        self.assertEqual(summary.missing, 1)
        self.assertEqual(summary.relation, 'equal')
        self.assertEqual(archive_summary(tree, budget='0.29').relation,
                         'greater')
        self.assertEqual(archive_summary(tree, budget='0.31').relation, 'less')
        # A tiny non-zero length makes an apparently equal budget exceeded.
        tree = parse_one(b'(a:0.3,b:0);', exact=True)
        self.assertEqual(archive_summary(tree, budget='0.3').relation, 'equal')
        self.assertEqual(
            archive_summary(tree, budget='0.3000000000').relation, 'equal')
        tree = parse_one(b'(a:0.3,b:1e-400);', exact=True)
        self.assertEqual(archive_summary(tree, budget='0.3').relation,
                         'greater')

    def test_recheck_delivered_tree(self):
        tree = parse_one(b'(a:1,b:2);', exact=True)
        first = archive_summary(tree, budget='3')
        self.assertEqual(first.relation, 'equal')
        second = first.check('4')
        self.assertEqual(second.relation, 'less')
        self.assertEqual(first.relation, 'equal')
        self.assertEqual(archive_summary(tree, budget='2').relation,
                         'greater')

    def test_errors_are_located_and_prior_trees_kept(self):
        raw = b'ok; (a:1e-,b);'
        records, error = read((raw,))
        self.assertEqual(error[0], 'invalid-length')
        self.assertEqual(len(records), 1)
        self.assertEqual(raw[error[1].byte:error[1].byte + 3], b'1e-')

    def test_bad_and_unfinished_trees_are_not_delivered(self):
        cases = [
            (b'(a,b;', 'unclosed-branch', 0),
            (b'(a,b); (c', 'incomplete-tree', 1),
            (b'(a,:1);', 'expected-node', 0),
            (b'a; [oops', 'unclosed-comment', 1),
            (b'(a,b); (c,d;', 'unclosed-branch', 1),
        ]
        for raw, code, complete in cases:
            records, error = read((raw,))
            self.assertEqual(error[0], code, raw)
            self.assertEqual([r.ordinal for r in records],
                             list(range(1, complete + 1)), raw)

    def test_exponent_and_number_caps(self):
        self.assertIsNone(read((b'(a:1e1000000000);',))[1])
        self.assertEqual(read((b'(a:1e1000000001);',))[1][0],
                         'invalid-length')
        records, error = read((b'(a:123456,b);',),
                              Limits(number_bytes=5))
        self.assertEqual(error[0], 'number-limit')
        self.assertEqual(error[1].byte, 3)
        # The cap applies to the number, not to labels or normal words.
        self.assertIsNone(read((b'(longlabel:1,b);',),
                               Limits(number_bytes=3))[1])

    def test_normal_mode_still_uses_floats(self):
        tree = parse_one(b'((a:0.1,b:0.2):1e-400,c:3);')
        self.assertEqual(tree.children[0].length, 1e-400)
        self.assertIsNone(tree.children[0].length_text)
        self.assertEqual(summarize(tree).missing_lengths, 0)
        stream = Stream()
        stream.feed(b'(a:1e-400);')
        stream.finish()
        record, = stream.drain()
        self.assertEqual(record.root.children[0].length, 0.0)

    def test_summarize_is_exact_for_archive_trees(self):
        tree = parse_one(b'(a:0.1,b:0.2);', exact=True)
        stats = summarize(tree, budget='0.3')
        self.assertIsInstance(stats.length, ExactNumber)
        self.assertEqual(stats.relation, 'equal')
        self.assertEqual(stats.missing_lengths, 0)

    def test_root_length_is_excluded(self):
        tree = parse_one(b'(a:1,b:2)root:99;', exact=True)
        summary = archive_summary(tree, budget='3')
        self.assertEqual(summary.known, 2)
        self.assertEqual(summary.total, ExactNumber.parse('3'))


if __name__ == '__main__':
    unittest.main()
