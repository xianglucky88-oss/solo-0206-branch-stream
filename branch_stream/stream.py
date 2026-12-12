from .delivery import Delivery
from .errors import ParseError
from .lexer import Lexer
from .limits import Limits
from .machine import TreeMachine
from .utf8 import Utf8Input

class Stream:
    def __init__(self, limits=Limits()):
        self.limits = limits
        self.input = Utf8Input()
        self.lexer = Lexer(limits)
        self.machine = TreeMachine(limits)
        self.delivery = Delivery()
        self.closed = False
        self.finished = False
        self.error = None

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
        except ParseError as error:
            self.closed = True
            self.error = error
            raise

    def finish(self):
        if self.closed:
            raise RuntimeError('stream is closed')
        self.closed = True
        try:
            self.input.finish()
            self._consume(self.lexer.finish())
            self.machine.finish(self.input.position)
        except ParseError as error:
            self.closed = True
            self.error = error
            raise
        self.finished = True

    def drain(self):
        return self.delivery.drain()

    def checkpoint(self):
        """Serialize this stream so another process can continue reading it.

        The checkpoint keeps only content which has not yet been confirmed by
        ``drain``: unfinished lexer input, open frames, pending drafts, trees
        which were delivered but not drained yet and the UTF-8 decoder tail.
        Already drained trees are forgotten, so checkpoint size and resume work
        depend only on unfinished or unconfirmed input.  A stream which stopped
        with a parse error may also be checkpointed; the pending trees and the
        error travel with it.
        """
        from . import checkpoint as checkpoint_module
        return checkpoint_module.encode(self)

    def save_progress(self):
        """Alias for :meth:`checkpoint`."""
        return self.checkpoint()

    @classmethod
    def restore(cls, data, *, limits=None):
        """Create a stream which continues from a checkpoint value."""
        from . import checkpoint as checkpoint_module
        return checkpoint_module.restore(data, limits=limits, stream_type=cls)
