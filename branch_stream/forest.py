from .errors import ParseError
from .stream import Stream


def parse_forest(chunks, *, limits=None, exact=False):
    """Parse a byte stream of trees, yielding each tree as it completes.

    Errors are raised after the trees completed before the error have been
    yielded, so callers can keep every fully delivered tree.
    """
    stream = Stream(limits, exact=exact)
    for chunk in chunks:
        try:
            stream.feed(chunk)
        except ParseError:
            yield from stream.drain()
            raise
        yield from stream.drain()
    stream.finish()
    yield from stream.drain()
