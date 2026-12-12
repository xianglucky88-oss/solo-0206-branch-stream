from dataclasses import dataclass, field

from .errors import ParseError
from .json_literals import LiteralReader
from .json_numbers import NumberReader
from .json_strings import StringReader


@dataclass(slots=True)
class _Element:
    """Bookkeeping for one in-flight top-level array element."""
    ordinal: int
    start: object
    bytes: int = 0
    last: object = None
    rejected: bool = False
    code: str | None = None
    depth: int = 0

    def reject(self, code):
        if not self.rejected:
            self.rejected = True
            self.code = code


@dataclass(slots=True)
class _Frame:
    kind: str                       # 'array' | 'object'
    value: object
    state: str                      # see _array_step / _object_step
    pending_key: object = None
    keys: set = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class JsonEvent:
    ordinal: int
    start: object
    end: object
    raw_bytes: int
    value: object
    rejected: bool
    code: str | None


class JsonReader:
    """Incremental parser for one top-level JSON array.

    Emits a JsonEvent per fully delimited array element.  An element that
    breaches a caller budget or the container schema is marked rejected, but
    its JSON syntax is still scanned to the closing boundary so later
    elements remain deliverable.  Grammar violations raise ParseError and
    are fatal: the prefix already confirmed stays available.
    """

    def __init__(self, limits, budget):
        self.limits = limits
        self.budget = budget
        self.stack = []
        self.element = None
        self.scalar = None
        self.scalar_kind = None
        self.started = False
        self.closed = False
        self.ordinal = 0
        self.events = []

    # -- entry point ------------------------------------------------------

    def consume(self, char, at):
        if self.scalar is None and char in ' \t\n\r':
            return
        if self.closed:
            raise ParseError('trailing-data', at)
        self.pending_width = len(char.encode('utf-8'))
        if self.scalar is None:
            self._grammar(char, at)
            return
        self._consume_scalar(char, at)

    def _charge_element(self, element, at, width=None):
        width = self.pending_width if width is None else width
        element.bytes += width
        element.last = at
        if element.bytes > self.limits.element_bytes:
            element.reject('element-limit')
        self.budget.spend(width, at)

    def _charge(self, at):
        if self.element is not None:
            self._charge_element(self.element, at)

    # -- structural grammar ----------------------------------------------

    def _grammar(self, char, at):
        if not self.started:
            if char != '[':
                raise ParseError('expected-array', at)
            self.started = True
            self.stack.append(_Frame('array', [], 'value'))
            return
        frame = self.stack[-1]
        if frame.kind == 'array':
            self._array_step(frame, char, at)
        else:
            self._object_step(frame, char, at)

    def _array_step(self, frame, char, at):
        if char == ']':
            if frame.state == 'need':
                raise ParseError('invalid-json', at)
            self._close(at)
            return
        if char == ',':
            if frame.state != 'comma':
                raise ParseError('invalid-json', at)
            self._charge(at)
            frame.state = 'need'
            return
        if frame.state not in ('value', 'need'):
            raise ParseError('invalid-json', at)
        self._begin_value(char, at)

    def _object_step(self, frame, char, at):
        if char == '}':
            if frame.state in ('need-key', 'colon', 'value'):
                raise ParseError('invalid-json', at)
            self._close(at)
            return
        if char == ',':
            if frame.state != 'comma':
                raise ParseError('invalid-json', at)
            self._charge(at)
            frame.state = 'need-key'
            return
        if frame.state == 'key' or frame.state == 'need-key':
            if char != '"':
                raise ParseError('invalid-json', at)
            self._begin_string(at, 'key')
        elif frame.state == 'colon':
            if char != ':':
                raise ParseError('invalid-json', at)
            self._charge(at)
            frame.state = 'value'
        elif frame.state == 'value':
            self._begin_value(char, at)
        else:
            raise ParseError('invalid-json', at)

    def _begin_value(self, char, at):
        if self.element is None:
            self.ordinal += 1
            self.element = _Element(self.ordinal, at)
        if len(self.stack) > 1:
            self.stack[-1].state = 'value'
        if char == '"':
            self._begin_string(at, 'string')
        elif char in '-0123456789':
            self._charge(at)
            self.scalar = NumberReader(char, at)
            self.scalar_kind = 'number'
        elif char in 'tfn':
            self._charge(at)
            self.scalar = LiteralReader(char, at)
            self.scalar_kind = 'literal'
        else:
            self._charge(at)
            self._open_container(char, at)

    def _begin_string(self, at, kind):
        self._charge(at)
        self.scalar = StringReader(at)
        self.scalar_kind = kind

    def _open_container(self, char, at):
        if char not in '[{':
            raise ParseError('invalid-json', at)
        if self.element.depth >= self.limits.json_depth:
            self.element.reject('json-depth-limit')
        self.element.depth += 1
        state = 'value' if char == '[' else 'key'
        self.stack.append(_Frame('array' if char == '[' else 'object',
                                 [] if char == '[' else {}, state))
    def _close(self, at):
        frame = self.stack.pop()
        if not self.stack:
            self.closed = True
            return
        element = self.element
        self._charge_element(element, at)
        element.depth -= 1
        if len(self.stack) == 1:
            self.element = None
            self._emit(element, frame.value, at)
            self.stack[0].state = 'comma'
        else:
            self._accept_value(frame.value, at)
    # -- scalar handling --------------------------------------------------

    def _consume_scalar(self, char, at):
        reader = self.scalar
        kind = self.scalar_kind
        if kind in ('string', 'key'):
            self._charge(at)
            if not reader.consume(char, at):
                return
            self.scalar = None
            value = reader.value()
            if kind == 'key':
                self._accept_key(value, at)
            else:
                self._accept_scalar(value, at)
            return
        if kind == 'number':
            if not reader.consume(char):
                self._charge(at)
                return
            self.scalar = None
            self._accept_scalar(reader.value(), at)
            self.consume(char, at)
            return
        self._charge(at)
        if not reader.consume(char, at):
            return
        self.scalar = None
        self._accept_scalar(reader.value(), at)

    def _accept_key(self, key, at):
        frame = self.stack[-1]
        if frame.kind != 'object':
            raise ParseError('invalid-json', at)
        if key in frame.keys:
            self.element.reject('duplicate-field')
        frame.keys.add(key)
        frame.pending_key = key
        frame.state = 'colon'

    def _accept_scalar(self, value, at):
        if len(self.stack) == 1:
            element = self.element
            self.element = None
            self._emit(element, value, at)
            self.stack[0].state = 'comma'
        else:
            self._accept_value(value, at)

    def _accept_value(self, value, at):
        frame = self.stack[-1]
        if frame.state != 'value':
            raise ParseError('invalid-json', at)
        if frame.kind == 'array':
            frame.value.append(value)
        else:
            frame.value[frame.pending_key] = value
            frame.pending_key = None
        frame.state = 'comma'

    def _emit(self, element, value, at):
        self.events.append(JsonEvent(
            element.ordinal, element.start, element.last, element.bytes,
            value, element.rejected, element.code))

    # -- end of input -----------------------------------------------------

    def finish(self, at):
        if not self.started:
            raise ParseError('unexpected-end', at)
        if self.scalar is not None:
            self.scalar.finish(at)
        if not self.closed:
            raise ParseError('unexpected-end', at)
