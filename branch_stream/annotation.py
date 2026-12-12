import json
from math import isfinite

from .errors import ParseError
from .punctuation import breaks_word


def format_label(label):
    if label is None:
        return ''
    if not label or '_' in label or any(breaks_word(c) for c in label):
        return "'" + label.replace("'", "''") + "'"
    return label


def format_length(length):
    if length is None:
        return ''
    if not isfinite(length) or length < 0:
        raise ValueError('invalid branch length')
    return ':' + repr(float(length))


class AnnotationText:
    """Collects the payload of a ``[& ... ]`` node annotation across chunks.

    The payload excludes the surrounding ``[&`` / ``]``. JSON string state is
    tracked so brackets inside strings never close the annotation early. The
    budget counts every raw byte of the full span, including the markers.
    """

    def __init__(self, limit, start):
        self.limit = limit
        self.start = start
        self.used = 2  # the opening '[' and '&'
        self.parts = []
        self.in_string = False
        self.escaped = False
        self.stack = []  # JSON-internal brackets; empty means payload top level

    def consume(self, char, at):
        width = len(char.encode('utf-8'))
        if self.used + width > self.limit:
            raise ParseError('annotation-byte-limit', at)
        self.used += width
        if self.in_string:
            self.parts.append(char)
            if self.escaped:
                self.escaped = False
            elif char == '\\':
                self.escaped = True
            elif char == '"':
                self.in_string = False
            return False
        if char == '"':
            self.in_string = True
        elif char in '[{':
            self.stack.append(char)
        elif char == ']':
            if not self.stack:
                return True  # the annotation's own closing bracket
            self.stack.pop()
        elif char == '}':
            self.stack.pop()
        self.parts.append(char)
        return False

    def text(self):
        return ''.join(self.parts)


def _reject_constant(_name):
    raise ValueError('non-finite JSON constant is not allowed')


def parse_annotation(token):
    try:
        value = json.loads(token.text, parse_constant=_reject_constant)
    except (json.JSONDecodeError, ValueError) as error:
        raise ParseError('invalid-annotation', token.start) from error
    if not isinstance(value, dict):
        raise ParseError('invalid-annotation', token.start)
    return value


def format_annotation(note):
    payload = json.dumps(note, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return '[&' + payload + ']'
