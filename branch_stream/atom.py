from .errors import ParseError
from .token import Token

class Atom:
    def __init__(self, limit):
        self.limit = limit
        self.start = None
        self.parts = []

    def append(self, char, at):
        if len(self.parts) >= self.limit:
            raise ParseError('token-limit', at)
        self.parts.append(char)

    def take(self, kind):
        item = Token(kind, ''.join(self.parts), self.start)
        self.start = None
        self.parts.clear()
        return item
