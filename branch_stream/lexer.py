from .annotation import AnnotationText
from .atom import Atom
from .comment import Comment
from .errors import ParseError
from .punctuation import MARKS, breaks_word
from .quoted import QuotedLabel
from .token import Token

class Lexer:
    def __init__(self, limits):
        self.atom = Atom(limits.token)
        self.comments = Comment(limits.comment_depth)
        self.quoted = None
        self.annotation = None
        self.annotation_limit = limits.annotation_bytes
        self.hot_pending = None

    def consume(self, char, at):
        if self.annotation is not None:
            if self.annotation.consume(char, at):
                text = self.annotation.text()
                start = self.annotation.start
                self.annotation = None
                yield Token('annotation', text, start)
            return
        if self.comments.depth:
            self.comments.consume(char, at)
            return
        if self.hot_pending is not None:
            start = self.hot_pending
            self.hot_pending = None
            if char == '&':
                self.annotation = AnnotationText(self.annotation_limit, start)
            else:
                self.comments.consume('[', start)
                self.comments.consume(char, at)
            return
        if self.quoted is not None:
            token = self.quoted.consume(char, at)
            if token is None:
                return
            self.quoted = None
            yield token
        if self.atom.start is not None:
            if not breaks_word(char):
                self.atom.append(char, at)
                return
            yield self.atom.take('word')
        if char in MARKS:
            yield Token(MARKS[char], char, at)
        elif char == '[':
            self.hot_pending = at
        elif char == ']':
            raise ParseError('unexpected-comment-close', at)
        elif char == "'":
            self.atom.start = at
            self.quoted = QuotedLabel(self.atom)
        elif not char.isspace():
            self.atom.start = at
            self.atom.append(char, at)

    def finish(self):
        if self.annotation is not None:
            raise ParseError('unclosed-annotation', self.annotation.start)
        if self.hot_pending is not None:
            raise ParseError('unclosed-comment', self.hot_pending)
        if self.comments.depth:
            raise ParseError('unclosed-comment', self.comments.start)
        if self.quoted is not None:
            if self.quoted.pending is None:
                raise ParseError('unclosed-label', self.atom.start)
            self.quoted = None
            yield self.atom.take('label')
        elif self.atom.start is not None:
            yield self.atom.take('word')
