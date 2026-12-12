from .errors import ParseError

LITERALS = {'t': 'true', 'f': 'false', 'n': 'null'}
VALUES = {'true': True, 'false': False, 'null': None}


class LiteralReader:
    def __init__(self, first, start):
        self.word = LITERALS.get(first)
        if self.word is None:
            raise ParseError('invalid-json-literal', start)
        self.start = start
        self.seen = first

    def consume(self, char, at):
        if not self.word.startswith(self.seen + char):
            raise ParseError('invalid-json-literal', at)
        self.seen += char
        return self.seen == self.word

    def finish(self, at):
        raise ParseError('unexpected-end', at)

    def value(self):
        return VALUES[self.word]
