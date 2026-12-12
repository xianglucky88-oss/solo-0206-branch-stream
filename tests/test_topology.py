from unittest import TestCase

from branch_stream import Node, Stream, compare_topologies, parse_one


class TopologyTests(TestCase):
    def test_streamed_trees_distinguish_polytomy_from_conflict(self):
        stream = Stream()
        payload = b'((A,B),C,D); (A,(C,B),D); (D,C,B,A);'
        for start in range(0, len(payload), 3):
            stream.feed(payload[start:start + 3])
        stream.finish()
        first, conflict, unresolved = (tree.root for tree in stream.drain())
        delta = compare_topologies(first, conflict)
        self.assertEqual(delta.distance, 2)
        self.assertEqual(delta.left_only[0].side, ('A', 'B'))
        self.assertEqual(delta.left_only[0].conflicts_with, ('B', 'C'))
        self.assertFalse(delta.compatible)
        refinement = compare_topologies(first, unresolved)
        self.assertEqual(refinement.distance, 1)
        self.assertTrue(refinement.compatible)

    def test_unrooted_reorientation_unary_edges_and_lengths(self):
        first = parse_one(b'((A:1,B:1),(C:1,D:1));')
        second = parse_one(b'(D:3,C:2,((B,A)inner)outer);')
        rooted = compare_topologies(first, second)
        self.assertEqual(rooted.shared, 1)
        self.assertEqual(rooted.distance, 1)
        unrooted = compare_topologies(first, second, rooted=False)
        self.assertEqual(unrooted.shared, 1)
        self.assertEqual(unrooted.distance, 0)
        self.assertEqual(unrooted, compare_topologies(second, first, rooted=False))

    def test_deep_tree_and_invalid_leaf_sets(self):
        tree = Node('leaf')
        for _ in range(2500):
            tree = Node(None, children=(tree,))
        self.assertEqual(compare_topologies(tree, Node('leaf'), rooted=False).distance, 0)
        with self.assertRaisesRegex(ValueError, 'duplicate leaf'):
            compare_topologies(parse_one(b'(a,a);'), parse_one(b'(a,b);'))
        with self.assertRaisesRegex(ValueError, 'leaf sets differ'):
            compare_topologies(parse_one(b'(a,b);'), parse_one(b'(a,c);'))
        with self.assertRaisesRegex(ValueError, 'named leaves'):
            compare_topologies(Node(None), Node(None))
