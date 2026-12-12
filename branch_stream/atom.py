from .errors import ParseError
from .token import Token


class Atom:
    """Accumulates one bare token.

    ``limit`` bounds ordinary words and quoted labels, in characters (the
    historical behaviour).  ``number_limit``, when given (archive mode), is
    the caller's per-number cap, in bytes, for a branch-length spelling.  It
    is enforced as characters arrive, so an over-long spelling is rejected
    without ever being buffered in full.
    """

    def __init__(self, limit, number_limit=None):
        self.limit = limit
        self.number_limit = number_limit
        self.current = limit
        self.number = False
        self.size = 0
        self.start = None
        self.parts = []

    def begin(self, start, *, number=False):
        self.start = start
        self.number = number and self.number_limit is not None
        self.current = self.number_limit if self.number else self.limit
        self.size = 0

    def append(self, char, at):
        if self.number:
            size = self.size + len(char.encode('utf-8'))
            if size > self.current:
                # Point at the beginning of the offending number, where it
                # occurs in the original archive.
                raise ParseError('number-limit', self.start)
            self.size = size
        elif len(self.parts) >= self.current:
            raise ParseError('token-limit', at)
        self.parts.append(char)

    def take(self, kind):
        item = Token(kind, ''.join(self.parts), self.start)
        self.start = None
        self.number = False
        self.size = 0
        self.parts.clear()
        return item
