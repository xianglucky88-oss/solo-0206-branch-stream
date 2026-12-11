from .errors import ParseError

class Comment:
    def __init__(self, limit):
        self.depth = 0
        self.start = None
        self.limit = limit

    def consume(self, char, at):
        if char == '[':
            if self.depth >= self.limit:
                raise ParseError('comment-depth-limit', at)
            if not self.depth:
                self.start = at
            self.depth += 1
        elif char == ']':
            self.depth -= 1
            if not self.depth:
                self.start = None
