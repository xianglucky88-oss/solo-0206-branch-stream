import json
import os
import random
import tempfile
import unittest

from branch_stream.gzarchive import (
    ArchiveReader, BudgetExceeded, FailureKind, MIN_BUDGET,
    locator_from_json, locator_to_json, readback_tree)
from gzarchive_helpers import (
    cut, gzip_member, with_crc_corrupted, with_deflate_corrupted,
    with_size_corrupted)


def consume(blob, budget=1 << 16, chunk_size=None, tmp_dir=None):
    """Feed ``blob`` and return (trees, diagnostics, reader)."""
    reader = ArchiveReader(budget=budget, tmp_dir=tmp_dir)
    if chunk_size is None:
        reader.feed(blob)
    else:
        for i in range(0, len(blob), chunk_size):
            reader.feed(blob[i:i + chunk_size])
    reader.finish()
    trees = []
    for tree in reader.drain():
        trees.append((tree.ordinal, tree.read_all_bytes(), tree.locator))
        tree.close()
    diags = reader.diagnostics()
    return trees, diags, reader


class ChunkedArchiveTests(unittest.TestCase):
    def partitions(self, blob):
        yield None
        yield 1
        yield 2
        yield 3
        rng = random.Random(17)
        for _ in range(12):
            yield rng.randrange(1, max(2, len(blob) + 1))

    def assert_invariant(self, blob, expected_trees, expected_kinds,
                         budget=1 << 16):
        baseline = None
        for chunk_size in self.partitions(blob):
            trees, diags, reader = consume(
                blob, budget=budget, chunk_size=chunk_size)
            reader.close()
            observed = ([(ordinal, payload) for ordinal, payload, _ in trees],
                        [d.kind for d in diags])
            if baseline is None:
                baseline = observed
            self.assertEqual(observed, baseline)
        self.assertEqual(baseline[0], expected_trees)
        self.assertEqual(baseline[1], expected_kinds)
        return trees

    def test_multi_member_ordered_delivery(self):
        blob = gzip_member(b'(a:1,b:2); (c,d);') + gzip_member(b'three;')
        trees = self.assert_invariant(
            blob,
            [(1, b'(a:1,b:2);'), (2, b'(c,d);'), (3, b'three;')],
            [])
        # Every delivery carries the original decompressed interval.
        self.assertEqual(
            [loc.decompressed_start for _, _, loc in trees], [0, 11, 17])
        self.assertEqual(
            [loc.decompressed_end for _, _, loc in trees], [10, 17, 23])

    def test_tree_spanning_members_with_locator(self):
        blob = gzip_member(b'((a,b),') + gzip_member(b'c); next;')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'a.gz')
            with open(path, 'wb') as handle:
                handle.write(blob)
            trees = self.assert_invariant(
                blob, [(1, b'((a,b),c);'), (2, b'next;')], [])
            first = trees[0][2]
            self.assertEqual([s.member_index for s in first.segments], [0, 1])
            self.assertEqual(first.segments[0].compressed_end,
                             first.segments[1].compressed_start)
            for block in (1, 2, 3, 7, 64):
                self.assertEqual(
                    b''.join(readback_tree(path, first, block=block)),
                    b'((a,b),c);')
            # JSON-serialisable, self-describing locator.
            restored = locator_from_json(locator_to_json(first))
            self.assertEqual(
                b''.join(readback_tree(path, restored)), b'((a,b),c);')

    def test_quoted_semicolon_and_comments_do_not_split_trees(self):
        plain = b"(a,'x;y',z[note;still]); tail;"
        blob = gzip_member(plain[:12]) + gzip_member(plain[12:])
        self.assert_invariant(
            blob,
            [(1, b"(a,'x;y',z[note;still]);"), (2, b'tail;')],
            [])

    def test_doubled_quote_escape(self):
        blob = gzip_member(b"'it''s';")
        self.assert_invariant(blob, [(1, b"'it''s';")], [])

    def test_optional_header_fields_and_hcrc(self):
        member = gzip_member(
            b'x;', name=b'tree.nwk', comment=b'note', extra=b'\x01\x02AB',
            fhcr=True)
        self.assert_invariant(member, [(1, b'x;')], [])

    def test_bad_header_crc_rejects_member_and_reports_offset(self):
        member = gzip_member(b'x;', name=b'tree.nwk', fhcr=True)
        # The two FHCRC bytes sit immediately before the DEFLATE payload.
        hlen = 10 + len(b'tree.nwk') + 1 + 2
        bad = bytearray(member)
        bad[hlen - 1] ^= 0xFF
        trees, diags, reader = consume(bytes(bad))
        reader.close()
        self.assertEqual(trees, [])
        self.assertEqual(diags[0].kind, FailureKind.GZIP_BAD_HEADER_CRC)
        self.assertEqual(diags[0].compressed_start, 0)
        self.assertFalse(diags[0].is_truncation)


class MemberFailureTests(unittest.TestCase):
    def test_confirmed_trees_survive_a_corrupt_member(self):
        good = gzip_member(b'first; second;')
        bad = with_crc_corrupted(gzip_member(b'third; fourth;'))
        blob = good + bad
        trees, diags, reader = consume(blob, chunk_size=1)
        reader.close()
        self.assertEqual([p for _, p, _ in trees], [b'first;', b'second;'])
        self.assertEqual(len(diags), 1)
        diag = diags[0]
        self.assertEqual(diag.kind, FailureKind.GZIP_CRC_MISMATCH)
        self.assertEqual(diag.member_index, 1)
        self.assertEqual(diag.compressed_start, len(good))
        self.assertTrue(diag.is_gzip_failure)
        self.assertFalse(diag.is_truncation)

    def test_tree_depending_on_bad_member_is_never_delivered(self):
        # CRC-only corruption keeps the DEFLATE byte stream (and thus the
        # lexical boundaries) intact, so the member still emits a closing ';'.
        # The member is rejected anyway, and the next fully valid member's
        # tree must still be delivered.
        first = gzip_member(b'ok;')
        bad = with_crc_corrupted(gzip_member(b'bad;'))
        second = gzip_member(b'later;')
        blob = first + bad + second
        trees, diags, reader = consume(blob)
        reader.close()
        delivered = [p for _, p, _ in trees]
        self.assertEqual(delivered, [b'ok;', b'later;'])
        self.assertEqual([d.kind for d in diags],
                         [FailureKind.GZIP_CRC_MISMATCH])

    def test_open_tree_swallowed_until_realignment(self):
        # When the corruption destroys the closing ';', the tree that was open
        # across the failure is swallowed up to the next structural ';'; only
        # trees starting cleanly after it are delivered.
        first = gzip_member(b'ok;')
        broken = with_deflate_corrupted(gzip_member(b'(part1,'))
        second = gzip_member(b'part2); later;')
        blob = first + broken + second
        trees, diags, reader = consume(blob)
        reader.close()
        delivered = [p for _, p, _ in trees]
        self.assertNotIn(b'part2);', delivered)
        self.assertIn(b'later;', delivered)
        self.assertTrue(any(d.kind == FailureKind.GZIP_CRC_MISMATCH
                            for d in diags))

    def test_skip_honours_semicolons_inside_quotes_and_comments(self):
        first = gzip_member(b'ok;')
        broken = with_deflate_corrupted(gzip_member(b'(a'))
        # The first structural ';' closes the lost tree; the quoted ';' and
        # the comment ';' inside that tail must not end the skip early.
        tail = b"(x'y;z'[c;]); done;"
        blob = first + broken + gzip_member(tail)
        trees, diags, reader = consume(blob)
        reader.close()
        delivered = [p for _, p, _ in trees]
        self.assertEqual(delivered, [b'ok;', b'done;'])

    def test_size_mismatch_is_distinct_from_crc(self):
        blob = with_size_corrupted(gzip_member(b'x;'))
        _, diags, reader = consume(blob)
        reader.close()
        self.assertEqual(diags[0].kind, FailureKind.GZIP_SIZE_MISMATCH)

    def test_gzip_trailer_truncation_vs_newick_truncation(self):
        member = gzip_member(b'complete; (incomplete')
        # The gzip trailer is exactly 8 bytes; cutting into it (but not into
        # the DEFLATE payload) is a gzip-level trailer truncation.
        truncated = cut(member, 3)
        _, diags, reader = consume(truncated)
        reader.close()
        self.assertEqual(diags[0].kind, FailureKind.GZIP_TRAILER_TRUNCATED)
        self.assertTrue(diags[0].is_truncation)

        # A perfectly valid gzip stream whose Newick content never closes.
        valid = gzip_member(b'complete; (incomplete')
        trees, diags2, reader = consume(valid)
        reader.close()
        self.assertEqual([p for _, p, _ in trees], [b'complete;'])
        self.assertEqual(diags2[0].kind, FailureKind.NEWICK_TRUNCATED)
        self.assertFalse(diags2[0].is_gzip_failure)
        self.assertTrue(diags2[0].is_truncation)
        self.assertEqual(diags2[0].member_index, -1)

    def test_header_truncation(self):
        member = gzip_member(b'x;')
        _, diags, reader = consume(member[:6])
        reader.close()
        self.assertEqual(diags[0].kind, FailureKind.GZIP_HEADER_TRUNCATED)
        self.assertEqual(diags[0].compressed_start, 0)

    def test_bad_magic_resyncs_at_next_member(self):
        good = gzip_member(b'one;')
        following = gzip_member(b'two;')
        blob = good + b'\x00\x01garbage' + following
        trees, diags, reader = consume(blob, chunk_size=1)
        reader.close()
        self.assertEqual([p for _, p, _ in trees], [b'one;', b'two;'])
        self.assertEqual(diags[0].kind, FailureKind.GZIP_BAD_MAGIC)
        self.assertEqual(diags[0].member_index, 1)
        self.assertEqual(diags[0].compressed_start, len(good))

    def test_magic_byte_split_across_feeds_is_not_an_error(self):
        member = gzip_member(b'only;')
        reader = ArchiveReader(budget=512)
        reader.feed(member[:1])
        self.assertEqual(reader.diagnostics(), ())
        reader.feed(member[1:])
        reader.finish()
        trees = [(t.ordinal, t.read_all_bytes()) for t in reader.drain()]
        self.assertEqual(trees, [(1, b'only;')])
        self.assertEqual(reader.diagnostics(), ())
        reader.close()

    def test_diagnostic_str_carries_index_offset_and_category(self):
        _, diags, reader = consume(with_crc_corrupted(gzip_member(b'x;')))
        reader.close()
        text = str(diags[0])
        self.assertIn('member 0', text)
        self.assertIn('compressed_start=0', text)
        self.assertIn('gzip-crc-mismatch', text)


class BudgetTests(unittest.TestCase):
    def test_below_minimum_budget_rejected(self):
        with self.assertRaises(BudgetExceeded):
            ArchiveReader(budget=MIN_BUDGET - 1)

    def test_oversized_tree_and_member_spool_to_disk(self):
        big = b'(' + b'a,' * 5000 + b'b);'
        blob = gzip_member(big)
        with tempfile.TemporaryDirectory() as tmp:
            trees, diags, reader = consume(
                blob, budget=MIN_BUDGET * 2, chunk_size=1, tmp_dir=tmp)
            reader.close()
        self.assertEqual(trees[0][1], big)
        self.assertEqual(diags, ())

    def test_ram_usage_never_exceeds_budget(self):
        blob = gzip_member(b'leaf; ' * 4000) + gzip_member(b'final;')
        reader = ArchiveReader(budget=2048)
        rng = random.Random(5)
        i = 0
        while i < len(blob):
            step = rng.randrange(1, 9)
            reader.feed(blob[i:i + step])
            i += step
            self.assertLessEqual(reader.budget.used, reader.budget.limit)
        reader.finish()
        self.assertLessEqual(reader.budget.used, reader.budget.limit)
        count = 0
        for tree in reader.drain():
            self.assertTrue(tree.read_all_bytes().endswith(b';'))
            tree.close()
            count += 1
        self.assertEqual(count, 4001)
        reader.close()

    def test_late_drain_does_not_lose_trees(self):
        blob = gzip_member(b'a; b; c;')
        reader = ArchiveReader(budget=1024)
        for i in range(0, len(blob), 2):
            reader.feed(blob[i:i + 2])
        reader.finish()
        # Consumer only collects after the whole archive was already processed.
        drained = reader.drain()
        self.assertEqual([t.read_all_bytes() for t in drained],
                         [b'a;', b'b;', b'c;'])
        for tree in drained:
            tree.close()
        reader.close()

    def test_long_header_fields_stream_inside_a_tiny_budget(self):
        # A header field far longer than the parse window must not require
        # holding it all at once: fixed-size streaming handles it, spilling to
        # temp storage under memory pressure instead of raising.
        member = gzip_member(b'x;', name=b'n' * 8192,
                             comment=b'c' * 4096)
        with tempfile.TemporaryDirectory() as tmp:
            trees, diags, reader = consume(
                member, budget=MIN_BUDGET * 2, chunk_size=1, tmp_dir=tmp)
            reader.close()
        self.assertEqual([(o, p) for o, p, _ in trees], [(1, b'x;')])
        self.assertEqual(diags, ())

    def test_budget_smaller_than_a_basic_unit_is_rejected(self):
        # An 8-byte gzip trailer plus a refill window is the smallest atomic
        # footprint; budgets that cannot hold it are refused up front rather
        # than failing midway through an archive.
        for too_small in (0, 1, 8, 64, MIN_BUDGET - 1):
            with self.assertRaises(BudgetExceeded):
                ArchiveReader(budget=too_small)


class ReadbackTests(unittest.TestCase):
    def test_readback_only_touches_listed_members(self):
        first = gzip_member(b'alpha; beta;')
        second = gzip_member(b'gamma;')
        third = gzip_member(b'delta;')
        blob = first + second + third
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'arc.gz')
            with open(path, 'wb') as handle:
                handle.write(blob)
            trees, diags, reader = consume(blob)
            reader.close()
            self.assertEqual(diags, ())
            target = next(loc for ordinal, _, loc in trees if ordinal == 3)
            self.assertEqual([s.member_index for s in target.segments], [1])
            payload = b''.join(readback_tree(path, target))
            self.assertEqual(payload, b'gamma;')
            # Locator JSON is plain data and round-trips.
            payload2 = b''.join(readback_tree(
                path, locator_from_json(json.dumps(json.loads(
                    locator_to_json(target))))))
            self.assertEqual(payload2, b'gamma;')

    def test_readback_detects_a_shortened_archive(self):
        member = gzip_member(b'x;')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'arc.gz')
            with open(path, 'wb') as handle:
                handle.write(member)
            trees, _, reader = consume(member)
            reader.close()
            locator = trees[0][2]
            with open(path, 'r+b') as handle:
                handle.truncate(len(member) - 2)
            with self.assertRaises(Exception):
                b''.join(readback_tree(path, locator))


class InvarianceFuzzTests(unittest.TestCase):
    def _random_newick(self, rng):
        labels = ['a', 'b', 'c', 'd', 'e', 'xy', 'its', 'cn']

        def leaf():
            text = rng.choice(labels)
            return "'" + text + "'" if rng.random() < 0.5 else text

        def tree(depth):
            if depth <= 0 or rng.random() < 0.4:
                return leaf()
            count = rng.randrange(2, 4)
            node = '(' + ','.join(tree(depth - 1) for _ in range(count)) + ')'
            return node + (leaf() if rng.random() < 0.3 else '')

        count = rng.randrange(1, 4)
        return ('; '.join(tree(rng.randrange(0, 3)) for _ in range(count))
                + ';').encode()

    def test_random_archives_are_chunk_and_budget_invariant(self):
        rng = random.Random(2024)
        whitespace = frozenset((0x20, 0x09, 0x0A, 0x0D, 0x0B, 0x0C))
        strip_gap = lambda blob: bytes(b for b in blob if b not in whitespace)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'fuzz.gz')
            for _ in range(40):
                plains = [self._random_newick(rng)
                          for _ in range(rng.randrange(1, 5))]
                blob = b''.join(gzip_member(p) for p in plains)
                with open(path, 'wb') as handle:
                    handle.write(blob)
                reference = None
                for budget in (256, 512, 4096):
                    reader = ArchiveReader(budget=budget, tmp_dir=tmp)
                    cuts, i = [0], 0
                    while i < len(blob):
                        i += rng.randrange(1, 8)
                        cuts.append(min(i, len(blob)))
                    for lo, hi in zip(cuts, cuts[1:]):
                        reader.feed(blob[lo:hi])
                        self.assertLessEqual(reader.budget.used,
                                             reader.budget.limit)
                    reader.finish()
                    observed = []
                    for tree in reader.drain():
                        payload = tree.read_all_bytes()
                        readback = b''.join(readback_tree(
                            path, tree.locator,
                            block=rng.choice((1, 3, 16, 4096))))
                        self.assertEqual(readback, payload)
                        observed.append(payload)
                        tree.close()
                    self.assertEqual(reader.diagnostics(), ())
                    joined = b''.join(observed)
                    self.assertEqual(joined, strip_gap(b''.join(plains)))
                    if reference is None:
                        reference = joined
                    else:
                        self.assertEqual(joined, reference)
                    reader.close()

    def test_random_corruptions_always_diagnose_and_keep_good_trees(self):
        rng = random.Random(77)
        for _ in range(40):
            count = rng.randrange(2, 5)
            members = [gzip_member(f't{j};'.encode() * rng.randrange(1, 3))
                       for j in range(count)]
            bad = rng.randrange(count)
            kind = rng.randrange(4)
            if kind == 0:
                members[bad] = with_crc_corrupted(members[bad])
            elif kind == 1:
                members[bad] = with_size_corrupted(members[bad])
            elif kind == 2:
                members[bad] = with_deflate_corrupted(members[bad])
            else:
                members[bad] = cut(members[bad], rng.randrange(1, 7))
            blob = b''.join(members)
            reader = ArchiveReader(budget=rng.choice((256, 512, 2048)))
            cuts, i = [0], 0
            while i < len(blob):
                i += rng.randrange(1, 6)
                cuts.append(min(i, len(blob)))
            for lo, hi in zip(cuts, cuts[1:]):
                reader.feed(blob[lo:hi])
            reader.finish()
            diagnostics = reader.diagnostics()
            self.assertTrue(diagnostics)
            self.assertTrue(any(d.kind.is_gzip_failure for d in diagnostics))
            for diag in diagnostics:
                if diag.kind.is_gzip_failure:
                    self.assertGreaterEqual(diag.member_index, 0)
                    self.assertGreaterEqual(diag.compressed_start, 0)
            for tree in reader.drain():
                self.assertTrue(tree.read_all_bytes().endswith(b';'))
            reader.close()


if __name__ == '__main__':
    unittest.main()
