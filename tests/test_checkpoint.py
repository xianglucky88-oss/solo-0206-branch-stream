import json
import os
import random
import tempfile
import unittest

from branch_stream import Limits, ParseError, Stream, newick
from branch_stream.checkpoint import CheckpointError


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


def key(records):
    return tuple((r.ordinal, r.start, r.end, ''.join(newick(r.root)))
                 for r in records)


def read_with_checkpoints(sample, cuts, *, drain_at_cut=True):
    """Split *sample* at *cuts*, checkpointing at each cut.

    After a cut the previous stream is discarded; only the checkpoint and the
    remaining bytes are used, mirroring a hand-off between processes.
    """
    cuts = set(cuts)
    out = []
    err = None
    stream = Stream()
    previous = 0
    try:
        for cut in sorted(cuts):
            stream.feed(sample[previous:cut])
            if drain_at_cut:
                out.extend(stream.drain())
            stream = Stream.restore(stream.checkpoint())
            previous = cut
        stream.feed(sample[previous:])
        stream.finish()
    except ParseError as error:
        err = error.code, error.position
    out.extend(stream.drain())
    return tuple(out), err


class CheckpointTests(unittest.TestCase):
    SAMPLE = (
        b"[outer[inner]] (A_A:+1.2e-3,('B''C':.5,'x,y':2))Root;"
        b" lone; (a,b,c); d:3;"
    )

    def assert_same(self, sample, cuts, drain_at_cut=True):
        expected = read((sample,))
        got = read_with_checkpoints(sample, cuts, drain_at_cut=drain_at_cut)
        self.assertEqual(key(got[0]), key(expected[0]))
        self.assertEqual(got[1], expected[1])
        self.assertEqual([r.root for r in got[0]], [r.root for r in expected[0]])

    def test_every_byte_cut(self):
        for cut in range(len(self.SAMPLE) + 1):
            with self.subTest(cut=cut):
                self.assert_same(self.SAMPLE, (cut,))
                self.assert_same(self.SAMPLE, (cut,), drain_at_cut=False)

    def test_many_cut_points(self):
        rng = random.Random(7)
        for _ in range(30):
            cuts = sorted({0, len(self.SAMPLE),
                           *(rng.randrange(len(self.SAMPLE) + 1) for _ in range(5))})
            with self.subTest(cuts=cuts):
                self.assert_same(self.SAMPLE, cuts)
                self.assert_same(self.SAMPLE, cuts, drain_at_cut=False)

    def test_cut_inside_utf8_character(self):
        sample = 'a; (βγ,δ);'.encode()
        for cut in range(len(sample) + 1):
            with self.subTest(cut=cut):
                self.assert_same(sample, (cut,))

    def test_cut_inside_label_comment_and_quotes(self):
        samples = [
            b"a; 'long quoted label';",
            b"a; [comment with [nesting]] b;",
            b"a; verylongtoken;",
            b"a; Name_With_Underscores;",
            b"a; (b:'1.5e-3');",
        ]
        for sample in samples:
            for cut in range(len(sample) + 1):
                with self.subTest(sample=sample, cut=cut):
                    self.assert_same(sample, (cut,))

    def test_errors_survive_the_handoff(self):
        cases = [
            (b'a; (b:1e-,c);', 'invalid-length'),
            (b'a; (c,', 'incomplete-tree'),
            (b"a; 'o", 'unclosed-label'),
            (b'a; [oops', 'unclosed-comment'),
            (b'a; \xF0\x9F', 'incomplete-utf8'),
            (b'a; \xFF', 'invalid-utf8'),
            (b'a; ]', 'unexpected-comment-close'),
            (b'(a,b); c,', 'orphan-delimiter'),
            (b'(a,b); (c,d)', 'incomplete-tree'),
        ]
        for sample, code in cases:
            expected = read((sample,))
            self.assertEqual(expected[1][0], code)
            for cut in range(len(sample) + 1):
                with self.subTest(sample=sample, cut=cut):
                    self.assert_same(sample, (cut,))

    def test_limits_preserved(self):
        cases = [
            (b'(a,(b,c));', Limits(depth=1), 'depth-limit'),
            (b"'abc';", Limits(token=2), 'token-limit'),
            (b'(a,b);', Limits(nodes=2), 'node-limit'),
            (b'[[]]a;', Limits(comment_depth=1), 'comment-depth-limit'),
        ]
        for sample, limits, code in cases:
            expected = read((sample,), limits)[1]
            self.assertEqual(expected[0], code)
            for cut in range(len(sample) + 1):
                stream = Stream(limits)
                try:
                    stream.feed(sample[:cut])
                except ParseError:
                    continue
                restored = Stream.restore(stream.checkpoint())
                with self.assertRaises(ParseError) as caught:
                    restored.feed(sample[cut:])
                    restored.finish()
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(caught.exception.position, expected[1])

    def test_pending_trees_are_delivered_in_order(self):
        stream = Stream()
        stream.feed(b'a; (b,c); (d,')
        # a and (b,c) are complete but not yet confirmed by drain
        restored = Stream.restore(stream.checkpoint())
        restored.feed(b'e); f;')
        restored.finish()
        records = restored.drain()
        self.assertEqual([r.ordinal for r in records], [1, 2, 3, 4])
        self.assertEqual([r.start.byte for r in records], [0, 3, 10, 17])
        self.assertEqual([r.end.byte for r in records], [2, 9, 16, 19])

    def test_checkpoint_after_drain_carries_only_open_tail(self):
        stream = Stream()
        stream.feed(b'a; (b,c); (d,e')
        before = len(stream.checkpoint())
        stream.drain()
        after = len(stream.checkpoint())
        self.assertLess(after, before)
        # Already confirmed trees are gone entirely.
        restored = Stream.restore(stream.checkpoint())
        restored.feed(b');')
        restored.finish()
        self.assertEqual([r.ordinal for r in restored.drain()], [3])

    def test_checkpoint_size_independent_of_drained_history(self):
        stream = Stream()
        sizes = []
        for index in range(200):
            stream.feed(b'ab;')
            stream.drain()
            if index in (0, 9, 99, 199):
                sizes.append(len(stream.checkpoint()))
        # Only the byte/ordinal digits may grow; no tree content remains.
        self.assertLessEqual(max(sizes) - min(sizes), 20)
        self.assertLess(max(sizes), 1000)

    def test_resume_after_finished_stream(self):
        stream = Stream()
        stream.feed(b'a; b;')
        stream.finish()
        restored = Stream.restore(stream.checkpoint())
        self.assertEqual([r.ordinal for r in restored.drain()], [1, 2])
        with self.assertRaises(RuntimeError):
            restored.feed(b'c;')

    def test_checkpoint_roundtrips_through_a_file(self):
        prefix = b"alpha; (beta,gamma); (delta"
        stream = Stream()
        stream.feed(prefix)
        saved = stream.checkpoint()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'progress.json')
            with open(path, 'wb') as handle:
                handle.write(saved)
            with open(path, 'rb') as handle:
                restored = Stream.restore(handle.read())
        restored.feed(b',epsilon);')
        restored.finish()
        expected = read((prefix + b',epsilon);',))[0]
        self.assertEqual(key(restored.drain()), key(expected))

    def test_checkpoint_is_transportable_json(self):
        stream = Stream()
        stream.feed(b"(a,'b''c'); d")
        saved = stream.checkpoint()
        self.assertIsInstance(saved, bytes)
        state = json.loads(saved.decode('utf-8'))
        self.assertEqual(state['format'], 'branch-stream-checkpoint')
        self.assertEqual(state['version'], 1)

    def test_malformed_checkpoints_are_rejected(self):
        for value in (b'', b'not json', b'{}', b'[]', b'"text"',
                      b'{"format":"branch-stream-checkpoint","version":99}'):
            with self.subTest(value=value):
                with self.assertRaises(CheckpointError):
                    Stream.restore(value)
        stream = Stream()
        stream.feed(b'a;')
        state = json.loads(stream.checkpoint())
        state['machine']['draft'] = {
            'mode': 'bogus', 'children': {'roots': [], 'nodes': []}}
        with self.assertRaises(CheckpointError):
            Stream.restore(json.dumps(state).encode())

    def test_errored_stream_can_hand_off_pending_trees_and_error(self):
        stream = Stream()
        with self.assertRaises(ParseError):
            stream.feed(b'a; (b,c); (d,')
            stream.feed(b']')
        saved = stream.checkpoint()
        restored = Stream.restore(saved)
        self.assertEqual(restored.error.code, 'unexpected-comment-close')
        self.assertEqual([r.ordinal for r in restored.drain()], [1, 2])
        with self.assertRaises(RuntimeError):
            restored.feed(b'e);')
        with self.assertRaises(RuntimeError):
            restored.finish()

    def test_checkpoint_of_a_fresh_stream_is_a_valid_start(self):
        restored = Stream.restore(Stream().checkpoint())
        restored.feed(b'x;')
        restored.finish()
        self.assertEqual([r.ordinal for r in restored.drain()], [1])

    def test_save_progress_alias_matches_checkpoint(self):
        stream = Stream()
        stream.feed(b'(a,[note]')
        self.assertEqual(stream.save_progress(), stream.checkpoint())

    def test_limits_override_on_restore(self):
        stream = Stream()
        stream.feed(b'(a')
        restored = Stream.restore(stream.checkpoint(), limits=Limits(nodes=1))
        self.assertEqual(restored.limits, Limits(nodes=1))
        with self.assertRaises(ParseError) as caught:
            restored.feed(b',b);')
        self.assertEqual(caught.exception.code, 'node-limit')


if __name__ == '__main__':
    unittest.main()
