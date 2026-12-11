import re
from math import isfinite
from .errors import ParseError

DECIMAL = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')

def parse_length(token):
    if token.kind != 'word' or not DECIMAL.fullmatch(token.text):
        raise ParseError('invalid-length', token.start)
    length = float(token.text)
    if not isfinite(length) or length < 0:
        raise ParseError('invalid-length', token.start)
    return length
