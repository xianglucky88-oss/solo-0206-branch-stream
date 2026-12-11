from .errors import ParseError
from .stream import Stream

def parse_forest(chunks, *, limits=None):
    stream = Stream() if limits is None else Stream(limits)
    for chunk in chunks:
        try:
            stream.feed(chunk)
        except ParseError:
            yield from stream.drain()
            raise
        yield from stream.drain()
    stream.finish()
    yield from stream.drain()
