import codecs
from .errors import ParseError
from .position import Position

class Utf8Input:
    def __init__(self):
        self.position = Position()
        self.decoder = codecs.getincrementaldecoder('utf-8')()

    def characters(self, data):
        for value in data:
            try:
                text = self.decoder.decode(bytes((value,)))
            except UnicodeDecodeError as error:
                raise ParseError('invalid-utf8', self.position) from error
            if text:
                position = self.position
                self.position = position.advance(text)
                yield text, position

    def finish(self):
        if self.decoder.getstate()[0]:
            raise ParseError('incomplete-utf8', self.position)
