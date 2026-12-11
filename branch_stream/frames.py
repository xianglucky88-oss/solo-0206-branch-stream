from .errors import ParseError

class Frames:
    def __init__(self, limit):
        self.limit = limit
        self.frames = []

    def open(self, at):
        if len(self.frames) >= self.limit:
            raise ParseError('depth-limit', at)
        self.frames.append([])

    def add(self, node, at):
        if not self.frames:
            raise ParseError('orphan-delimiter', at)
        self.frames[-1].append(node)

    def close(self, node, at):
        self.add(node, at)
        return tuple(self.frames.pop())

    def __bool__(self):
        return bool(self.frames)
