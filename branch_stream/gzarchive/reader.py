"""Archive reader: ordered, checksum-gated delivery of Newick trees.

The reader owns four moving parts:

* a file-backed :class:`~branch_stream.gzarchive.spool.Spool` holding incoming
  compressed bytes within a memory head,
* a compacting :class:`~branch_stream.gzarchive.spool.Window` the gzip state
  machine parses from,
* :class:`~branch_stream.gzarchive.gzip_members.GzipParser`, which validates
  every member (CRC32 and ISIZE) and reports its compressed interval,
* :class:`~branch_stream.gzarchive.scanner.NewickScanner`, which marks tree
  boundaries inside the decompressed byte stream.

Delivery rule: a tree becomes collectable only after it is terminated by ``;``
and *every* member contributing bytes to it has validated.  A member failure
invalidates exactly the trees that touch that member; trees confirmed earlier
remain collectable forever.
"""

from dataclasses import dataclass

from .errors import BudgetExceeded, FailureKind
from .gzip_members import GZIP_MAGIC, GzipParser, MemberFailure
from .readback import Locator, Segment
from .scanner import NewickScanner, NewickTruncated, TREE
from .spool import Budget, Spool, Window


@dataclass(frozen=True, slots=True)
class MemberDiagnostic:
    """Diagnostic for one failed gzip member slot (or a Newick-level EOF)."""

    kind: FailureKind
    member_index: int
    compressed_start: int
    compressed_at: int
    detail: str

    @property
    def is_gzip_failure(self):
        return self.kind.is_gzip_failure

    @property
    def is_truncation(self):
        return self.kind.is_truncation

    def __str__(self):
        return (f'member {self.member_index} '
                f'compressed_start={self.compressed_start} '
                f'fault_at={self.compressed_at} '
                f'kind={self.kind.value}: {self.detail}')


# Alias kept for callers that want the generic name.
Diagnostic = MemberDiagnostic


@dataclass(slots=True)
class _Span:
    """A tree's contiguous presence inside one gzip member."""

    member_index: int
    decompressed_start: int
    decompressed_end: int


@dataclass(slots=True)
class _PendingTree:
    ordinal: int
    spool: Spool
    decompressed_start: int
    decompressed_end: int
    spans: list


class ArchivedTree:
    """A delivered Newick tree with its intervals and compressed locator."""

    __slots__ = ('ordinal', 'decompressed_start', 'decompressed_end',
                 'member_indices', 'segments', '_spool', '_consumed')

    def __init__(self, pending, segments):
        self.ordinal = pending.ordinal
        self.decompressed_start = pending.decompressed_start
        self.decompressed_end = pending.decompressed_end
        self.member_indices = tuple(s.member_index for s in segments)
        self.segments = tuple(segments)
        self._spool = pending.spool
        self._consumed = False

    @property
    def size(self):
        return self.decompressed_end - self.decompressed_start

    @property
    def locator(self):
        """:class:`~branch_stream.gzarchive.readback.Locator` for local readback."""
        return Locator(self.segments, self.decompressed_start,
                       self.decompressed_end)

    def read_bytes(self, block=65536):
        """Yield the tree's exact original decompressed bytes in blocks."""
        if self._consumed:
            raise RuntimeError('tree bytes have already been consumed once')
        self._consumed = True
        yield from self._spool.read_all(block)

    def read_all_bytes(self):
        """Return the whole tree as one ``bytes`` object (may be very large)."""
        return b''.join(self.read_bytes())

    def close(self):
        """Release the backing buffer (RAM head or temporary file)."""
        if self._spool is not None:
            self._spool.close()
            self._spool = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __len__(self):
        return self.size

    def __del__(self):
        try:
            self.close()
        except Exception:  # pragma: no cover - best effort cleanup
            pass


class ArchiveReader:
    """Streaming reader for concatenated gzip members carrying Newick trees."""

    def __init__(self, budget=1 << 20, tmp_dir=None, block=None,
                 max_comment_depth=32):
        self.budget = Budget(budget)
        self.tmp_dir = tmp_dir
        # Fixed allocations keep live-window behaviour independent of the
        # caller's feed() chunk sizes.
        self.block = block or max(64, budget // 4)
        self.window_cap = max(128, budget // 2)
        self._archive = Spool(self.budget, tmp_dir, prefix='gzarchive-in-')
        self._window = Window(self.budget, self.window_cap)
        self.scanner = NewickScanner(max_comment_depth)
        self._parser = GzipParser(
            self._on_header, self._on_decompressed,
            self._on_member_valid, self._on_member_failure)
        self._members = {}            # index -> validated Member
        self._delivered = []          # ArchivedTree, in order
        self._pending = []            # _PendingTree awaiting member validity
        self._diagnostics = []
        self._draft = None            # _PendingTree under construction
        self._resync = False
        # After a failed member the decompressed boundary is unreliable: a
        # tree that started before the failure cannot be reconstructed and the
        # next bytes may be its middle.  The barrier suppresses every new tree
        # until a whole member validates, proving the stream is aligned again.
        self._barrier = False
        self._barrier_tree_open = False
        self._eof = False
        self._closed = False
        self._total_decompressed = 0
        self._total_compressed = 0

    # -- public API ----------------------------------------------------------

    def feed(self, chunk):
        """Append one arbitrary-sized compressed chunk and pump the pipeline."""
        if self._closed:
            raise RuntimeError('reader is closed')
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            raise TypeError('chunk must be bytes-like')
        if self._eof:
            raise RuntimeError('finish() has already been called')
        self._archive.write(bytes(chunk), self.block)
        self._total_compressed += len(chunk)
        self._pump()

    def finish(self):
        """Declare end of input; flush trailing diagnostics and validate EOF."""
        if self._closed:
            raise RuntimeError('reader is closed')
        self._eof = True
        self._pump()
        if self.scanner.skipping:
            # The lost tree's terminating ';' never arrived because the stream
            # really ended here.  This is a consequence of the earlier member
            # failure, not an independent Newick truncation; just clean up.
            self.scanner.reset()
            self._abort_draft()
        elif self.scanner.in_tree:
            # After every gzip concern is settled, an open Newick construct is
            # a Newick-level truncation (the decompressed stream ended early).
            try:
                self.scanner.finish(self._total_decompressed)
            except NewickTruncated as error:
                self._diagnostics.append(MemberDiagnostic(
                    kind=error.kind, member_index=-1,
                    compressed_start=-1, compressed_at=-1,
                    detail=('Newick stream ended inside a tree/label/comment '
                            f'at decompressed byte {error.global_byte}')))
            self._abort_draft()
        self._release_available()

    def drain(self):
        """Return and detach all currently collectable trees, in order."""
        self._release_available()
        out = self._delivered
        self._delivered = []
        return tuple(out)

    def diagnostics(self):
        """Return and detach all accumulated member diagnostics, in order."""
        out = self._diagnostics
        self._diagnostics = []
        return tuple(out)

    @property
    def pending_count(self):
        """Trees held back because a contributing member is not yet validated."""
        return len(self._pending) + (1 if self._draft is not None else 0)

    @property
    def total_decompressed(self):
        return self._total_decompressed

    @property
    def total_compressed(self):
        return self._total_compressed

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._archive.close()
        for pending in self._pending:
            pending.spool.close()
        if self._draft is not None:
            self._draft.spool.close()
        for tree in self._delivered:
            tree.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- pumping -------------------------------------------------------------

    def _pump(self):
        def spool_drained():
            return self._archive.position == self._archive.written

        while True:
            progressed = False
            if len(self._window.buf) < self.window_cap:
                added = self._window.refill(self._archive, self.block)
                if added:
                    progressed = True
            if self._resync:
                if self._do_resync():
                    progressed = True
                if self._resync:
                    if not progressed:
                        break  # need more fed bytes to find the next magic
                    continue
            if self._window.buf:
                before = len(self._window.buf)
                self._parser.pump(self._window)
                if len(self._window.buf) != before:
                    progressed = True
            if not progressed and self._window.buf and \
                    self._parser.bad_magic_pending:
                break  # resync owns the remaining window bytes
            if not progressed and len(self._window.buf) >= self.window_cap \
                    and not spool_drained():
                # The window is full, the spool still holds bytes, and the
                # state machine could not consume anything: the atomic unit in
                # flight (a gzip header field, an unterminated deflate block…)
                # is larger than the budgeted window can ever hold.
                raise BudgetExceeded(
                    f'gzip unit in state {self._parser.state!r} does not fit '
                    f'in the {self.window_cap}-byte parse window; raise the '
                    'RAM budget')
            if spool_drained() and not self._window.buf:
                break
            if not progressed:
                # No bytes moved and nothing to refill: only legitimate once
                # everything has been consumed; otherwise loop would spin.
                break
        if self._eof and spool_drained() and not self._resync:
            self._parser.finish_eof(self._window)

    def _do_resync(self):
        """Skip non-member bytes up to the next gzip magic signature."""
        idx = self._window.find(GZIP_MAGIC)
        if idx >= 0:
            if idx:
                self._window.take(idx)
            self._resync = False
            self._parser.resync_at()
            return True
        # The signature can straddle a window boundary: keep a possible first
        # magic byte, discard the rest.
        tail = 1 if self._window.buf and self._window.buf[-1] == GZIP_MAGIC[0] \
            else 0
        keep = len(self._window.buf) - tail
        if keep:
            self._window.take(keep)
        return False

    # -- gzip parser callbacks ----------------------------------------------

    def _on_header(self, member):
        # A clean header anchors a new decompressed region.  If a tree was
        # physically open when the previous member failed, the bytes up to and
        # including the next structural ';' are that lost tree's untrusted
        # tail.  Enter skip mode so that tail is swallowed and never forms a
        # deliverable tree; the first tree starting after that ';' is genuine.
        if self._barrier and self._barrier_tree_open:
            self._abort_draft()
            self.scanner.begin_skip_to_semicolon()
            self._barrier_tree_open = False

    def _on_decompressed(self, plain):
        base = self._total_decompressed
        self._total_decompressed = base + len(plain)
        member = self._parser.member
        member_index = member.index if member is not None else -1

        def sink(kind, payload, payload_base):
            if kind == 'end':
                if self._draft is not None:
                    self._finish_draft(payload[0], payload[1])
                return
            if kind == TREE:
                if self._draft is None:
                    self._begin_draft()
                self._draft.spool.write(payload, self.block)
                self._note_draft_span(member_index, payload_base,
                                      payload_base + len(payload))
            # GAP bytes are intentionally discarded.

        self.scanner.scan(plain, base, sink)

    def _on_member_valid(self, member):
        self._members[member.index] = member
        # The member that survived the barrier fully validated: the stream is
        # aligned and subsequent members are trusted again.
        self._barrier = False
        self._release_available()

    def _on_member_failure(self, failure):
        assert isinstance(failure, MemberFailure)
        self._diagnostics.append(MemberDiagnostic(
            kind=failure.kind,
            member_index=failure.member_index,
            compressed_start=failure.compressed_start,
            compressed_at=failure.compressed_at,
            detail=failure.detail))
        # Every tree that touches the failed member is undeliverable, as is
        # any draft still open when the member breaks (it may have started in
        # an earlier member and run into this one).
        failed = failure.member_index
        kept = []
        for pending in self._pending:
            if any(span.member_index == failed for span in pending.spans):
                pending.spool.close()
            else:
                kept.append(pending)
        self._pending = kept
        # Remember whether a Newick tree was physically open at the failure.
        # A DEFLATE-level failure may have swallowed decompressed bytes (the
        # tree's opening could be among them), so treat it conservatively as an
        # open tree and skip to the next structural ';' during realignment.
        # Checksum/trailer failures happen after every byte was decompressed,
        # so the scanner's own state is trustworthy for them.
        if failure.kind == FailureKind.GZIP_DEFLATE_INVALID:
            tree_was_open = True
        else:
            tree_was_open = self.scanner.in_tree
        if self._draft is not None:
            self._abort_draft()
        self._barrier = True
        self._barrier_tree_open = tree_was_open
        self._resync = True

    # -- draft / pending bookkeeping ----------------------------------------

    def _begin_draft(self):
        spool = Spool(self.budget, self.tmp_dir, prefix='gzarchive-tree-')
        self._draft = _PendingTree(
            ordinal=self.scanner.ordinal + 1, spool=spool,
            decompressed_start=self._total_decompressed,
            decompressed_end=self._total_decompressed,
            spans=[])

    def _note_draft_span(self, member_index, start, end):
        draft = self._draft
        if member_index < 0:
            return
        if draft.spans and draft.spans[-1].member_index == member_index:
            draft.spans[-1].decompressed_end = max(
                draft.spans[-1].decompressed_end, end)
        else:
            draft.spans.append(_Span(member_index, start, end))
        draft.decompressed_end = max(draft.decompressed_end, end)

    def _finish_draft(self, start, end):
        draft = self._draft
        draft.decompressed_start = start
        draft.decompressed_end = end
        self._pending.append(draft)
        self._draft = None

    def _abort_draft(self):
        if self._draft is not None:
            self._draft.spool.close()
            self._draft = None

    def _release_available(self):
        """Move FIFO-pending trees to delivery once all members are valid."""
        remaining = []
        for pending in self._pending:
            needed = {span.member_index for span in pending.spans}
            if needed <= self._members.keys():
                segments = []
                for span in pending.spans:
                    member = self._members[span.member_index]
                    segments.append(Segment(
                        member_index=span.member_index,
                        compressed_start=member.compressed_start,
                        compressed_end=member.compressed_end,
                        member_decompressed_start=member.decompressed_start,
                        decompressed_start=span.decompressed_start,
                        decompressed_end=span.decompressed_end))
                tree = ArchivedTree(pending, segments)
                pending.spool = None  # ownership transfers to the tree
                self._delivered.append(tree)
            else:
                remaining.append(pending)
        self._pending = remaining
