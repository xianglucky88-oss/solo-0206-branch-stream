from collections import deque
from .record import TreeRecord

class Delivery:
    def __init__(self):
        self.results = deque()
        self.start = None
        self.ordinal = 0

    def accept(self, token, root):
        if self.start is None:
            self.start = token.start
        if root is not None:
            self.ordinal += 1
            self.results.append(TreeRecord(self.ordinal, root, self.start, token.start.advance(';')))
            self.start = None

    def drain(self):
        result = tuple(self.results)
        self.results.clear()
        return result
