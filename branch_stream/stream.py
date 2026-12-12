from .delivery import Delivery
from .errors import ParseError
from .lexer import Lexer
from .limits import Limits
from .machine import TreeMachine
from .utf8 import Utf8Input


class Stream:
    """Incremental Newick reader.

    ``exact=True`` selects archive mode: branch lengths are never converted
    to binary floats.  Each node keeps an exact decimal value and the exact
    original spelling, so nothing is rounded to zero and re-serialisation
    reproduces the caller's digits.  ``Limits.exponent`` and
    ``Limits.number_bytes`` are honoured only in that mode.
    """

    def __init__(self, limits=None, *, exact=None, archive=None):
        limits = Limits() if limits is None else limits
        if archive is not None:
            if exact is not None and bool(exact) != bool(archive):
                raise TypeError('exact and archive disagree')
            exact = archive
        if exact is None:
            exact = bool(getattr(limits, 'exact', False)
                         or getattr(limits, 'archive', False))
        self.input = Utf8Input()
        self.lexer = Lexer(limits, exact=exact)
        max_exponent = getattr(limits, 'exponent', None)
        if max_exponent is not None:
            from .exact import MAX_EXPONENT
            max_exponent = min(max_exponent, MAX_EXPONENT)
        self.machine = TreeMachine(
            limits, exact=exact, max_exponent=max_exponent)
        self.delivery = Delivery()
        self.exact = exact
        self.closed = False

    def _consume(self, tokens):
        for token in tokens:
            self.delivery.accept(token, self.machine.consume(token))

    def feed(self, chunk):
        if self.closed:
            raise RuntimeError('stream is closed')
        if not isinstance(chunk, bytes):
            raise TypeError('chunk must be bytes')
        try:
            for char, pos in self.input.characters(chunk):
                self._consume(self.lexer.consume(char, pos))
        except ParseError:
            self.closed = True
            raise

    def finish(self):
        if self.closed:
            raise RuntimeError('stream is closed')
        self.closed = True
        self.input.finish()
        self._consume(self.lexer.finish())
        self.machine.finish(self.input.position)

    def drain(self):
        return self.delivery.drain()
