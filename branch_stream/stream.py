from .delivery import Delivery
from .errors import ParseError
from .lexer import Lexer
from .limits import Limits
from .machine import TreeMachine
from .utf8 import Utf8Input

class Stream:
    def __init__(self, limits=Limits()):
        self.input = Utf8Input()
        self.lexer = Lexer(limits)
        self.machine = TreeMachine(limits)
        self.delivery = Delivery()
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
