import random
import unittest

from branch_stream import (
    Limits,
    ParseError,
    Stream,
    delete_annotation,
    newick,
    parse_one,
    set_annotation,
)
from branch_stream.walk import walk


def read(parts, limits=Limits()):
    stream = Stream(limits)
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


class AnnotationParseTests(unittest.TestCase):
    def test_annotation_position_and_ownership(self):
        records, err = read([
            b"(a[&{\"k\":1}]:0.5, b)inner[&{\"z\":[true,null]}]:1;"])
        self.assertIsNone(err)
        inner = records[0].root
        self.assertEqual(inner.label, 'inner')
        self.assertEqual(inner.note, {'z': [True, None]})  # after ')' and label
        self.assertEqual(inner.length, 1.0)
        leaf = inner.children[0]
        self.assertEqual(leaf.label, 'a')
        self.assertEqual(leaf.note, {'k': 1})              # after label, before length
        self.assertEqual(leaf.length, 0.5)
        self.assertIsNone(inner.children[1].note)          # node without annotation

    def test_named_internal_node_annotation_after_label(self):
        root = parse_one(b'((a,b)x[&{"v":2}],c);')
        self.assertEqual(root.children[0].label, 'x')
        self.assertEqual(root.children[0].note, {'v': 2})

    def test_field_types_are_preserved(self):
        note = parse_one(
            b'a[&{"i":7,"f":1.5,"s":"x","b":false,"n":null,"a":[1,{}],"o":{"p":"q"}}];'
        ).note
        self.assertEqual(note, {
            'i': 7, 'f': 1.5, 's': 'x', 'b': False, 'n': None,
            'a': [1, {}], 'o': {'p': 'q'},
        })
        self.assertIsInstance(note['i'], int)
        self.assertIsInstance(note['f'], float)

    def test_brackets_and_quotes_inside_payload(self):
        root = parse_one(b'a[&{"s":"[x] } &","a":[[1],{"y":[]}]}];')
        self.assertEqual(root.note, {'s': '[x] } &', 'a': [[1], {'y': []}]})

    def test_plain_comments_remain_ignored(self):
        root = parse_one(b"[head[nested]] (a,[mid] b)r[tail];")
        self.assertTrue(all(node.note is None for _, node in walk(root)))

    def test_annotation_distinguishes_from_comment_by_marker(self):
        # '[&' immediately after '[' opens an annotation; any other char is a comment
        self.assertEqual(parse_one(b'a[&{"a":1}];').note, {'a': 1})
        self.assertIsNone(parse_one(b'a[ &{"a":1}];').note)   # whitespace breaks marker
        self.assertIsNone(parse_one(b'a[x&{"a":1}];').note)   # ordinary nested comment

    def test_invalid_annotation_is_located_and_not_delivered(self):
        cases = [
            (b'a; b[&{bad}];', 'invalid-annotation'),
            (b'a[&{"a":tru}];', 'invalid-annotation'),
            (b'a[&[1,2]];', 'invalid-annotation'),       # top-level must be object
            (b'a[&];', 'invalid-annotation'),            # empty payload
            (b'a[&{"x":NaN}];', 'invalid-annotation'),   # non-finite constant
            (b'a[&{"a":1} ;', 'unclosed-annotation'),
            (b'a[&{"unterminated":"x}];', 'unclosed-annotation'),
            (b'a[&{"a":1}][&{"b":2}];', 'duplicate-annotation'),
            (b'a[&{"a":1}]:1[&{"b":2}];', 'unexpected-token'),
        ]
        for sample, code in cases:
            with self.subTest(sample=sample):
                records, err = read([sample])
                self.assertIsNotNone(err)
                self.assertEqual(err[0], code)
                expected_byte = sample.rfind(b'[&') if code in (
                    'duplicate-annotation', 'unexpected-token') else sample.find(b'[&')
                self.assertEqual(err[1].byte, expected_byte)
                self.assertEqual(len(records), 1 if sample.startswith(b'a;') else 0)

    def test_error_position_tracks_lines_and_columns(self):
        records, err = read([b'a;\n(b, c[&{bad}])x;'])
        self.assertEqual(err[0], 'invalid-annotation')
        self.assertEqual((err[1].byte, err[1].line, err[1].column), (8, 2, 6))

    def test_byte_budget_counts_full_raw_span(self):
        payload = b'a[&{"k":"' + b'x' * 40 + b'"}];'
        span = payload.rfind(b']') - payload.find(b'[') + 1
        records, err = read([payload], Limits(annotation_bytes=span - 1))
        self.assertEqual(err[0], 'annotation-byte-limit')
        self.assertEqual(records, ())
        # exactly fitting is accepted
        records, err = read([payload], Limits(annotation_bytes=span))
        self.assertIsNone(err)
        self.assertEqual(records[0].root.note, {'k': 'x' * 40})

    def test_byte_budget_uses_utf8_width_and_works_across_chunks(self):
        sample = ('a[&{"v":"' + ('中' * 8) + '"}];').encode()
        span = sample.rfind(b']') - sample.find(b'[') + 1
        records, err = read([sample], Limits(annotation_bytes=span - 1))
        self.assertEqual(err[0], 'annotation-byte-limit')
        records, err = read([sample[:6], sample[6:]],
                            Limits(annotation_bytes=span - 1))
        self.assertEqual(err[0], 'annotation-byte-limit')
        # the same bytes fit once the budget covers the full span
        records, err = read([sample[:6], sample[6:]],
                            Limits(annotation_bytes=span))
        self.assertIsNone(err)
        self.assertEqual(records[0].root.note, {'v': '中' * 8})

    def test_annotation_split_across_chunks_is_invariant(self):
        sample = (b'(a[&{"k":[1,2],"s":"[x]"}],b[&{}])r[&{"z":null}]:1;'
                  b' c[&{"m":true}];')
        expected, exp_err = read([sample])
        self.assertIsNone(exp_err)
        for cut in range(len(sample) + 1):
            records, err = read([sample[:cut], sample[cut:]])
            self.assertEqual(err, exp_err)
            self.assertEqual(records, expected)
        rng = random.Random(11)
        for _ in range(40):
            cuts = sorted({0, len(sample),
                           *(rng.randrange(len(sample)) for _ in range(8))})
            parts = [sample[a:b] for a, b in zip(cuts, cuts[1:])]
            records, err = read(parts)
            self.assertEqual(err, exp_err)
            self.assertEqual(records, expected)


class AnnotationEditTests(unittest.TestCase):
    def test_set_and_roundtrip_deterministic(self):
        root = parse_one(b'(a,b)r;')
        updated = set_annotation(root, (0,), {'z': 1, 'a': [True, None, {'x': '中文'}]})
        self.assertIsNone(root.children[0].note)  # original untouched
        text = ''.join(newick(updated))
        # sorted keys, compact separators, literal UTF-8
        self.assertEqual(text, '(a[&{"a":[true,null,{"x":"中文"}],"z":1}],b)r;')
        self.assertEqual(parse_one(text.encode()), updated)

    def test_empty_annotation_differs_from_deleted(self):
        root = parse_one(b'a[&{}];')
        self.assertEqual(root.note, {})
        self.assertEqual(''.join(newick(root)), 'a[&{}];')
        removed = delete_annotation(root, ())
        self.assertIsNone(removed.note)
        self.assertEqual(''.join(newick(removed)), 'a;')
        # deleting an absent annotation is a no-op-equivalent
        self.assertEqual(delete_annotation(removed, ()), removed)

    def test_edit_internal_node_and_reparse_under_cuts(self):
        root = parse_one(b'((a,b)x,c)r;')
        updated = set_annotation(root, (0,), {'role': 'clade'})
        updated = set_annotation(updated, (0, 0), {'leaf': True})
        blob = ''.join(newick(updated)).encode()
        for cut in range(len(blob) + 1):
            records, err = read([blob[:cut], blob[cut:]])
            self.assertIsNone(err)
            self.assertEqual(records[0].root, updated)

    def test_validation(self):
        root = parse_one(b'(a,b)r;')
        with self.assertRaises(TypeError):
            set_annotation(root, (), [1, 2])
        with self.assertRaises(TypeError):
            set_annotation(root, (), {'x': object()})
        with self.assertRaises(KeyError):
            set_annotation(root, (9,), {})
        with self.assertRaises(KeyError):
            set_annotation(root, (0, 1), {})


if __name__ == '__main__':
    unittest.main()
