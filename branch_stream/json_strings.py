from .errors import ParseError

ESCAPES = {'"': '"', '\\': '\\', '/': '/', 'b': '\b', 'f': '\f',
           'n': '\n', 'r': '\r', 't': '\t'}
HEX = '0123456789abcdefABCDEF'


class StringReader:
    """Streaming JSON string; the opening quote has already been seen."""

    def __init__(self, start):
        self.start = start
        self.parts = []
        self.state = 'text'       # text | escape | hex
        self.hex = ''
        self.high_surrogate = 0

    def consume(self, char, at):
        if self.state == 'hex':
            return self._escape_hex(char, at)
        if self.state == 'escape':
            self.state = 'text'
            if char in ESCAPES:
                self.parts.append(ESCAPES[char])
            elif char == 'u':
                self.state = 'hex'
                self.hex = ''
            else:
                raise ParseError('invalid-json-escape', at)
            return False
        if char == '\\':
            self.state = 'escape'
            return False
        if char == '"':
            if self.high_surrogate:
                raise ParseError('lone-surrogate', at)
            return True
        if ord(char) < 0x20:
            raise ParseError('control-in-string', at)
        self.parts.append(char)
        return False

    def _escape_hex(self, char, at):
        if char not in HEX:
            raise ParseError('invalid-json-escape', at)
        self.hex += char
        if len(self.hex) < 4:
            return False
        code = int(self.hex, 16)
        self.hex = ''
        self.state = 'text'
        if 0xD800 <= code <= 0xDBFF:
            if self.high_surrogate:
                raise ParseError('lone-surrogate', at)
            self.high_surrogate = code
            return False
        if 0xDC00 <= code <= 0xDFFF:
            if not self.high_surrogate:
                raise ParseError('lone-surrogate', at)
            code = 0x10000 + (self.high_surrogate - 0xD800) * 0x400 + (code - 0xDC00)
            self.high_surrogate = 0
        elif self.high_surrogate:
            raise ParseError('lone-surrogate', at)
        self.parts.append(chr(code))
        return False

    def finish(self, at):
        if self.state != 'text' or self.high_surrogate:
            raise ParseError('unexpected-end', at)
        raise ParseError('unclosed-string', self.start)

    def value(self):
        return ''.join(self.parts)
