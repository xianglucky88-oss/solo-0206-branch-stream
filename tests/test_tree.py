import random
import unittest
from branch_stream import Limits, ParseError, Stream, newick, parse_one, summarize
from branch_stream.name_index import name_index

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

class TreeTests(unittest.TestCase):
    def partitions(self, sample):
        yield (sample,)
        yield [sample[i:i+1] for i in range(len(sample))]
        for cut in range(len(sample)+1):
            yield sample[:cut], sample[cut:]
        rng = random.Random(63)
        for _ in range(20):
            cuts = sorted({0, len(sample), *(rng.randrange(len(sample)) for _ in range(10))})
            yield [sample[a:b] for a,b in zip(cuts,cuts[1:])]

    def test_cut_invariance_and_roundtrip(self):
        sample = "[备注[内]] (A_A:+1.2e-3,('β''δ':.5,'x,y':2))Root; lone;".encode()
        expected = read((sample,))
        self.assertIsNone(expected[1])
        for parts in self.partitions(sample):
            self.assertEqual(read(parts), expected)
        first = expected[0][0]
        root = first.root
        self.assertEqual(root.label, 'Root')
        self.assertEqual(name_index(root), {'A A':((0,),), "β'δ":((1,0),), 'x,y':((1,1),)})
        self.assertEqual(summarize(root).missing_lengths, 1)
        self.assertEqual(parse_one(''.join(newick(root)).encode()), root)
        self.assertEqual(sample[first.start.byte:first.end.byte][-1:], b';')

    def test_error_and_prior_delivery_invariance(self):
        cases = [(b'a; (b:1e-,c);', 'invalid-length'), (b'a; (c,', 'incomplete-tree'),
                 (b"a; 'o", 'unclosed-label'), (b'a; [oops', 'unclosed-comment'),
                 (b'a; \xF0\x9F', 'incomplete-utf8'), (b'a; \xFF', 'invalid-utf8')]
        for sample, code in cases:
            expected = read((sample,))
            self.assertEqual(expected[1][0],code)
            self.assertEqual(len(expected[0]),1)
            for parts in self.partitions(sample):
                self.assertEqual(read(parts), expected)

    def test_limits(self):
        self.assertEqual(read([b'(a,(b,c));'], Limits(depth=1))[1][0], 'depth-limit')
        self.assertEqual(read([b"'abc';"], Limits(token=2))[1][0], 'token-limit')
        self.assertEqual(read([b'(a,b);'], Limits(nodes=2))[1][0], 'node-limit')
        self.assertEqual(read([b'[[]]a;'], Limits(comment_depth=1))[1][0], 'comment-depth-limit')
