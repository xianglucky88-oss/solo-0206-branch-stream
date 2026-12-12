from collections import deque

from .archive_records import ArchiveTree, ElementDiagnostic
from .errors import ParseError
from .json_reader import JsonReader
from .limits import Limits
from .memory_budget import MemoryBudget
from .stream import Stream
from .utf8 import Utf8Input


class ArchiveStream:
    """Streaming reader for a JSON array of Newick tree records.

    feed() accepts arbitrary byte chunks; drain() returns ArchiveTree and
    ElementDiagnostic records in element order.  Element-level failures are
    delivered as diagnostics and do not stop the stream, while outer JSON
    corruption or truncation raises ParseError and closes the stream; the
    already-confirmed prefix remains drainable.
    """

    def __init__(self, limits=Limits()):
        self.limits = limits
        self.budget = MemoryBudget(limits.memory)
        self.input = Utf8Input()
        self.reader = JsonReader(limits, self.budget)
        self.results = deque()
        self.closed = False

    def feed(self, chunk):
        if self.closed:
            raise RuntimeError('stream is closed')
        if not isinstance(chunk, bytes):
            raise TypeError('chunk must be bytes')
        try:
            for char, pos in self.input.characters(chunk):
                self.reader.consume(char, pos)
            self._settle()
        except ParseError:
            # Confirm every element already fully delimited before the
            # fatal outer error; the failure must not void its prefix.
            self._settle()
            self.closed = True
            raise

    def finish(self):
        if self.closed:
            raise RuntimeError('stream is closed')
        self.closed = True
        try:
            self.input.finish()
            self.reader.finish(self.input.position)
        finally:
            self._settle()

    def drain(self):
        result = tuple(self.results)
        for item in result:
            self.budget.release(item.raw_bytes)
        self.results.clear()
        return result

    # -- internals --------------------------------------------------------

    def _settle(self):
        while self.reader.events:
            event = self.reader.events.pop(0)
            self._process(event)

    def _process(self, event):
        if event.rejected:
            self.results.append(ElementDiagnostic(
                event.ordinal, 'container', event.code,
                event.start, event.end, event.raw_bytes))
            return
        record = self._validate(event)
        if record is not None:
            self.results.append(record)

    def _validate(self, event):
        value = event.value
        if not isinstance(value, dict):
            return self._container(event, 'element-not-object')
        if any(key not in ('newick', 'rooted') for key in value):
            return self._container(event, 'unknown-field')
        if 'newick' not in value:
            return self._container(event, 'missing-newick-field')
        payload = value['newick']
        if not isinstance(payload, str):
            return self._container(event, 'invalid-newick-field')
        if 'rooted' in value and not isinstance(value['rooted'], bool):
            return self._container(event, 'invalid-rooted-field')
        rooted = value.get('rooted')
        return self._parse_tree(event, payload.encode('utf-8'), rooted)
    def _container(self, event, code):
        return ElementDiagnostic(
            event.ordinal, 'container', code,
            event.start, event.end, event.raw_bytes)

    def _parse_tree(self, event, data, rooted):
        stream = Stream(self.limits)
        try:
            stream.feed(data)
            stream.finish()
        except ParseError as error:
            return ElementDiagnostic(
                event.ordinal, 'tree', error.code,
                event.start, event.end, event.raw_bytes,
                inner_position=error.position)
        records = stream.drain()
        if len(records) != 1:
            return ElementDiagnostic(
                event.ordinal, 'tree', 'multiple-trees',
                event.start, event.end, event.raw_bytes)
        record = records[0]
        return ArchiveTree(
            event.ordinal, record.root, rooted,
            event.start, event.end, event.raw_bytes)


def parse_archive(chunks, *, limits=None):
    """Convenience generator: yield records until the first fatal error."""
    stream = ArchiveStream() if limits is None else ArchiveStream(limits)
    for chunk in chunks:
        try:
            stream.feed(chunk)
        except ParseError:
            yield from stream.drain()
            raise
        yield from stream.drain()
    stream.finish()
    yield from stream.drain()
