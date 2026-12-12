"""Streaming Newick boundary scanner that preserves raw bytes.

The scanner does *not* build a parse tree: it only decides which decompressed
bytes belong to a Newick tree (from its first non-whitespace byte through the
terminating ``;``) and which bytes are gaps between trees.  It understands
exactly the lexical contexts where structural characters lose meaning:

* single-quoted labels with doubled quotes (``'it''s'``) as escapes,
* nested square-bracket comments ``[ ... [ ... ] ... ]``,
* ordinary whitespace.

Everything else is passed through untouched, so grammar details beyond tree
delimiting do not affect delivery.  An unterminated tree, label or comment at
end of input is reported as :data:`FailureKind.NEWICK_TRUNCATED`, which is
distinct from every gzip-level truncation.

Skip mode (:meth:`NewickScanner.begin_skip_to_semicolon`) reuses the exact same
lexical state machine but emits nothing, swallowing bytes up to and including
the next *structural* ``;`` (one outside quotes and comments).  It closes a
tree whose opening gzip member was lost, so the tail of that tree in the next
member is never mistaken for a brand-new tree.
"""

from .errors import FailureKind

GAP = 'gap'
TREE = 'tree'
QUOTE = 'quote'
COMMENT = 'comment'
WHITESPACE = frozenset((0x20, 0x09, 0x0A, 0x0D, 0x0B, 0x0C))
APOS = 0x27   # '
OPEN = 0x5B   # [
CLOSE = 0x5D  # ]
SEMI = 0x3B   # ;


class NewickTruncated(Exception):
    """Raised internally at end of input while a tree is still open."""

    def __init__(self, kind, global_byte):
        self.kind = kind
        self.global_byte = global_byte
        super().__init__(f'{kind.value} at byte {global_byte}')


class NewickScanner:
    def __init__(self, max_comment_depth=32):
        self.state = GAP
        self.comment_depth = 0
        self.quote_pending = False  # previous byte was a quote inside a label
        self.tree_start = None      # global decompressed byte of first byte
        self.max_comment_depth = max_comment_depth
        self.ordinal = 0            # number of completed trees seen
        self.skipping = False       # swallow until the next structural ';'

    @property
    def in_tree(self):
        return self.state != GAP

    def begin_skip_to_semicolon(self):
        """Discard bytes until the next structural ``;`` (inclusive)."""
        self.skipping = True
        # TREE lexical context so quotes/comments are honoured while hunting
        # for the structural ';'; nothing is emitted while skipping.
        self.state = TREE
        self.comment_depth = 0
        self.quote_pending = False
        self.tree_start = None

    def _begin_tree(self, global_byte):
        self.state = TREE
        self.tree_start = global_byte

    def scan(self, data, base, sink):
        """Process ``data`` whose first byte is at global offset ``base``.

        ``sink(kind, chunk, chunk_base)`` receives raw chunks tagged
        :data:`GAP` or :data:`TREE` with the global offset of the chunk's
        first byte.  A completed tree is announced with
        ``sink('end', (start, end), start)``.
        """
        # buf_base[0] is the global offset of buf[0]; held in a list so the
        # per-character step helpers can update it across a GAP -> TREE switch.
        buf = bytearray()
        buf_base = [base]
        pos = base
        for ch in data:
            if self.skipping:
                self._step_skip(ch)
                pos += 1
                continue
            pos = self._step(ch, pos, sink, buf, buf_base)
            # Keep buf_base aligned with the first un-emitted buffered byte.
            if not buf:
                buf_base[0] = pos
        if buf:
            sink(TREE if self.state != GAP else GAP, bytes(buf), buf_base[0])

    # -- lexical state machine ----------------------------------------------

    def _step_skip(self, ch):
        """Advance the lexical machine while swallowing every byte."""
        if self.state == QUOTE:
            if self.quote_pending:
                self.quote_pending = False
                if ch == APOS:
                    return  # doubled quote: still inside the label
                # Label just closed; re-dispatch this byte in TREE context so
                # an immediate '[' or ';' is not skipped as an ordinary byte.
                self.state = TREE
            else:
                if ch == APOS:
                    self.quote_pending = True
                return
        if self.state == COMMENT:
            if ch == OPEN:
                self.comment_depth += 1
            elif ch == CLOSE:
                self.comment_depth -= 1
                if self.comment_depth == 0:
                    self.state = TREE
            return
        # state == TREE
        if ch == APOS:
            self.state = QUOTE
            self.quote_pending = False
        elif ch == OPEN:
            self.state = COMMENT
            self.comment_depth = 1
        elif ch == SEMI:
            # Structural terminator of the lost tree.
            self.skipping = False
            self.state = GAP
            self.quote_pending = False
            self.comment_depth = 0

    def _step(self, ch, pos, sink, buf, buf_base):
        if self.state == GAP:
            if ch in WHITESPACE:
                buf.append(ch)
                return pos + 1
            if buf:
                sink(GAP, bytes(buf), buf_base[0])
                buf.clear()
            self._begin_tree(pos)
            # This byte starts the tree; any bytes buffered from now on have
            # this position as their base.
            buf_base[0] = pos
            # The tree's first byte may itself open a quoted label or comment;
            # re-dispatch it in TREE context so the lexical state is correct.
            if ch == APOS or ch == OPEN or ch == SEMI:
                return self._step_tree(ch, pos, sink, buf)
            buf.append(ch)
            return pos + 1

        if self.state == QUOTE:
            if self.quote_pending:
                self.quote_pending = False
                if ch == APOS:
                    # Escaped doubled quote: the second quote is label content.
                    buf.append(ch)
                    return pos + 1
                # The label closed on the previous quote.  This byte is not
                # label content; re-dispatch it in TREE context exactly once so
                # an immediate '[' or ';' is honoured without duplication.
                self.state = TREE
                return self._step_tree(ch, pos, sink, buf)
            buf.append(ch)
            if ch == APOS:
                self.quote_pending = True
            return pos + 1

        if self.state == COMMENT:
            buf.append(ch)
            if ch == OPEN:
                self.comment_depth += 1
                if self.comment_depth > self.max_comment_depth:
                    self.comment_depth = self.max_comment_depth
            elif ch == CLOSE:
                self.comment_depth -= 1
                if self.comment_depth == 0:
                    self.state = TREE
            return pos + 1

        return self._step_tree(ch, pos, sink, buf)

    def _step_tree(self, ch, pos, sink, buf):
        if ch == APOS:
            self.state = QUOTE
            self.quote_pending = False
            buf.append(ch)
        elif ch == OPEN:
            self.state = COMMENT
            self.comment_depth = 1
            buf.append(ch)
        elif ch == SEMI:
            buf.append(ch)
            sink(TREE, bytes(buf), pos + 1 - len(buf))
            buf.clear()
            start = self.tree_start
            self.ordinal += 1
            self.state = GAP
            self.tree_start = None
            sink('end', (start, pos + 1), start)
        else:
            buf.append(ch)
        return pos + 1

    def finish(self, global_length):
        """Validate that no tree, label or comment is left open."""
        if self.state == QUOTE or self.quote_pending:
            raise NewickTruncated(FailureKind.NEWICK_TRUNCATED,
                                  self.tree_start or global_length)
        if self.state == COMMENT:
            raise NewickTruncated(FailureKind.NEWICK_TRUNCATED,
                                  self.tree_start or global_length)
        if self.state == TREE:
            raise NewickTruncated(FailureKind.NEWICK_TRUNCATED,
                                  self.tree_start if self.tree_start is not None
                                  else global_length)

    def reset(self):
        """Drop any partial tree state (the owning gzip member failed)."""
        self.state = GAP
        self.comment_depth = 0
        self.quote_pending = False
        self.tree_start = None
        self.skipping = False
