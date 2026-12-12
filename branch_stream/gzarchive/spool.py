"""RAM-budgeted byte buffers with transparent spillover to temporary files.

The archive reader must keep honouring a fixed working-memory budget even when
a single gzip member or a single Newick tree is larger than that budget.  The
trick is to never need the whole unit in RAM at once:

* :class:`Spool` is an append-then-read-sequentially buffer split into two
  segments: an optional backing file holding every flushed prefix, and a RAM
  head holding the bytes appended since the last flush.  A stream of any size
  therefore only needs the head in memory.
* :class:`Window` is the compacting parse window fed from a spool.
* :class:`Budget` is the shared counter.  When an allocation would exceed the
  limit it first asks every registered spool to spill its head; only if no
  spool can make room does it raise :class:`BudgetExceeded`.

Changing input chunk sizes cannot change behaviour: every write is sliced into
fixed-size allocations and every read is a fixed-size refill.
"""

import tempfile

from .errors import BudgetExceeded

#: Smallest budget that can hold a gzip header prefix, an 8-byte trailer and a
#: refill window at the same time.  Budgets below this are rejected up front.
MIN_BUDGET = 256


class Budget:
    """Shared working-memory counter with spillback pressure handling."""

    def __init__(self, limit):
        if not isinstance(limit, int) or limit <= 0:
            raise BudgetExceeded(
                f'budget {limit!r} is not a positive integer number of bytes')
        if limit < MIN_BUDGET:
            raise BudgetExceeded(
                f'budget {limit} bytes cannot hold a basic processing unit; '
                f'minimum is {MIN_BUDGET} bytes')
        self.limit = limit
        self.used = 0
        self.high_water = 0
        self._spillers = []

    def register(self, spill_callback):
        self._spillers.append(spill_callback)

    def acquire(self, size, *, unit='buffer'):
        """Reserve ``size`` bytes, spilling spool heads on pressure.

        Raises :class:`BudgetExceeded` when one allocation alone exceeds the
        whole budget or when every spillable buffer has been flushed and the
        unspillable parse window still leaves no room for the basic unit.
        """
        if size <= 0:
            return
        if size > self.limit:
            raise BudgetExceeded(
                f'{unit} of {size} bytes exceeds the whole RAM budget of '
                f'{self.limit} bytes; it cannot be split further')
        if self.used + size <= self.limit:
            self.used += size
            self.high_water = max(self.high_water, self.used)
            return
        # Under pressure: flush spool heads, biggest first, until it fits.
        while self.used + size > self.limit:
            heads = [(cb(), cb) for cb in self._spillers]
            heads = [(n, cb) for n, cb in heads if n > 0]
            if not heads:
                break
            heads.sort(key=lambda item: item[0], reverse=True)
            heads[0][1]()  # flush one head, then re-measure for fairness
        if self.used + size > self.limit:
            raise BudgetExceeded(
                f'need {size} bytes for {unit} but {self.used} of '
                f'{self.limit} budget bytes are held by an unspillable window')
        self.used += size
        self.high_water = max(self.high_water, self.used)

    def release(self, size):
        if size <= 0:
            return
        if size > self.used:  # pragma: no cover - defensive accounting
            raise RuntimeError('budget release exceeds reservation')
        self.used -= size


class Spool:
    """Sequential byte buffer: a flushed file prefix plus a RAM head.

    Invariant: bytes ``[0, file_end)`` live in the backing file, bytes
    ``[file_end, written)`` live in ``_head``.  Reads consume the file prefix
    first (the file cursor always equals the consumed position while it is
    below ``file_end``), then the head.
    """

    def __init__(self, budget, tmp_dir=None, prefix='gzarchive-'):
        self.budget = budget
        self.tmp_dir = tmp_dir
        self.prefix = prefix
        self._head = bytearray()
        self._file = None
        self._file_end = 0      # bytes flushed to the file (also head origin)
        self._written = 0       # total bytes appended
        self._position = 0      # total bytes consumed
        budget.register(self._spill)

    @property
    def head_bytes(self):
        return len(self._head)

    @property
    def written(self):
        return self._written

    @property
    def position(self):
        return self._position

    def write(self, data, block):
        """Append ``data`` in fixed ``block``-sized budget allocations."""
        view = memoryview(data)
        total = len(view)
        cursor = 0
        while cursor < total:
            size = min(block, total - cursor)
            self.budget.acquire(size, unit='spool block')
            self._head += view[cursor:cursor + size]
            cursor += size
            self._written += size

    def _spill(self):
        """Flush the RAM head to the backing file. Returns bytes freed."""
        if not self._head:
            return 0
        if self._file is None:
            self._file = tempfile.TemporaryFile(
                mode='w+b', dir=self.tmp_dir, prefix=self.prefix)
        else:
            # Reads may have moved the cursor; writes always append at end.
            self._file.seek(0, 2)
        self._file.write(bytes(self._head))
        self._file.flush()
        freed = len(self._head)
        self._file_end = self._written
        self._head.clear()
        self.budget.release(freed)
        return freed

    def read(self, size):
        """Consume up to ``size`` bytes from the front (may be short)."""
        out = bytearray()
        if self._file is not None and self._position < self._file_end:
            # The cursor may sit at end-of-file after a spill; seek to the
            # exact byte that has not been consumed yet.
            self._file.seek(self._position)
            want = min(size - len(out), self._file_end - self._position)
            while want > 0:
                chunk = self._file.read(want)
                if not chunk:  # pragma: no cover - backing file is local
                    break
                out += chunk
                want -= len(chunk)
        head_taken = 0
        if len(out) < size and self._head:
            head_taken = min(size - len(out), len(self._head))
            out += self._head[:head_taken]
            del self._head[:head_taken]
            # Head bytes were RAM-resident; free their reservation now that
            # the caller holds them (the parse window reserves its own copy).
            self.budget.release(head_taken)
        got = len(out)
        self._position += got
        return bytes(out)

    def read_all(self, block):
        """Yield the whole remaining content in budget-sized pieces."""
        while True:
            chunk = self.read(block)
            if not chunk:
                return
            yield chunk

    def close(self):
        if self._file is not None:
            self._file.close()
            self._file = None
        if self._head:
            self.budget.release(len(self._head))
            self._head.clear()
        self._file_end = self._written = self._position = 0

    def __del__(self):
        try:
            self.close()
        except Exception:  # pragma: no cover - best effort cleanup
            pass


class Window:
    """Compacting parse window over the unconsumed tail of a :class:`Spool`.

    The gzip state machine works only on the bytes held here; consumed prefixes
    are released immediately so the window never grows with stream length.
    ``base`` is the absolute archive offset of ``buf[0]``.
    """

    def __init__(self, budget, cap):
        self.budget = budget
        self.cap = cap
        self.buf = bytearray()
        self.base = 0

    @property
    def end(self):
        """Absolute offset just past the last buffered byte."""
        return self.base + len(self.buf)

    def refill(self, spool, block):
        """Pull one block (or less) from the spool; returns bytes added."""
        room = self.cap - len(self.buf)
        if room <= 0:
            raise BudgetExceeded(
                f'parse window of {self.cap} bytes is full and the gzip unit '
                'in it cannot be consumed; raise the RAM budget')
        size = min(block, room)
        chunk = spool.read(size)
        if chunk:
            self.budget.acquire(len(chunk), unit='parse window')
            self.buf += chunk
        return len(chunk)

    def take(self, size):
        if size > len(self.buf):
            raise IndexError('window does not hold that many bytes')
        out = bytes(self.buf[:size])
        del self.buf[:size]
        self.base += size
        self.budget.release(size)
        return out

    def take_byte(self):
        value = self.buf[0]
        del self.buf[:1]
        self.base += 1
        self.budget.release(1)
        return value

    def starts_with(self, signature):
        return self.buf[:len(signature)] == bytearray(signature)

    def find(self, signature):
        """Relative index of the next occurrence of ``signature`` or -1."""
        return self.buf.find(signature)
