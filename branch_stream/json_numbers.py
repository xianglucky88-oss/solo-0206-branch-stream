import re
from math import isfinite

from .errors import ParseError

NUMBER = re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')


class NumberReader:
    """Accumulates a JSON number until the following structural byte."""

    def __init__(self, first, start):
        self.start = start
        self.text = first

    def consume(self, char):
        if char in ' \t\n\r,]}':
            return True
        self.text += char
        return False

    def value(self):
        if not NUMBER.fullmatch(self.text):
            raise ParseError('invalid-json-number', self.start)
        result = float(self.text) if '.' in self.text or 'e' in self.text.lower() else int(self.text)
        if not isfinite(result):
            raise ParseError('invalid-json-number', self.start)
        return result

    def finish(self, at):
        raise ParseError('unexpected-end', self.start)
