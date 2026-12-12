from .atom import Atom
from .comment import Comment
from .errors import ParseError
from .punctuation import MARKS, breaks_word
from .quoted import QuotedLabel
from .token import Token


class Lexer:
    def __init__(self, limits, *, exact=False):
        self.atom = Atom(
            limits.token,
            getattr(limits, 'number_bytes', None) if exact else None)
        self.comments = Comment(limits.comment_depth)
        self.quoted = None
        self.exact = exact
        # A bare word directly after ``:`` is a length spelling, so the
        # archive number-size cap applies to it instead of the token cap.
        self.expect_number = False

    def _emit(self, token):
        if token.kind in MARKS.values():
            self.expect_number = self.exact and token.kind == 'colon'
        elif token.kind in ('word', 'label'):
            self.expect_number = False
        return token

    def consume(self, char, at):
        if self.comments.depth:
            self.comments.consume(char, at)
            return
        if self.quoted is not None:
            token = self.quoted.consume(char, at)
            if token is None:
                return
            self.quoted = None
            yield self._emit(token)
        if self.atom.start is not None:
            if not breaks_word(char):
                self.atom.append(char, at)
                return
            yield self._emit(self.atom.take('word'))
        if char in MARKS:
            yield self._emit(Token(MARKS[char], char, at))
        elif char == '[':
            self.comments.consume(char, at)
        elif char == ']':
            raise ParseError('unexpected-comment-close', at)
        elif char == "'":
            self.atom.begin(at)
            self.quoted = QuotedLabel(self.atom)
        elif not char.isspace():
            self.atom.begin(at, number=self.expect_number)
            self.atom.append(char, at)

    def finish(self):
        if self.comments.depth:
            raise ParseError('unclosed-comment', self.comments.start)
        if self.quoted is not None:
            if self.quoted.pending is None:
                raise ParseError('unclosed-label', self.atom.start)
            self.quoted = None
            yield self._emit(self.atom.take('label'))
        elif self.atom.start is not None:
            yield self._emit(self.atom.take('word'))
