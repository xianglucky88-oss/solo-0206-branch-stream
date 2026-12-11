from .errors import ParseError

class NodeBudget:
    def __init__(self, limit):
        self.limit = limit
        self.nodes = 0

    def spend(self, at):
        if self.nodes >= self.limit:
            raise ParseError('node-limit', at)
        self.nodes += 1

    def reset(self):
        self.nodes = 0
