import json
import random
import unittest

from branch_stream import (ArchiveStream, ArchiveTree, ElementDiagnostic,
                           Limits, ParseError, parse_archive, summarize)


def read(parts, limits=Limits()):
    stream = ArchiveStream(limits)
    out = []
    try:
        for part in parts:
            stream.feed(part)
            out.extend(stream.drain())
        stream.finish()
        err = None
    except ParseError as error:
        err = error.code, error.position
    return tuple(out) + stream.drain(), err


def partitions(sample, seed=91):
    yield (sample,)
    yield [sample[i:i + 1] for i in range(len(sample))]
    for cut in range(len(sample) + 1):
        yield sample[:cut], sample[cut:]
    rng = random.Random(seed)
    for _ in range(30):
        cuts = sorted({0, len(sample), *(rng.randrange(len(sample)) for _ in range(10))})
        yield [sample[a:b] for a, b in zip(cuts, cuts[1:])]


SAMPLE = (b'[{"newick": "(A:1,B:2)R;", "rooted": true}, '
          b'{"newick": "lone;", "rooted": false}, '
          b'{"newick": "default;"}, '
          b'{"newick": "(a,;"}, '
          b'{"newick": "(bad"}, '
          b'42, null, "x", [1, 2], '
          b'{"rooted": true}, '
          b'{"newick": 7}, '
          b'{"newick": "a;", "rooted": 1}, '
          b'{"newick": "a;", "extra": false}, '
          b'{"newick": "a;b;"}, '
          b'{"newick": "[note] ok;", "rooted": false}]')


class ArchiveTests(unittest.TestCase):
    def test_accepted_trees_and_rooted_defaults(self):
        records, err = read([SAMPLE])
        self.assertIsNone(err)
        trees = [r for r in records if isinstance(r, ArchiveTree)]
        diags = [r for r in records if isinstance(r, ElementDiagnostic)]
        self.assertEqual([t.ordinal for t in trees], [1, 2, 3, 15])
        self.assertEqual([t.rooted for t in trees], [True, False, None, False])
        self.assertEqual(trees[0].root.label, 'R')
        self.assertEqual(summarize(trees[0].root).leaves, 2)
        self.assertEqual(trees[-1].root.label, 'ok')
        ordinals = [d.ordinal for d in diags]
        self.assertEqual(ordinals, [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14])

    def test_diagnostic_scopes_and_inner_positions(self):
        records, _ = read([SAMPLE])
        by_ordinal = {r.ordinal: r for r in records}
        bad_tree = by_ordinal[4]
        self.assertEqual(bad_tree.scope, 'tree')
        self.assertEqual(bad_tree.code, 'expected-node')
        self.assertEqual(bad_tree.inner_position.byte, 3)
        incomplete = by_ordinal[5]
        self.assertEqual((incomplete.scope, incomplete.code), ('tree', 'incomplete-tree'))
        multiple = by_ordinal[14]
        self.assertEqual((multiple.scope, multiple.code), ('tree', 'multiple-trees'))
        for ordinal, code in [(6, 'element-not-object'), (10, 'missing-newick-field'),
                              (11, 'invalid-newick-field'), (12, 'invalid-rooted-field'),
                              (13, 'unknown-field')]:
            diag = by_ordinal[ordinal]
            self.assertEqual(diag.scope, 'container')
            self.assertEqual(diag.code, code)
            self.assertIsNone(diag.inner_position)

    def test_ordinal_skips_nothing_and_byte_offsets_point_at_elements(self):
        records, _ = read([SAMPLE])
        self.assertEqual([r.ordinal for r in records], list(range(1, 16)))
        first_bytes = {1: b'{', 6: b'4', 7: b'n', 8: b'"', 9: b'['}
        for ordinal, token in first_bytes.items():
            record = next(r for r in records if r.ordinal == ordinal)
            self.assertEqual(SAMPLE[record.start.byte:record.start.byte + 1], token)
            self.assertGreater(record.raw_bytes, 0)
            self.assertLessEqual(record.end.byte + 1, len(SAMPLE))

    def test_chunk_invariance(self):
        expected = read([SAMPLE])
        for parts in partitions(SAMPLE):
            self.assertEqual(read(parts), expected)

    def test_outer_corruption_is_fatal_but_prefix_is_delivered(self):
        cases = [
            (b'', 'unexpected-end'),
            (b'   ', 'unexpected-end'),
            (b'{}', 'expected-array'),
            (b'"x"', 'expected-array'),
            (b'[{"newick":"a;"}] junk', 'trailing-data'),
            (b'[,1]', 'invalid-json'),
            (b'[1,,2]', 'invalid-json'),
            (b'[1 2]', 'invalid-json'),
            (b'[{"a":1,}]', 'invalid-json'),
            (b'[01]', 'invalid-json-number'),
            (b'[1.2.3]', 'invalid-json-number'),
            (b'[tru]', 'invalid-json-literal'),
            (b'["abc', 'unclosed-string'),
            (b'["\\uD800"]', 'lone-surrogate'),
            (b'["\x01"]', 'control-in-string'),
            (b'["\\q"]', 'invalid-json-escape'),
            (b'[{"newick":"a;"}', 'unexpected-end'),
            (b'[{"newick":"a;"},', 'unexpected-end'),
        ]
        for sample, code in cases:
            records, err = read([sample])
            self.assertIsNotNone(err, sample)
            self.assertEqual(err[0], code, sample)
            # nothing confirmed after the failure is delivered; a record
            # ending on the error byte itself was confirmed just before it
            for record in records:
                self.assertLessEqual(record.end.byte, err[1].byte)

    def test_first_error_position_and_eof_position(self):
        records, err = read([b'[1, 2, 3x]'])
        self.assertEqual(err[0], 'invalid-json-number')
        self.assertEqual(err[1].byte, 7)
        records, err = read([b'[{"newick":"a;"}, {"broken"'])
        self.assertEqual(err[0], 'unexpected-end')
        self.assertEqual(err[1].byte, 27)
        # prefix confirmed before the failure stays available
        self.assertEqual(len(records), 1)

    def test_fatal_error_keeps_stream_closed_and_drainable(self):
        stream = ArchiveStream()
        stream.feed(b'[{"newick":"a;"},{"newick":"b;"}')
        with self.assertRaises(ParseError):
            stream.finish()
        with self.assertRaises(RuntimeError):
            stream.feed(b']')
        prefix = stream.drain()
        self.assertEqual([r.ordinal for r in prefix], [1, 2])
        self.assertEqual(stream.drain(), ())

    def test_rejected_element_still_scanned_to_boundary(self):
        sample = b'[{"newick": "' + b'x' * 100 + b'"}, {"newick": "after;"}]'
        records, err = read([sample], Limits(element_bytes=20, memory=10 ** 6))
        self.assertIsNone(err)
        self.assertEqual([getattr(r, 'code', None) for r in records],
                         ['element-limit', None])
        self.assertEqual(records[1].root.label, 'after')

    def test_json_depth_limit_is_an_element_diagnostic(self):
        sample = b'[' + b'[' * 8 + b'1' + b']' * 8 + b', {"newick":"deep;"}]'
        records, err = read([sample], Limits(json_depth=4, memory=10 ** 6))
        self.assertIsNone(err)
        self.assertEqual(records[0].scope, 'container')
        self.assertEqual(records[0].code, 'json-depth-limit')
        self.assertEqual(records[1].root.label, 'deep')

    def test_duplicate_field_is_rejected_but_stream_continues(self):
        records, err = read([b'[{"newick":"a;","newick":"b;"},{"newick":"c;"}]'])
        self.assertIsNone(err)
        self.assertEqual(records[0].code, 'duplicate-field')
        self.assertEqual(records[1].root.label, 'c')

    def test_memory_budget_is_fatal_and_drain_refunds(self):
        stream = ArchiveStream(Limits(memory=16, element_bytes=1024))
        with self.assertRaises(ParseError) as caught:
            stream.feed(b'[{"newick":"aaaaaaaaaaaaaaaaaaaaaaaa"}]')
        self.assertEqual(caught.exception.code, 'memory-limit')
        # undelivered records release budget when drained
        stream2 = ArchiveStream(Limits(memory=4096))
        stream2.feed(b'[{"newick":"' + b'a' * 200 + b';"}]')
        before = stream2.budget.used
        stream2.finish()
        stream2.drain()
        self.assertEqual(stream2.budget.used, 0)
        self.assertGreater(before, 0)

    def test_inner_newick_limits_map_to_tree_scope(self):
        deep = b'(' * 200 + b'a' + b')' * 200 + b';'
        sample = b'[{"newick":' + json.dumps(deep.decode()).encode() + b'}]'
        records, err = read([sample], Limits(depth=8, memory=10 ** 7))
        self.assertIsNone(err)
        self.assertEqual((records[0].scope, records[0].code), ('tree', 'depth-limit'))

    def test_unicode_escapes_and_utf8_positions(self):
        sample = '[{"newick":"β;","rooted":true}]'.encode()
        records, err = read([sample])
        self.assertIsNone(err)
        self.assertEqual(records[0].root.label, 'β')
        self.assertEqual(records[0].start.byte, 1)
        records, err = read([b'[{"newick":"\xff"}]'])
        self.assertEqual(err[0], 'invalid-utf8')
        records, err = read([b'[{"newick":"\xF0\x9F"}]'])
        self.assertEqual(err[0], 'invalid-utf8')

    def test_empty_and_whitespace_only_arrays(self):
        self.assertEqual(read([b'[]']), ((), None))
        self.assertEqual(read([b'  [\n\t ]  ']), ((), None))

    def test_raw_spans_cover_original_element_bytes(self):
        compact = b'[{"newick":"a;"},{"newick":"(b,c);","rooted":false},[1,2],true]'
        records, err = read([compact])
        self.assertIsNone(err)
        for record in records:
            span = compact[record.start.byte:record.end.byte + 1]
            self.assertEqual(record.raw_bytes, len(span))
        self.assertEqual(compact[records[2].start.byte:records[2].end.byte + 1], b'[1,2]')
        # whitespace inside an element is free, everything else is charged
        spaced = b'[ { "newick" : "a;" } , true ]'
        records, _ = read([spaced])
        span = spaced[records[0].start.byte:records[0].end.byte + 1]
        charged = sum(1 for byte in span if chr(byte) not in ' \t\n\r')
        self.assertEqual(records[0].raw_bytes, charged)
        # multibyte UTF-8 is accounted in bytes, not characters
        unicode_sample = '[{"newick":"叶β;"}]'.encode()
        records, _ = read([unicode_sample])
        record = records[0]
        self.assertEqual(unicode_sample[record.start.byte:record.end.byte + 1],
                         unicode_sample[1:-1])
        self.assertEqual(record.raw_bytes, len(unicode_sample) - 2)

    def test_records_stay_in_array_order_across_drains(self):
        stream = ArchiveStream()
        stream.feed(b'[{"newick":"a;"}, {"newick":"b;')
        first = stream.drain()
        self.assertEqual([r.ordinal for r in first], [1])
        stream.feed(b'"}, {"newick":"c;"}, {"newick":"d;"}]')
        stream.finish()
        rest = stream.drain()
        self.assertEqual([r.ordinal for r in rest], [2, 3, 4])
        self.assertEqual([r.root.label for r in rest], ['b', 'c', 'd'])

    def test_element_size_boundary_is_exclusive_and_non_fatal(self):
        inside = b'{"newick":"123456789012345678;"}'
        stream = ArchiveStream(Limits(element_bytes=len(inside), memory=10 ** 6))
        stream.feed(b'[' + inside + b',{"newick":"after;"}]')
        stream.finish()
        records = stream.drain()
        self.assertIsInstance(records[0], ArchiveTree)
        over = b'{"newick":"1234567890123456789;"}'
        stream = ArchiveStream(Limits(element_bytes=len(inside), memory=10 ** 6))
        stream.feed(b'[' + over + b',{"newick":"after;"}]')
        stream.finish()
        records = stream.drain()
        self.assertEqual(records[0].code, 'element-limit')
        self.assertEqual(records[1].root.label, 'after')

    def test_parse_archive_helper(self):
        records = list(parse_archive([b'[{"newick":"a;"}', b',{"newick":"b;"}]']))
        self.assertEqual([r.ordinal for r in records], [1, 2])
        with self.assertRaises(ParseError):
            list(parse_archive([b'[']))


if __name__ == '__main__':
    unittest.main()
